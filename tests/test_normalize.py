from app.configuration.normalize import compare_snapshots, snapshot_tables, user_role_union


def _snap(components, **tables):
    raw = {}
    if "group" in components:
        raw["group"] = {"groups": tables.get("groups", []), "errors": []}
    if "role_settings" in components:
        raw["role_settings"] = {"roles": tables.get("roles", []), "errors": [], "flag_keys": []}
    if "role_assignment" in components:
        raw["role_assignment"] = {"assignments": tables.get("assignments", []), "errors": []}
    out = snapshot_tables(raw)
    out["captured_components"] = list(components)
    return out


def test_missing_component_is_not_removed():
    prev = _snap(["group"], groups=[{"group_id": "1", "group_name": "A", "static_group": True, "members": []}])
    tgt = _snap(
        ["group", "role_settings"],
        groups=[{"group_id": "1", "group_name": "A", "static_group": True, "members": []}],
        roles=[{"role_id": "r1", "role_name": "HR", "permissions": []}],
    )
    result = compare_snapshots(prev, tgt, ["group", "role_settings"])
    assert any(n["component"] == "role_settings" and n["reason"] == "not_captured" for n in result["not_comparable"])
    assert result["counts"]["removed"] == 0


def test_rename_is_modified_same_id():
    prev = _snap(["group"], groups=[{"group_id": "1", "group_name": "Old", "static_group": True, "members": []}])
    tgt = _snap(["group"], groups=[{"group_id": "1", "group_name": "New", "static_group": True, "members": []}])
    result = compare_snapshots(prev, tgt, ["group"])
    kinds = {r["change_type"] for r in result["rows"]}
    assert "modified" in kinds
    assert "removed" not in kinds
    assert "added" not in kinds


def test_reordered_permissions_unchanged():
    perms_a = [
        {"type": "t", "section": "s", "permission": "p2", "flags": {"view": "X"}},
        {"type": "t", "section": "s", "permission": "p1", "flags": {"view": "X"}},
    ]
    perms_b = list(reversed(perms_a))
    prev = _snap(["role_settings"], roles=[{"role_id": "r1", "role_name": "R", "permissions": perms_a}])
    tgt = _snap(["role_settings"], roles=[{"role_id": "r1", "role_name": "R", "permissions": perms_b}])
    result = compare_snapshots(prev, tgt, ["role_settings"])
    assert result["counts"]["modified"] == 0
    assert result["counts"]["unchanged"] == 1


def test_flag_change_detected():
    prev = _snap(
        ["role_settings"],
        roles=[{
            "role_id": "r1",
            "role_name": "R",
            "permissions": [{"type": "t", "section": "s", "permission": "p", "flags": {"view": "X"}}],
        }],
    )
    tgt = _snap(
        ["role_settings"],
        roles=[{
            "role_id": "r1",
            "role_name": "R",
            "permissions": [{"type": "t", "section": "s", "permission": "p", "flags": {"view": "X", "edit": "X"}}],
        }],
    )
    result = compare_snapshots(prev, tgt, ["role_settings"])
    assert result["counts"]["modified"] >= 1


def test_user_role_union_removed():
    prev = {
        "captured_components": ["role_assignment", "group"],
        "user_roles": [{"user_id": "u1", "role_id": "r1", "via_group_id": "g1"}],
        "assignments": [{"role_id": "r1", "role_name": "Admin"}],
        "role_settings": [],
    }
    tgt = {
        "captured_components": ["role_assignment", "group"],
        "user_roles": [],
        "assignments": [{"role_id": "r1", "role_name": "Admin"}],
        "role_settings": [],
    }
    out = user_role_union(prev, tgt, "u1")
    assert out["roles"][0]["change_type"] == "removed"
