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
