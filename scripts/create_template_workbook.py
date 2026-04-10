#!/usr/bin/env python3
"""Generate template_workbook.xlsx — Home, Role, Group, Settings sheets (header rows only)."""

from __future__ import annotations

import os
import sys

_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _root)

from openpyxl import Workbook

from sf_permission_export import apply_permission_group_headers


def main() -> None:
    out = os.path.join(_root, "template_workbook.xlsx")
    wb = Workbook()

    ws_home = wb.active
    ws_home.title = "Home"
    ws_home.append(["Section", "Description"])

    ws_role = wb.create_sheet("Role")
    # RBP matrix: row labels = permission settings; dynamic columns = roles (see Permission Setting.xlsx).
    ws_role.append(
        [
            "Permission setting",
            "(Use Role Settings → reload in the app; export includes all roles; pick a role in the UI.)",
        ]
    )

    ws_group = wb.create_sheet("Group")
    apply_permission_group_headers(ws_group)

    ws_settings = wb.create_sheet("Settings")
    ws_settings.append(
        [
            "Category",
            "Setting Key",
            "Value",
            "Last Changed",
            "Notes",
        ]
    )

    wb.save(out)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
