"""Normalize snapshots and compute deterministic diffs on stable IDs.

The snapshot is the RBP workbook model: ``groups`` / ``roles`` / ``catalog`` built
from the captured raw payload by :mod:`app.configuration.rbp.model`, plus a
user-role index derived from the captured group membership.
"""

from __future__ import annotations

from typing import Any

from app.configuration.registry import NORMALIZER_VERSION, SCHEMA_VERSION
from app.configuration.rbp.model import assemble_model


def _sorted_unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for v in values:
        s = str(v)
        if s not in seen:
            seen.add(s)
            out.append(s)
    out.sort()
    return out


def build_user_index(raw: dict[str, Any]) -> dict[str, Any]:
    """User → group and user → role index from the captured group membership."""
    users: dict[str, dict[str, Any]] = {}
    display = raw.get("displayNames") or {}
    members_by_group = raw.get("groupMembers") or {}

    for gid, members in members_by_group.items():
        for m in members or []:
            uid = str(m.get("userId") or "").strip()
            if not uid:
                continue
            name = " ".join(
                p for p in (m.get("firstName"), m.get("middleName"), m.get("lastName")) if p
            ).strip()
            rec = users.setdefault(
                uid,
                {
                    "user_id": uid,
                    "user_name": str(m.get("userName") or ""),
                    "display_name": name,
                    "display": display.get(uid, ""),
                    "group_ids": [],
                },
            )
            rec["group_ids"].append(str(gid))
            if m.get("userName") and not rec.get("user_name"):
                rec["user_name"] = str(m.get("userName"))
    for rec in users.values():
        rec["group_ids"] = _sorted_unique(rec["group_ids"])

    group_members: dict[str, list[str]] = {
        str(gid): [str(m.get("userId")) for m in (rows or []) if m.get("userId")]
        for gid, rows in members_by_group.items()
    }

    user_roles: list[dict[str, Any]] = []
    missing_groups: set[str] = set()
    for role in raw.get("roles") or []:
        role_id = str(role.get("roleId") or "")
        rules = (raw.get("rulesByRole") or {}).get(role_id) or []
        for rule in rules:
            if rule.get("status") in (0, "0", False):
                continue
            links = (raw.get("groupLinks") or {}).get(str(rule.get("ruleId"))) or {}
            for ag in links.get("accessGroups") or []:
                gid = str(ag.get("groupID") or ag.get("groupId") or "")
                members = group_members.get(gid)
                if members is None:
                    missing_groups.add(gid)
                    continue
                for uid in members:
                    user_roles.append(
                        {
                            "user_id": uid,
                            "role_id": role_id,
                            "role_name": role.get("roleName"),
                            "via_group_id": gid,
                            "via_group_name": ag.get("groupName"),
                            "rule_id": str(rule.get("ruleId")),
                        }
                    )

    return {
        "users": sorted(users.values(), key=lambda u: u["user_id"]),
        "user_roles": user_roles,
        "coverage": "partial" if missing_groups else "group_membership_at_capture",
        "limitation": (
            "User-role rows are grants via permission groups captured in this snapshot "
            "(static / no-definition / user-pool groups). Dynamic criteria groups are not "
            "expanded into members at capture time. They are not effective permissions."
        ),
        "missing_groups": sorted(missing_groups),
    }


def snapshot_tables(components: dict[str, Any]) -> dict[str, Any]:
    model = assemble_model(components)
    notes: list[str] = list(components.get("notes") or [])
    user_index = (
        build_user_index(components)
        if components.get("groupMembers")
        else {
            "users": [],
            "user_roles": [],
            "coverage": "none",
            "limitation": "No group membership was captured; user index is empty.",
            "missing_groups": [],
        }
    )
    summary = {
        "host": components.get("host"),
        "companyId": components.get("company"),
        "locale": components.get("locale") or "en_GB",
        "groups": len(model["groups"]),
        "roles": len(model["roles"]),
        "catalogRows": len(model["catalog"]),
        "labelledRows": model["coverage"]["labelledKeys"],
        "warnings": notes,
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "normalizer_version": NORMALIZER_VERSION,
        "groups": model["groups"],
        "roles": model["roles"],
        "catalog": model["catalog"],
        "coverage": model["coverage"],
        "summary": summary,
        "users": user_index["users"],
        "user_roles": user_index["user_roles"],
        "user_coverage": user_index["coverage"],
        "user_coverage_limitation": user_index["limitation"],
        "component_errors": {},
    }


