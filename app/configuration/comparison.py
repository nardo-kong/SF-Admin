"""Deterministic comparison of two immutable versions (local/sync)."""

from __future__ import annotations

import json
import os
from typing import Any

from app.configuration import jsonutil, repository as repo
from app.configuration.normalize import compare_snapshots, user_role_union
from app.configuration.paths_util import artifact_dir, comparison_dir
from app.configuration.workbook import write_comparison_workbook


class ComparisonError(Exception):
    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def load_snapshot(version: dict[str, Any]) -> dict[str, Any]:
    refs = jsonutil.loads(version.get("artifact_refs"), {}) or {}
    name = refs.get("snapshot") or "snapshot.json"
    path = os.path.join(artifact_dir(version["tenant_key"], version["id"]), name)
    if not os.path.isfile(path):
        raise ComparisonError("snapshot_missing", f"Snapshot file missing for {version['id']}", 409)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not data.get("captured_components"):
        data["captured_components"] = jsonutil.loads(version.get("components"), []) or []
    return data


def assert_comparable(base: dict[str, Any], target: dict[str, Any], tenant_key: str) -> None:
    if base["id"] == target["id"]:
        raise ComparisonError("same_version", "Previous and target versions must be different")
    if base.get("tenant_key") != tenant_key or target.get("tenant_key") != tenant_key:
        raise ComparisonError("cross_tenant", "Versions belong to another tenant", 403)
    if base.get("config_type") != target.get("config_type"):
        raise ComparisonError("type_mismatch", "Versions are different configuration types")
    if base.get("status") != "ready" or target.get("status") != "ready":
        raise ComparisonError("version_not_ready", "Both versions must be Ready")


def run_comparison(
    *,
    tenant_key: str,
    base_version_id: str,
    target_version_id: str,
    components: list[str],
    created_by: str,
    user_id: str | None = None,
    role_ids: list[str] | None = None,
) -> dict[str, Any]:
    base = repo.get_version(base_version_id)
    target = repo.get_version(target_version_id)
    if not base or not target:
        raise ComparisonError("version_not_found", "Version not found", 404)
    assert_comparable(base, target, tenant_key)

    prev = load_snapshot(base)
    tgt = load_snapshot(target)
    result = compare_snapshots(prev, tgt, components)
    user_result = None
    if user_id:
        if "role_assignment" not in (prev.get("captured_components") or []) or "role_assignment" not in (
            tgt.get("captured_components") or []
        ):
            raise ComparisonError(
                "not_comparable",
                "User-role comparison requires role_assignment in both historical versions. "
                "Live substitution is not used.",
            )
        user_result = user_role_union(prev, tgt, user_id)
        if role_ids:
            wanted = set(role_ids)
            user_result = {
                **user_result,
                "roles": [r for r in user_result["roles"] if r["role_id"] in wanted],
                "filtered_role_ids": sorted(wanted),
            }

    cid = repo.new_id("cmp")
    dest = comparison_dir(tenant_key, cid)
    rows_path = os.path.join(dest, "rows.json")
    payload = {
        "rows": result["rows"],
        "counts": result["counts"],
        "count_unit": result["count_unit"],
        "not_comparable": result["not_comparable"],
        "user": user_result,
    }
    with open(rows_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    xlsx_path = os.path.join(dest, "comparison.xlsx")
    write_comparison_workbook(
        xlsx_path,
        comparison_id=cid,
        base_version=base["id"],
        target_version=target["id"],
        summary=result,
        rows=result["rows"],
    )
    summary = {
        "counts": result["counts"],
        "count_unit": result["count_unit"],
        "not_comparable": result["not_comparable"],
        "base_sequence": base.get("sequence"),
        "target_sequence": target.get("sequence"),
        "user": None
        if not user_result
        else {"user_id": user_result["user_id"], "role_count": len(user_result["roles"])},
    }
    repo.insert_comparison(
        {
            "id": cid,
            "tenant_key": tenant_key,
            "config_type": base["config_type"],
            "base_version_id": base["id"],
            "target_version_id": target["id"],
            "components": jsonutil.dumps(components),
            "scope": "user" if user_id else "configuration",
            "user_id": user_id,
            "role_ids": jsonutil.dumps(role_ids or []),
            "summary": jsonutil.dumps(summary),
            "artifact_path": dest,
            "created_at": repo.utcnow(),
            "created_by": created_by,
        }
    )
    return {"id": cid, "summary": summary}


def load_comparison_payload(row: dict[str, Any]) -> dict[str, Any]:
    path = os.path.join(row["artifact_path"], "rows.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def search_users(base: dict[str, Any], target: dict[str, Any], q: str, *, limit: int = 50) -> list[dict[str, Any]]:
    prev = load_snapshot(base)
    tgt = load_snapshot(target)
    by_id: dict[str, dict[str, Any]] = {}
    for u in (prev.get("users") or []) + (tgt.get("users") or []):
        by_id[str(u.get("user_id"))] = u
    needle = (q or "").strip().lower()
    out = []
    for uid, u in sorted(by_id.items()):
        hay = " ".join(
            str(u.get(k) or "") for k in ("user_id", "user_name", "display_name")
        ).lower()
        if needle and needle not in hay:
            continue
        out.append(
            {
                "user_id": uid,
                "user_name": u.get("user_name") or "",
                "display_name": u.get("display_name") or "",
            }
        )
        if len(out) >= limit:
            break
    return out
