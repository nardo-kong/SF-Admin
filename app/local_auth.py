"""Local demo accounts for the admin console. Not SuccessFactors credentials."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from typing import Any

from app.configuration.db import connect, init_db, transaction
from app.logging_config import get_logger
from app.paths import configure_dir

logger = get_logger("app.local_auth")

ITERATIONS = 200_000
USERS_FILENAME = "local_users.json"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iter_s, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    try:
        rounds = int(iter_s)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), rounds)
    return secrets.compare_digest(dk.hex(), digest)


def _normalize_username(username: str) -> str:
    return (username or "").strip()


def get_user(username: str) -> dict[str, Any] | None:
    init_db()
    name = _normalize_username(username)
    if not name:
        return None
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM local_user WHERE username=?", (name,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_user(username: str, password: str, *, created_by: str = "seed") -> None:
    name = _normalize_username(username)
    if not name:
        raise ValueError("Username is required")
    if len(name) > 64:
        raise ValueError("Username is too long")
    if not (password or "").strip():
        raise ValueError("Password is required")
    if get_user(name):
        raise ValueError("Username already exists")
    from app.configuration.repository import utcnow

    with transaction() as conn:
        conn.execute(
            "INSERT INTO local_user (username, password_hash, created_at, created_by) VALUES (?,?,?,?)",
            (name, hash_password(password), utcnow(), created_by),
        )


def authenticate(username: str, password: str) -> str | None:
    row = get_user(username)
    if not row:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return row["username"]


def _users_file() -> str:
    return os.path.join(configure_dir(), USERS_FILENAME)


def seed_users() -> None:
    """Ensure the default demo account and any operator file accounts exist."""

    init_db()
    demo_user = os.environ.get("SFADMIN_DEMO_USERNAME", "demo").strip() or "demo"
    demo_password = os.environ.get("SFADMIN_DEMO_PASSWORD", "demo")
    if not get_user(demo_user):
        create_user(demo_user, demo_password, created_by="seed")
        logger.info("local_user_seeded", username=demo_user)

    path = _users_file()
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except Exception as e:  # noqa: BLE001
        logger.error("local_users_file_invalid", path=path, error=str(e))
        return
    rows = payload.get("users") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = _normalize_username(str(item.get("username") or ""))
        password = str(item.get("password") or "")
        if not name or not password or get_user(name):
            continue
        try:
            create_user(name, password, created_by="file")
            logger.info("local_user_imported", username=name)
        except ValueError:
            continue
