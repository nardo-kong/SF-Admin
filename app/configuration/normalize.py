"""Normalize snapshots and compute deterministic diffs on stable IDs."""

from __future__ import annotations

from typing import Any

from app.configuration.registry import NORMALIZER_VERSION, SCHEMA_VERSION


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


def build_user_index(group_payload: dict[str, Any], assignment_payload: dict[str, Any] | None) -> dict[str, Any]:
    users: dict[str, dict[str, Any]] = {}
    for g in group_payload.get("groups") or []:
        for m in g.get("members") or []:
            uid = str(m.get("user_id") or "").strip()
            if not uid:
                continue
            rec = users.setdefault(
                uid,
                {
                    "user_id": uid,
                    "user_name": m.get("user_name") or "",
                    "display_name": " ".join(
                        p for p in (m.get("first_name"), m.get("middle_name"), m.get("last_name")) if p
                    ).strip(),
                    "group_ids": [],
                },
            )
            rec["group_ids"].append(str(g.get("group_id")))
            if m.get("user_name") and not rec.get("user_name"):
                rec["user_name"] = m.get("user_name")
    for rec in users.values():
        rec["group_ids"] = _sorted_unique(rec["group_ids"])

    user_roles: list[dict[str, Any]] = []
    coverage = "none"
    if assignment_payload:
        group_members: dict[str, list[str]] = {}
        for g in group_payload.get("groups") or []:
            group_members[str(g.get("group_id"))] = [
                str(m.get("user_id")) for m in (g.get("members") or []) if m.get("user_id")
            ]
        missing_groups: set[str] = set()
        for a in assignment_payload.get("assignments") or []:
            if a.get("status") == "Inactive":
                continue
            role_id = str(a.get("role_id") or "")
            access = a.get("access_groups") or []
            if not access:
                continue
            for ag in access:
                gid = str(ag.get("group_id") or "")
                members = group_members.get(gid)
                if members is None:
                    missing_groups.add(gid)
                    continue
                for uid in members:
                    user_roles.append({"user_id": uid, "role_id": role_id, "via_group_id": gid, "rule_id": a.get("rule_id")})
        coverage = "partial" if missing_groups else "group_membership_at_capture"
        assignment_payload = dict(assignment_payload)
        assignment_payload["user_role_missing_groups"] = sorted(missing_groups)

    return {
        "users": sorted(users.values(), key=lambda u: u["user_id"]),
        "user_roles": user_roles,
        "coverage": coverage,
        "limitation": (
            "User-role rows are grants via permission groups captured in this snapshot. "
            "They are not effective permissions. Dynamic target populations, relation-based "
            "grants without a group, and uncaptured membership are omitted."
        ),
    }


