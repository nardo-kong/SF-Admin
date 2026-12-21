"""Run configuration generation jobs and publish immutable versions."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from typing import Any

from app.configuration import jsonutil, repository as repo
from app.configuration.adapters import permission as perm
from app.configuration.normalize import snapshot_tables
from app.configuration.paths_util import publish_dir
from app.configuration.registry import NORMALIZER_VERSION, SCHEMA_VERSION, validate_components
from app.configuration.workbook import write_unified_workbook
from app.logging_config import get_logger
from app.paths import configuration_data_dir
from sf_permission_export import basic_auth_session

logger = get_logger("configuration.generation")


class GenerationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run_generation_job(
    job_id: str,
    *,
    api_host: str,
    company_id: str,
    username: str,
    password: str,
    created_by: str,
) -> None:
    job = repo.get_job(job_id)
    if not job:
        raise GenerationError("job_not_found", job_id)
    tenant_key = job["tenant_key"]
    config_type = job["config_type"]
    components = jsonutil.loads(job["components"], [])
    components = validate_components(config_type, components)
    started = repo.utcnow()
    repo.update_job(job_id, status="running", stage="validate", started_at=job.get("started_at") or started)

    sess = basic_auth_session(username, password, company_id, api_host.rstrip("/"))

    def progress(component: str, done: int, total: int, errors: int) -> None:
        repo.update_job(
            job_id,
            stage=f"extract:{component}",
            progress_done=done,
            progress_total=total,
            error_message=None if errors == 0 else f"{errors} component errors so far",
        )

    raw: dict[str, Any] = {}
    try:
        if "group" in components:
            raw["group"] = perm.extract_groups(
                sess,
                api_host=api_host,
                company=company_id,
                user=username,
                password=password,
                progress=progress,
            )
        if "role_settings" in components:
            raw["role_settings"] = perm.extract_role_settings(
                sess, api_host=api_host, company=company_id, progress=progress
            )
        if "role_assignment" in components:
            raw["role_assignment"] = perm.extract_role_assignments(
                sess, api_host=api_host, company=company_id, progress=progress
            )
    except Exception as e:  # noqa: BLE001
        logger.error("generation_extract_failed", job_id=job_id, error=str(e), exc_info=True)
        repo.update_job(
            job_id,
            status="failed",
            stage="extract",
            error_code="extract_failed",
            error_message=str(e),
            finished_at=repo.utcnow(),
            lease_owner=None,
            lease_until=None,
        )
        return

    fatal_errors = []
    for name in components:
        payload = raw.get(name) or {}
        errs = payload.get("errors") or []
        if name not in raw:
            fatal_errors.append(f"{name}: component was not extracted")
            continue
        if errs:
            sample = errs[0]
            if isinstance(sample, dict):
                sample = sample.get("error") or str(sample)
            fatal_errors.append(f"{name}: {len(errs)} extraction error(s); {sample}")

    if fatal_errors:
        repo.update_job(
            job_id,
            status="failed",
            stage="extract",
            error_code="extract_empty",
            error_message="; ".join(fatal_errors),
            finished_at=repo.utcnow(),
            lease_owner=None,
            lease_until=None,
        )
        return

    repo.update_job(job_id, stage="normalize")
    tables = snapshot_tables(raw)
    tables["captured_components"] = components
    finished = repo.utcnow()
    seq = repo.next_sequence(tenant_key, config_type)
    version_id = f"v{seq:03d}_{job_id[-8:]}"
    version_label = f"v{seq:03d}"
    manifest = {
        "version_id": version_id,
        "version_label": version_label,
        "sequence": seq,
        "tenant_key": tenant_key,
        "company_id": company_id,
        "api_host": api_host.rstrip("/"),
        "config_type": config_type,
        "components": components,
        "schema_version": SCHEMA_VERSION,
        "normalizer_version": NORMALIZER_VERSION,
        "capture_started_at": started,
        "capture_finished_at": finished,
        "trigger": job.get("trigger"),
        "created_by": created_by,
        "job_id": job_id,
        "component_error_counts": {k: v.get("error_count", 0) for k, v in raw.items()},
    }

    repo.update_job(job_id, stage="write_workbook")
    root = configuration_data_dir()
    staging = tempfile.mkdtemp(prefix=f"{version_id}_", dir=root)
    try:
        snapshot_path = os.path.join(staging, "snapshot.json")
        raw_path = os.path.join(staging, "raw.json")
        xlsx_path = os.path.join(staging, "permission.xlsx")
        manifest_path = os.path.join(staging, "manifest.json")
        with open(snapshot_path, "w", encoding="utf-8") as f:
            json.dump(tables, f, ensure_ascii=False, indent=2)
        with open(raw_path, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        write_unified_workbook(xlsx_path, version_id=version_label, manifest=manifest, tables=tables)
        checksum = _sha256_file(snapshot_path)
        dest = publish_dir(tenant_key, version_id)
        repo.update_job(job_id, stage="publish")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            shutil.rmtree(dest)
        os.replace(staging, dest)
        staging = ""  # moved
        refs = {
            "snapshot": "snapshot.json",
            "raw": "raw.json",
            "xlsx": "permission.xlsx",
            "manifest": "manifest.json",
        }
        repo.insert_version(
            {
                "id": version_id,
                "tenant_key": tenant_key,
                "config_type": config_type,
                "sequence": seq,
                "components": jsonutil.dumps(components),
                "schema_version": SCHEMA_VERSION,
                "capture_started_at": started,
                "capture_finished_at": finished,
                "created_by": created_by,
                "job_id": job_id,
                "manifest": jsonutil.dumps(manifest),
                "artifact_refs": jsonutil.dumps(refs),
                "checksum": checksum,
                "status": "ready",
            }
        )
        repo.update_job(
            job_id,
            status="succeeded",
            stage="done",
            version_id=version_id,
            finished_at=finished,
            progress_done=1,
            progress_total=1,
            lease_owner=None,
            lease_until=None,
            error_code=None,
            error_message=None,
        )
        repo.insert_audit(
            tenant_key=tenant_key,
            kind="version_published",
            actor=created_by,
            payload={"version_id": version_id, "job_id": job_id, "components": components},
        )
        logger.info("generation_succeeded", job_id=job_id, version_id=version_id)
    except Exception as e:  # noqa: BLE001
        logger.error("generation_publish_failed", job_id=job_id, error=str(e), exc_info=True)
        repo.update_job(
            job_id,
            status="failed",
            stage="publish",
            error_code="publish_failed",
            error_message=str(e),
            finished_at=repo.utcnow(),
            lease_owner=None,
            lease_until=None,
        )
        if staging and os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
