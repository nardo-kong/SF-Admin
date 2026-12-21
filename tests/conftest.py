from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _config_dir(tmp_path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "configuration"
    root.mkdir()
    monkeypatch.setenv("SFADMIN_CONFIGURATION_DIR", str(root))
    monkeypatch.delenv("SFADMIN_CLEANUP_WRITES", raising=False)
    from app.configuration.db import reset_for_tests

    reset_for_tests()
    yield
    reset_for_tests()
