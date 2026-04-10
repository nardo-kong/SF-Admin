"""Build markdown tables from permission group excel rows."""

from __future__ import annotations

from typing import Any


def rows_to_markdown_table(rows: list[dict[str, Any]], *, max_rows: int = 50) -> str:
    cols = [
        ("groupName", "Group Name"),
        ("userType", "User Type"),
        ("staticOrDynamic", "Static Or Dynamic"),
        ("includePeoplePool", "Include People Pool"),
        ("includeValues", "Include Values"),
        ("excludePeoplePool", "Exclude People Pool"),
        ("excludeValues", "Exclude Values"),
    ]
    headers = [h for _, h in cols]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    shown = rows[:max_rows]
    for row in shown:
        cells = []
        for key, _ in cols:
            v = row.get(key, "") or ""
            s = str(v).replace("|", "\\|").replace("\n", " ")
            if len(s) > 200:
                s = s[:197] + "..."
            cells.append(s)
        lines.append("| " + " | ".join(cells) + " |")
    total = len(rows)
    if total > max_rows:
        lines.append("")
        lines.append(
            f"*Showing {max_rows} of {total} rows. Full data is in the JSON file in the workplace folder.*"
        )
    return "\n".join(lines)
