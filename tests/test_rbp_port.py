"""Tests for the RBP workbook pipeline port (xlsx writer, labels, model, sheets)."""

from __future__ import annotations

import gzip
import json
import zipfile
from pathlib import Path

import pytest

from app.configuration.rbp import labels as rbp_labels
from app.configuration.rbp import model as rbp_model
from app.configuration.rbp import sheets as rbp_sheets
from app.configuration.rbp.xlsx import Workbook, cell_ref, col_name, split_ref

FIXTURES = Path(__file__).parent / "fixtures"
GOLDEN_MODEL = FIXTURES / "rbp-golden-model.json.gz"
GOLDEN_XLSX = FIXTURES / "rbp-golden.xlsx"


# ----------------------------------------------------------------- helpers


def test_col_refs():
    assert col_name(1) == "A"
    assert col_name(26) == "Z"
    assert col_name(27) == "AA"
    assert col_name(6452) == "IND"
    assert cell_ref(3, 4) == "D3"
    assert split_ref("AA12") == (12, 27)


def test_xlsx_roundtrip(tmp_path):
    wb = Workbook()
    ws = wb.add_sheet("S1")
    ws.set_cell(1, 1, "title", "title")
    ws.set_cell(2, 1, "h1", "header")
    ws.set_cell(2, 2, "h2", "header")
    ws.merge("A2", "B2")
    ws.set_cell(3, 1, "a & b <c>")
    ws.set_cell(3, 2, 42)
    ws.set_cell(3, 2, "Yes", "yes")
    ws.set_col_width(1, 1, 20)
    ws.freeze(2, 1)
    ws.auto_filter("A2:B3")
    out = tmp_path / "t.xlsx"
    wb.save(str(out))

    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert "[Content_Types].xml" in names
        assert "xl/worksheets/sheet1.xml" in names
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert 't="inlineStr"' in sheet
        assert "a &amp; b &lt;c&gt;" in sheet
        assert '<mergeCell ref="A2:B2"/>' in sheet
        assert 'state="frozen"' in sheet
        assert '<autoFilter ref="A2:B3"/>' in sheet

    openpyxl = pytest.importorskip("openpyxl")
    loaded = openpyxl.load_workbook(str(out), read_only=True)
    ws2 = loaded["S1"]
    rows = list(ws2.iter_rows(min_row=1, max_row=3, values_only=True))
    assert rows[0][0] == "title"
    assert rows[1][0] == "h1" and rows[1][1] == "h2"
    assert rows[2][0] == "a & b <c>"


# ----------------------------------------------------------------- labels


def test_strip_level():
    assert rbp_labels.strip_level("$_personalInfo_read") == ("$_personalInfo", "read")
    assert rbp_labels.strip_level("$_jobInfo_ec_comp_int_write") == ("$_jobInfo_ec_comp_int", "write")
    assert rbp_labels.strip_level("$_x_business_rules_for_ec_imports") == ("$_x", "business_rules_for_ec_imports")
    assert rbp_labels.strip_level("all") == ("all", "")


def test_parse_permission_metadata_minimal():
    xml = """
    <permission-config>
      <category name="cat_one">
        <permissions>
          <permission-item perm-type="T" permission-string-value="$_a_view">
            <message key="K"><content language="en-GB"><![CDATA[View A]]></content></message>
          </permission-item>
          <none-all-other-permission>
            <permission-item perm-type="T" permission-string-value="all">
              <message key="K"><content language="en-GB"><![CDATA[All]]></content></message>
            </permission-item>
            <all-permission></all-permission>
            <message key="G"><content language="en-GB"><![CDATA[Functional Permissions]]></content></message>
          </none-all-other-permission>
          <field-permission>
            <field-id id="jobInfo_x"><message key="F"><content language="en-GB"><![CDATA[Field X]]></content></message></field-id>
            <field-action id="read"><message key="A"><content language="en-GB"><![CDATA[View Current]]></content></message></field-action>
            <permission-item perm-type="DATA_MODEL" permission-string-value="$_jobInfo_x_read">
              <message key="A"><content language="en-GB"><![CDATA[View Current]]></content></message>
            </permission-item>
          </field-permission>
        </permissions>
        <message key="C"><content language="en-GB"><![CDATA[Section One]]></content></message>
      </category>
    </permission-config>
    """
    idx = rbp_labels.parse_permission_metadata(xml)
    a = idx["T|$_a_view"]
    assert a["section"] == "Section One"
    assert a["permission"] == "View A"
    assert a["sub"] == "a_view" or a["sub"] == "a"

    f = idx["DATA_MODEL|$_jobInfo_x_read"]
    assert f["entity"] == "jobInfo"
    assert f["permission"] == "Field X"
    assert f["level"] == "View Current"


