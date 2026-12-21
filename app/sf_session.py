"""Server-side SuccessFactors credentials per browser session."""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass


@dataclass
class SFCredentials:
    api_host: str
    company_id: str
    username: str
    password: str
    created_at: float
    actor: str = ""

    def actor_name(self) -> str:
        return (self.actor or self.username or "").strip() or "unknown"


_lock = threading.Lock()
_by_id: dict[str, SFCredentials] = {}
_TTL_SEC = 8 * 3600


def create_session(creds: SFCredentials) -> str:
    sid = secrets.token_urlsafe(32)
    with _lock:
        _prune_locked()
        _by_id[sid] = creds
    return sid


def get_session(session_id: str | None) -> SFCredentials | None:
    if not session_id:
        return None
    with _lock:
        _prune_locked()
        c = _by_id.get(session_id)
        if c is None:
            return None
        if time.time() - c.created_at > _TTL_SEC:
            del _by_id[session_id]
            return None
        return c


def destroy_session(session_id: str | None) -> None:
    if not session_id:
        return
    with _lock:
        _by_id.pop(session_id, None)


def _prune_locked() -> None:
    now = time.time()
    dead = [k for k, v in _by_id.items() if now - v.created_at > _TTL_SEC]
    for k in dead:
        del _by_id[k]
