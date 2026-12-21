from __future__ import annotations

import os

from app.paths import configuration_data_dir


def artifacts_root() -> str:
    path = os.path.join(configuration_data_dir(), "artifacts")
    os.makedirs(path, exist_ok=True)
    return path


def publish_dir(tenant_key: str, version_id: str) -> str:
    return os.path.join(artifacts_root(), tenant_key, version_id)


def artifact_dir(tenant_key: str, version_id: str) -> str:
    return publish_dir(tenant_key, version_id)


def comparison_dir(tenant_key: str, comparison_id: str) -> str:
    path = os.path.join(artifacts_root(), tenant_key, "comparisons", comparison_id)
    os.makedirs(path, exist_ok=True)
    return path
