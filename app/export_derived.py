"""Write LLM-oriented digest and audit files next to raw SuccessFactors export JSON."""

from __future__ import annotations

import json
import os
from typing import Any, Literal

from app.logging_config import get_logger

logger = get_logger("app.export_derived")

ExportKind = Literal["permission_groups", "rbp_matrix"]


def _digest_path_for_raw(raw_json_path: str) -> str:
    base, _ = os.path.splitext(raw_json_path)
    return f"{base}_digest.json"


def _audit_path_for_raw(raw_json_path: str) -> str:
    base, _ = os.path.splitext(raw_json_path)
    return f"{base}_audit.json"


def _row_sig_permission_group(excel_row: dict[str, Any]) -> str:
    parts = [
        str(excel_row.get("groupName", "")),
        str(excel_row.get("staticOrDynamic", "")),
        str(excel_row.get("includePeoplePool", "")),
        str(excel_row.get("includeValues", "")),
        str(excel_row.get("excludePeoplePool", "")),
        str(excel_row.get("excludeValues", "")),
    ]
    return "|".join(parts)


def build_permission_group_digest(payload: dict[str, Any]) -> dict[str, Any]:
    groups = payload.get("groups")
    if not isinstance(groups, list):
        groups = []
    names: list[str] = []
    for g in groups[:5000]:
        if not isinstance(g, dict):
            continue
        er = g.get("excelRow")
        if isinstance(er, dict):
            n = er.get("groupName")
            if isinstance(n, str) and n:
                names.append(n)
    sample = sorted(set(names))[:80]
    static_n = dyn_n = 0
    for g in groups:
        if not isinstance(g, dict):
            continue
        er = g.get("excelRow")
        if not isinstance(er, dict):
            continue
        so = str(er.get("staticOrDynamic", "")).lower()
        if "static" in so:
            static_n += 1
        elif "dynamic" in so:
            dyn_n += 1
    return {
        "kind": "permission_groups",
        "exportedAt": payload.get("exportedAt"),
        "company": payload.get("company"),
        "apiHost": payload.get("apiHost"),
        "groupCount": len(groups),
        "sampleGroupNames": sample,
        "sampleGroupNamesTruncated": len(sample) < len(set(names)),
        "staticLikeRows": static_n,
        "dynamicLikeRows": dyn_n,
        "errorCount": len(payload.get("errors") or []) if isinstance(payload.get("errors"), list) else 0,
        "excelColumns": [
            "groupName",
            "grantedTarget",
            "userType",
            "staticOrDynamic",
            "locked",
            "includePeoplePool",
            "includeValues",
            "excludePeoplePool",
            "excludeValues",
            "comments",
        ],
        "notes": "Full membership rules live in raw JSON under groups[].excelRow. Use tools to read slices.",
    }


def build_permission_group_audit(payload: dict[str, Any]) -> dict[str, Any]:
    groups = payload.get("groups")
    if not isinstance(groups, list):
        groups = []
    name_counts: dict[str, int] = {}
    sig_map: dict[str, list[str]] = {}
    for g in groups:
        if not isinstance(g, dict):
            continue
        er = g.get("excelRow")
        if not isinstance(er, dict):
            continue
        gn = er.get("groupName")
        if isinstance(gn, str) and gn.strip():
            name_counts[gn] = name_counts.get(gn, 0) + 1
        sig = _row_sig_permission_group(er)
        if sig not in sig_map:
            sig_map[sig] = []
        if isinstance(gn, str) and gn:
            sig_map[sig].append(gn)
    duplicate_names = sorted([n for n, c in name_counts.items() if c > 1])
    identical_settings: list[dict[str, Any]] = []
    for sig, gnames in sig_map.items():
        uniq = sorted(set(gnames))
        if len(uniq) > 1:
            identical_settings.append({"groupNames": uniq[:50], "count": len(uniq), "truncated": len(uniq) > 50})
    identical_settings.sort(key=lambda x: -x["count"])
    return {
        "kind": "permission_groups",
        "exportedAt": payload.get("exportedAt"),
        "duplicateGroupNames": duplicate_names[:200],
        "duplicateGroupNamesTruncated": len(duplicate_names) > 200,
        "groupsWithIdenticalExcelRowContent": identical_settings[:100],
        "identicalSettingsTruncated": len(identical_settings) > 100,
    }


def _flatten_rbp_row(row: dict[str, Any], keys: list[str]) -> str:
    return "|".join(str(row.get(k, "")) for k in keys)


def build_rbp_digest(payload: dict[str, Any]) -> dict[str, Any]:
    role_names = payload.get("roleNames")
    if not isinstance(role_names, list):
        role_names = []
    rn = [str(x) for x in role_names if isinstance(x, str) or x is not None]
    col_meta = payload.get("columns")
    col_keys: list[str] = []
    if isinstance(col_meta, list):
        for c in col_meta:
            if isinstance(c, dict) and isinstance(c.get("key"), str):
                col_keys.append(c["key"])
    matrix_rows = payload.get("rows")
    n_matrix = len(matrix_rows) if isinstance(matrix_rows, list) else 0
    rms = payload.get("roleMatrices")
    n_roles = len(rms) if isinstance(rms, list) else 0
    return {
        "kind": "rbp_matrix",
        "exportedAt": payload.get("exportedAt"),
        "company": payload.get("company"),
        "apiHost": payload.get("apiHost"),
        "entity": payload.get("entity"),
        "roleFilter": payload.get("roleFilter"),
        "roleExportCap": payload.get("roleExportCap"),
        "roleCount": n_roles or len(rn),
        "combinedMatrixRowCount": n_matrix,
        "roleNamesSample": rn[:100],
        "roleNamesTruncated": len(rn) > 100,
        "columnKeys": col_keys,
        "errorCount": len(payload.get("errors") or []) if isinstance(payload.get("errors"), list) else 0,
        "notes": "Per-role permission lines are in roleMatrices[].rows. Similarity audit summarizes overlapping permission lines between roles.",
    }


