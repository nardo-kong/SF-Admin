"""Thread-safe in-memory progress for long-running session jobs (e.g. OData export)."""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_by_session: dict[str, dict[str, Any]] = {}


def set_progress(session_id: str, **kwargs: Any) -> None:
    with _lock:
        cur = dict(_by_session.get(session_id, {}))
        cur.update(kwargs)
        _by_session[session_id] = cur


def get_progress(session_id: str) -> dict[str, Any] | None:
    with _lock:
        v = _by_session.get(session_id)
        return dict(v) if v else None


def clear_progress(session_id: str) -> None:
    with _lock:
        _by_session.pop(session_id, None)