# ----------------------------------------------------------------- model


def test_split_permission():
    assert rbp_model.split_permission("$_jobInfo_view_history") == {"base": "$_jobInfo", "level": "View History"}
    assert rbp_model.split_permission("$_jobInfo_ec_comp_int_read") == {
        "base": "$_jobInfo_ec_comp_int",
        "level": "View",
    }
    assert rbp_model.split_permission("$_jobInfo_x_business_rules_for_ec_imports")["level"] == "Business Rules"
    assert rbp_model.split_permission("weird") == {"base": "weird", "level": "Granted"}


def test_parse_pools():
    out = rbp_model.parse_pools(
        ["(Division / First Level Department = Tai Kwun (TAI)) AND (Employee Class = Contractor)", "(X >= 3)"]
    )
    assert out["kinds"].startswith("Division / First Level Department (AND) Employee Class")
    assert "Contractor" in out["values"]
    assert " (OR) " in out["kinds"]
    assert out["values"].endswith("3")


def test_member_cell():
    assert rbp_model.member_cell(["a", "b"]) == "a , b"
    assert "人數過多" in rbp_model.member_cell([str(i) for i in range(201)])


def test_collation_matches_js_locale_compare():
    # punctuation before digits before letters; lowercase before uppercase on ties
    assert rbp_model.collate_sort(["[Cutover] Data Admin", "ALL_Modules"]) == ["[Cutover] Data Admin", "ALL_Modules"]
    assert rbp_model.collate_sort(["b", "A", "a", "B"]) == ["a", "A", "b", "B"]
    assert rbp_model.collate_sort(["x 1", "x_1", "x-1"]) == ["x 1", "x_1", "x-1"]
    assert rbp_model.collate_sort(["Executive Review Export", "Executive Review Edit"]) == [
        "Executive Review Edit",
        "Executive Review Export",
    ]
    # en dash sorts as a hyphen (ICU punctuation bucket), before an opening bracket
    assert rbp_model.collate_sort(
        ["Employee Data Conversion (22)", "Employee Data Conversion \u2013 Terminate"]
    ) == ["Employee Data Conversion \u2013 Terminate", "Employee Data Conversion (22)"]


def test_assemble_model_small():
    raw = {
        "groups": [
            {
                "groupID": 1,
                "groupName": "G1",
                "groupType": "permission",
                "staticGroup": True,
                "userType": "E",
                "activeMembershipCount": 2,
                "totalMemberCount": 2,
            }
        ],
        "groupDefs": {},
        "groupMembers": {"1": [{"userId": "u1", "firstName": "A", "lastName": "B"}]},
        "displayNames": {"u1": "DISP"},
        "roles": [{"roleId": 10, "roleName": "Role A", "roleDesc": "desc", "userType": "E"}],
        "permissionsByRole": {"10": [{"permissionType": "DATA_MODEL", "permissionStringValue": "$_jobInfo_view"}]},
        "rulesByRole": {
            "10": [
                {
                    "ruleId": 5,
                    "status": 1,
                    "accessGroupLevel": 32767,
                    "targetGroupLevel": 0,
                    "excludeSelf": False,
                    "includeSelf": True,
                    "myFilter": "SELF",
                }
            ]
        },
        "groupLinks": {"5": {"accessGroups": [{"groupID": 1, "groupName": "G1"}], "targetGroups": []}},
        "permLabels": {
            "DATA_MODEL|$_jobInfo_view": {
                "section": "Job Information",
                "permission": "Job Information Actions",
                "level": "View",
                "sub": "jobInfo",
                "entity": "jobInfo",
            }
        },
    }
    model = rbp_model.assemble_model(raw)
    assert len(model["groups"]) == 1
    g = model["groups"][0]
    assert g["grantedTarget"] == "Role A"
    assert "Static members (1)" == g["includePoolType"]
    assert model["roles"][0]["groups"][0]["levelsUp"] == "All"
    assert model["roles"][0]["groups"][0]["status"] == "Active"
    cat = model["catalog"][0]
    assert cat["parent"] == "Job Information"
    assert cat["grants"]["Role A"] == {"view": True}


