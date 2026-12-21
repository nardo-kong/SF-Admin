"""Minimal zero-dependency XLSX writer.

Python port of the sf-odata CLI writer (``scripts/lib/xlsx.js``) so the
Permission workbook SF-Admin produces is identical, cell for cell, to the one
the CLI produces.  Sparse storage: only non-empty cells are serialised, which
matters for the Permission Setting matrix (2,400 rows x ~6,450 columns but only
~110k populated cells) — openpyxl would allocate ~15M Cell objects for it.

Supported: inline strings, a fixed set of styles, column widths, frozen panes,
merged ranges and an auto-filter.
"""

from __future__ import annotations

import math
import re
import zipfile
from io import BytesIO
from typing import Any

XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def esc(v: Any) -> str:
    out = str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _CTRL_RE.sub("", out)


def col_name(n: int) -> str:
    s = ""
    while n > 0:
        r = (n - 1) % 26
        s = chr(65 + r) + s
        n = (n - 1) // 26
    return s


def cell_ref(row: int, col: int) -> str:
    return f"{col_name(col)}{row}"


def split_ref(ref: str) -> tuple[int, int]:
    m = re.match(r"^([A-Z]+)(\d+)$", ref.strip())
    if not m:
        raise ValueError(f"Bad cell reference: {ref}")
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)), col


# Styles are index-referenced from every cell; fixed order, same as the CLI.
STYLES: list[dict[str, Any]] = [
    {"name": None, "bold": False, "fill": None, "wrap": False},  # 0 default
    {"name": "title", "bold": True, "fill": None, "wrap": False, "size": 14},
    {"name": "bold", "bold": True, "fill": None, "wrap": False},
    {"name": "header", "bold": True, "fill": "FFD9E1F2", "wrap": True, "border": True},
    {"name": "subheader", "bold": False, "fill": "FFF2F2F2", "wrap": True, "border": True},
    {"name": "yes", "bold": False, "fill": "FFC6EFCE", "wrap": False},
]
STYLE_INDEX = {s["name"]: i for i, s in enumerate(STYLES)}


def styles_xml() -> str:
    fills = [s["fill"] for s in STYLES if s.get("fill")]
    fill_xml = "".join(
        ['<fill><patternFill patternType="none"/></fill>', '<fill><patternFill patternType="gray125"/></fill>']
        + [
            f'<fill><patternFill patternType="solid"><fgColor rgb="{c}"/><bgColor indexed="64"/></patternFill></fill>'
            for c in fills
        ]
    )

    def fill_index(c: str) -> int:
        return 2 + fills.index(c)

    xfs = []
    for s in STYLES:
        align = '<alignment vertical="top"/>' if not s.get("wrap") else '<alignment wrapText="1" vertical="top"/>'
        attrs = [
            f'fontId="{1 if (s.get("bold") or s.get("size")) else 0}"',
            f'fillId="{fill_index(s["fill"]) if s.get("fill") else 0}"',
            f'borderId="{1 if s.get("border") else 0}"',
            'xfId="0"',
            'applyAlignment="1"',
        ]
        if s.get("fill"):
            attrs.append('applyFill="1"')
        if s.get("border"):
            attrs.append('applyBorder="1"')
        xfs.append(f'<xf numFmtId="0" {" ".join(attrs)}>{align}</xf>')

    return (
        f'{XML_DECL}<styleSheet xmlns="{NS_MAIN}">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
        "</fonts>"
        f'<fills count="{2 + len(fills)}">{fill_xml}</fills>'
        '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right>'
        '<top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>'
        "</borders>"
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="{len(STYLES)}">{"".join(xfs)}</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )


