"""Chat completion against a local OpenAI-compatible LLM server (LM Studio, MLX, etc.)."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import requests
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
)

from app.llm_config import load_llm_settings, resolve_api_key
from app.logging_config import get_logger

logger = get_logger("app.llm")

DEFAULT_BASE_URL = "http://127.0.0.1:1234/v1"
DEFAULT_MODEL = "qwen3.5-0.8b-mlx"


def _is_allowed_llm_base(url: str) -> bool:
    """Allow loopback and RFC1918 hosts so a LAN MLX / LM Studio box is permitted."""

    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if host in ("localhost", "127.0.0.1", "0.0.0.0"):
        return True
    if host.startswith("192.168."):
        return True
    if host.startswith("10."):
        return True
    parts = host.split(".")
    if len(parts) == 4 and parts[0] == "172":
        try:
            second = int(parts[1])
            if 16 <= second <= 31:
                return True
        except ValueError:
            pass
    return False


def _openai_base_to_origin(base_url: str) -> str:
    """``http://host:port/v1`` → ``http://host:port`` for LM Studio's REST API."""

    u = base_url.rstrip("/")
    if u.lower().endswith("/v1"):
        u = u[:-3]
    return u.rstrip("/")


def _first_loaded_chat_model_from_rest(origin: str, api_key: str, timeout: float) -> str | None:
    """Use LM Studio ``GET /api/v0/models`` (``state: loaded``), not OpenAI ``/v1/models`` order."""

    url = f"{origin}/api/v0/models"
    headers: dict[str, str] = {}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    try:
        r = requests.get(url, headers=headers, timeout=timeout)
        r.raise_for_status()
        payload = r.json()
    except Exception as e:
        logger.warning("lmstudio_rest_models_failed", url=url, error=str(e))
        return None

    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None

    loaded = [
        x
        for x in items
        if isinstance(x, dict)
        and str(x.get("state", "")).lower() == "loaded"
        and isinstance(x.get("id"), str)
        and x["id"].strip()
    ]
    if not loaded:
        return None

    def _pick(preferred_type: str) -> str | None:
        for x in loaded:
            if str(x.get("type", "")).lower() == preferred_type:
                return str(x["id"]).strip()
        return None

    for t in ("llm", "vlm"):
        mid = _pick(t)
        if mid:
            logger.info("llm_model_from_lmstudio_loaded_state", model=mid, model_type=t)
            return mid

    for x in loaded:
        if str(x.get("type", "")).lower() == "embeddings":
            continue
        mid = str(x["id"]).strip()
        logger.info("llm_model_from_lmstudio_loaded_state", model=mid, model_type=x.get("type"))
        return mid

    return None


def _first_listed_model_id(client: OpenAI) -> str | None:
    """First entry from OpenAI-compatible ``/v1/models`` (arbitrary order; not “loaded in UI”)."""

    try:
        lst = client.models.list()
        if lst.data:
            mid = lst.data[0].id
            logger.info("llm_model_from_openai_models_first_entry", model=mid)
            return mid
    except Exception as e:
        logger.warning("llm_models_list_failed", error=str(e))
    return None


def _resolve_effective_model(
    client: OpenAI,
    configured: str,
    *,
    base_url: str,
    api_key: str,
    timeout: float,
) -> str:
    if configured.strip().lower() != "auto":
        return configured.strip()

    origin = _openai_base_to_origin(base_url)
    rest_timeout = min(float(timeout), 30.0)
    loaded = _first_loaded_chat_model_from_rest(origin, api_key, rest_timeout)
    if loaded:
        return loaded

    first = _first_listed_model_id(client)
    if not first:
        raise ValueError(
            "**LM Studio:** could not resolve `model: \"auto\"`. Load a chat model in LM Studio, "
            "start **Local Server**, or set `\"model\"` to the exact id from the UI "
            f"(e.g. `{DEFAULT_MODEL}`). If `/api/v0/models` is unavailable, "
            "`auto` falls back to the **first** entry of `/v1/models`, which is **not** "
            "the model selected in the Load tab."
        )
    logger.warning(
        "llm_auto_fallback_openai_models_first",
        model=first,
        hint="Prefer explicit model id or ensure GET /api/v0/models returns state=loaded",
    )
    return first


def _model_mismatch_bad_request(exc: BadRequestError) -> bool:
    body = str(exc)
    return "model_not_found" in body or "invalid model" in body.lower()


