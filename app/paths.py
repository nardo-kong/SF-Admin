"""Project-root-relative paths."""

from __future__ import annotations

import os

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def project_root() -> str:
    return _PROJECT_ROOT


def workplace_dir() -> str:
    return os.path.join(_PROJECT_ROOT, "workplace")


def conversations_dir() -> str:
    return os.path.join(_PROJECT_ROOT, "conversations")


def configure_dir() -> str:
    return os.path.join(_PROJECT_ROOT, ".configure")


def web_dist_dir() -> str:
    return os.path.join(_PROJECT_ROOT, "web", "dist")


def configuration_data_dir() -> str:
    """Persistent configuration-management store (SQLite + immutable artifacts)."""

    override = os.environ.get("SFADMIN_CONFIGURATION_DIR", "").strip()
    if override:
        return override
    return os.path.join(_PROJECT_ROOT, "data", "configuration")


def template_workbook_path() -> str:
    return os.path.join(_PROJECT_ROOT, "template_workbook.xlsx")
