"""Sheet builders for the RBP permission workbook.

The Excel output is the sf-odata v47/v48 layout, cell for cell:

  1. Permission Group   (A-J, 2 header rows, data from row 4)
  2. Permission ROLE    (A-S, 4 header rows, data from row 5)
  3. Permission Setting (A-D + one 16-column block per role, headers in rows 2-3, data from row 4)
  4. Metadata           (Field / Value)

The same builders also feed the browser sheet viewer (``ui_sheet``) so the UI and
the downloaded workbook can never disagree.
"""

from __future__ import annotations

from typing import Any

from app.configuration.rbp.model import (
    ACTION_TO_COLUMN,
    FILTER_LABELS,
    SETTING_SUBCOLUMNS,
    collate_sort,
    member_cell,
    relation_label,
)
from app.configuration.rbp.xlsx import Sheet, Workbook, col_name


def _write_banner(ws: Sheet, title: str) -> None:
    ws.set_cell(1, 1, title, "title")


def _write_header_cells(ws: Sheet, row: int, cells: dict[int, str], style: str) -> None:
    for col, text in cells.items():
        ws.set_cell(row, col, text, style)


# --------------------------------------------------------------------- Permission Group


def build_group_sheet(wb: Workbook, model: dict[str, Any]) -> Sheet:
    ws = wb.add_sheet("Permission Group")
    _write_banner(ws, "Permission Group")
    _write_header_cells(
        ws,
        2,
        {
            1: "Group Name",
            2: "Granted / Target",
            3: "User Type",
            4: "Static Or Dynamic",
            5: "Choose Group Members",
            7: "Exclude these people from the group",
        },
        "header",
    )
    ws.set_cell(3, 5, "People Pool", "subheader")
    ws.set_cell(3, 6, "Values / Members", "subheader")
    ws.set_cell(2, 9, "Total Members", "header")
    ws.set_cell(2, 10, "Resolved Members (API)", "header")
    ws.set_cell(3, 10, "displayName (userId Last, First)", "subheader")
    ws.set_cell(3, 7, "People Pool", "subheader")
    ws.set_cell(3, 8, "Values / Members", "subheader")
    for a, b in (("E2", "F2"), ("G2", "H2"), ("I2", "I3"), ("A2", "A3"), ("B2", "B3"), ("C2", "C3"), ("D2", "D3")):
        ws.merge(a, b)

    row = 4
    for g in model.get("groups") or []:
        ws.set_cell(row, 1, g.get("groupName"))
        ws.set_cell(row, 2, g.get("grantedTarget") or "")
        ws.set_cell(row, 3, g.get("userType") or "")
        ws.set_cell(row, 4, "Static" if g.get("staticGroup") else "Dynamic")
        ws.set_cell(row, 5, g.get("includePoolType") or "")
        ws.set_cell(row, 6, g.get("includePoolValue") or "")
        ws.set_cell(row, 7, g.get("excludePoolType") or "")
        ws.set_cell(row, 8, g.get("excludePoolValue") or "")
        mc = g.get("memberCount")
        ws.set_cell(row, 9, "" if mc is None or mc == "" else str(mc))
        res = g.get("resolvedMembers") or []
        res_count = g.get("resolvedCount")
        if res_count is None:
            res_count = len(res)
        if res:
            ws.set_cell(row, 10, member_cell(res))
        elif (res_count or 0) > 200:
            ws.set_cell(row, 10, f"（共 {res_count} 人，人數過多未列出）")
        row += 1

    ws.set_col_width(1, 1, 36)
    ws.set_col_width(2, 2, 30)
    ws.set_col_width(3, 4, 18)
    ws.set_col_width(5, 6, 34)
    ws.set_col_width(7, 8, 30)
    ws.set_col_width(9, 9, 16)
    ws.set_col_width(10, 10, 46)
    ws.auto_filter(f"A3:J{max(row - 1, 3)}")
    ws.freeze(3, 1)
    return ws


# --------------------------------------------------------------------- Permission ROLE


