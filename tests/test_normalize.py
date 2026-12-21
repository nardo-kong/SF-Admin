from app.configuration.normalize import compare_snapshots, snapshot_tables, user_role_union


def _snap(components, *, groups=None, roles=None, catalog=None, raw_extra=None):
    """Build a snapshot from captured raw data in the RBP model shape."""
    raw = {
        "groups": groups or [],
        "roles": roles or [],
        "permissionsByRole": {},
        "rulesByRole": {},
        "groupLinks": {},
        "groupDefs": {},
        "groupMembers": {},
        "displayNames": {},
        "permLabels": {},
    }
    if raw_extra:
        raw.update(raw_extra)
    out = snapshot_tables(raw)
    if catalog is not None:
        out["catalog"] = catalog
    else:
        out["catalog"] = []
    out["captured_components"] = list(components)
    return out


def _group(gid: str, name: str, **extra):
    g = {
        "groupID": gid,
        "groupName": name,
        "groupType": "permission",
        "staticGroup": False,
        "userType": "E",
    }
    g.update(extra)
    return g


def test_missing_component_is_not_comparable():
    prev = _snap(["group"], groups=[_group("1", "A")])
    tgt = _snap(["group", "role_settings"], groups=[_group("1", "A")])
    result = compare_snapshots(prev, tgt, ["group", "role_settings"])
    assert any(n["component"] == "role_settings" and n["reason"] == "not_captured" for n in result["not_comparable"])
    assert result["counts"]["removed"] == 0


def test_rename_is_modified_same_id():
    prev = _snap(["group"], groups=[_group("1", "Old")])
    tgt = _snap(["group"], groups=[_group("1", "New")])
    result = compare_snapshots(prev, tgt, ["group"])
    kinds = {r["change_type"] for r in result["rows"]}
    assert "modified" in kinds
    assert "removed" not in kinds
    assert "added" not in kinds


def test_legacy_snapshot_not_comparable():
    prev = {"captured_components": ["group"], "groups": [{"group_id": "1", "group_name": "A"}]}
    tgt = _snap(["group"], groups=[_group("1", "A")])
    result = compare_snapshots(prev, tgt, ["group"])
    assert any(n["reason"] == "legacy_schema" for n in result["not_comparable"])


def test_permission_grant_change_detected():
    cat_a = [
        {
            "key": "T|$_p",
            "type": "User Permissions",
            "section": "S",
            "permission": "P",
            "sub": "p",
            "parent": "",
            "grants": {"R": {"view": True}},
        }
    ]
    cat_b = [
        {
            "key": "T|$_p",
            "type": "User Permissions",
            "section": "S",
            "permission": "P",
            "sub": "p",
            "parent": "",
            "grants": {"R": {"view": True, "Edit or Edit/Insert": True}},
        }
    ]
    prev = _snap(["role_settings"], catalog=cat_a)
    tgt = _snap(["role_settings"], catalog=cat_b)
    result = compare_snapshots(prev, tgt, ["role_settings"])
    assert result["counts"]["modified"] >= 1
    assert any(r["field"] == "grants" for r in result["rows"])


def test_unchanged_catalog_counts_unchanged():
    cat = [
        {
            "key": "T|$_p",
            "type": "User Permissions",
            "section": "S",
            "permission": "P",
            "sub": "p",
            "parent": "",
            "grants": {"R": {"view": True}, "Other": {"Delete": True}},
        }
    ]
    prev = _snap(["role_settings"], catalog=cat)
    tgt = _snap(["role_settings"], catalog=cat)
    result = compare_snapshots(prev, tgt, ["role_settings"])
    assert result["counts"]["modified"] == 0
    assert result["counts"]["unchanged"] == 1


def test_user_role_union_removed():
    prev = {
        "captured_components": ["role_assignment", "group"],
        "user_roles": [{"user_id": "u1", "role_id": "r1", "via_group_id": "g1"}],
        "roles": [{"roleId": "r1", "roleName": "Admin"}],
    }
    tgt = {
        "captured_components": ["role_assignment", "group"],
        "user_roles": [],
        "roles": [{"roleId": "r1", "roleName": "Admin"}],
    }
    out = user_role_union(prev, tgt, "u1")
    assert out["roles"][0]["change_type"] == "removed"
