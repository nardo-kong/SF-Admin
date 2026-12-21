"""Unified Permission workbook for an immutable version.

The Excel file is rendered by :mod:`app.configuration.rbp.sheets` (v47/v48
layout + a Metadata tab).  The browser sheet viewer reads the same model, so the
UI and the download always agree.
"""

from __future__ import annotations

from typing import Any

from app.configuration.rbp import sheets as rbp_sheets
from app.configuration.rbp.xlsx import Workbook


def _manifest_of(version: dict[str, Any]) -> dict[str, Any]:
    manifest = version.get("manifest")
    if isinstance(manifest, dict):
        return manifest
    return {}


def _is_model_snapshot(snapshot: dict[str, Any]) -> bool:
    return "catalog" in snapshot and "roles" in snapshot


def list_workbook_sheets(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Catalog of browseable sheets for a snapshot (no row payload)."""
    if _is_model_snapshot(snapshot):
        return rbp_sheets.list_sheets(snapshot)
    # Legacy (pre-RBP-model) versions: nothing else is browseable.
    return [{"id": "metadata", "title": "Metadata", "kind": "workbook", "row_count": 14}]


def get_workbook_sheet(sheet_id: str, version: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    manifest = _manifest_of(version)
    label = str(version.get("label") or version.get("id") or "")
    if _is_model_snapshot(snapshot):
        return rbp_sheets.ui_sheet(sheet_id, snapshot, version_label=label, manifest=manifest)
    if sheet_id == "metadata":
        rows = [
            {"c1": "Version", "c2": label},
            {"c1": "Version ID", "c2": str(version.get("id") or "")},
            {"c1": "Company", "c2": str(manifest.get("company_id") or version.get("company_id") or "")},
            {"c1": "API host", "c2": str(manifest.get("api_host") or "")},
            {"c1": "Capture started (UTC)", "c2": str(version.get("capture_started_at") or "")},
            {"c1": "Capture finished (UTC)", "c2": str(version.get("capture_finished_at") or "")},
            {"c1": "Legacy snapshot", "c2": "This version predates the RBP model schema; only Metadata is browseable."},
        ]
        return {
            "id": "metadata",
            "title": "Metadata",
            "kind": "workbook",
            "columns": [{"key": "c1", "title": "Field"}, {"key": "c2", "title": "Value"}],
            "rows": rows,
            "row_count": len(rows),
            "note": None,
        }
    raise KeyError(sheet_id)


def write_unified_workbook(path: str, *, version_id: str, manifest: dict[str, Any], tables: dict[str, Any]) -> None:
    """Write the Permission workbook (3 v47 sheets + Metadata)."""
    rbp_sheets.write_workbook(path, tables, version_label=version_id, manifest=manifest)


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

    meta = wb.add_sheet("Metadata")
    meta.set_cell(1, 1, "Field", "header")
    meta.set_cell(1, 2, "Value", "header")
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
        meta.set_cell(i, 1, k)
        meta.set_cell(i, 2, "" if v is None else str(v))
    meta.set_col_width(1, 1, 28)
    meta.set_col_width(2, 2, 80)

    summary_ws = wb.add_sheet("Summary")
    summary_ws.set_cell(1, 1, "Change type", "header")
    summary_ws.set_cell(1, 2, "Count", "header")
    for i, key in enumerate(("added", "removed", "modified", "unchanged"), start=2):
        summary_ws.set_cell(i, 1, key)
        summary_ws.set_cell(i, 2, (summary.get("counts") or {}).get(key, 0))

    changes = wb.add_sheet("Changes")
    headers = ["Component", "Object", "Object ID", "Field", "Previous", "Target", "Change type"]
    for i, h in enumerate(headers, start=1):
        changes.set_cell(1, i, h, "header")
    r = 2
    for row in rows:
        if row.get("change_type") == "unchanged":
            continue
        changes.set_cell(r, 1, row.get("component"))
        changes.set_cell(r, 2, row.get("object_name"))
        changes.set_cell(r, 3, row.get("object_id"))
        changes.set_cell(r, 4, row.get("field"))
        changes.set_cell(r, 5, "" if row.get("previous") is None else str(row.get("previous")))
        changes.set_cell(r, 6, "" if row.get("target") is None else str(row.get("target")))
        changes.set_cell(r, 7, row.get("change_type"))
        r += 1
    wb.save(path)