def _build_messages(
    system: str,
    history: list[dict[str, str]],
    user_message: str,
) -> list[dict[str, Any]]:
    """Single ``user`` message: system + transcript + latest query (Qwen / LM Studio Jinja safe)."""

    parts: list[str] = [
        system.strip(),
        "",
        "### Prior conversation",
        "",
    ]
    for m in history:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            tag = "User" if m["role"] == "user" else "Assistant"
            parts.append(f"{tag}: {m['content'].strip()}")
            parts.append("")
    parts.append("### Current message")
    parts.append("")
    parts.append(f"User: {user_message.strip()}")
    blob = "\n".join(p for p in parts if p is not None).strip()
    if not blob:
        blob = user_message.strip() or "Hello"
    return [{"role": "user", "content": blob}]


def run_chat_completion(
    history: list[dict[str, str]],
    user_message: str,
    *,
    system_extra: str | None = None,
) -> str:
    settings = load_llm_settings()
    api_key = resolve_api_key(settings)
    if not api_key:
        logger.warning("llm_not_configured")
        return (
            "The AI assistant is not configured: set `api_key` in `.configure/llm.local.json` "
            "(LM Studio accepts any non-empty string, e.g. `lm-studio`) or set `LLM_API_KEY`."
        )

    base_url = str(settings.get("base_url") or DEFAULT_BASE_URL).strip()
    if not _is_allowed_llm_base(base_url):
        return (
            "**LLM config:** `base_url` must use **localhost** or a **private LAN** address "
            f"(e.g. `192.168.x.x`). Current value: `{base_url}`"
        )

    model_cfg = settings.get("model")
    if model_cfg is None or (isinstance(model_cfg, str) and not model_cfg.strip()):
        model_cfg = DEFAULT_MODEL
    else:
        model_cfg = str(model_cfg).strip()
    timeout = float(settings.get("timeout_sec") or 120)

    system = settings.get("system_prompt") or (
        "You help review SAP SuccessFactors permission group data. "
        "The user can extract permission groups by choosing option 1 or asking to extract. "
        "Be concise and practical."
    )
    if system_extra:
        system = f"{system}\n\n{system_extra}"

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)

    try:
        effective_model = _resolve_effective_model(
            client,
            model_cfg,
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
        )
    except ValueError as e:
        return str(e)

    msgs = _build_messages(system, history, user_message)
    logger.debug(
        "llm_request",
        model=effective_model,
        history_len=len(history),
    )
    try:
        try:
            resp = client.chat.completions.create(model=effective_model, messages=msgs)
        except BadRequestError as e:
            if _model_mismatch_bad_request(e):
                fallback = _first_listed_model_id(client)
                if fallback and fallback != effective_model:
                    logger.info(
                        "llm_model_retry_after_mismatch",
                        previous=effective_model,
                        fallback=fallback,
                    )
                    resp = client.chat.completions.create(model=fallback, messages=msgs)
                else:
                    raise
            else:
                raise
        choice = resp.choices[0]
        content = (choice.message.content or "").strip()
        logger.debug("llm_response", content_length=len(content))
        return content
    except (IndexError, AttributeError):
        logger.error("llm_empty_choices")
        return "The model returned an empty response."
    except AuthenticationError as e:
        logger.error("llm_auth_failed", error=str(e), exc_info=True)
        return (
            "LM Studio rejected the request (401). Set `api_key` in `.configure/llm.local.json` "
            "to any non-empty string (e.g. `lm-studio`); the local server usually ignores it."
        )
    except (APIConnectionError, APITimeoutError) as e:
        logger.error("llm_connection_failed", base_url=base_url, error=str(e), exc_info=True)
        return (
            f"**Could not reach the LLM server** (`{base_url}`).\n\n"
            "Ensure the OpenAI-compatible server is running on the host/port in `.configure/llm.json` "
            f"(model `{model_cfg}`). Test with: `curl {base_url.rstrip('/')}/models`.\n\n"
            f"Details: `{e!s}`"
        )
    except BadRequestError as e:
        err_s = str(e)
        if (
            "jinja" in err_s.lower()
            or "prompt template" in err_s.lower()
            or "no user query" in err_s.lower()
        ):
            logger.error("llm_lmstudio_jinja_failed", error=err_s[:1200])
            return (
                "**LM Studio rejected the prompt (Jinja template).**\n\n"
                "This app sends a **single user message** to avoid common Qwen 3.5 template bugs. "
                "If you still see this:\n\n"
                "1. **Update LM Studio** to the latest build.\n"
                "2. In **My Models** → your model → **Prompt Template**, try a community preset.\n"
                "3. See [LM Studio bug tracker](https://github.com/lmstudio-ai/lmstudio-bug-tracker/issues?q=No+user+query).\n\n"
                f"Details: `{err_s[:400]}{'…' if len(err_s) > 400 else ''}`"
            )
        logger.error("llm_bad_request", error=err_s, exc_info=True)
        raise
    except Exception as e:
        logger.error("llm_api_error", error=str(e), exc_info=True)
        raise
