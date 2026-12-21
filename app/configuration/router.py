"""HTTP API for configuration generation, comparison, cleanup, and schedules."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.configuration import jsonutil, repository as repo
from app.configuration.cleanup import (
    CleanupError,
    restore_group,
    run_deletions,
    run_scan,
)
from app.configuration.comparison import (
    ComparisonError,
    load_comparison_payload,
    load_snapshot,
    run_comparison,
    search_users,
)
from app.configuration.normalize import user_role_union
from app.configuration.paths_util import artifact_dir
from app.configuration.recurrence import describe_skip_policy, next_run_after
from app.configuration.registry import types_payload, validate_components
from app.configuration.workbook import get_workbook_sheet, list_workbook_sheets
from app.configuration.settings import (
    OAUTH_LIVE_BLOCKER,
    cleanup_writes_enabled,
    oauth_scheduling_available,
)
from app.configuration.tenant import tenant_key as make_tenant_key
from app.sf_session import SFCredentials, get_session
from app.cookie_auth import read_session_id

COOKIE_NAME = "sfadmin_session"
router = APIRouter(prefix="/api/configurations", tags=["configurations"])


def _err(status: int, code: str, message: str, details: Any = None) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"code": code, "message": message, "details": details or {}},
    )


def get_creds(request: Request) -> SFCredentials:
    raw = request.cookies.get(COOKIE_NAME)
    sid = read_session_id(raw)
    creds = get_session(sid)
    if creds is None:
        raise _err(401, "unauthenticated", "Not authenticated. Sign in again.")
    return creds


Creds = Annotated[SFCredentials, Depends(get_creds)]


def tenant_of(creds: SFCredentials) -> str:
    return make_tenant_key(creds.api_host, creds.company_id)


def actor_of(creds: SFCredentials) -> str:
    return creds.actor_name()


def _parse_json_fields(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    out = dict(row)
    for k in keys:
        if k in out and isinstance(out[k], str):
            try:
                out[k] = jsonutil.loads(out[k], out[k])
            except Exception:
                pass
    return out


def serialize_job(row: dict[str, Any]) -> dict[str, Any]:
    d = _parse_json_fields(row, ("components",))
    return {
        "id": d.get("id"),
        "tenant_key": d.get("tenant_key"),
        "config_type": d.get("config_type"),
        "components": d.get("components"),
        "trigger": d.get("trigger"),
        "schedule_id": d.get("schedule_id"),
        "actor": d.get("actor"),
        "status": d.get("status"),
        "progress_done": d.get("progress_done") or 0,
        "progress_total": d.get("progress_total") or 0,
        "stage": d.get("stage"),
        "error_code": d.get("error_code"),
        "error_message": d.get("error_message"),
        "started_at": d.get("started_at"),
        "finished_at": d.get("finished_at"),
        "version_id": d.get("version_id"),
        "attempt": d.get("attempt") or 1,
        "credential_mode": d.get("credential_mode"),
    }


def serialize_version(row: dict[str, Any]) -> dict[str, Any]:
    d = _parse_json_fields(row, ("components", "manifest", "artifact_refs"))
    label = None
    if isinstance(d.get("manifest"), dict):
        label = d["manifest"].get("version_label")
    return {
        "id": d.get("id"),
        "label": label or f"v{int(d.get('sequence') or 0):03d}",
        "sequence": d.get("sequence"),
        "config_type": d.get("config_type"),
        "components": d.get("components"),
        "schema_version": d.get("schema_version"),
        "capture_started_at": d.get("capture_started_at"),
        "capture_finished_at": d.get("capture_finished_at"),
        "created_by": d.get("created_by"),
        "job_id": d.get("job_id"),
        "checksum": d.get("checksum"),
        "status": d.get("status"),
        "trigger": (d["manifest"].get("trigger") if isinstance(d.get("manifest"), dict) else None),
        "manifest": d.get("manifest"),
    }


def serialize_schedule(row: dict[str, Any]) -> dict[str, Any]:
    d = _parse_json_fields(row, ("components", "recurrence"))
    spec = d.get("recurrence") if isinstance(d.get("recurrence"), dict) else {}
    return {
        **{k: d.get(k) for k in (
            "id", "name", "config_type", "mode", "timezone", "next_run_at",
            "enabled", "created_by", "updated_at", "last_run_at", "last_job_id",
            "missed_count", "status",
        )},
        "components": d.get("components"),
        "recurrence": spec,
        "skip_policy": describe_skip_policy({**spec, "frequency": spec.get("frequency")}),
        "oauth_required": True,
    }


class JobCreateBody(BaseModel):
    config_type: str = "permission"
    components: list[str] = Field(default_factory=lambda: ["role_settings", "group", "role_assignment"])


class ScheduleCreateBody(BaseModel):
    name: str
    config_type: str = "permission"
    components: list[str] = Field(default_factory=lambda: ["role_settings", "group", "role_assignment"])
    mode: str
    timezone: str = "Asia/Hong_Kong"
    recurrence: dict[str, Any] = Field(default_factory=dict)


class SchedulePreviewBody(BaseModel):
    mode: str
    timezone: str = "Asia/Hong_Kong"
    recurrence: dict[str, Any] = Field(default_factory=dict)


class SchedulePatchBody(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    timezone: str | None = None
    recurrence: dict[str, Any] | None = None
    components: list[str] | None = None


class ComparisonCreateBody(BaseModel):
    base_version_id: str
    target_version_id: str
    components: list[str] = Field(default_factory=lambda: ["role_settings", "group", "role_assignment"])
    user_id: str | None = None
    role_ids: list[str] | None = None


class ScanCreateBody(BaseModel):
    config_type: str = "permission"
    object_type: str


class DeletionBody(BaseModel):
    scan_id: str
    object_ids: list[str]
    confirmation: str
    idempotency_key: str | None = None


class RestoreBody(BaseModel):
    confirmation: str = "RESTORE"


@router.get("/types")
def get_types(_creds: Creds) -> dict[str, Any]:
    return types_payload(
        oauth_scheduling=oauth_scheduling_available(),
        cleanup_writes=cleanup_writes_enabled(),
    )


@router.post("/jobs", status_code=202)
def create_job(body: JobCreateBody, creds: Creds) -> dict[str, Any]:
    try:
        components = validate_components(body.config_type, body.components)
    except ValueError as e:
        raise _err(422, "invalid_components", str(e)) from e
    if not oauth_scheduling_available():
        raise _err(403, "oauth_unavailable", OAUTH_LIVE_BLOCKER)
    tk = tenant_of(creds)
    job_id = repo.insert_job(
        {
            "tenant_key": tk,
            "config_type": body.config_type,
            "components": jsonutil.dumps(components),
            "trigger": "run_now",
            "actor": actor_of(creds),
            "status": "queued",
            "stage": "queued",
            "credential_mode": "oauth",
            "api_host": creds.api_host,
            "company_id": creds.company_id,
        }
    )
    repo.insert_audit(
        tenant_key=tk,
        kind="job_submitted",
        actor=actor_of(creds),
        payload={"job_id": job_id, "components": components},
    )
    return {"id": job_id, "status": "queued"}


@router.get("/jobs")
def list_jobs(
    creds: Creds,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    rows = repo.list_jobs(tenant_of(creds), limit=limit, offset=offset)
    return {"items": [serialize_job(r) for r in rows], "limit": limit, "offset": offset}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_job(job_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "job_not_found", "Job not found")
    return serialize_job(row)


@router.get("/versions")
def list_versions(
    creds: Creds,
    config_type: str = "permission",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    rows = repo.list_versions(tenant_of(creds), config_type, limit=limit, offset=offset)
    return {"items": [serialize_version(r) for r in rows], "limit": limit, "offset": offset}


@router.get("/versions/{version_id}")
def get_version(version_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_version(version_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "version_not_found", "Version not found")
    return serialize_version(row)


@router.get("/versions/{version_id}/components/{component}")
def get_version_component(
    version_id: str,
    component: str,
    creds: Creds,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    row = repo.get_version(version_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "version_not_found", "Version not found")
    snap = load_snapshot(row)
    key_map = {
        "role_settings": "roles",
        "group": "groups",
        "users": "users",
        "user_roles": "user_roles",
    }
    if component not in key_map and component != "role_assignment":
        raise _err(422, "unknown_component", component)
    captured = set(snap.get("captured_components") or [])
    if component in ("role_settings", "group", "role_assignment") and component not in captured:
        return {
            "component": component,
            "status": "not_captured",
            "items": [],
            "total": 0,
            "limit": limit,
            "offset": offset,
        }
    if component == "role_assignment":
        records = [
            {
                "role_id": r.get("roleId"),
                "role_name": r.get("roleName"),
                "rule_id": g.get("ruleId"),
                "status": g.get("status"),
                "group_name": g.get("groupName"),
                "levels_up": g.get("levelsUp"),
                "levels_down": g.get("levelsDown"),
                "target_population_of": g.get("targetPopulationOf"),
                "relation_role": g.get("relationRole"),
            }
            for r in snap.get("roles") or []
            for g in (r.get("groups") or [])
        ]
    else:
        records = snap.get(key_map[component]) or []
    page = records[offset : offset + limit]
    extra: dict[str, Any] = {}
    if component in ("users", "user_roles"):
        extra["coverage"] = snap.get("user_coverage")
        extra["limitation"] = snap.get("user_coverage_limitation")
    return {
        "component": component,
        "status": "ok",
        "items": page,
        "total": len(records),
        "limit": limit,
        "offset": offset,
        **extra,
    }


@router.get("/versions/{version_id}/workbook")
def get_version_workbook(version_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_version(version_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "version_not_found", "Version not found")
    try:
        snap = load_snapshot(row)
    except ComparisonError as e:
        raise _err(e.status, e.code, e.message) from e
    return {
        "version": serialize_version(row),
        "sheets": list_workbook_sheets(snap),
    }


@router.get("/versions/{version_id}/workbook/{sheet_id}")
def get_version_workbook_sheet(version_id: str, sheet_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_version(version_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "version_not_found", "Version not found")
    try:
        snap = load_snapshot(row)
        sheet = get_workbook_sheet(sheet_id, serialize_version(row), snap)
    except ComparisonError as e:
        raise _err(e.status, e.code, e.message) from e
    except KeyError:
        raise _err(404, "sheet_not_found", f"Sheet {sheet_id} is not in this version") from None
    return sheet


@router.get("/versions/{version_id}/download")
def download_version(version_id: str, creds: Creds) -> FileResponse:
    row = repo.get_version(version_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "version_not_found", "Version not found")
    refs = jsonutil.loads(row.get("artifact_refs"), {}) or {}
    name = refs.get("xlsx") or "permission.xlsx"
    path = os.path.join(artifact_dir(row["tenant_key"], row["id"]), name)
    if not os.path.isfile(path):
        raise _err(404, "artifact_missing", "Workbook file is missing")
    label = f"permission_{serialize_version(row)['label']}.xlsx"
    return FileResponse(
        path,
        filename=label,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/schedules")
def list_schedules(creds: Creds) -> dict[str, Any]:
    rows = repo.list_schedules(tenant_of(creds))
    return {
        "items": [serialize_schedule(r) for r in rows],
        "scheduling_available": oauth_scheduling_available(),
        "scheduling_blocker": None if oauth_scheduling_available() else OAUTH_LIVE_BLOCKER,
    }


@router.post("/schedules/preview")
def preview_schedule(body: SchedulePreviewBody, _creds: Creds) -> dict[str, Any]:
    spec = {**body.recurrence, "mode": body.mode, "timezone": body.timezone}
    try:
        nxt = next_run_after(datetime.now(timezone.utc), spec)
    except ValueError as e:
        raise _err(422, "invalid_recurrence", str(e)) from e
    return {
        "next_run_at": nxt.strftime("%Y-%m-%dT%H:%M:%SZ") if nxt else None,
        "skip_policy": describe_skip_policy(spec),
    }


@router.post("/schedules", status_code=201)
def create_schedule(body: ScheduleCreateBody, creds: Creds) -> dict[str, Any]:
    if not oauth_scheduling_available():
        raise _err(403, "scheduling_unavailable", OAUTH_LIVE_BLOCKER)
    try:
        components = validate_components(body.config_type, body.components)
    except ValueError as e:
        raise _err(422, "invalid_components", str(e)) from e
    spec = {**body.recurrence, "mode": body.mode, "timezone": body.timezone}
    now = datetime.now(timezone.utc)
    try:
        nxt = next_run_after(now, spec)
    except ValueError as e:
        raise _err(422, "invalid_recurrence", str(e)) from e
    if body.mode == "once" and nxt is None:
        raise _err(422, "invalid_recurrence", "once schedule run_at is in the past")
    sid = repo.insert_schedule(
        {
            "tenant_key": tenant_of(creds),
            "name": body.name.strip() or "Untitled schedule",
            "config_type": body.config_type,
            "components": jsonutil.dumps(components),
            "mode": body.mode,
            "recurrence": jsonutil.dumps(body.recurrence),
            "timezone": body.timezone,
            "next_run_at": nxt.strftime("%Y-%m-%dT%H:%M:%SZ") if nxt else None,
            "enabled": 1,
            "credential_ref": "oauth",
            "created_by": actor_of(creds),
            "updated_at": repo.utcnow(),
            "status": "active" if body.mode == "recurring" else "once",
            "api_host": creds.api_host,
            "company_id": creds.company_id,
        }
    )
    row = repo.get_schedule(sid)
    return serialize_schedule(row or {"id": sid})


@router.patch("/schedules/{schedule_id}")
def patch_schedule(schedule_id: str, body: SchedulePatchBody, creds: Creds) -> dict[str, Any]:
    row = repo.get_schedule(schedule_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "schedule_not_found", "Schedule not found")
    if not oauth_scheduling_available():
        raise _err(403, "scheduling_unavailable", "OAuth scheduling is not configured")
    fields: dict[str, Any] = {"updated_at": repo.utcnow()}
    if body.name is not None:
        fields["name"] = body.name
    if body.enabled is not None:
        fields["enabled"] = 1 if body.enabled else 0
        if body.enabled and row.get("status") in ("paused",):
            fields["status"] = "active" if row.get("mode") == "recurring" else "once"
        if not body.enabled:
            fields["status"] = "paused"
    if body.timezone is not None:
        fields["timezone"] = body.timezone
    if body.components is not None:
        try:
            fields["components"] = jsonutil.dumps(
                validate_components(row["config_type"], body.components)
            )
        except ValueError as e:
            raise _err(422, "invalid_components", str(e)) from e
    rec = jsonutil.loads(row.get("recurrence"), {}) or {}
    if body.recurrence is not None:
        rec = body.recurrence
        fields["recurrence"] = jsonutil.dumps(rec)
    tz = body.timezone or row.get("timezone") or "Asia/Hong_Kong"
    spec = {**rec, "mode": row.get("mode"), "timezone": tz}
    try:
        nxt = next_run_after(datetime.now(timezone.utc), spec)
    except ValueError as e:
        raise _err(422, "invalid_recurrence", str(e)) from e
    fields["next_run_at"] = nxt.strftime("%Y-%m-%dT%H:%M:%SZ") if nxt else None
    repo.update_schedule(schedule_id, **fields)
    return serialize_schedule(repo.get_schedule(schedule_id) or row)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, creds: Creds) -> dict[str, str]:
    row = repo.get_schedule(schedule_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "schedule_not_found", "Schedule not found")
    repo.delete_schedule(schedule_id)
    return {"status": "deleted"}


@router.post("/schedules/{schedule_id}/run", status_code=202)
def run_schedule(schedule_id: str, creds: Creds) -> dict[str, Any]:
    if not oauth_scheduling_available():
        raise _err(403, "scheduling_unavailable", "OAuth scheduling is not configured")
    row = repo.get_schedule(schedule_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "schedule_not_found", "Schedule not found")
    job_id = repo.insert_job(
        {
            "tenant_key": row["tenant_key"],
            "config_type": row["config_type"],
            "components": row["components"],
            "trigger": "manual_schedule",
            "schedule_id": schedule_id,
            "actor": actor_of(creds),
            "status": "queued",
            "stage": "queued",
            "credential_mode": "oauth",
            "api_host": row.get("api_host") or creds.api_host,
            "company_id": row.get("company_id") or creds.company_id,
        }
    )
    return {"id": job_id, "status": "queued"}


@router.post("/comparisons")
def create_comparison(body: ComparisonCreateBody, creds: Creds) -> dict[str, Any]:
    try:
        components = validate_components("permission", body.components)
        out = run_comparison(
            tenant_key=tenant_of(creds),
            base_version_id=body.base_version_id,
            target_version_id=body.target_version_id,
            components=components,
            created_by=actor_of(creds),
            user_id=body.user_id,
            role_ids=body.role_ids,
        )
    except ValueError as e:
        raise _err(422, "invalid_components", str(e)) from e
    except ComparisonError as e:
        raise _err(e.status, e.code, e.message) from e
    return out


@router.get("/comparisons/{comparison_id}")
def get_comparison(
    comparison_id: str,
    creds: Creds,
    change_type: str | None = None,
    component: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    include_unchanged: bool = False,
) -> dict[str, Any]:
    row = repo.get_comparison(comparison_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "comparison_not_found", "Comparison not found")
    payload = load_comparison_payload(row)
    rows = payload.get("rows") or []
    if not include_unchanged:
        rows = [r for r in rows if r.get("change_type") != "unchanged"]
    if change_type:
        rows = [r for r in rows if r.get("change_type") == change_type]
    if component:
        rows = [r for r in rows if r.get("component") == component]
    summary = jsonutil.loads(row.get("summary"), {}) or {}
    return {
        "id": row["id"],
        "base_version_id": row["base_version_id"],
        "target_version_id": row["target_version_id"],
        "components": jsonutil.loads(row.get("components"), []),
        "scope": row.get("scope"),
        "user_id": row.get("user_id"),
        "summary": summary,
        "user": payload.get("user"),
        "items": rows[offset : offset + limit],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
    }


@router.get("/comparisons/{comparison_id}/download")
def download_comparison(comparison_id: str, creds: Creds) -> FileResponse:
    row = repo.get_comparison(comparison_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "comparison_not_found", "Comparison not found")
    path = os.path.join(row["artifact_path"], "comparison.xlsx")
    if not os.path.isfile(path):
        raise _err(404, "artifact_missing", "Comparison workbook missing")
    return FileResponse(
        path,
        filename=f"comparison_{comparison_id}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/comparison-users")
def comparison_users(
    creds: Creds,
    base_version_id: str,
    target_version_id: str,
    q: str = "",
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    tk = tenant_of(creds)
    base = repo.get_version(base_version_id)
    target = repo.get_version(target_version_id)
    if not base or not target or base.get("tenant_key") != tk or target.get("tenant_key") != tk:
        raise _err(404, "version_not_found", "Version not found")
    return {"items": search_users(base, target, q, limit=limit)}


@router.get("/comparison-user-roles")
def comparison_user_roles(
    creds: Creds,
    base_version_id: str,
    target_version_id: str,
    user_id: str,
    role_ids: str | None = None,
) -> dict[str, Any]:
    tk = tenant_of(creds)
    base = repo.get_version(base_version_id)
    target = repo.get_version(target_version_id)
    if not base or not target or base.get("tenant_key") != tk or target.get("tenant_key") != tk:
        raise _err(404, "version_not_found", "Version not found")
    prev = load_snapshot(base)
    tgt = load_snapshot(target)
    captured_ok = (
        "role_assignment" in (prev.get("captured_components") or [])
        and "role_assignment" in (tgt.get("captured_components") or [])
    )
    if not captured_ok:
        raise _err(
            422,
            "not_comparable",
            "User-role comparison requires role_assignment in both historical versions.",
        )
    result = user_role_union(prev, tgt, user_id)
    if role_ids:
        wanted = {x.strip() for x in role_ids.split(",") if x.strip()}
        result["roles"] = [r for r in result["roles"] if r["role_id"] in wanted]
    result["coverage"] = {
        "previous": prev.get("user_coverage"),
        "target": tgt.get("user_coverage"),
        "limitation": prev.get("user_coverage_limitation"),
    }
    return result


@router.post("/cleanup/scans", status_code=202)
def create_scan(body: ScanCreateBody, creds: Creds) -> dict[str, Any]:
    if body.config_type != "permission":
        raise _err(422, "unsupported_type", "Only Permission cleanup is available")
    if body.object_type not in ("permission_group", "permission_role"):
        raise _err(422, "unsupported_object_type", body.object_type)
    import threading

    from sf_permission_export import basic_auth_session

    tk = tenant_of(creds)
    scan_id = repo.insert_scan(
        {
            "tenant_key": tk,
            "config_type": body.config_type,
            "object_type": body.object_type,
            "status": "queued",
            "operator": actor_of(creds),
        }
    )
    actor = actor_of(creds)
    username, password, api_host, company_id = (
        creds.username,
        creds.password,
        creds.api_host,
        creds.company_id,
    )

    def _run() -> None:
        try:
            sess = basic_auth_session(username, password, company_id, api_host)
            run_scan(
                tenant_key=tk,
                object_type=body.object_type,
                sess=sess,
                api_host=api_host,
                company_id=company_id,
                username=username,
                password=password,
                operator=actor,
                scan_id=scan_id,
            )
        except Exception as e:  # noqa: BLE001
            repo.update_scan(scan_id, status="failed", result=jsonutil.dumps({"error": str(e)}))

    threading.Thread(target=_run, name=f"cleanup-scan-{scan_id}", daemon=True).start()
    return {"id": scan_id, "status": "queued"}


@router.get("/cleanup/scans/{scan_id}")
def get_scan(scan_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_scan(scan_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "scan_not_found", "Scan not found")
    payload = jsonutil.loads(row.get("result"), {}) or {}
    return {
        "id": row["id"],
        "object_type": row.get("object_type"),
        "status": row.get("status"),
        "scanned_at": row.get("scanned_at"),
        "expires_at": row.get("expires_at"),
        "writes_enabled": cleanup_writes_enabled(),
        **payload,
    }


@router.post("/cleanup/deletions", status_code=202)
def create_deletions(body: DeletionBody, creds: Creds) -> dict[str, Any]:
    from sf_permission_export import basic_auth_session

    sess = basic_auth_session(creds.username, creds.password, creds.company_id, creds.api_host)
    try:
        op_id = run_deletions(
            tenant_key=tenant_of(creds),
            scan_id=body.scan_id,
            object_ids=body.object_ids,
            confirmation=body.confirmation,
            actor=actor_of(creds),
            sess=sess,
            api_host=creds.api_host,
            company_id=creds.company_id,
            username=creds.username,
            password=creds.password,
            idempotency_key=body.idempotency_key,
        )
    except CleanupError as e:
        raise _err(e.status, e.code, e.message) from e
    items = repo.list_items(op_id)
    return {
        "id": op_id,
        "status": "completed",
        "items": [_parse_json_fields(i, ("evidence",)) for i in items],
        "writes_enabled": cleanup_writes_enabled(),
    }


@router.get("/cleanup/history")
def cleanup_history(
    creds: Creds,
    object_type: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    rows = repo.list_history(tenant_of(creds), object_type=object_type, limit=limit, offset=offset)
    items = []
    for r in rows:
        d = _parse_json_fields(r, ("evidence",))
        items.append(
            {
                "id": d.get("id"),
                "object_id": d.get("object_id"),
                "object_name": d.get("object_name"),
                "object_type": d.get("object_type"),
                "status": d.get("status"),
                "actor": d.get("actor"),
                "deleted_at": d.get("deleted_at"),
                "archive_id": d.get("archive_id"),
                "error": d.get("error"),
                "restore_supported": d.get("object_type") == "permission_group" and bool(d.get("archive_id")),
            }
        )
    return {"items": items, "writes_enabled": cleanup_writes_enabled()}


@router.get("/cleanup/history/{item_id}")
def cleanup_history_item(item_id: str, creds: Creds) -> dict[str, Any]:
    row = repo.get_history_item(item_id)
    if not row or row.get("tenant_key") != tenant_of(creds):
        raise _err(404, "item_not_found", "History item not found")
    d = _parse_json_fields(row, ("evidence",))
    archive = repo.get_archive(d["archive_id"]) if d.get("archive_id") else None
    return {
        **{k: d.get(k) for k in (
            "id", "object_id", "object_name", "object_type", "status", "actor",
            "deleted_at", "archive_id", "error", "evidence",
        )},
        "archive": None
        if not archive
        else {
            "id": archive.get("id"),
            "original_id": archive.get("original_id"),
            "restore_state": archive.get("restore_state"),
            "new_id": archive.get("new_id"),
            "created_at": archive.get("created_at"),
        },
        "restore_supported": d.get("object_type") == "permission_group" and bool(d.get("archive_id")),
    }


@router.post("/cleanup/history/{item_id}/restore")
def cleanup_restore(item_id: str, body: RestoreBody, creds: Creds) -> dict[str, Any]:
    from sf_permission_export import basic_auth_session

    sess = basic_auth_session(creds.username, creds.password, creds.company_id, creds.api_host)
    try:
        out = restore_group(
            tenant_key=tenant_of(creds),
            item_id=item_id,
            actor=actor_of(creds),
            sess=sess,
            api_host=creds.api_host,
            company_id=creds.company_id,
            confirmation=body.confirmation,
        )
    except CleanupError as e:
        raise _err(e.status, e.code, e.message) from e
    return out
