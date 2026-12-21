from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from app.configuration.db import init_db
from app.configuration.paths_util import publish_dir
from app.configuration.repository import insert_version
from app.configuration.tenant import tenant_key
from app.sf_session import SFCredentials


API_HOST = "https://api.example.com"
COMPANY = "ACME"
TENANT = tenant_key(API_HOST, COMPANY)


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    from app.main import app
    from app.configuration import router as cfg_router

    creds = SFCredentials(
        api_host=API_HOST,
        company_id=COMPANY,
        username="tester",
        password="secret",
        created_at=0,
    )
    app.dependency_overrides[cfg_router.get_creds] = lambda: creds
    monkeypatch.setattr("app.configuration.router.oauth_scheduling_available", lambda: False)
    monkeypatch.setattr("app.configuration.settings.oauth_scheduling_available", lambda: False)
    monkeypatch.setattr("app.sf_oauth.is_enabled", lambda: False)
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _write_version(vid: str, seq: int, components: list[str], tables: dict) -> None:
    init_db()
    dest = publish_dir(TENANT, vid)
    os.makedirs(dest, exist_ok=True)
    snap = {**tables, "captured_components": components}
    with open(os.path.join(dest, "snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f)
    insert_version(
        {
            "id": vid,
            "tenant_key": TENANT,
            "config_type": "permission",
            "sequence": seq,
            "components": json.dumps(components),
            "schema_version": "permission.v1",
            "capture_started_at": "2026-01-01T00:00:00Z",
            "capture_finished_at": "2026-01-01T00:01:00Z",
            "created_by": "tester",
            "job_id": f"job_{seq}",
            "manifest": "{}",
            "artifact_refs": json.dumps({"snapshot": "snapshot.json", "xlsx": "permission.xlsx"}),
            "checksum": "x",
            "status": "ready",
        }
    )


def test_types_registry(client: TestClient):
    r = client.get("/api/configurations/types")
    assert r.status_code == 200
    types = {t["id"]: t for t in r.json()["types"]}
    assert types["permission"]["available"] is True
    assert types["ec"]["coming_soon"] is True
    assert types["permission"]["operations"]["generate_run_now"] is False
    assert types["permission"]["operations"]["generate_schedule"] is False
    assert types["permission"]["operations"]["cleanup_delete"] is False


def test_job_rejects_empty_components(client: TestClient):
    r = client.post("/api/configurations/jobs", json={"config_type": "permission", "components": []})
    assert r.status_code == 422


def test_job_blocked_without_oauth(client: TestClient):
    r = client.post(
        "/api/configurations/jobs",
        json={"config_type": "permission", "components": ["group"]},
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "oauth_unavailable"


def test_job_queued_with_oauth_mode(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app.configuration import repository as repo

    monkeypatch.setattr("app.configuration.router.oauth_scheduling_available", lambda: True)
    r = client.post(
        "/api/configurations/jobs",
        json={"config_type": "permission", "components": ["group"]},
    )
    assert r.status_code == 202
    job = repo.get_job(r.json()["id"])
    assert job is not None
    assert job["credential_mode"] == "oauth"
    assert job["trigger"] == "run_now"


def test_schedule_preview(client: TestClient):
    r = client.post(
        "/api/configurations/schedules/preview",
        json={
            "mode": "recurring",
            "timezone": "UTC",
            "recurrence": {"frequency": "daily", "time": "02:00"},
        },
    )
    assert r.status_code == 200
    assert r.json()["next_run_at"]


def test_job_rejects_ec(client: TestClient):
    r = client.post("/api/configurations/jobs", json={"config_type": "ec", "components": ["group"]})
    assert r.status_code == 422


def test_schedule_blocked_without_oauth(client: TestClient):
    r = client.post(
        "/api/configurations/schedules",
        json={
            "name": "nightly",
            "mode": "recurring",
            "timezone": "Asia/Hong_Kong",
            "recurrence": {"frequency": "daily", "time": "02:00"},
            "components": ["group"],
        },
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "scheduling_unavailable"


def test_comparison_same_version_rejected(client: TestClient):
    _write_version(
        "v001_aaaa",
        1,
        ["group"],
        {"groups": [{"group_id": "1", "group_name": "A", "static_group": True, "members": []}]},
    )
    r = client.post(
        "/api/configurations/comparisons",
        json={"base_version_id": "v001_aaaa", "target_version_id": "v001_aaaa", "components": ["group"]},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "same_version"


def test_comparison_missing_scope_not_removed(client: TestClient):
    _write_version(
        "v001_bbbb",
        1,
        ["group"],
        {"groups": [{"group_id": "1", "group_name": "A", "static_group": True, "members": []}]},
    )
    _write_version(
        "v002_cccc",
        2,
        ["group", "role_settings"],
        {
            "groups": [{"group_id": "1", "group_name": "A", "static_group": True, "members": []}],
            "role_settings": [{"role_id": "r1", "role_name": "HR", "permissions": []}],
        },
    )
    r = client.post(
        "/api/configurations/comparisons",
        json={
            "base_version_id": "v001_bbbb",
            "target_version_id": "v002_cccc",
            "components": ["group", "role_settings"],
        },
    )
    assert r.status_code == 200, r.text
    summary = r.json()["summary"]
    assert any(n["component"] == "role_settings" for n in summary["not_comparable"])
    assert summary["counts"]["removed"] == 0


def test_comparison_cross_tenant_denied(client: TestClient):
    other = tenant_key("https://other.example.com", "OTHER")
    init_db()
    dest = publish_dir(other, "v009_zzzz")
    os.makedirs(dest, exist_ok=True)
    with open(os.path.join(dest, "snapshot.json"), "w", encoding="utf-8") as f:
        json.dump({"captured_components": ["group"], "groups": []}, f)
    insert_version(
        {
            "id": "v009_zzzz",
            "tenant_key": other,
            "config_type": "permission",
            "sequence": 9,
            "components": json.dumps(["group"]),
            "schema_version": "permission.v1",
            "capture_started_at": "2026-01-01T00:00:00Z",
            "capture_finished_at": "2026-01-01T00:01:00Z",
            "created_by": "x",
            "job_id": "job_x",
            "manifest": "{}",
            "artifact_refs": json.dumps({"snapshot": "snapshot.json"}),
            "checksum": "x",
            "status": "ready",
        }
    )
    _write_version("v001_dddd", 1, ["group"], {"groups": []})
    r = client.post(
        "/api/configurations/comparisons",
        json={"base_version_id": "v001_dddd", "target_version_id": "v009_zzzz", "components": ["group"]},
    )
    assert r.status_code == 403


def test_user_compare_requires_historical_assignment(client: TestClient):
    _write_version("v001_eeee", 1, ["group"], {"groups": [], "users": [], "user_roles": []})
    _write_version("v002_ffff", 2, ["group"], {"groups": [], "users": [], "user_roles": []})
    r = client.get(
        "/api/configurations/comparison-user-roles",
        params={"base_version_id": "v001_eeee", "target_version_id": "v002_ffff", "user_id": "u1"},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "not_comparable"


def test_cleanup_writes_blocked(client: TestClient):
    r = client.post(
        "/api/configurations/cleanup/deletions",
        json={"scan_id": "scan_nope", "object_ids": ["1"], "confirmation": "DELETE"},
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "writes_disabled"


def test_legacy_auth_me_still_present(client: TestClient):
    r = client.get("/api/auth/me")
    assert r.status_code == 200
    assert "authenticated" in r.json()


def test_workbook_browse_sheets(client: TestClient):
    _write_version(
        "v010_book",
        10,
        ["group", "role_settings", "role_assignment"],
        {
            "groups": [
                {
                    "groupId": "g1",
                    "groupName": "HR",
                    "staticGroup": True,
                    "userType": "Employee",
                    "includePoolType": "Static members (1)",
                    "includePoolValue": "Alice",
                    "excludePoolType": "",
                    "excludePoolValue": "",
                    "memberCount": 1,
                    "resolvedMembers": [],
                    "resolvedCount": 0,
                    "grantedTarget": "Admin: #rule1",
                }
            ],
            "roles": [
                {
                    "roleId": "r1",
                    "roleName": "Admin",
                    "roleDesc": "",
                    "userType": "E",
                    "permissionCount": 1,
                    "groups": [
                        {
                            "ruleId": "rule1",
                            "status": "Active",
                            "groupName": "HR",
                            "levelsUp": "All",
                            "targetPopulationOf": "",
                            "relationRole": "",
                            "excludeSelf": "No",
                            "includeSelf": "",
                            "levelsDown": "0",
                            "myFilter": "",
                        }
                    ],
                }
            ],
            "catalog": [
                {
                    "key": "T|$_login",
                    "type": "User Permissions",
                    "section": "General",
                    "permission": "Login",
                    "sub": "login",
                    "parent": "",
                    "child": "",
                    "filter": "",
                    "labelled": True,
                    "grants": {"Admin": {"view": True}},
                }
            ],
        },
    )
    cat = client.get("/api/configurations/versions/v010_book/workbook")
    assert cat.status_code == 200
    ids = [s["id"] for s in cat.json()["sheets"]]
    assert ids == ["metadata", "role", "group", "settings"]

    role = client.get("/api/configurations/versions/v010_book/workbook/role")
    assert role.status_code == 200
    body = role.json()
    assert body["row_count"] == 1
    assert body["rows"][0]["c1"] == "Admin: #rule1"
    assert body["rows"][0]["c2"] == "Active"

    group = client.get("/api/configurations/versions/v010_book/workbook/group").json()
    assert group["rows"][0]["c1"] == "HR"
    assert group["rows"][0]["c4"] == "Static"

    settings = client.get("/api/configurations/versions/v010_book/workbook/settings").json()
    assert settings["rows"][0]["c3"] == "Login"

    meta = client.get("/api/configurations/versions/v010_book/workbook/metadata").json()
    assert meta["rows"][0]["c1"] == "Version"

    missing = client.get("/api/configurations/versions/v010_book/workbook/nope")
    assert missing.status_code == 404


def test_workbook_legacy_snapshot_only_metadata(client: TestClient):
    # A pre-RBP-model snapshot (no catalog/roles) keeps only the Metadata sheet.
    _write_version("v011_group_only", 11, ["group"], {"groups": []})
    cat = client.get("/api/configurations/versions/v011_group_only/workbook")
    ids = [s["id"] for s in cat.json()["sheets"]]
    assert ids == ["metadata"]
    r = client.get("/api/configurations/versions/v011_group_only/workbook/role")
    assert r.status_code == 404
    m = client.get("/api/configurations/versions/v011_group_only/workbook/metadata")
    assert m.status_code == 200
    assert any(row["c1"] == "Legacy snapshot" for row in m.json()["rows"])
