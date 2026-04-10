"""Load LLM settings from .configure/llm.json with optional llm.local.json override."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from typing import Any

from app.paths import configure_dir


def load_llm_settings() -> dict[str, Any]:
    base = _read_json(os.path.join(configure_dir(), "llm.json"))
    local_path = os.path.join(configure_dir(), "llm.local.json")
    if os.path.isfile(local_path):
        local = _read_json(local_path)
        base = _deep_merge(base, local)
    return base


def _read_json(path: str) -> dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _deep_merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(a)
    for k, v in b.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _normalize_api_key(raw: str) -> str:
    s = raw.strip()
    for ch in ("\ufeff", "\u200b", "\u200c", "\u200d"):
        s = s.strip(ch)
    return s


def resolve_api_key(settings: dict[str, Any]) -> str | None:
    """Resolve key: optional ``api_key_env`` → ``api_key`` in JSON → ``LLM_API_KEY`` env."""

    env_name = _normalize_api_key(str(settings.get("api_key_env") or ""))
    if env_name:
        v = _normalize_api_key(os.environ.get(env_name, ""))
        if v:
            return v

    key = settings.get("api_key")
    if isinstance(key, str):
        v = _normalize_api_key(key)
        if v:
            return v

    v = _normalize_api_key(os.environ.get("LLM_API_KEY", ""))
    if v:
        return v

    return None