def _role_data_rows(model: dict[str, Any]) -> list[list[Any]]:
    """The 19-column Permission ROLE data rows (one per assignment)."""
    out: list[list[Any]] = []
    for role in model.get("roles") or []:
        grants = role.get("groups") or [{}]
        if not grants:
            grants = [{}]
        for grant in grants:
            cells: list[Any] = [""] * 19
            rule_id = grant.get("ruleId")
            cells[0] = role.get("roleName") if rule_id in (None, "") else f"{role.get('roleName')}: #{rule_id}"
            cells[1] = grant.get("status") or ""
            cells[2] = role.get("roleDesc") or ""
            granted_everyone = (grant.get("groupName") or "").strip() == "$$EVERYONE$$"
            target = (grant.get("targetPopulationOf") or "")
            target_everyone = (not target) or target.strip() == "$$EVERYONE$$"
            lv_up = grant.get("levelsUp")
            manager_same = "Yes" if (lv_up not in (None, "", 0, "0") and str(lv_up) != "0") else "No"
            target_text = FILTER_LABELS.get(grant.get("myFilter") or "") or ("" if target_everyone else target)
            if grant.get("relationRole"):
                cells[9] = relation_label(grant.get("relationRole") or "")
                cells[10] = "Yes" if granted_everyone else "No"
                cells[11] = "" if granted_everyone else grant.get("groupName")
                cells[12] = manager_same
                cells[13] = "" if lv_up is None else str(lv_up)
                cells[14] = "Yes" if target_everyone else "No"
                cells[15] = "" if target_everyone else target
                ld = grant.get("levelsDown")
                cells[16] = "" if ld is None else str(ld)
                cells[17] = grant.get("includeSelf") or ""
                cells[18] = grant.get("excludeSelf") or ""
            else:
                cells[3] = "Everyone (All Employees)" if granted_everyone else grant.get("groupName")
                cells[4] = manager_same
                cells[5] = "" if lv_up is None else str(lv_up)
                cells[6] = "Yes" if target_everyone else "No"
                cells[7] = target_text
                cells[8] = grant.get("excludeSelf") or ""
            out.append(cells)
    return out


ROLE_HEADER_2 = {1: "Role Name", 2: "Assignment Status", 3: "Description", 4: "Permission Group", 10: "Role"}
ROLE_HEADER_3 = {
    4: "Define whom you want to grant this role permission to",
    7: "Specify the target population",
    10: "Define whom you want to grant this role permission to",
    15: "Specify the target population",
}
ROLE_HEADER_4 = {
    4: "Group Name",
    5: "Allow their manager same permission / Grant the same access to managers",
    6: "Levels Up",
    7: "Everyone",
    8: "Target Population of",
    9: "Exclude user from having access to self / Exclude granted users from having the same access to themselves.",
    10: "Role Name",
    11: "All",
    12: "Only those in group below",
    13: "Allow their manager same permission / Grant the same access to managers",
    14: "Levels Up",
    15: "Granted users reports",
    16: "Only the reports in groups below",
    17: "Levels Down",
    18: "Include access to granted user (self) / Granted users also have the same access to themselves.",
    19: "Exclude user from having access to self / Exclude granted users from having the same access to themselves.",
}


def build_role_sheet(wb: Workbook, model: dict[str, Any]) -> Sheet:
    ws = wb.add_sheet("Permission ROLE")
    _write_banner(ws, "Permission ROLE")
    _write_header_cells(ws, 2, ROLE_HEADER_2, "header")
    _write_header_cells(ws, 3, ROLE_HEADER_3, "subheader")
    _write_header_cells(ws, 4, ROLE_HEADER_4, "header")
    for a, b in (
        ("A2", "A4"), ("B2", "B4"), ("C2", "C4"), ("D2", "I2"), ("J2", "S2"),
        ("D3", "F3"), ("G3", "I3"), ("J3", "N3"), ("O3", "S3"),
    ):
        ws.merge(a, b)

    rows = _role_data_rows(model)
    for i, cells in enumerate(rows):
        r = 5 + i
        for j, v in enumerate(cells, start=1):
            ws.set_cell(r, j, v)
    ws.set_col_width(1, 1, 46)
    ws.set_col_width(2, 2, 16)
    ws.set_col_width(3, 3, 30)
    ws.set_col_width(4, 4, 32)
    ws.set_col_width(5, 19, 20)
    ws.auto_filter(f"A4:S{max(5 + len(rows) - 1, 5)}")
    ws.freeze(4, 1)
    return ws


# --------------------------------------------------------------------- Permission Setting