def _canon(value: Any) -> Any:
    if value is True:
        return True
    if value is False:
        return False
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        items = [_canon(x) for x in value]
        try:
            return sorted(items, key=lambda x: str(x))
        except TypeError:
            return items
    if isinstance(value, dict):
        return {k: _canon(value[k]) for k in sorted(value)}
    return str(value)


def _eq(a: Any, b: Any) -> bool:
    return _canon(a) == _canon(b)


def diff_maps(
    previous: dict[str, dict[str, Any]],
    target: dict[str, dict[str, Any]],
    *,
    name_field: str,
    compare_fields: list[str],
    component: str,
    object_kind: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    keys = set(previous) | set(target)
    for key in sorted(keys, key=str):
        p = previous.get(key)
        t = target.get(key)
        if p is None and t is not None:
            rows.append(
                {
                    "component": component,
                    "object_kind": object_kind,
                    "object_id": key,
                    "object_name": t.get(name_field) or key,
                    "field": "*",
                    "previous": None,
                    "target": _canon(t),
                    "change_type": "added",
                }
            )
            continue
        if t is None and p is not None:
            rows.append(
                {
                    "component": component,
                    "object_kind": object_kind,
                    "object_id": key,
                    "object_name": p.get(name_field) or key,
                    "field": "*",
                    "previous": _canon(p),
                    "target": None,
                    "change_type": "removed",
                }
            )
            continue
        assert p is not None and t is not None
        renamed = p.get(name_field) != t.get(name_field)
        field_changes = []
        for field in compare_fields:
            if field == name_field:
                continue
            if field == "grants" and isinstance(p.get(field), dict) and isinstance(t.get(field), dict):
                nested = _diff_grant_map(
                    p.get(field) or {},
                    t.get(field) or {},
                    component=component,
                    object_kind=object_kind,
                    object_id=key,
                    object_name=t.get(name_field) or key,
                )
                if nested:
                    field_changes.append(field)
                    rows.extend(nested)
                continue
            if not _eq(p.get(field), t.get(field)):
                field_changes.append(field)
                rows.append(
                    {
                        "component": component,
                        "object_kind": object_kind,
                        "object_id": key,
                        "object_name": t.get(name_field) or key,
                        "field": field,
                        "previous": _canon(p.get(field)),
                        "target": _canon(t.get(field)),
                        "change_type": "modified",
                    }
                )
        if renamed:
            rows.append(
                {
                    "component": component,
                    "object_kind": object_kind,
                    "object_id": key,
                    "object_name": t.get(name_field) or key,
                    "field": name_field,
                    "previous": p.get(name_field),
                    "target": t.get(name_field),
                    "change_type": "modified",
                }
            )
        if not renamed and not field_changes:
            rows.append(
                {
                    "component": component,
                    "object_kind": object_kind,
                    "object_id": key,
                    "object_name": t.get(name_field) or key,
                    "field": "*",
                    "previous": None,
                    "target": None,
                    "change_type": "unchanged",
                }
            )
    return rows


def _diff_grant_map(
    previous: dict[str, Any],
    target: dict[str, Any],
    *,
    component: str,
    object_kind: str,
    object_id: str,
    object_name: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for role in sorted(set(previous) | set(target), key=str):
        pv = previous.get(role)
        tv = target.get(role)
        if _eq(pv, tv):
            continue
        if pv is None:
            change = "added"
        elif tv is None:
            change = "removed"
        else:
            change = "modified"
        rows.append(
            {
                "component": component,
                "object_kind": object_kind,
                "object_id": object_id,
                "object_name": object_name,
                "field": role,
                "previous": None if pv is None else _canon(pv),
                "target": None if tv is None else _canon(tv),
                "change_type": change,
            }
        )
    return rows


def _is_model_snapshot(snap: dict[str, Any]) -> bool:
    return "catalog" in snap and "roles" in snap


def _catalog_norm(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": entry.get("type"),
        "section": entry.get("section"),
        "permission": entry.get("permission"),
        "sub": entry.get("sub"),
        "parent": entry.get("parent"),
        "grants": entry.get("grants") or {},
    }


def _compact_flags(flags: Any) -> dict[str, Any]:
    if not isinstance(flags, dict):
        return {}
    return {str(k): v for k, v in flags.items() if v not in (None, "")}


def _permission_maps(snap: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    catalog = snap.get("catalog")
    if isinstance(catalog, list) and catalog:
        return {str(e.get("key")): _catalog_norm(e) for e in catalog}
    roles = snap.get("role_settings")
    if not isinstance(roles, list) or not roles:
        return None
    out: dict[str, dict[str, Any]] = {}
    for role in roles:
        role_name = str(role.get("role_name") or role.get("role_id") or "")
        for perm in role.get("permissions") or []:
            key = f"{perm.get('type')}|{perm.get('section')}|{perm.get('permission')}"
            entry = out.get(key)
            if entry is None:
                entry = {
                    "type": perm.get("type"),
                    "section": perm.get("section"),
                    "permission": perm.get("permission"),
                    "sub": perm.get("section"),
                    "parent": "",
                    "grants": {},
                }
                out[key] = entry
            compact = _compact_flags(perm.get("flags"))
            if compact:
                entry["grants"][role_name] = compact
    return out


def _group_norm(g: dict[str, Any]) -> dict[str, Any]:
    return {
        "groupName": g.get("groupName"),
        "grantedTarget": g.get("grantedTarget"),
        "userType": g.get("userType"),
        "staticGroup": g.get("staticGroup"),
        "includePoolType": g.get("includePoolType"),
        "includePoolValue": g.get("includePoolValue"),
        "excludePoolType": g.get("excludePoolType"),
        "excludePoolValue": g.get("excludePoolValue"),
        "memberCount": g.get("memberCount"),
    }


def _assignments(snap: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for role in snap.get("roles") or []:
        for grant in role.get("groups") or []:
            key = f"{role.get('roleId')}#{grant.get('ruleId')}"
            out[key] = {
                "role_name": f"{role.get('roleName')}: #{grant.get('ruleId')}",
                "status": grant.get("status"),
                "groupName": grant.get("groupName"),
                "levelsUp": grant.get("levelsUp"),
                "levelsDown": grant.get("levelsDown"),
                "targetPopulationOf": grant.get("targetPopulationOf"),
                "relationRole": grant.get("relationRole"),
                "includeSelf": grant.get("includeSelf"),
                "excludeSelf": grant.get("excludeSelf"),
                "myFilter": grant.get("myFilter"),
            }
    return out


def compare_snapshots(
    previous: dict[str, Any],
    target: dict[str, Any],
    components: list[str],
) -> dict[str, Any]:
    prev_set = set(previous.get("captured_components") or [])
    tgt_set = set(target.get("captured_components") or [])
    rows: list[dict[str, Any]] = []
    not_comparable: list[dict[str, str]] = []

    if "role_settings" in components:
        if "role_settings" not in prev_set or "role_settings" not in tgt_set:
            not_comparable.append({"component": "role_settings", "reason": "not_captured"})
        else:
            p_map = _permission_maps(previous)
            t_map = _permission_maps(target)
            if p_map is None or t_map is None:
                not_comparable.append({"component": "role_settings", "reason": "legacy_schema"})
            else:
                rows.extend(
                    diff_maps(
                        p_map,
                        t_map,
                        name_field="permission",
                        compare_fields=["type", "section", "permission", "sub", "parent", "grants"],
                        component="role_settings",
                        object_kind="permission",
                    )
                )

    if "group" in components:
        if "group" not in prev_set or "group" not in tgt_set:
            not_comparable.append({"component": "group", "reason": "not_captured"})
        elif not _is_model_snapshot(previous) or not _is_model_snapshot(target):
            not_comparable.append({"component": "group", "reason": "legacy_schema"})
        else:
            p_g = {str(g.get("groupId")): _group_norm(g) for g in previous.get("groups") or []}
            t_g = {str(g.get("groupId")): _group_norm(g) for g in target.get("groups") or []}
            rows.extend(
                diff_maps(
                    p_g,
                    t_g,
                    name_field="groupName",
                    compare_fields=[
                        "grantedTarget", "userType", "staticGroup",
                        "includePoolType", "includePoolValue",
                        "excludePoolType", "excludePoolValue", "memberCount",
                    ],
                    component="group",
                    object_kind="group",
                )
            )

    if "role_assignment" in components:
        if "role_assignment" not in prev_set or "role_assignment" not in tgt_set:
            not_comparable.append({"component": "role_assignment", "reason": "not_captured"})
        elif not _is_model_snapshot(previous) or not _is_model_snapshot(target):
            not_comparable.append({"component": "role_assignment", "reason": "legacy_schema"})
        else:
            rows.extend(
                diff_maps(
                    _assignments(previous),
                    _assignments(target),
                    name_field="role_name",
                    compare_fields=[
                        "status", "groupName", "levelsUp", "levelsDown", "targetPopulationOf",
                        "relationRole", "includeSelf", "excludeSelf", "myFilter",
                    ],
                    component="role_assignment",
                    object_kind="assignment",
                )
            )

    counts = {"added": 0, "removed": 0, "modified": 0, "unchanged": 0}
    for row in rows:
        counts[row["change_type"]] = counts.get(row["change_type"], 0) + 1

    return {
        "rows": rows,
        "counts": counts,
        "count_unit": "changed entries (object/field)",
        "not_comparable": not_comparable,
    }


def user_role_union(
    previous: dict[str, Any],
    target: dict[str, Any],
    user_id: str,
) -> dict[str, Any]:
    def roles_for(snap: dict[str, Any]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for rel in snap.get("user_roles") or []:
            if str(rel.get("user_id")) != user_id:
                continue
            out.setdefault(str(rel.get("role_id")), set()).add(str(rel.get("via_group_id") or ""))
        return out

    p = roles_for(previous)
    t = roles_for(target)
    names: dict[str, str] = {}
    for r in (previous.get("roles") or []) + (target.get("roles") or []):
        names[str(r.get("roleId"))] = str(r.get("roleName") or names.get(str(r.get("roleId")) or ""))
    for a in (previous.get("assignments") or []) + (target.get("assignments") or []):
        names[str(a.get("role_id"))] = str(a.get("role_name") or names.get(str(a.get("role_id")) or ""))
    for r in (previous.get("role_settings") or []) + (target.get("role_settings") or []):
        names[str(r.get("role_id"))] = str(r.get("role_name") or names.get(str(r.get("role_id")) or ""))

    union = sorted(set(p) | set(t))
    rows = []
    for rid in union:
        if rid in p and rid not in t:
            change = "removed"
        elif rid in t and rid not in p:
            change = "added"
        else:
            change = "retained"
        rows.append(
            {
                "role_id": rid,
                "role_name": names.get(rid, rid),
                "change_type": change,
                "previous_groups": sorted(p.get(rid) or []),
                "target_groups": sorted(t.get(rid) or []),
            }
        )
    return {"user_id": user_id, "roles": rows}