def snapshot_tables(components: dict[str, Any]) -> dict[str, Any]:
    groups = components.get("group") or {}
    assignments = components.get("role_assignment") or {}
    roles = components.get("role_settings") or {}
    user_index = build_user_index(groups, assignments if assignments else None) if groups else {
        "users": [],
        "user_roles": [],
        "coverage": "none",
        "limitation": "Group component was not captured; user index is empty.",
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "normalizer_version": NORMALIZER_VERSION,
        "role_settings": roles.get("roles") or [],
        "groups": groups.get("groups") or [],
        "assignments": assignments.get("assignments") or [],
        "users": user_index["users"],
        "user_roles": user_index["user_roles"],
        "user_coverage": user_index["coverage"],
        "user_coverage_limitation": user_index["limitation"],
        "component_errors": {
            name: payload.get("errors") or []
            for name, payload in components.items()
            if isinstance(payload, dict)
        },
        "flag_keys": roles.get("flag_keys") or [],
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
            p_roles = {str(r["role_id"]): r for r in previous.get("role_settings") or []}
            t_roles = {str(r["role_id"]): r for r in target.get("role_settings") or []}
            # Compare identity + permission set, not list order.
            def role_cmp(r: dict[str, Any]) -> dict[str, Any]:
                perms = []
                for p in r.get("permissions") or []:
                    perms.append(
                        {
                            "type": p.get("type"),
                            "section": p.get("section"),
                            "permission": p.get("permission"),
                            "flags": p.get("flags") or {},
                        }
                    )
                perms.sort(key=lambda x: (x["type"], x["section"], x["permission"]))
                return {
                    "role_id": r.get("role_id"),
                    "role_name": r.get("role_name"),
                    "user_type": r.get("user_type"),
                    "role_desc": r.get("role_desc"),
                    "permissions": perms,
                }

            p_norm = {k: role_cmp(v) for k, v in p_roles.items()}
            t_norm = {k: role_cmp(v) for k, v in t_roles.items()}
            rows.extend(
                diff_maps(
                    p_norm,
                    t_norm,
                    name_field="role_name",
                    compare_fields=["user_type", "role_desc", "permissions"],
                    component="role_settings",
                    object_kind="role",
                )
            )

    if "group" in components:
        if "group" not in prev_set or "group" not in tgt_set:
            not_comparable.append({"component": "group", "reason": "not_captured"})
        else:
            def g_cmp(g: dict[str, Any]) -> dict[str, Any]:
                members = _sorted_unique([str(m.get("user_id")) for m in g.get("members") or [] if m.get("user_id")])
                return {
                    "group_id": g.get("group_id"),
                    "group_name": g.get("group_name"),
                    "user_type": g.get("user_type"),
                    "static_group": g.get("static_group"),
                    "include_people_pool": g.get("include_people_pool"),
                    "include_values": g.get("include_values"),
                    "exclude_people_pool": g.get("exclude_people_pool"),
                    "exclude_values": g.get("exclude_values"),
                    "member_ids": members,
                }

            p_g = {str(g["group_id"]): g_cmp(g) for g in previous.get("groups") or []}
            t_g = {str(g["group_id"]): g_cmp(g) for g in target.get("groups") or []}
            rows.extend(
                diff_maps(
                    p_g,
                    t_g,
                    name_field="group_name",
                    compare_fields=[
                        "user_type",
                        "static_group",
                        "include_people_pool",
                        "include_values",
                        "exclude_people_pool",
                        "exclude_values",
                        "member_ids",
                    ],
                    component="group",
                    object_kind="group",
                )
            )

    if "role_assignment" in components:
        if "role_assignment" not in prev_set or "role_assignment" not in tgt_set:
            not_comparable.append({"component": "role_assignment", "reason": "not_captured"})
        else:
            def a_cmp(a: dict[str, Any]) -> dict[str, Any]:
                return {
                    "rule_id": a.get("rule_id"),
                    "role_id": a.get("role_id"),
                    "role_name": a.get("role_name"),
                    "status": a.get("status"),
                    "relation_role": a.get("relation_role"),
                    "access_group_level": a.get("access_group_level"),
                    "target_group_level": a.get("target_group_level"),
                    "include_self": a.get("include_self"),
                    "exclude_self": a.get("exclude_self"),
                    "my_filter": a.get("my_filter"),
                    "access_group_ids": _sorted_unique(
                        [str(g.get("group_id")) for g in a.get("access_groups") or []]
                    ),
                    "target_group_ids": _sorted_unique(
                        [str(g.get("group_id")) for g in a.get("target_groups") or []]
                    ),
                }

            p_a = {str(a["rule_id"] or f"role:{a.get('role_id')}"): a_cmp(a) for a in previous.get("assignments") or []}
            t_a = {str(a["rule_id"] or f"role:{a.get('role_id')}"): a_cmp(a) for a in target.get("assignments") or []}
            rows.extend(
                diff_maps(
                    p_a,
                    t_a,
                    name_field="role_name",
                    compare_fields=[
                        "role_id",
                        "status",
                        "relation_role",
                        "access_group_level",
                        "target_group_level",
                        "include_self",
                        "exclude_self",
                        "my_filter",
                        "access_group_ids",
                        "target_group_ids",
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
    for a in (previous.get("assignments") or []) + (target.get("assignments") or []):
        names[str(a.get("role_id"))] = str(a.get("role_name") or "")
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