def build_setting_sheet(wb: Workbook, model: dict[str, Any]) -> Sheet:
    ws = wb.add_sheet("Permission Setting")
    _write_banner(ws, "Permission Setting")
    ws.set_cell(2, 1, "Type", "header")
    ws.set_cell(2, 2, "Section", "header")
    ws.set_cell(2, 3, "Permission", "header")
    ws.set_cell(2, 4, "Sub Permission", "header")
    ws.merge("A2", "A3")
    ws.merge("B2", "B3")
    ws.merge("C2", "C3")
    ws.merge("D2", "D3")

    roles = collate_sort([r.get("roleName") for r in model.get("roles") or []])
    n_sub = len(SETTING_SUBCOLUMNS)

    def block_start(i: int) -> int:
        return 5 + i * n_sub

    for i, name in enumerate(roles):
        start = block_start(i)
        ws.set_cell(2, start, name, "subheader")
        ws.merge(f"{col_name(start)}2", f"{col_name(start + n_sub - 1)}2")
        for j, h in enumerate(SETTING_SUBCOLUMNS):
            ws.set_cell(3, start + j, h, "header")

    for i, entry in enumerate(model.get("catalog") or []):
        row = 4 + i
        ws.set_cell(row, 1, entry.get("type"))
        ws.set_cell(row, 2, entry.get("section"))
        level3 = entry.get("parent") or entry.get("permission")
        if level3:
            ws.set_cell(row, 3, level3)
        if entry.get("parent") and entry.get("child"):
            ws.set_cell(row, 4, entry.get("child"))
        elif entry.get("sub"):
            ws.set_cell(row, 4, entry.get("sub"))
        if not entry.get("permission"):
            continue
        grants = entry.get("grants") or {}
        for ri, name in enumerate(roles):
            marks = grants.get(name)
            if not marks:
                continue
            start = block_start(ri)
            for j, sub in enumerate(SETTING_SUBCOLUMNS):
                if sub not in marks:
                    continue
                mark = marks[sub]
                ws.set_cell(row, start + j, "Yes" if mark is True else str(mark), "yes")

    ws.set_col_width(1, 1, 22)
    ws.set_col_width(2, 2, 42)
    ws.set_col_width(3, 3, 52)
    ws.set_col_width(4, 4, 24)
    ws.set_col_width(5, 5 + len(roles) * n_sub, 12)
    ws.freeze(3, 4)
    return ws


# --------------------------------------------------------------------- Metadata


def metadata_rows(*, version_label: str, manifest: dict[str, Any], model: dict[str, Any]) -> list[tuple[str, str]]:
    catalog = model.get("catalog") or []
    labelled = sum(1 for e in catalog if e.get("labelled"))
    rows = [
        ("Version", version_label),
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
        ("Permission label locale", manifest.get("locale") or "en_GB"),
        ("Permission groups", str(len(model.get("groups") or []))),
        ("Roles", str(len(model.get("roles") or []))),
        ("Catalogue rows", str(len(catalog))),
        ("Catalogue rows labelled", f"{labelled}/{len(catalog)}"),
        (
            "Consistency note",
            "Extraction is non-atomic across SuccessFactors APIs; capture interval is recorded.",
        ),
    ]
    return [(k, "" if v is None else str(v)) for k, v in rows]


def build_metadata_sheet(wb: Workbook, *, version_label: str, manifest: dict[str, Any], model: dict[str, Any]) -> Sheet:
    ws = wb.add_sheet("Metadata")
    _write_banner(ws, "Metadata")
    ws.set_cell(2, 1, "Field", "header")
    ws.set_cell(2, 2, "Value", "header")
    for i, (k, v) in enumerate(metadata_rows(version_label=version_label, manifest=manifest, model=model), start=3):
        ws.set_cell(i, 1, k)
        ws.set_cell(i, 2, v)
    ws.set_col_width(1, 1, 28)
    ws.set_col_width(2, 2, 80)
    ws.freeze(2, 1)
    return ws


def build_workbook(model: dict[str, Any], *, version_label: str, manifest: dict[str, Any]) -> Workbook:
    wb = Workbook()
    build_group_sheet(wb, model)
    build_role_sheet(wb, model)
    build_setting_sheet(wb, model)
    build_metadata_sheet(wb, version_label=version_label, manifest=manifest, model=model)
    return wb


def write_workbook(path: str, model: dict[str, Any], *, version_label: str, manifest: dict[str, Any]) -> None:
    build_workbook(model, version_label=version_label, manifest=manifest).save(path)


# --------------------------------------------------------------------- UI sheet JSON


def _cell_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else ""
    return str(v)


