"""Unified Permission workbook for an immutable version."""

from __future__ import annotations

from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from sf_permission_export import apply_permission_group_headers
from sf_rbp_matrix_export import FIELD_DEFS


def _header(cell, value: str) -> None:
    cell.value = value
    cell.font = Font(bold=True)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else ""
    if isinstance(value, (list, tuple)):
        return ", ".join(_cell(v) for v in value if v is not None and v != "")
    return str(value)


def _col(key: str, title: str) -> dict[str, str]:
    return {"key": key, "title": title}


def _sheet(
    sheet_id: str,
    title: str,
    *,
    kind: str,
    columns: list[dict[str, str]],
    rows: list[dict[str, str]],
    note: str | None = None,
    yes_from: int | None = None,
) -> dict[str, Any]:
    return {
        "id": sheet_id,
        "title": title,
        "kind": kind,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "note": note,
        "yes_from": yes_from,
    }


def _role_name_map(snapshot: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for role in snapshot.get("role_settings") or []:
        rid = str(role.get("role_id") or "")
        if rid:
            out[rid] = str(role.get("role_name") or rid)
    for a in snapshot.get("assignments") or []:
        rid = str(a.get("role_id") or "")
        if rid and rid not in out:
            out[rid] = str(a.get("role_name") or rid)
    return out


def _group_name_map(snapshot: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for g in snapshot.get("groups") or []:
        gid = str(g.get("group_id") or "")
        if gid:
            out[gid] = str(g.get("group_name") or gid)
    return out


def build_metadata_sheet(version: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    manifest = version.get("manifest") if isinstance(version.get("manifest"), dict) else {}
    captured = snapshot.get("captured_components") or version.get("components") or []
    if isinstance(captured, str):
        captured = [captured]
    rows = [
        {"field": "Version", "value": _cell(version.get("label") or version.get("id"))},
        {"field": "Version ID", "value": _cell(version.get("id"))},
        {"field": "Sequence", "value": _cell(version.get("sequence"))},
        {"field": "Company", "value": _cell(manifest.get("company_id") or version.get("company_id"))},
        {"field": "API host", "value": _cell(manifest.get("api_host"))},
        {"field": "Configuration type", "value": _cell(version.get("config_type") or "permission")},
        {"field": "Components", "value": ", ".join(str(c) for c in captured)},
        {"field": "Schema version", "value": _cell(version.get("schema_version") or snapshot.get("schema_version"))},
        {"field": "Capture started (UTC)", "value": _cell(version.get("capture_started_at"))},
        {"field": "Capture finished (UTC)", "value": _cell(version.get("capture_finished_at"))},
        {"field": "Trigger", "value": _cell(version.get("trigger") or manifest.get("trigger"))},
        {"field": "Created by", "value": _cell(version.get("created_by"))},
        {"field": "Job ID", "value": _cell(version.get("job_id") or manifest.get("job_id"))},
        {
            "field": "Consistency note",
            "value": "Extraction is non-atomic across SuccessFactors APIs; capture interval is recorded.",
        },
    ]
    return _sheet(
        "metadata",
        "Metadata",
        kind="workbook",
        columns=[_col("field", "Field"), _col("value", "Value")],
        rows=rows,
    )


def build_role_sheet(snapshot: dict[str, Any]) -> dict[str, Any]:
    flag_keys: list[str] = list(snapshot.get("flag_keys") or [])
    if not flag_keys:
        flag_keys = [k for k, _t, _c in FIELD_DEFS]
    titles = {k: t for k, t, _c in FIELD_DEFS}
    columns = [
        _col("type", "Type"),
        _col("section", "Section"),
        _col("permission", "Permission"),
        _col("role_id", "Role ID"),
        _col("role_name", "Role Name"),
        *[_col(fk, titles.get(fk, fk)) for fk in flag_keys],
    ]
    rows: list[dict[str, str]] = []
    for role in snapshot.get("role_settings") or []:
        for perm in role.get("permissions") or []:
            flags = perm.get("flags") or {}
            row = {
                "type": _cell(perm.get("type")),
                "section": _cell(perm.get("section")),
                "permission": _cell(perm.get("permission")),
                "role_id": _cell(role.get("role_id")),
                "role_name": _cell(role.get("role_name")),
            }
            for fk in flag_keys:
                row[fk] = _cell(flags.get(fk))
            rows.append(row)
    return _sheet(
        "role",
        "Role",
        kind="workbook",
        columns=columns,
        rows=rows,
        yes_from=5,
        note="Excel sheet Role — one row per role permission. Filter by Role Name or Type to review a matrix slice.",
    )


def build_group_sheet(snapshot: dict[str, Any]) -> dict[str, Any]:
    columns = [
        _col("group_id", "Group ID"),
        _col("groupName", "Group Name"),
        _col("grantedTarget", "Granted / Target"),
        _col("userType", "User Type"),
        _col("staticOrDynamic", "Static Or Dynamic"),
        _col("locked", "Locked"),
        _col("includePeoplePool", "Include — People Pool"),
        _col("includeValues", "Include — Values"),
        _col("excludePeoplePool", "Exclude — People Pool"),
        _col("excludeValues", "Exclude — Values"),
        _col("memberCount", "Members captured"),
        _col("comments", "Comments"),
    ]
    rows: list[dict[str, str]] = []
    for g in snapshot.get("groups") or []:
        excel = g.get("excel_row") or {}
        static = g.get("static_group")
        rows.append(
            {
                "group_id": _cell(g.get("group_id")),
                "groupName": _cell(excel.get("groupName") or g.get("group_name")),
                "grantedTarget": _cell(excel.get("grantedTarget")),
                "userType": _cell(excel.get("userType") or g.get("user_type")),
                "staticOrDynamic": _cell(
                    excel.get("staticOrDynamic")
                    or ("Static" if static else "Dynamic" if static is False else "")
                ),
                "locked": _cell(excel.get("locked")),
                "includePeoplePool": _cell(excel.get("includePeoplePool") or g.get("include_people_pool")),
                "includeValues": _cell(excel.get("includeValues") or g.get("include_values")),
                "excludePeoplePool": _cell(excel.get("excludePeoplePool") or g.get("exclude_people_pool")),
                "excludeValues": _cell(excel.get("excludeValues") or g.get("exclude_values")),
                "memberCount": _cell(len(g.get("members") or [])),
                "comments": _cell(excel.get("comments")),
            }
        )
    return _sheet(
        "group",
        "Group",
        kind="workbook",
        columns=columns,
        rows=rows,
        note="Excel sheet Group — definitions and people-pool criteria. Open Members to inspect captured users.",
    )


def build_settings_sheet(snapshot: dict[str, Any]) -> dict[str, Any]:
    columns = [
        _col("role_name", "Role Name"),
        _col("status", "Assignment Status"),
        _col("rule_id", "Rule ID"),
        _col("role_id", "Role ID"),
        _col("relation_role", "Relation"),
        _col("access_groups", "Access groups"),
        _col("target_groups", "Target groups"),
        _col("access_group_level", "Levels up"),
        _col("target_group_level", "Levels down"),
        _col("include_self", "Include self"),
        _col("exclude_self", "Exclude self"),
        _col("my_filter", "My filter"),
    ]
    rows: list[dict[str, str]] = []
    for a in snapshot.get("assignments") or []:
        access = ", ".join(
            f"{g.get('group_name')} ({g.get('group_id')})" for g in a.get("access_groups") or []
        )
        target = ", ".join(
            f"{g.get('group_name')} ({g.get('group_id')})" for g in a.get("target_groups") or []
        )
        rows.append(
            {
                "role_name": _cell(a.get("role_name")),
                "status": _cell(a.get("status")),
                "rule_id": _cell(a.get("rule_id")),
                "role_id": _cell(a.get("role_id")),
                "relation_role": _cell(a.get("relation_role")),
                "access_groups": access,
                "target_groups": target,
                "access_group_level": _cell(a.get("access_group_level")),
                "target_group_level": _cell(a.get("target_group_level")),
                "include_self": _cell(a.get("include_self")),
                "exclude_self": _cell(a.get("exclude_self")),
                "my_filter": _cell(a.get("my_filter")),
            }
        )
    return _sheet(
        "settings",
        "Settings",
        kind="workbook",
        columns=columns,
        rows=rows,
        note="Excel sheet Settings — role assignments (RBPRule). Names of assignments are not exposed by SuccessFactors.",
    )


def build_members_sheet(snapshot: dict[str, Any]) -> dict[str, Any]:
    gmap = _group_name_map(snapshot)
    rows: list[dict[str, str]] = []
    for u in snapshot.get("users") or []:
        gids = u.get("group_ids") or []
        names = [gmap.get(str(gid), str(gid)) for gid in gids]
        rows.append(
            {
                "user_id": _cell(u.get("user_id")),
                "user_name": _cell(u.get("user_name")),
                "display_name": _cell(u.get("display_name")),
                "group_count": _cell(len(gids)),
                "group_ids": ", ".join(str(g) for g in gids),
                "groups": ", ".join(names),
            }
        )
    return _sheet(
        "members",
        "Members",
        kind="derived",
        columns=[
            _col("user_id", "User ID"),
            _col("user_name", "Username"),
            _col("display_name", "Display name"),
            _col("group_count", "Group count"),
            _col("groups", "Groups"),
            _col("group_ids", "Group IDs"),
        ],
        rows=rows,
        note="Derived from captured group membership. Not a worksheet in the downloaded XLSX. Dynamic groups only include members resolved at capture time.",
    )


def build_user_roles_sheet(snapshot: dict[str, Any]) -> dict[str, Any]:
    rmap = _role_name_map(snapshot)
    gmap = _group_name_map(snapshot)
    umap = {str(u.get("user_id")): u for u in snapshot.get("users") or []}
    rows: list[dict[str, str]] = []
    for ur in snapshot.get("user_roles") or []:
        uid = str(ur.get("user_id") or "")
        rid = str(ur.get("role_id") or "")
        gid = str(ur.get("via_group_id") or "")
        user = umap.get(uid) or {}
        rows.append(
            {
                "user_id": uid,
                "user_name": _cell(user.get("user_name")),
                "display_name": _cell(user.get("display_name")),
                "role_id": rid,
                "role_name": rmap.get(rid, rid),
                "via_group_id": gid,
                "via_group_name": gmap.get(gid, gid),
                "rule_id": _cell(ur.get("rule_id")),
            }
        )
    limitation = snapshot.get("user_coverage_limitation") or (
        "User-role rows are grants via permission groups at capture time, not effective permission."
    )
    return _sheet(
        "user_roles",
        "User roles",
        kind="derived",
        columns=[
            _col("user_id", "User ID"),
            _col("user_name", "Username"),
            _col("display_name", "Display name"),
            _col("role_name", "Role Name"),
            _col("role_id", "Role ID"),
            _col("via_group_name", "Via group"),
            _col("via_group_id", "Group ID"),
            _col("rule_id", "Rule ID"),
        ],
        rows=rows,
        note=limitation,
    )


def list_workbook_sheets(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Catalog of browseable sheets for a snapshot (no row payload)."""

    captured = set(snapshot.get("captured_components") or [])
    items: list[dict[str, Any]] = [
        {
            "id": "metadata",
            "title": "Metadata",
            "kind": "workbook",
            "row_count": 14,
        }
    ]
    if "role_settings" in captured:
        n = sum(len(r.get("permissions") or []) for r in snapshot.get("role_settings") or [])
        items.append({"id": "role", "title": "Role", "kind": "workbook", "row_count": n})
    if "group" in captured:
        items.append(
            {"id": "group", "title": "Group", "kind": "workbook", "row_count": len(snapshot.get("groups") or [])}
        )
    if "role_assignment" in captured:
        items.append(
            {
                "id": "settings",
                "title": "Settings",
                "kind": "workbook",
                "row_count": len(snapshot.get("assignments") or []),
            }
        )
    if "group" in captured:
        items.append(
            {
                "id": "members",
                "title": "Members",
                "kind": "derived",
                "row_count": len(snapshot.get("users") or []),
            }
        )
    if "group" in captured and "role_assignment" in captured:
        items.append(
            {
                "id": "user_roles",
                "title": "User roles",
                "kind": "derived",
                "row_count": len(snapshot.get("user_roles") or []),
            }
        )
    return items


def get_workbook_sheet(sheet_id: str, version: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    builders = {
        "metadata": lambda: build_metadata_sheet(version, snapshot),
        "role": lambda: build_role_sheet(snapshot),
        "group": lambda: build_group_sheet(snapshot),
        "settings": lambda: build_settings_sheet(snapshot),
        "members": lambda: build_members_sheet(snapshot),
        "user_roles": lambda: build_user_roles_sheet(snapshot),
    }
    if sheet_id not in builders:
        raise KeyError(sheet_id)
    catalog = {s["id"]: s for s in list_workbook_sheets(snapshot)}
    if sheet_id != "metadata" and sheet_id not in catalog:
        raise KeyError(sheet_id)
    return builders[sheet_id]()


def write_unified_workbook(path: str, *, version_id: str, manifest: dict[str, Any], tables: dict[str, Any]) -> None:
    wb = Workbook()
    meta = wb.active
    meta.title = "Metadata"
    rows = [
        ("Version", version_id),
        ("Sequence", manifest.get("sequence")),
        ("Tenant", manifest.get("tenant_key")),
        ("Company", manifest.get("company_id")),
        ("API host", manifest.get("api_host")),
        ("Configuration type", manifest.get("config_type")),
        ("Components", ", ".join(manifest.get("components") or [])),
        ("Schema version", manifest.get("schema_version")),
        ("Normalizer version", manifest.get("normalizer_version")),
        ("Capture started (UTC)", manifest.get("capture_started_at")),
        ("Capture finished (UTC)", manifest.get("capture_finished_at")),
        ("Trigger", manifest.get("trigger")),
        ("Created by", manifest.get("created_by")),
        ("Job ID", manifest.get("job_id")),
        (
            "Consistency note",
            "Extraction is non-atomic across SuccessFactors APIs; capture interval is recorded.",
        ),
    ]
    _header(meta.cell(1, 1), "Field")
    _header(meta.cell(1, 2), "Value")
    for i, (k, v) in enumerate(rows, start=2):
        meta.cell(i, 1, k)
        meta.cell(i, 2, "" if v is None else str(v))
    meta.column_dimensions["A"].width = 28
    meta.column_dimensions["B"].width = 80

    captured = set(manifest.get("components") or [])

    if "role_settings" in captured:
        ws = wb.create_sheet("Role")
        flag_keys: list[str] = list(tables.get("flag_keys") or [])
        if not flag_keys:
            flag_keys = [k for k, _t, _c in FIELD_DEFS]
        titles = {k: t for k, t, _c in FIELD_DEFS}
        ws.cell(1, 1, "Type")
        ws.cell(1, 2, "Section")
        ws.cell(1, 3, "Permission")
        ws.cell(1, 4, "Role ID")
        ws.cell(1, 5, "Role Name")
        for i, fk in enumerate(flag_keys, start=6):
            ws.cell(1, i, titles.get(fk, fk))
            ws.cell(1, i).font = Font(bold=True)
        for c in range(1, 6):
            ws.cell(1, c).font = Font(bold=True)
        r = 2
        for role in tables.get("role_settings") or []:
            for perm in role.get("permissions") or []:
                ws.cell(r, 1, perm.get("type"))
                ws.cell(r, 2, perm.get("section"))
                ws.cell(r, 3, perm.get("permission"))
                ws.cell(r, 4, role.get("role_id"))
                ws.cell(r, 5, role.get("role_name"))
                flags = perm.get("flags") or {}
                for i, fk in enumerate(flag_keys, start=6):
                    ws.cell(r, i, flags.get(fk) or "")
                r += 1
        for col in range(1, 6 + len(flag_keys)):
            ws.column_dimensions[get_column_letter(col)].width = 18

    if "group" in captured:
        ws = wb.create_sheet("Group")
        apply_permission_group_headers(ws)
        start = 5
        for i, g in enumerate(tables.get("groups") or []):
            row = g.get("excel_row") or {}
            rr = start + i
            ws.cell(rr, 3, row.get("groupName") or g.get("group_name"))
            ws.cell(rr, 4, row.get("grantedTarget") or None)
            ws.cell(rr, 5, row.get("userType") or g.get("user_type"))
            ws.cell(rr, 6, row.get("staticOrDynamic") or ("Static" if g.get("static_group") else "Dynamic"))
            ws.cell(rr, 7, row.get("locked") or None)
            ws.cell(rr, 8, row.get("includePeoplePool") or g.get("include_people_pool"))
            ws.cell(rr, 9, row.get("includeValues") or g.get("include_values"))
            ws.cell(rr, 10, row.get("excludePeoplePool") or g.get("exclude_people_pool"))
            ws.cell(rr, 11, row.get("excludeValues") or g.get("exclude_values"))
            ws.cell(rr, 12, row.get("comments") or None)

    if "role_assignment" in captured:
        ws = wb.create_sheet("Settings")
        headers = [
            "Role Name",
            "Assignment Status",
            "Rule ID",
            "Role ID",
            "Relation",
            "Access groups",
            "Target groups",
            "Levels up",
            "Levels down",
            "Include self",
            "Exclude self",
            "My filter",
        ]
        for i, h in enumerate(headers, start=1):
            _header(ws.cell(1, i), h)
        r = 2
        for a in tables.get("assignments") or []:
            access = ", ".join(
                f"{g.get('group_name')} ({g.get('group_id')})" for g in a.get("access_groups") or []
            )
            target = ", ".join(
                f"{g.get('group_name')} ({g.get('group_id')})" for g in a.get("target_groups") or []
            )
            values = [
                a.get("role_name"),
                a.get("status"),
                a.get("rule_id"),
                a.get("role_id"),
                a.get("relation_role"),
                access,
                target,
                a.get("access_group_level"),
                a.get("target_group_level"),
                a.get("include_self"),
                a.get("exclude_self"),
                a.get("my_filter"),
            ]
            for i, v in enumerate(values, start=1):
                cell = ws.cell(r, i, "" if v is None else str(v))
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            r += 1
        for col in range(1, 13):
            ws.column_dimensions[get_column_letter(col)].width = 22

    wb.save(path)


def write_comparison_workbook(
    path: str,
    *,
    comparison_id: str,
    base_version: str,
    target_version: str,
    summary: dict[str, Any],
    rows: list[dict[str, Any]],
) -> None:
    wb = Workbook()
    meta = wb.active
    meta.title = "Metadata"
    _header(meta.cell(1, 1), "Field")
    _header(meta.cell(1, 2), "Value")
    info = [
        ("Comparison ID", comparison_id),
        ("Previous version", base_version),
        ("Target version", target_version),
        ("Count unit", summary.get("count_unit")),
        ("Added", summary.get("counts", {}).get("added")),
        ("Removed", summary.get("counts", {}).get("removed")),
        ("Modified", summary.get("counts", {}).get("modified")),
        ("Unchanged", summary.get("counts", {}).get("unchanged")),
        ("Not comparable", summary.get("not_comparable")),
    ]
    for i, (k, v) in enumerate(info, start=2):
        meta.cell(i, 1, k)
        meta.cell(i, 2, str(v) if v is not None else "")

    summary_ws = wb.create_sheet("Summary")
    _header(summary_ws.cell(1, 1), "Change type")
    _header(summary_ws.cell(1, 2), "Count")
    for i, key in enumerate(("added", "removed", "modified", "unchanged"), start=2):
        summary_ws.cell(i, 1, key)
        summary_ws.cell(i, 2, (summary.get("counts") or {}).get(key, 0))

    changes = wb.create_sheet("Changes")
    headers = ["Component", "Object", "Object ID", "Field", "Previous", "Target", "Change type"]
    for i, h in enumerate(headers, start=1):
        _header(changes.cell(1, i), h)
    r = 2
    for row in rows:
        if row.get("change_type") == "unchanged":
            continue
        changes.cell(r, 1, row.get("component"))
        changes.cell(r, 2, row.get("object_name"))
        changes.cell(r, 3, row.get("object_id"))
        changes.cell(r, 4, row.get("field"))
        changes.cell(r, 5, str(row.get("previous")))
        changes.cell(r, 6, str(row.get("target")))
        changes.cell(r, 7, row.get("change_type"))
        r += 1
    wb.save(path)
