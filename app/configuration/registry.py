"""Configuration type / component registry. Permission is the only enabled type."""

from __future__ import annotations

from typing import Any

from app.configuration.settings import OAUTH_LIVE_BLOCKER

SCHEMA_VERSION = "permission.v1"
NORMALIZER_VERSION = "1.0"

PERMISSION_COMPONENTS: dict[str, dict[str, Any]] = {
    "role_settings": {
        "id": "role_settings",
        "label": "Role Settings",
        "description": (
            "Permission role definitions and permission entries "
            "(PermissionRole / RBPRole)."
        ),
        "supported": True,
        "operations": ["generate", "compare"],
    },
    "group": {
        "id": "group",
        "label": "Group",
        "description": (
            "Permission group definitions, criteria pools, and resolved membership "
            "(DynamicGroup / getExpandedDynamicGroupById / getUsersByDynamicGroup)."
        ),
        "supported": True,
        "operations": ["generate", "compare", "cleanup"],
    },
    "role_assignment": {
        "id": "role_assignment",
        "label": "Role Assignment",
        "description": (
            "Grant/target relationships (RBPRule + accessGroups/targetGroups). "
            "User-role membership is derived from assigned groups at capture time; "
            "it is not effective permission."
        ),
        "supported": True,
        "operations": ["generate", "compare"],
        "coverage_note": (
            "Assignment names are not exposed by SuccessFactors OData. "
            "Rows are keyed by ruleId. User-role coverage depends on captured "
            "group membership for groups referenced by assignments."
        ),
    },
}

CLEANUP_OBJECT_TYPES: dict[str, dict[str, Any]] = {
    "permission_group": {
        "id": "permission_group",
        "label": "Permission Group",
        "supported_scan": True,
        "supported_delete": True,  # gated by write flag + live revalidation
        "supported_restore": True,
        "empty_groups_eligible": False,
        "dynamic_groups_eligible": False,
    },
    "permission_role": {
        "id": "permission_role",
        "label": "Permission Role",
        "supported_scan": True,
        "supported_delete": True,  # gated by write flag
        "supported_restore": False,
        "inactive_definition": (
            "SuccessFactors OData has no role status field. Inactive is derived: "
            "the role has zero assignments with RBPRule.status active (1). "
            "This is not 'zero active users'."
        ),
    },
}


def permission_type_descriptor(*, oauth_scheduling: bool, cleanup_writes: bool) -> dict[str, Any]:
    return {
        "id": "permission",
        "label": "Permission",
        "available": True,
        "schema_version": SCHEMA_VERSION,
        "components": list(PERMISSION_COMPONENTS.values()),
        "operations": {
            "generate_run_now": oauth_scheduling,
            "generate_schedule": oauth_scheduling,
            "compare": True,
            "user_compare": True,
            "cleanup_scan": True,
            "cleanup_delete": cleanup_writes,
            "cleanup_restore": cleanup_writes,
        },
        "scheduling_blocker": None if oauth_scheduling else OAUTH_LIVE_BLOCKER,
        "cleanup_write_blocker": None
        if cleanup_writes
        else (
            "Production write flag SFADMIN_CLEANUP_WRITES is off. Scan and "
            "history are available; delete/restore are disabled until approved."
        ),
        "cleanup_object_types": list(CLEANUP_OBJECT_TYPES.values()),
    }


def types_payload(*, oauth_scheduling: bool, cleanup_writes: bool) -> dict[str, Any]:
    return {
        "types": [
            permission_type_descriptor(
                oauth_scheduling=oauth_scheduling, cleanup_writes=cleanup_writes
            ),
            {
                "id": "ec",
                "label": "Employee Central",
                "available": False,
                "coming_soon": True,
                "components": [],
                "operations": {},
            },
        ]
    }


def validate_components(config_type: str, components: list[str]) -> list[str]:
    if config_type != "permission":
        raise ValueError("Only Permission is available in this release")
    known = set(PERMISSION_COMPONENTS)
    ordered = []
    for c in components:
        if c not in known:
            raise ValueError(f"Unknown component: {c}")
        if c not in ordered:
            ordered.append(c)
    if not ordered:
        raise ValueError("Select at least one component")
    unsupported = [c for c in ordered if not PERMISSION_COMPONENTS[c]["supported"]]
    if unsupported:
        raise ValueError(f"Unsupported components: {', '.join(unsupported)}")
    return ordered