def list_sheets(model: dict[str, Any]) -> list[dict[str, Any]]:
    role_rows = _role_data_rows(model)
    return [
        {"id": "metadata", "title": "Metadata", "kind": "workbook", "row_count": 20},
        {"id": "role", "title": "Permission ROLE", "kind": "workbook", "row_count": len(role_rows)},
        {"id": "group", "title": "Permission Group", "kind": "workbook", "row_count": len(model.get("groups") or [])},
        {"id": "settings", "title": "Permission Setting", "kind": "workbook", "row_count": len(model.get("catalog") or [])},
    ]


def ui_sheet(
    sheet_id: str,
    model: dict[str, Any],
    *,
    version_label: str,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    """Browser sheet payload: ``columns`` ([{key,title}]) + ``rows`` ([{key: text}])."""
    if sheet_id == "group":
        headers = {
            1: "Group Name", 2: "Granted / Target", 3: "User Type", 4: "Static Or Dynamic",
            5: "People Pool", 6: "Values / Members", 7: "People Pool", 8: "Values / Members",
            9: "Total Members", 10: "Resolved Members (API)",
        }
        columns = [{"key": f"c{c}", "title": t} for c, t in headers.items()]
        rows = []
        for g in model.get("groups") or []:
            res = g.get("resolvedMembers") or []
            rc = g.get("resolvedCount") or len(res)
            members_cell = member_cell(res) if res else (f"（共 {rc} 人，人數過多未列出）" if rc > 200 else "")
            values = [
                g.get("groupName"), g.get("grantedTarget"), g.get("userType"),
                "Static" if g.get("staticGroup") else "Dynamic",
                g.get("includePoolType"), g.get("includePoolValue"),
                g.get("excludePoolType"), g.get("excludePoolValue"),
                g.get("memberCount"), members_cell,
            ]
            rows.append({f"c{i}": _cell_text(v) for i, v in enumerate(values, start=1)})
        return {
            "id": "group", "title": "Permission Group", "kind": "workbook",
            "columns": columns, "rows": rows, "row_count": len(rows),
            "note": "Permission Group — same rows and columns as the Excel sheet.",
        }

    if sheet_id == "role":
        headers = {}
        headers.update(ROLE_HEADER_2)
        headers.update(ROLE_HEADER_3)
        headers.update(ROLE_HEADER_4)
        columns = [{"key": f"c{c}", "title": headers.get(c, "")} for c in range(1, 20)]
        rows = [{f"c{i}": _cell_text(v) for i, v in enumerate(cells, start=1)} for cells in _role_data_rows(model)]
        return {
            "id": "role", "title": "Permission ROLE", "kind": "workbook",
            "columns": columns, "rows": rows, "row_count": len(rows),
            "note": "Permission ROLE — one row per role assignment; same rows and columns as the Excel sheet.",
        }

    if sheet_id == "settings":
        columns = [
            {"key": "c1", "title": "Type"},
            {"key": "c2", "title": "Section"},
            {"key": "c3", "title": "Permission"},
            {"key": "c4", "title": "Sub Permission"},
            {"key": "c5", "title": "Roles granted"},
        ]
        rows = []
        for e in model.get("catalog") or []:
            granted = sorted((e.get("grants") or {}).keys())
            rows.append(
                {
                    "c1": _cell_text(e.get("type")),
                    "c2": _cell_text(e.get("section")),
                    "c3": _cell_text(e.get("parent") or e.get("permission")),
                    "c4": _cell_text(e.get("child") if e.get("parent") else (e.get("sub") or "")),
                    "c5": str(len(granted)),
                }
            )
        return {
            "id": "settings", "title": "Permission Setting", "kind": "workbook",
            "columns": columns, "rows": rows, "row_count": len(rows),
            "note": (
                "Permission Setting — catalogue view. The Excel sheet has the full role x action matrix "
                "(one 16-column block per role); this view shows the Type / Section / Permission / "
                "Sub Permission key and how many roles hold it."
            ),
        }

    if sheet_id == "metadata":
        columns = [{"key": "c1", "title": "Field"}, {"key": "c2", "title": "Value"}]
        rows = [
            {"c1": k, "c2": v}
            for k, v in metadata_rows(version_label=version_label, manifest=manifest, model=model)
        ]
        return {
            "id": "metadata", "title": "Metadata", "kind": "workbook",
            "columns": columns, "rows": rows, "row_count": len(rows),
            "note": "Version metadata — same rows as the Excel Metadata sheet.",
        }

    raise KeyError(sheet_id)
