"""Session markdown files under conversations/."""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from app.logging_config import get_logger
from app.paths import conversations_dir

logger = get_logger("app.conversations")

_file_locks: dict[str, threading.Lock] = {}
_file_locks_guard = threading.Lock()


def _file_lock(session_id: str) -> threading.Lock:
    with _file_locks_guard:
        if session_id not in _file_locks:
            _file_locks[session_id] = threading.Lock()
        return _file_locks[session_id]


@dataclass
class ChatMessage:
    role: str  # "user" | "assistant"
    content: str
    at: str
    meta: dict[str, Any] | None = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ensure_dir() -> Path:
    d = Path(conversations_dir())
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_sessions() -> list[dict[str, Any]]:
    base = _ensure_dir()
    out: list[dict[str, Any]] = []
    for p in sorted(base.glob("*.md"), key=lambda x: x.stat().st_mtime, reverse=True):
        meta = _read_frontmatter(p)
        if meta:
            out.append(
                {
                    "id": meta.get("id", p.stem),
                    "title": meta.get("title", "Untitled"),
                    "updated_at": meta.get("updated_at", ""),
                }
            )
    return out


def create_session(welcome_assistant_content: str) -> tuple[str, Path]:
    _ensure_dir()
    sid = str(uuid.uuid4())
    title = "New chat"
    now = _now_iso()
    fm = {
        "id": sid,
        "title": title,
        "created_at": now,
        "updated_at": now,
    }
    body = _format_message("assistant", welcome_assistant_content, now)
    path = Path(conversations_dir()) / f"{sid}.md"
    path.write_text(_dump_file(fm, body), encoding="utf-8")
    logger.info("session_created", session_id=sid[:8])
    return sid, path


def get_messages(session_id: str) -> tuple[dict[str, Any], list[ChatMessage]]:
    with _file_lock(session_id):
        path = Path(conversations_dir()) / f"{session_id}.md"
        if not path.is_file():
            logger.warning("session_not_found", session_id=session_id[:8])
            raise FileNotFoundError(session_id)
        text = path.read_text(encoding="utf-8")
        fm, body = _parse_fm_and_body_from_text(text)
        messages = _parse_messages(body)
        return fm or {}, messages


def append_user_message(session_id: str, content: str) -> None:
    with _file_lock(session_id):
        path = Path(conversations_dir()) / f"{session_id}.md"
        if not path.is_file():
            logger.warning("append_user_session_not_found", session_id=session_id[:8])
            raise FileNotFoundError(session_id)
        text = path.read_text(encoding="utf-8")
        fm, body = _parse_fm_and_body_from_text(text)
        now = _now_iso()
        fm["updated_at"] = now
        body = body.rstrip() + "\n\n" + _format_message("user", content, now)
        path.write_text(_dump_file(fm, body), encoding="utf-8")
        logger.debug("user_message_appended", session_id=session_id[:8], content_len=len(content))


def append_assistant_message(
    session_id: str, content: str, meta: dict[str, Any] | None = None
) -> None:
    with _file_lock(session_id):
        path = Path(conversations_dir()) / f"{session_id}.md"
        if not path.is_file():
            logger.warning("append_assistant_session_not_found", session_id=session_id[:8])
            raise FileNotFoundError(session_id)
        text = path.read_text(encoding="utf-8")
        fm, body = _parse_fm_and_body_from_text(text)
        now = _now_iso()
        fm["updated_at"] = now
        block = _format_message("assistant", content, now, meta)
        body = body.rstrip() + "\n\n" + block
        path.write_text(_dump_file(fm, body), encoding="utf-8")
        logger.debug("assistant_message_appended", session_id=session_id[:8], content_len=len(content))


def update_title_from_first_user_line(session_id: str) -> None:
    with _file_lock(session_id):
        path = Path(conversations_dir()) / f"{session_id}.md"
        if not path.is_file():
            return
        text = path.read_text(encoding="utf-8")
        fm, body = _parse_fm_and_body_from_text(text)
        messages = _parse_messages(body)
        for m in messages:
            if m.role == "user":
                line = m.content.strip().split("\n")[0][:80]
                if line:
                    fm["title"] = line
                break
        path.write_text(_dump_file(fm, body), encoding="utf-8")


def delete_session(session_id: str) -> None:
    with _file_lock(session_id):
        path = Path(conversations_dir()) / f"{session_id}.md"
        if path.is_file():
            path.unlink()
            logger.info("session_deleted", session_id=session_id[:8])
        else:
            logger.warning("delete_session_not_found", session_id=session_id[:8])
            raise FileNotFoundError(session_id)
    with _file_locks_guard:
        _file_locks.pop(session_id, None)


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)


def _parse_fm_and_body_from_text(text: str) -> tuple[dict[str, Any], str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text.lstrip()
    fm = yaml.safe_load(m.group(1)) or {}
    return fm, text[m.end() :].lstrip()


def _read_frontmatter(path: Path) -> dict[str, Any] | None:
    text = path.read_text(encoding="utf-8")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return None
    return yaml.safe_load(m.group(1)) or {}


def _body_after_frontmatter(text: str) -> str:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return text
    return text[m.end() :].lstrip()


def _dump_file(fm: dict[str, Any], body: str) -> str:
    y = yaml.safe_dump(fm, default_flow_style=False, allow_unicode=True).strip()
    return f"---\n{y}\n---\n\n{body.lstrip()}"


def _format_message(
    role: str, content: str, at: str, meta: dict[str, Any] | None = None
) -> str:
    lines = [f"### {role}", f"<!-- {at} -->", content.strip()]
    if meta:
        lines.append("```meta")
        lines.append(yaml.safe_dump(meta, allow_unicode=True).strip())
        lines.append("```")
    return "\n".join(lines)


_MSG_START = re.compile(r"^### (user|assistant)\s*$", re.MULTILINE)
_META_FENCE = re.compile(r"```meta\n(.*?)\n```\s*$", re.DOTALL)


def _parse_messages(body: str) -> list[ChatMessage]:
    body = body.strip()
    if not body:
        return []
    parts = list(_MSG_START.finditer(body))
    if not parts:
        return []
    messages: list[ChatMessage] = []
    for i, m in enumerate(parts):
        role = m.group(1)
        start = m.end()
        end = parts[i + 1].start() if i + 1 < len(parts) else len(body)
        chunk = body[start:end].strip()
        ts = ""
        rest = chunk
        if chunk.startswith("<!--"):
            close = chunk.find("-->")
            if close != -1:
                inner = chunk[4:close].strip()
                ts = inner
                rest = chunk[close + 3 :].strip()
        meta = None
        mm = _META_FENCE.search(rest)
        if mm:
            try:
                meta = yaml.safe_load(mm.group(1)) or {}
            except yaml.YAMLError:
                meta = {}
            rest = rest[: mm.start()].strip()
        messages.append(ChatMessage(role=role, content=rest, at=ts, meta=meta))
    return messages