def test_catalog_tie_break_is_deterministic():
    raw = {
        "groups": [],
        "groupDefs": {},
        "groupMembers": {},
        "displayNames": {},
        "roles": [{"roleId": 1, "roleName": "R"}],
        "permissionsByRole": {
            "1": [
                {"permissionType": "T", "permissionStringValue": "$_zeta_all"},
                {"permissionType": "T", "permissionStringValue": "$_alpha_all"},
            ]
        },
        "rulesByRole": {},
        "groupLinks": {},
        "permLabels": {
            "T|$_zeta_all": {"section": "S", "permission": "All", "group": "Zeta", "level": "All", "sub": "zeta"},
            "T|$_alpha_all": {"section": "S", "permission": "All", "group": "Alpha", "level": "All", "sub": "alpha"},
        },
    }
    model = rbp_model.assemble_model(raw)
    assert [e["parent"] for e in model["catalog"]] == ["Alpha", "Zeta"]


# ----------------------------------------------------------------- capture paging


class _FakeResp:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload
        self.text = ""

    def json(self):
        return self._payload


class _FakeSess:
    def __init__(self, payloads):
        self._payloads = list(payloads)
        self.calls = []

    def get(self, url, timeout=0):
        self.calls.append(url)
        return _FakeResp(self._payloads.pop(0))


def test_paged_retries_short_page(monkeypatch):
    """A truncated mid-stream page must be re-requested, not treated as the last page."""
    from app.configuration.rbp import capture

    def page(*ids):
        return {"d": {"results": [{"groupID": i} for i in ids], "__count": 5}}

    monkeypatch.setattr(capture, "PAGE", 2)
    monkeypatch.setattr(capture.time, "sleep", lambda _s: None)
    sess = _FakeSess([page(1, 2), page(3), page(3, 4), page(5)])
    rows = capture._paged(
        sess, "https://example", "DynamicGroupDefinition", select=None, orderby=None, company="c"
    )
    assert [r["groupID"] for r in rows] == [1, 2, 3, 4, 5]
    assert "$inlinecount=allpages" in sess.calls[0]
    # page 2 was short: the same offset is requested again before advancing
    assert sess.calls[1].split("$skip=")[1].startswith("2&")
    assert sess.calls[2].split("$skip=")[1].startswith("2&")
    assert sess.calls[3].split("$skip=")[1].startswith("4&")


# ----------------------------------------------------------------- golden parity


@pytest.mark.skipif(not GOLDEN_MODEL.exists() or not GOLDEN_XLSX.exists(), reason="golden fixture not present")
def test_golden_workbook_parity(tmp_path):
    """Rendering the golden model must reproduce the golden xlsx cell for cell."""
    model = json.loads(gzip.decompress(GOLDEN_MODEL.read_bytes()).decode("utf-8"))
    out = tmp_path / "out.xlsx"
    rbp_sheets.write_workbook(
        str(out), model, version_label="v001", manifest={"locale": "en_GB", "components": []}
    )

    openpyxl = pytest.importorskip("openpyxl")
    want = openpyxl.load_workbook(str(GOLDEN_XLSX), read_only=True, data_only=True)
    got = openpyxl.load_workbook(str(out), read_only=True, data_only=True)

    assert got.sheetnames[:3] == want.sheetnames[:3]
    for name in want.sheetnames[:3]:
        ws_w, ws_g = want[name], got[name]
        assert ws_g.max_row == ws_w.max_row, f"{name}: row count"
        assert ws_g.max_column == ws_w.max_column, f"{name}: column count"
        for r_idx, (row_w, row_g) in enumerate(
            zip(ws_w.iter_rows(values_only=True), ws_g.iter_rows(values_only=True)), start=1
        ):
            for c_idx, (vw, vg) in enumerate(zip(row_w, row_g), start=1):
                assert (vg if vg is not None else "") == (vw if vw is not None else ""), (
                    f"{name}!{col_name(c_idx)}{r_idx}: {vg!r} != {vw!r}"
                )
