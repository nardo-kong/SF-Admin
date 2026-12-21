"""Permission cleanup scan, gated delete, and group restore."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import requests

from app.configuration import jsonutil, repository as repo
from app.configuration.adapters import permission as perm
from app.configuration.registry import SCHEMA_VERSION
from app.configuration.settings import cleanup_writes_enabled
from app.logging_config import get_logger
from sf_rbp_matrix_export import format_odata_key as rbp_key

logger = get_logger("configuration.cleanup")

SCAN_TTL_HOURS = 4


class CleanupError(Exception):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _member_status(row: dict[str, Any]) -> str:
    raw = row.get("status") or row.get("userStatus") or row.get("hrisStatus")
    if raw in ("t", "T", "active", "Active", True, 1, "1"):
        return "Active"
    if raw in ("f", "F", "inactive", "Inactive", False, 0, "0"):
        return "Inactive"
    return "unknown"


def evaluate_group_candidate(
    group: dict[str, Any],
    *,
    referenced_group_ids: set[str],
) -> dict[str, Any]:
    gid = str(group.get("group_id") or "")
    name = group.get("group_name") or gid
    reasons: list[str] = []
    if group.get("coverage") not in (None, "complete"):
        reasons.append("incomplete_coverage")
    if not group.get("static_group"):
        reasons.append("dynamic_group")
    members = group.get("members") or []
    if not members:
        reasons.append("empty_group")
    statuses = [_member_status(m) if "status" in m or "userStatus" in m else m.get("derived_status") or "unknown" for m in members]
    if members and any(s == "unknown" for s in statuses):
        reasons.append("unknown_membership")
    if any(s == "Active" for s in statuses):
        reasons.append("active_member")
    if gid in referenced_group_ids:
        reasons.append("role_reference")
    eligible = not reasons
    return {
        "object_id": gid,
        "object_name": name,
        "eligible": eligible,
        "reasons": reasons,
        "evidence": {
            "static_group": bool(group.get("static_group")),
            "member_count": len(members),
            "member_statuses": {
                "active": sum(1 for s in statuses if s == "Active"),
                "inactive": sum(1 for s in statuses if s == "Inactive"),
                "unknown": sum(1 for s in statuses if s == "unknown"),
            },
            "referenced_by_assignments": gid in referenced_group_ids,
            "coverage": group.get("coverage"),
        },
    }


def evaluate_role_candidate(role_id: str, role_name: str, assignments: list[dict[str, Any]]) -> dict[str, Any]:
    mine = [a for a in assignments if str(a.get("role_id")) == str(role_id) and a.get("rule_id")]
    active = [a for a in mine if a.get("status") == "Active"]
    inactive = [a for a in mine if a.get("status") == "Inactive"]
    unknown = [a for a in mine if a.get("status") not in ("Active", "Inactive")]
    reasons: list[str] = []
    if unknown:
        reasons.append("unknown_assignment_status")
    if active:
        reasons.append("active_assignment")
    eligible = not reasons
    return {
        "object_id": str(role_id),
        "object_name": role_name,
        "eligible": eligible,
        "reasons": reasons,
        "evidence": {
            "inactive_definition": (
                "Inactive is derived: zero assignments with RBPRule.status Active. "
                "SuccessFactors OData has no role status field. This is not 'zero active users'."
            ),
            "active_assignment_count": len(active),
            "inactive_assignment_count": len(inactive),
            "unknown_assignment_count": len(unknown),
            "total_assignment_count": len(mine),
        },
    }


def fetch_user_status(sess: requests.Session, api_host: str, company_id: str, user_id: str) -> str:
    base = api_host.rstrip("/")
    uid = quote(str(user_id), safe="")
    url = (
        f"{base}/odata/v2/User('{uid}')?$select=userId,status&$format=json"
        f"&company={quote(company_id, safe='')}"
    )
    r = sess.get(url, timeout=60)
    if r.status_code != 200:
        return "unknown"
    d = r.json().get("d") or {}
    return _member_status(d)


def enrich_group_member_status(
    sess: requests.Session, api_host: str, company_id: str, groups: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    cache: dict[str, str] = {}
    out = []
    for g in groups:
        members = []
        for m in g.get("members") or []:
            mm = dict(m)
            if mm.get("status") in (None, "") and mm.get("userStatus") in (None, ""):
                uid = str(mm.get("user_id") or "")
                if uid and uid not in cache:
                    cache[uid] = fetch_user_status(sess, api_host, company_id, uid)
                if uid:
                    mm["status"] = cache.get(uid, "unknown")
            members.append(mm)
        out.append({**g, "members": members})
    return out


def referenced_group_ids(assignments: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for a in assignments:
        for g in (a.get("access_groups") or []) + (a.get("target_groups") or []):
            gid = str(g.get("group_id") or "")
            if gid:
                out.add(gid)
    return out


def _expires_at() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=SCAN_TTL_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_scan(
    *,
    tenant_key: str,
    object_type: str,
    sess: requests.Session,
    api_host: str,
    company_id: str,
    username: str,
    password: str,
    operator: str,
    scan_id: str,
) -> None:
    repo.update_scan(scan_id, status="running")
    try:
        if object_type == "permission_group":
            groups = perm.extract_groups(
                sess,
                api_host=api_host,
                company=company_id,
                user=username,
                password=password,
                progress=None,
            )
            assignments = perm.extract_role_assignments(
                sess, api_host=api_host, company=company_id, progress=None
            )
            refs = referenced_group_ids(assignments.get("assignments") or [])
            enriched = enrich_group_member_status(
                sess, api_host, company_id, groups.get("groups") or []
            )
            candidates = []
            excluded = []
            for g in enriched:
                rec = evaluate_group_candidate(g, referenced_group_ids=refs)
                (candidates if rec["eligible"] else excluded).append(rec)
            result = {
                "object_type": object_type,
                "candidates": candidates,
                "excluded_count": len(excluded),
                "excluded_reason_counts": _reason_counts(excluded),
                "component_errors": {
                    "group": groups.get("error_count", 0),
                    "role_assignment": assignments.get("error_count", 0),
                },
                "notes": [
                    "Empty groups are not eligible.",
                    "Dynamic groups are not eligible (future membership cannot be proven empty).",
                    "Unknown or partial membership is not eligible.",
                ],
            }
            if groups.get("error_count") or assignments.get("error_count"):
                result["coverage"] = "partial"
                result["notes"].append(
                    "Scan had extraction errors; unknown objects were not marked eligible."
                )
            else:
                result["coverage"] = "complete"
        elif object_type == "permission_role":
            roles = perm.extract_role_settings(
                sess, api_host=api_host, company=company_id, progress=None
            )
            assignments = perm.extract_role_assignments(
                sess, api_host=api_host, company=company_id, progress=None
            )
            by_role: dict[str, list[dict[str, Any]]] = {}
            for a in assignments.get("assignments") or []:
                by_role.setdefault(str(a.get("role_id")), []).append(a)
            candidates = []
            excluded = []
            for r in roles.get("roles") or []:
                rec = evaluate_role_candidate(
                    str(r.get("role_id")),
                    str(r.get("role_name") or r.get("role_id")),
                    by_role.get(str(r.get("role_id")), []),
                )
                (candidates if rec["eligible"] else excluded).append(rec)
            result = {
                "object_type": object_type,
                "candidates": candidates,
                "excluded_count": len(excluded),
                "excluded_reason_counts": _reason_counts(excluded),
                "component_errors": {
                    "role_settings": roles.get("error_count", 0),
                    "role_assignment": assignments.get("error_count", 0),
                },
                "notes": [
                    "Inactive is derived from assignment status, not user activity.",
                    "Role restore is not supported.",
                ],
                "coverage": "partial"
                if roles.get("error_count") or assignments.get("error_count")
                else "complete",
            }
        else:
            raise CleanupError("unsupported_object_type", object_type)

        repo.update_scan(
            scan_id,
            status="ready",
            scanned_at=repo.utcnow(),
            expires_at=_expires_at(),
            result=jsonutil.dumps(result),
        )
        repo.insert_audit(
            tenant_key=tenant_key,
            kind="cleanup_scan",
            actor=operator,
            payload={"scan_id": scan_id, "object_type": object_type, "eligible": len(result["candidates"])},
        )
    except Exception as e:  # noqa: BLE001
        logger.error("cleanup_scan_failed", scan_id=scan_id, error=str(e), exc_info=True)
        repo.update_scan(scan_id, status="failed", result=jsonutil.dumps({"error": str(e)}))


def _reason_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for r in rows:
        for reason in r.get("reasons") or []:
            counts[reason] = counts.get(reason, 0) + 1
    return counts


def _scan_payload(scan: dict[str, Any]) -> dict[str, Any]:
    return jsonutil.loads(scan.get("result"), {}) or {}


def _candidate_map(scan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    payload = _scan_payload(scan)
    return {c["object_id"]: c for c in payload.get("candidates") or [] if c.get("eligible")}


def revalidate_group(sess: requests.Session, api_host: str, company_id: str, username: str, password: str, group_id: str) -> dict[str, Any]:
    groups = perm.extract_groups(
        sess, api_host=api_host, company=company_id, user=username, password=password, progress=None
    )
    assignments = perm.extract_role_assignments(
        sess, api_host=api_host, company=company_id, progress=None
    )
    refs = referenced_group_ids(assignments.get("assignments") or [])
    match = next((g for g in groups.get("groups") or [] if str(g.get("group_id")) == str(group_id)), None)
    if not match:
        return {
            "eligible": False,
            "reasons": ["not_found_on_revalidate"],
            "evidence": {},
            "raw": None,
        }
    match = enrich_group_member_status(sess, api_host, company_id, [match])[0]
    rec = evaluate_group_candidate(match, referenced_group_ids=refs)
    rec["raw"] = match
    return rec


def revalidate_role(sess: requests.Session, api_host: str, company_id: str, role_id: str, role_name: str) -> dict[str, Any]:
    assignments = perm.extract_role_assignments(
        sess, api_host=api_host, company=company_id, progress=None
    )
    rec = evaluate_role_candidate(role_id, role_name, assignments.get("assignments") or [])
    rec["raw"] = None
    return rec


def _delete_group(sess: requests.Session, api_host: str, company_id: str, group_id: str) -> None:
    base = api_host.rstrip("/")
    gid = quote(str(group_id), safe="")
    url = f"{base}/odata/v2/DynamicGroup({gid}L)?company={quote(company_id, safe='')}"
    r = sess.delete(url, timeout=120, headers={"Accept": "application/json"})
    if r.status_code not in (200, 202, 204):
        raise CleanupError(
            "sf_delete_failed",
            f"SuccessFactors rejected group delete ({r.status_code}): {r.text[:400]}",
            502,
        )


def _delete_role(sess: requests.Session, api_host: str, company_id: str, role_id: str) -> None:
    base = api_host.rstrip("/")
    key = rbp_key(role_id)
    company = quote(company_id, safe="")
    last_err = None
    for entity in ("RBPRole", "PermissionRole"):
        url = f"{base}/odata/v2/{entity}({key})?company={company}"
        r = sess.delete(url, timeout=120, headers={"Accept": "application/json"})
        if r.status_code in (200, 202, 204):
            return
        last_err = f"{entity} {r.status_code}: {r.text[:300]}"
        if r.status_code == 404:
            continue
        raise CleanupError("sf_delete_failed", f"SuccessFactors rejected role delete: {last_err}", 502)
    raise CleanupError("sf_delete_failed", f"Role not found for delete: {last_err}", 502)


def _create_group(sess: requests.Session, api_host: str, company_id: str, definition: dict[str, Any]) -> str:
    base = api_host.rstrip("/")
    url = f"{base}/odata/v2/DynamicGroup?company={quote(company_id, safe='')}"
    body = {
        "groupName": definition.get("group_name"),
        "groupType": "permission",
        "userType": definition.get("user_type") or None,
        "staticGroup": True,
    }
    r = sess.post(url, json=body, timeout=120, headers={"Accept": "application/json", "Content-Type": "application/json"})
    if r.status_code not in (200, 201, 202):
        raise CleanupError(
            "sf_restore_failed",
            f"SuccessFactors rejected group create ({r.status_code}): {r.text[:400]}",
            502,
        )
    data = r.json().get("d") or {}
    new_id = str(data.get("groupID") or data.get("groupId") or "").rstrip("L")
    if not new_id:
        raise CleanupError(
            "sf_restore_unverified",
            "Create returned no groupID; original ID restoration is unverified.",
            502,
        )
    return new_id


def run_deletions(
    *,
    tenant_key: str,
    scan_id: str,
    object_ids: list[str],
    confirmation: str,
    actor: str,
    sess: requests.Session,
    api_host: str,
    company_id: str,
    username: str,
    password: str,
    idempotency_key: str | None,
) -> str:
    if not cleanup_writes_enabled():
        raise CleanupError(
            "writes_disabled",
            "SFADMIN_CLEANUP_WRITES is off. Scan and history remain available.",
            403,
        )
    if confirmation.strip().upper() != "DELETE":
        raise CleanupError("confirmation_required", "Type DELETE to confirm")
    if not object_ids:
        raise CleanupError("none_selected", "Select at least one object")

    scan = repo.get_scan(scan_id)
    if not scan or scan.get("tenant_key") != tenant_key:
        raise CleanupError("scan_not_found", "Scan not found", 404)
    if scan.get("status") != "ready":
        raise CleanupError("scan_not_ready", "Scan is not ready")
    if scan.get("expires_at") and scan["expires_at"] < repo.utcnow():
        raise CleanupError("scan_expired", "Scan expired; run a new live scan", 409)

    cmap = _candidate_map(scan)
    object_type = scan.get("object_type")
    op_id = repo.insert_operation(
        {
            "tenant_key": tenant_key,
            "scan_id": scan_id,
            "actor": actor,
            "object_type": object_type,
            "status": "running",
            "created_at": repo.utcnow(),
            "confirmation": confirmation,
            "idempotency_key": idempotency_key,
        }
    )

    for oid in object_ids:
        cand = cmap.get(str(oid))
        item_id = repo.insert_item(
            {
                "operation_id": op_id,
                "object_id": str(oid),
                "object_name": (cand or {}).get("object_name") or oid,
                "status": "queued",
                "evidence": jsonutil.dumps((cand or {}).get("evidence") or {}),
            }
        )
        if not cand:
            repo.update_item(
                item_id,
                status="skipped",
                error="Not eligible on the scan (or unknown id)",
                finished_at=repo.utcnow(),
            )
            continue
        try:
            if object_type == "permission_group":
                live = revalidate_group(sess, api_host, company_id, username, password, str(oid))
                if not live.get("eligible"):
                    repo.update_item(
                        item_id,
                        status="skipped",
                        error="Revalidation failed: " + ",".join(live.get("reasons") or ["stale"]),
                        evidence=jsonutil.dumps(live.get("evidence") or {}),
                        finished_at=repo.utcnow(),
                    )
                    continue
                raw = live.get("raw") or {}
                checksum = hashlib.sha256(jsonutil.dumps(raw).encode("utf-8")).hexdigest()
                arch_id = repo.insert_archive(
                    {
                        "tenant_key": tenant_key,
                        "original_id": str(oid),
                        "definition": jsonutil.dumps(raw),
                        "schema_version": SCHEMA_VERSION,
                        "checksum": checksum,
                        "created_at": repo.utcnow(),
                        "restore_state": "archived",
                    }
                )
                _delete_group(sess, api_host, company_id, str(oid))
                repo.update_item(
                    item_id,
                    status="deleted",
                    archive_id=arch_id,
                    finished_at=repo.utcnow(),
                    evidence=jsonutil.dumps(live.get("evidence") or {}),
                )
            elif object_type == "permission_role":
                live = revalidate_role(sess, api_host, company_id, str(oid), cand.get("object_name") or oid)
                if not live.get("eligible"):
                    repo.update_item(
                        item_id,
                        status="skipped",
                        error="Revalidation failed: " + ",".join(live.get("reasons") or ["stale"]),
                        evidence=jsonutil.dumps(live.get("evidence") or {}),
                        finished_at=repo.utcnow(),
                    )
                    continue
                _delete_role(sess, api_host, company_id, str(oid))
                repo.update_item(
                    item_id,
                    status="deleted",
                    finished_at=repo.utcnow(),
                    evidence=jsonutil.dumps(live.get("evidence") or {}),
                )
            else:
                repo.update_item(item_id, status="failed", error="unsupported", finished_at=repo.utcnow())
        except Exception as e:  # noqa: BLE001
            logger.error("cleanup_item_failed", item_id=item_id, error=str(e), exc_info=True)
            repo.update_item(item_id, status="failed", error=str(e), finished_at=repo.utcnow())

    repo.update_operation(op_id, status="completed")
    repo.insert_audit(
        tenant_key=tenant_key,
        kind="cleanup_delete",
        actor=actor,
        payload={"operation_id": op_id, "scan_id": scan_id, "object_ids": object_ids},
    )
    return op_id


def restore_group(
    *,
    tenant_key: str,
    item_id: str,
    actor: str,
    sess: requests.Session,
    api_host: str,
    company_id: str,
    confirmation: str,
) -> dict[str, Any]:
    if not cleanup_writes_enabled():
        raise CleanupError("writes_disabled", "SFADMIN_CLEANUP_WRITES is off.", 403)
    if confirmation.strip().upper() != "RESTORE":
        raise CleanupError("confirmation_required", "Type RESTORE to confirm")
    item = repo.get_history_item(item_id)
    if not item or item.get("tenant_key") != tenant_key:
        raise CleanupError("item_not_found", "History item not found", 404)
    if item.get("object_type") != "permission_group":
        raise CleanupError("restore_unsupported", "Role deletion has no restore")
    arch_id = item.get("archive_id")
    if not arch_id:
        raise CleanupError("no_archive", "No archive is attached to this item")
    archive = repo.get_archive(arch_id)
    if not archive:
        raise CleanupError("archive_missing", "Archive record missing", 409)
    if archive.get("restore_state") == "restored":
        raise CleanupError("already_restored", "This archive was already restored", 409)
    definition = jsonutil.loads(archive.get("definition"), {}) or {}
    new_id = _create_group(sess, api_host, company_id, definition)
    if new_id == str(archive.get("original_id")):
        note = "Restored with original group ID."
    else:
        note = (
            "SuccessFactors assigned a new group ID; original ID restoration is not "
            "guaranteed. Members and criteria were not replayed automatically."
        )
    repo.update_archive(arch_id, restore_state="restored", new_id=new_id)
    repo.insert_audit(
        tenant_key=tenant_key,
        kind="cleanup_restore",
        actor=actor,
        payload={"item_id": item_id, "archive_id": arch_id, "new_id": new_id},
    )
    return {"original_id": archive.get("original_id"), "new_id": new_id, "note": note}
