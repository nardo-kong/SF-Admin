"""Signed cookie for opaque server session id."""

from __future__ import annotations

import os

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.logging_config import get_logger

logger = get_logger("app.cookie_auth")


def _ser() -> URLSafeTimedSerializer:
    secret = os.environ.get("SFADMIN_SECRET", "dev-change-me-in-production")
    return URLSafeTimedSerializer(secret, salt="sfadmin-session")


def sign_session_id(session_id: str) -> str:
    logger.debug("signing_session_id", session_id_prefix=session_id[:8])
    return _ser().dumps(session_id)


def read_session_id(cookie_value: str | None) -> str | None:
    if not cookie_value:
        return None
    try:
        sid = _ser().loads(cookie_value, max_age=8 * 3600)
        logger.debug("session_id_loaded", session_id_prefix=str(sid)[:8])
        return sid
    except BadSignature:
        logger.warning("cookie_bad_signature")
        return None
    except SignatureExpired:
        logger.warning("cookie_signature_expired")
        return None
