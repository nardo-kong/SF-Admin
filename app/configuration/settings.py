"""Feature flags for configuration management."""

from __future__ import annotations

import os

from app import sf_oauth

OAUTH_LIVE_BLOCKER = (
    "Live SuccessFactors capture requires a persistent OAuth service credential "
    "(.configure/sf_oauth.json or SF_OAUTH_* env). Local demo login does not "
    "store SuccessFactors passwords."
)


def oauth_scheduling_available() -> bool:
    return sf_oauth.is_enabled()


def cleanup_writes_enabled() -> bool:
    raw = os.environ.get("SFADMIN_CLEANUP_WRITES", "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def worker_id() -> str:
    return os.environ.get("SFADMIN_WORKER_ID", "local-1")