def build_rbp_similarity_audit(payload: dict[str, Any]) -> dict[str, Any]:
    rms = payload.get("roleMatrices")
    if not isinstance(rms, list):
        return {
            "kind": "rbp_matrix",
            "exportedAt": payload.get("exportedAt"),
            "identicalPermissionSets": [],
            "highSimilarityPairs": [],
            "error": "No roleMatrices in payload",
        }
    col_meta = payload.get("columns")
    col_keys: list[str] = []
    if isinstance(col_meta, list):
        for c in col_meta:
            if isinstance(c, dict) and isinstance(c.get("key"), str):
                col_keys.append(c["key"])
    if not col_keys:
        col_keys = ["type", "section", "permission", "granted", "searchable", "view"]

    role_to_sigs: dict[str, set[str]] = {}
    for block in rms:
        if not isinstance(block, dict):
            continue
        rname = block.get("roleName")
        if not isinstance(rname, str) or not rname:
            continue
        rows = block.get("rows")
        if not isinstance(rows, list):
            continue
        sigs: set[str] = set()
        for row in rows:
            if isinstance(row, dict):
                sigs.add(_flatten_rbp_row(row, col_keys))
        role_to_sigs[rname] = sigs

    # Identical sets (same permission lines)
    sig_to_roles: dict[frozenset[str], list[str]] = {}
    for rname, sigs in role_to_sigs.items():
        if not sigs and not any(
            isinstance(block, dict) and block.get("roleName") == rname and block.get("error")
            for block in rms
        ):
            continue
        key = frozenset(sigs)
        sig_to_roles.setdefault(key, []).append(rname)

    identical_groups = [sorted(v) for v in sig_to_roles.values() if len(v) > 1]
    identical_groups.sort(key=lambda g: (-len(g), g[0] if g else ""))

    # Jaccard similarity on permission line sets
    role_list = sorted(role_to_sigs.keys())
    pairs: list[tuple[float, str, str, int, int, int]] = []
    for i, a in enumerate(role_list):
        sa = role_to_sigs[a]
        if not sa:
            continue
        for b in role_list[i + 1 :]:
            sb = role_to_sigs[b]
            if not sb:
                continue
            inter = len(sa & sb)
            union = len(sa | sb)
            j = inter / union if union else 0.0
            if j >= 0.85 and j < 1.0:
                pairs.append((j, a, b, len(sa), len(sb), inter))
    pairs.sort(key=lambda x: (-x[0], x[1], x[2]))
    high_sim = [
        {
            "jaccard": round(p[0], 4),
            "roleA": p[1],
            "roleB": p[2],
            "linesRoleA": p[3],
            "linesRoleB": p[4],
            "sharedLines": p[5],
        }
        for p in pairs[:150]
    ]

    return {
        "kind": "rbp_matrix",
        "exportedAt": payload.get("exportedAt"),
        "identicalPermissionSets": identical_groups[:80],
        "identicalSetsTruncated": len(identical_groups) > 80,
        "highSimilarityPairs": high_sim,
        "highSimilarityTruncated": len(pairs) > 150,
        "similarityNotes": "Jaccard on full flattened permission rows (all columns). Pairs with Jaccard 1.0 appear under identicalPermissionSets.",
    }


def write_derived_for_export(
    raw_json_path: str,
    kind: ExportKind,
    payload: dict[str, Any] | None = None,
) -> tuple[str | None, str | None]:
    """Write digest + audit next to raw JSON. If payload is None, load from raw_json_path."""

    if payload is None:
        try:
            with open(raw_json_path, encoding="utf-8") as f:
                payload = json.load(f)
        except OSError as e:
            logger.warning("export_derived_read_failed", path=raw_json_path, error=str(e))
            return None, None
        except json.JSONDecodeError as e:
            logger.warning("export_derived_json_invalid", path=raw_json_path, error=str(e))
            return None, None

    if kind == "permission_groups":
        digest_obj = build_permission_group_digest(payload)
        audit_obj = build_permission_group_audit(payload)
    else:
        digest_obj = build_rbp_digest(payload)
        audit_obj = build_rbp_similarity_audit(payload)

    digest_path = _digest_path_for_raw(raw_json_path)
    audit_path = _audit_path_for_raw(raw_json_path)
    try:
        d = os.path.dirname(digest_path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(digest_path, "w", encoding="utf-8") as f:
            json.dump(digest_obj, f, indent=2, ensure_ascii=False)
        with open(audit_path, "w", encoding="utf-8") as f:
            json.dump(audit_obj, f, indent=2, ensure_ascii=False)
    except OSError as e:
        logger.warning("export_derived_write_failed", error=str(e))
        return None, None

    return os.path.basename(digest_path), os.path.basename(audit_path)