class Sheet:
    def __init__(self, name: str) -> None:
        self.name = name
        self.rows: dict[int, dict[int, dict[str, Any]]] = {}
        self.cols: dict[int, float] = {}
        self.merges: list[str] = []
        self.freeze_rows = 0
        self.freeze_cols = 0
        self.filter_ref: str | None = None
        self.max_row = 0
        self.max_col = 0

    def set_cell(self, row: int, col: int, value: Any, style: str | None = None) -> "Sheet":
        if value is None or value == "":
            return self
        self.rows.setdefault(row, {})[col] = {"value": value, "style": style}
        if row > self.max_row:
            self.max_row = row
        if col > self.max_col:
            self.max_col = col
        return self

    def set_row(self, row: int, values: list[Any], style: str | None = None) -> "Sheet":
        for i, v in enumerate(values, start=1):
            self.set_cell(row, i, v, style)
        return self

    def set_col_width(self, from_col: int, to_col: int, width: float) -> "Sheet":
        for c in range(from_col, to_col + 1):
            self.cols[c] = width
        return self

    def merge(self, from_ref: str, to_ref: str) -> "Sheet":
        self.merges.append(f"{from_ref}:{to_ref}")
        return self

    def auto_filter(self, ref: str) -> "Sheet":
        self.filter_ref = ref
        return self

    def freeze(self, rows: int, cols: int) -> "Sheet":
        self.freeze_rows = rows or 0
        self.freeze_cols = cols or 0
        return self

    def dimension(self) -> str:
        if not self.max_row:
            return "A1"
        return f"A1:{cell_ref(self.max_row, self.max_col)}"

    def to_xml(self) -> str:
        col_xml = ""
        if self.cols:
            col_xml = "<cols>" + "".join(
                f'<col min="{c}" max="{c}" width="{w}" customWidth="1"/>'
                for c, w in sorted(self.cols.items())
            ) + "</cols>"

        sheet_view_xml = '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        if self.freeze_rows or self.freeze_cols:
            top_left = cell_ref(self.freeze_rows + 1, self.freeze_cols + 1)
            if self.freeze_rows and self.freeze_cols:
                active = "bottomRight"
            elif self.freeze_rows:
                active = "bottomLeft"
            else:
                active = "topRight"
            pane = "<pane"
            if self.freeze_cols:
                pane += f' xSplit="{self.freeze_cols}"'
            if self.freeze_rows:
                pane += f' ySplit="{self.freeze_rows}"'
            pane += f' topLeftCell="{top_left}" activePane="{active}" state="frozen"/>'
            sheet_view_xml = (
                '<sheetViews><sheetView workbookViewId="0">'
                + pane
                + f'<selection pane="{active}" activeCell="{top_left}" sqref="{top_left}"/>'
                + "</sheetView></sheetViews>"
            )

        row_xml = []
        for row_num in sorted(self.rows):
            cells = []
            for col, cell in sorted(self.rows[row_num].items()):
                style_idx = STYLE_INDEX.get(cell["style"], 0) if cell["style"] else 0
                s_attr = f' s="{style_idx}"' if style_idx else ""
                v = cell["value"]
                ref = cell_ref(row_num, col)
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                    cells.append(f'<c r="{ref}"{s_attr}><v>{v}</v></c>')
                else:
                    cells.append(
                        f'<c r="{ref}"{s_attr} t="inlineStr"><is><t xml:space="preserve">{esc(v)}</t></is></c>'
                    )
            row_xml.append(f'<row r="{row_num}">{"".join(cells)}</row>')

        merge_xml = ""
        if self.merges:
            merge_xml = (
                f'<mergeCells count="{len(self.merges)}">'
                + "".join(f'<mergeCell ref="{m}"/>' for m in self.merges)
                + "</mergeCells>"
            )

        return (
            f'{XML_DECL}<worksheet xmlns="{NS_MAIN}">'
            f'<dimension ref="{self.dimension()}"/>'
            + sheet_view_xml
            + '<sheetFormatPr defaultRowHeight="14.5"/>'
            + col_xml
            + f'<sheetData>{"".join(row_xml)}</sheetData>'
            + (f'<autoFilter ref="{self.filter_ref}"/>' if self.filter_ref else "")
            + merge_xml
            + "</worksheet>"
        )


class Workbook:
    def __init__(self) -> None:
        self.sheets: list[Sheet] = []

    def add_sheet(self, name: str) -> Sheet:
        safe = re.sub(r"[\\/*?:\[\]]", " ", str(name))[:31]
        ws = Sheet(safe or f"Sheet{len(self.sheets) + 1}")
        self.sheets.append(ws)
        return ws

    def to_bytes(self) -> bytes:
        if not self.sheets:
            raise ValueError("Workbook has no sheets")

        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(len(self.sheets))
        )
        files: list[tuple[str, str]] = [
            (
                "[Content_Types].xml",
                f'{XML_DECL}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                + overrides
                + "</Types>",
            ),
            (
                "_rels/.rels",
                f'{XML_DECL}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>",
            ),
            (
                "xl/workbook.xml",
                f'{XML_DECL}<workbook xmlns="{NS_MAIN}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                "<sheets>"
                + "".join(
                    f'<sheet name="{esc(s.name)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>'
                    for i, s in enumerate(self.sheets)
                )
                + "</sheets></workbook>",
            ),
            (
                "xl/_rels/workbook.xml.rels",
                f'{XML_DECL}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + "".join(
                    f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                    for i in range(len(self.sheets))
                )
                + f'<Relationship Id="rId{len(self.sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                "</Relationships>",
            ),
            ("xl/styles.xml", styles_xml()),
        ]
        for i, s in enumerate(self.sheets):
            files.append((f"xl/worksheets/sheet{i + 1}.xml", s.to_xml()))

        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in files:
                zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(zi, data.encode("utf-8"))
        return buf.getvalue()

    def save(self, path: str) -> None:
        with open(path, "wb") as f:
            f.write(self.to_bytes())
