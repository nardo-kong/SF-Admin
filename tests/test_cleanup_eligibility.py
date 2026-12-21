from app.configuration.cleanup import evaluate_group_candidate, evaluate_role_candidate, referenced_group_ids


def test_empty_and_dynamic_excluded():
    empty = evaluate_group_candidate(
        {"group_id": "1", "group_name": "E", "static_group": True, "members": [], "coverage": "complete"},
        referenced_group_ids=set(),
    )
    assert empty["eligible"] is False
    assert "empty_group" in empty["reasons"]

    dyn = evaluate_group_candidate(
        {
            "group_id": "2",
            "group_name": "D",
            "static_group": False,
            "coverage": "complete",
            "members": [{"user_id": "u", "status": "f"}],
        },
        referenced_group_ids=set(),
    )
    assert dyn["eligible"] is False
    assert "dynamic_group" in dyn["reasons"]


def test_active_member_and_role_ref_excluded():
    g = {
        "group_id": "9",
        "group_name": "G",
        "static_group": True,
        "coverage": "complete",
        "members": [{"user_id": "u1", "status": "t"}, {"user_id": "u2", "status": "f"}],
    }
    rec = evaluate_group_candidate(g, referenced_group_ids=set())
    assert rec["eligible"] is False
    assert "active_member" in rec["reasons"]

    rec2 = evaluate_group_candidate(
        {
            "group_id": "9",
            "group_name": "G",
            "static_group": True,
            "coverage": "complete",
            "members": [{"user_id": "u2", "status": "f"}],
        },
        referenced_group_ids={"9"},
    )
    assert rec2["eligible"] is False
    assert "role_reference" in rec2["reasons"]


def test_all_inactive_static_unreferenced_eligible():
    rec = evaluate_group_candidate(
        {
            "group_id": "3",
            "group_name": "Idle",
            "static_group": True,
            "coverage": "complete",
            "members": [{"user_id": "u2", "status": "Inactive"}],
        },
        referenced_group_ids=set(),
    )
    assert rec["eligible"] is True


def test_unknown_membership_excluded():
    rec = evaluate_group_candidate(
        {
            "group_id": "4",
            "group_name": "U",
            "static_group": True,
            "coverage": "complete",
            "members": [{"user_id": "u2"}],
        },
        referenced_group_ids=set(),
    )
    assert rec["eligible"] is False
    assert "unknown_membership" in rec["reasons"]


def test_role_inactive_derived_from_assignments():
    active = evaluate_role_candidate(
        "r1",
        "HR",
        [{"role_id": "r1", "rule_id": "x", "status": "Active"}],
    )
    assert active["eligible"] is False
    idle = evaluate_role_candidate(
        "r1",
        "HR",
        [{"role_id": "r1", "rule_id": "x", "status": "Inactive"}],
    )
    assert idle["eligible"] is True


def test_referenced_ids_from_assignments():
    refs = referenced_group_ids(
        [
            {
                "access_groups": [{"group_id": "1"}],
                "target_groups": [{"group_id": "2"}],
            }
        ]
    )
    assert refs == {"1", "2"}
