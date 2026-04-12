"""Chat completion via OpenRouter (OpenAI-compatible API)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    RateLimitError,
)

from app.llm_config import load_llm_settings, resolve_api_key
from app.logging_config import get_logger

logger = get_logger("app.llm")

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "google/gemma-4-31b-it"


def _parsed_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _is_openrouter_base(url: str) -> bool:
    h = _parsed_host(url)
    return h == "openrouter.ai" or h.endswith(".openrouter.ai")


def _is_allowed_llm_base(url: str) -> bool:
    """Allow loopback / RFC1918 (legacy local servers) or HTTPS OpenRouter only."""

    try:
        p = urlparse(url)
        scheme = (p.scheme or "").lower()
        host = (p.hostname or "").lower()
    except Exception:
        return False

    if _is_openrouter_base(url):
        return scheme == "https"

    if scheme not in ("http", "https"):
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


def _normalize_openrouter_api_key(api_key: str) -> str:
    """OpenRouter keys are ``sk-or-v1-…``; some UIs only show the ``v1-…`` suffix."""

    k = api_key.strip()
    if k.startswith("sk-or-"):
        return k
    if k.startswith("v1-"):
        return f"sk-or-{k}"
    return k


def _openai_client(
    settings: dict[str, Any],
    *,
    api_key: str,
    base_url: str,
    timeout: float,
) -> OpenAI:
    if _is_openrouter_base(base_url):
        api_key = _normalize_openrouter_api_key(api_key)
    kwargs: dict[str, Any] = {"api_key": api_key, "base_url": base_url, "timeout": timeout}
    if _is_openrouter_base(base_url):
        headers: dict[str, str] = {"X-OpenRouter-Title": "SF Admin"}
        ref = settings.get("openrouter_http_referer")
        if isinstance(ref, str) and ref.strip():
            headers["HTTP-Referer"] = ref.strip()
        title = settings.get("openrouter_title")
        if isinstance(title, str) and title.strip():
            headers["X-OpenRouter-Title"] = title.strip()
        kwargs["default_headers"] = headers
    return OpenAI(**kwargs)


def _primary_and_fallback_models(settings: dict[str, Any]) -> tuple[str, str | None]:
    raw_p = settings.get("model")
    if isinstance(raw_p, str) and raw_p.strip():
        primary = raw_p.strip()
    else:
        primary = DEFAULT_MODEL

    raw_f = settings.get("fallback_model")
    if isinstance(raw_f, str) and raw_f.strip():
        fb = raw_f.strip()
        if fb != primary:
            return primary, fb
    return primary, None


def _model_mismatch_bad_request(exc: BadRequestError) -> bool:
    body = str(exc)
    return "model_not_found" in body or "invalid model" in body.lower()


def _bad_request_suggests_rate_or_free_tier(exc: BadRequestError) -> bool:
    s = str(exc).lower()
    return any(
        needle in s
        for needle in (
            "rate",
            "too many requests",
            "quota",
            "insufficient",
            "free model",
            "capacity",
            "overload",
        )
    )


def _build_messages(
    system: str,
    history: list[dict[str, str]],
    user_message: str,
) -> list[dict[str, Any]]:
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


_TOOL_FOLLOWUP_USER = (
    "The messages above include JSON from local data tools. Answer the user's question "
    "(from the first user message in this chat) using only that information. "
    "If you need more local data, call tools again."
)


def _not_configured_message() -> str:
    return (
        "The AI assistant is not configured: set `api_key` in `.configure/llm.local.json` "
        "with your [OpenRouter](https://openrouter.ai/) API key, or set the `LLM_API_KEY` "
        "environment variable."
    )


def _auth_failed_message() -> str:
    return (
        "OpenRouter rejected the request (401). Check that your API key is valid and "
        "set in `.configure/llm.local.json` (`api_key`) or `LLM_API_KEY`."
    )


def _connection_failed_message(base_url: str, model: str, e: Exception) -> str:
    return (
        f"**Could not reach the LLM API** (`{base_url}`).\n\n"
        "Check network access and `base_url` in `.configure/llm.json`. "
        f"Configured model: `{model}`.\n\n"
        f"Details: `{e!s}`"
    )


def run_chat_completion_with_tools(
    history: list[dict[str, str]],
    user_message: str,
    *,
    system_extra: str | None = None,
    tools: list[dict[str, Any]],
    tool_runner: Callable[[str, dict[str, Any]], str],
    max_tool_rounds: int = 6,
) -> str:
    """Chat with OpenAI-style tools; falls back to single-blob completion if the server rejects tools."""

    settings = load_llm_settings()
    api_key = resolve_api_key(settings)
    if not api_key:
        logger.warning("llm_not_configured")
        return _not_configured_message()

    base_url = str(settings.get("base_url") or DEFAULT_BASE_URL).strip()
    if not _is_allowed_llm_base(base_url):
        return (
            "**LLM config:** `base_url` must be **https://openrouter.ai/api/v1** or a **localhost** / "
            f"**private LAN** OpenAI-compatible server. Current value: `{base_url}`"
        )

    primary, fallback_m = _primary_and_fallback_models(settings)
    timeout = float(settings.get("timeout_sec") or 120)

    system = settings.get("system_prompt") or (
        "You help review SAP SuccessFactors permission group data. "
        "The user can extract permission groups by choosing option 1 or asking to extract. "
        "Be concise and practical."
    )
    if system_extra:
        system = f"{system}\n\n{system_extra}"

    client = _openai_client(settings, api_key=api_key, base_url=base_url, timeout=timeout)

    msgs: list[dict[str, Any]] = list(_build_messages(system, history, user_message))
    eff_model = primary

    def _create(extra: dict[str, Any] | None = None) -> Any:
        nonlocal eff_model
        kwargs: dict[str, Any] = {"model": eff_model, "messages": msgs}
        if extra:
            kwargs.update(extra)
        try:
            return client.chat.completions.create(**kwargs)
        except RateLimitError:
            if fallback_m and eff_model != fallback_m:
                eff_model = fallback_m
                kwargs["model"] = eff_model
                return client.chat.completions.create(**kwargs)
            raise
        except APIStatusError as e:
            if (
                fallback_m
                and eff_model != fallback_m
                and e.status_code in (402, 429)
            ):
                eff_model = fallback_m
                kwargs["model"] = eff_model
                return client.chat.completions.create(**kwargs)
            raise
        except BadRequestError as e:
            if fallback_m and eff_model != fallback_m and (
                _model_mismatch_bad_request(e)
                or _bad_request_suggests_rate_or_free_tier(e)
            ):
                eff_model = fallback_m
                kwargs["model"] = eff_model
                return client.chat.completions.create(**kwargs)
            raise

    try:
        try:
            resp = _create({"tools": tools, "tool_choice": "auto"})
        except BadRequestError as e:
            err_s = str(e).lower()
            if (
                "tool" in err_s
                or "function" in err_s
                or "invalid" in err_s
                or "jinja" in err_s
                or "prompt template" in err_s
                or "no user query" in err_s
            ):
                logger.warning("llm_tools_unsupported_fallback", error=str(e)[:500])
                return run_chat_completion(history, user_message, system_extra=system_extra)
            raise

        for _ in range(max_tool_rounds):
            if not resp.choices:
                return "The model returned no choices."
            choice = resp.choices[0]
            msg = choice.message
            tcalls = getattr(msg, "tool_calls", None)
            if not tcalls:
                return (msg.content or "").strip() or "The model returned an empty response."

            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in tcalls
                ],
            }
            msgs.append(assistant_entry)

            for tc in tcalls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except json.JSONDecodeError:
                    args = {}
                out = tool_runner(tc.function.name, args)
                msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": out,
                    }
                )

            msgs.append({"role": "user", "content": _TOOL_FOLLOWUP_USER})

            try:
                resp = _create({"tools": tools, "tool_choice": "auto"})
            except BadRequestError as e:
                err_s = str(e).lower()
                if "jinja" in err_s or "no user query" in err_s or "prompt template" in err_s:
                    logger.warning("llm_tool_round_template_retry", error=str(e)[:400])
                    msgs.pop()
                    msgs.append(
                        {
                            "role": "user",
                            "content": "Continue: reply to the user using the tool output JSON above.",
                        }
                    )
                    try:
                        resp = _create({"tools": tools, "tool_choice": "auto"})
                    except BadRequestError as e2:
                        logger.error("llm_tool_round_failed", error=str(e2), exc_info=True)
                        return (
                            "**The model rejected the follow-up message after tool use.**\n\n"
                            "Try asking again without tools, or shorten the export context.\n\n"
                            f"Details: `{e2!s}`"
                        )
                else:
                    logger.error("llm_tool_round_failed", error=str(e), exc_info=True)
                    return f"**LLM error during tool use:** `{e!s}`"

        return "**Tool loop limit reached.** Try a narrower question or re-export with a smaller dataset."
    except AuthenticationError:
        logger.error("llm_auth_failed", exc_info=True)
        return _auth_failed_message()
    except (APIConnectionError, APITimeoutError) as e:
        logger.error("llm_connection_failed", base_url=base_url, error=str(e), exc_info=True)
        return _connection_failed_message(base_url, primary, e)
    except BadRequestError as e:
        err_s = str(e)
        el = err_s.lower()
        if "jinja" in el or "prompt template" in el or "no user query" in el:
            logger.warning("llm_template_outer_fallback", error=err_s[:800])
            return run_chat_completion(history, user_message, system_extra=system_extra)
        raise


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
        return _not_configured_message()

    base_url = str(settings.get("base_url") or DEFAULT_BASE_URL).strip()
    if not _is_allowed_llm_base(base_url):
        return (
            "**LLM config:** `base_url` must be **https://openrouter.ai/api/v1** or a **localhost** / "
            f"**private LAN** OpenAI-compatible server. Current value: `{base_url}`"
        )

    primary, fallback_m = _primary_and_fallback_models(settings)
    timeout = float(settings.get("timeout_sec") or 120)

    system = settings.get("system_prompt") or (
        "You help review SAP SuccessFactors permission group data. "
        "The user can extract permission groups by choosing option 1 or asking to extract. "
        "Be concise and practical."
    )
    if system_extra:
        system = f"{system}\n\n{system_extra}"

    client = _openai_client(settings, api_key=api_key, base_url=base_url, timeout=timeout)

    msgs = _build_messages(system, history, user_message)
    logger.debug(
        "llm_request",
        model=primary,
        history_len=len(history),
    )
    eff_model = primary

    def _do_create() -> Any:
        nonlocal eff_model
        try:
            return client.chat.completions.create(model=eff_model, messages=msgs)
        except RateLimitError:
            if fallback_m and eff_model != fallback_m:
                eff_model = fallback_m
                logger.info("llm_fallback_after_rate_limit", model=eff_model)
                return client.chat.completions.create(model=eff_model, messages=msgs)
            raise
        except APIStatusError as e:
            if fallback_m and eff_model != fallback_m and e.status_code in (402, 429):
                eff_model = fallback_m
                logger.info("llm_fallback_after_status", status=e.status_code, model=eff_model)
                return client.chat.completions.create(model=eff_model, messages=msgs)
            raise
        except BadRequestError as e:
            if fallback_m and eff_model != fallback_m and (
                _model_mismatch_bad_request(e)
                or _bad_request_suggests_rate_or_free_tier(e)
            ):
                eff_model = fallback_m
                logger.info(
                    "llm_fallback_after_bad_request",
                    model=eff_model,
                    error=str(e)[:300],
                )
                return client.chat.completions.create(model=eff_model, messages=msgs)
            raise

    try:
        resp = _do_create()
        choice = resp.choices[0]
        content = (choice.message.content or "").strip()
        logger.debug("llm_response", content_length=len(content))
        return content
    except (IndexError, AttributeError):
        logger.error("llm_empty_choices")
        return "The model returned an empty response."
    except AuthenticationError as e:
        logger.error("llm_auth_failed", error=str(e), exc_info=True)
        return _auth_failed_message()
    except (APIConnectionError, APITimeoutError) as e:
        logger.error("llm_connection_failed", base_url=base_url, error=str(e), exc_info=True)
        return _connection_failed_message(base_url, primary, e)
    except BadRequestError as e:
        err_s = str(e)
        if (
            "jinja" in err_s.lower()
            or "prompt template" in err_s.lower()
            or "no user query" in err_s.lower()
        ):
            logger.error("llm_template_rejected", error=err_s[:1200])
            return (
                "**The model rejected the prompt format.**\n\n"
                "Try a different model in `.configure/llm.json` or contact support.\n\n"
                f"Details: `{err_s[:400]}{'…' if len(err_s) > 400 else ''}`"
            )
        logger.error("llm_bad_request", error=err_s, exc_info=True)
        raise
    except Exception as e:
        logger.error("llm_api_error", error=str(e), exc_info=True)
        raise
