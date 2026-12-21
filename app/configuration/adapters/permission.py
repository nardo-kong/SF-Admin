"""Permission configuration extractors. Reuse existing OData helpers; capture stable IDs."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable
from urllib.parse import quote

import requests

from app.logging_config import get_logger
from sf_permission_export import (
    MAX_WORKERS,
    PAGE_SIZE,
    LabelResolver,
    fetch_expanded_group,
    fetch_permission_groups_meta,
    fetch_static_group_members,
    row_from_expanded,
    row_from_meta_only,
    row_from_static_group,
)
from sf_rbp_matrix_export import (
    FIELD_DEFS,
    collect_dynamic_flag_keys,
    discover_role_entity,
    fetch_all_roles,
    fetch_role_permissions,
    flatten_permission,
    format_odata_key,
    role_display_name,
    role_id_value,
    row_key_tuple,
)

logger = get_logger("configuration.adapters.permission")

ProgressCb = Callable[[str, int, int, int], None]


def _cq(company: str) -> str:
    return quote(str(company), safe="")


def _group_id(meta: dict[str, Any]) -> str:
    return str(meta.get("groupID") or "").rstrip("L")


def fetch_permission_groups_full_meta(
    sess: requests.Session, base: str, company: str
) -> list[dict[str, Any]]:
    """Like fetch_permission_groups_meta but includes membership counts."""

    rows: list[dict[str, Any]] = []
    skip = 0
    while True:
        url = (
            f"{base}/odata/v2/DynamicGroup"
            f"?$format=json&$filter=groupType%20eq%20'permission'"
            f"&$select=groupID,groupName,userType,staticGroup,"
            f"activeMembershipCount,totalMemberCount,createdBy,lastModifiedDate"
            f"&$orderby=groupID&$top={PAGE_SIZE}&$skip={skip}"
            f"&company={company}"
        )
        r = sess.get(url, timeout=120)
        r.raise_for_status()
        batch = r.json().get("d", {}).get("results", [])
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        skip += PAGE_SIZE
    return rows


def fetch_group_members(
    sess: requests.Session, base: str, company: str, group_id: str, *, active_only: bool
) -> list[dict[str, Any]]:
    flag = "true" if active_only else "false"
    url = (
        f"{base}/odata/v2/getUsersByDynamicGroup"
        f"?groupId={group_id}L&activeOnly={flag}&$format=json&company={company}"
    )
    r = sess.get(url, timeout=180)
    r.raise_for_status()
    data = r.json()
    raw = data.get("d")
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        inner = raw.get("results") or raw.get("getUsersByDynamicGroup")
        if isinstance(inner, list):
            return [x for x in inner if isinstance(x, dict)]
    return []


def _member_record(row: dict[str, Any]) -> dict[str, Any]:
    uid = str(row.get("userId") or row.get("userID") or "").strip()
    return {
        "user_id": uid,
        "user_name": str(row.get("userName") or row.get("username") or ""),
        "first_name": str(row.get("firstName") or ""),
        "middle_name": str(row.get("middleName") or ""),
        "last_name": str(row.get("lastName") or ""),
        "person_guid": str(row.get("personGUID") or row.get("personGuid") or ""),
    }


def extract_groups(
    sess: requests.Session,
    *,
    api_host: str,
    company: str,
    user: str,
    password: str,
    progress: ProgressCb | None = None,
) -> dict[str, Any]:
    base = api_host.rstrip("/")
    metas = fetch_permission_groups_full_meta(sess, base, company)
    if not metas:
        metas = fetch_permission_groups_meta(sess, base, company)
    resolver = LabelResolver(user, password, company, base)
    total = len(metas)
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    done = 0

    def job(meta: dict[str, Any]) -> dict[str, Any]:
        gid = _group_id(meta)
        name = str(meta.get("groupName") or "")
        static = meta.get("staticGroup") is True
        coverage = "complete"
        members: list[dict[str, Any]] = []
        excel_row: dict[str, Any]
        source = "unknown"
        try:
            if static:
                raw_members = fetch_static_group_members(sess, base, company, gid)
                members = [_member_record(m) for m in raw_members]
                excel_row = row_from_static_group(meta, raw_members)
                source = "static"
            else:
                try:
                    payload = fetch_expanded_group(sess, base, company, gid)
                    excel_row = row_from_expanded(payload, resolver)
                    source = "expanded"
                except requests.HTTPError as he:
                    body = he.response.text if he.response is not None else ""
                    if he.response is not None and he.response.status_code == 400 and "no basic filter" in body.lower():
                        excel_row = row_from_meta_only(meta)
                        source = "meta_only"
                        coverage = "partial"
                    else:
                        raise
                try:
                    raw_members = fetch_group_members(sess, base, company, gid, active_only=False)
                    members = [_member_record(m) for m in raw_members]
                except Exception as mem_err:  # noqa: BLE001
                    coverage = "partial"
                    excel_row = dict(excel_row)
                    excel_row["comments"] = (excel_row.get("comments") or "") + f" membership: {mem_err}"
        except Exception as e:  # noqa: BLE001
            return {"error": {"groupID": gid, "groupName": name, "error": str(e)}}

        return {
            "record": {
                "group_id": gid,
                "group_name": name,
                "user_type": "" if meta.get("userType") is None else str(meta.get("userType")),
                "static_group": static,
                "active_membership_count": meta.get("activeMembershipCount"),
                "total_member_count": meta.get("totalMemberCount"),
                "created_by": meta.get("createdBy"),
                "last_modified_date": meta.get("lastModifiedDate"),
                "include_people_pool": excel_row.get("includePeoplePool") or "",
                "include_values": excel_row.get("includeValues") or "",
                "exclude_people_pool": excel_row.get("excludePeoplePool") or "",
                "exclude_values": excel_row.get("excludeValues") or "",
                "excel_row": excel_row,
                "members": members,
                "coverage": coverage,
                "source": source,
            }
        }

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(job, m) for m in metas]
        for fut in as_completed(futs):
            out = fut.result()
            done += 1
            if "error" in out:
                errors.append(out["error"])
            else:
                records.append(out["record"])
            if progress:
                progress("group", done, total, len(errors))

    records.sort(key=lambda r: int(r["group_id"]) if str(r["group_id"]).isdigit() else 0)
    return {
        "component": "group",
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(records),
        "error_count": len(errors),
        "errors": errors,
        "groups": records,
    }


def extract_role_settings(
    sess: requests.Session,
    *,
    api_host: str,
    company: str,
    progress: ProgressCb | None = None,
) -> dict[str, Any]:
    base = api_host.rstrip("/")
    entity, id_field = discover_role_entity(sess, base, company)
    role_rows = fetch_all_roles(sess, base, company, entity)
    role_rows.sort(key=lambda r: role_display_name(r).lower())
    total = len(role_rows)
    roles: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    all_perms: list[dict[str, Any]] = []

    for idx, rr in enumerate(role_rows):
        rid, perms, err = fetch_role_permissions(sess, base, company, entity, id_field, rr)
        name = role_display_name(rr)
        if err:
            errors.append({"role_id": rid, "role_name": name, "error": err})
            roles.append(
                {
                    "role_id": str(rid),
                    "role_name": name,
                    "user_type": "" if rr.get("userType") is None else str(rr.get("userType")),
                    "role_desc": str(rr.get("roleDesc") or rr.get("description") or ""),
                    "permissions": [],
                    "coverage": "failed",
                    "error": err,
                }
            )
        else:
            assert perms is not None
            all_perms.extend(perms)
            roles.append(
                {
                    "role_id": str(rid),
                    "role_name": name,
                    "user_type": "" if rr.get("userType") is None else str(rr.get("userType")),
                    "role_desc": str(rr.get("roleDesc") or rr.get("description") or ""),
                    "raw_permissions": perms,
                    "coverage": "complete" if perms else "empty",
                }
            )
        if progress:
            progress("role_settings", idx + 1, max(total, 1), len(errors))

    dyn_keys = tuple(collect_dynamic_flag_keys(all_perms))
    flag_keys = [k for k, _t, _c in FIELD_DEFS] + [f"extra_{k}" for k in dyn_keys]
    for role in roles:
        raw = role.pop("raw_permissions", None) or []
        merged: dict[tuple[str, str, str], dict[str, str]] = {}
        order: list[tuple[str, str, str]] = []
        for p in raw:
            flat = flatten_permission(p, dyn_keys)
            rk = row_key_tuple(p)
            if not rk[2] and not rk[1]:
                continue
            if rk not in merged:
                merged[rk] = flat
                order.append(rk)
            else:
                cur = merged[rk]
                for fk in flag_keys:
                    if not cur.get(fk) and flat.get(fk):
                        cur[fk] = flat[fk]
        role["permissions"] = [
            {
                "type": merged[k]["type"],
                "section": merged[k]["section"],
                "permission": merged[k]["permission"],
                "flags": {fk: merged[k].get(fk, "") for fk in flag_keys},
            }
            for k in order
        ]

    return {
        "component": "role_settings",
        "entity": entity,
        "id_field": id_field,
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(roles),
        "error_count": len(errors),
        "errors": errors,
        "flag_keys": flag_keys,
        "roles": roles,
    }


def _nav_results(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, list):
        return [x for x in value if isinstance(x, dict)]
    if isinstance(value, dict):
        if "results" in value and isinstance(value["results"], list):
            return [x for x in value["results"] if isinstance(x, dict)]
    return []


def _group_refs(block: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for g in _nav_results(block):
        gid = str(g.get("groupID") or g.get("groupId") or g.get("id") or "").rstrip("L")
        if not gid:
            continue
        out.append({"group_id": gid, "group_name": str(g.get("groupName") or g.get("name") or "")})
    return out


def _rule_status(raw: Any) -> str:
    if raw in (1, "1", True, "Active", "active"):
        return "Active"
    if raw in (0, "0", False, "Inactive", "inactive"):
        return "Inactive"
    return "" if raw is None else str(raw)


def fetch_rule_with_groups(
    sess: requests.Session, base: str, company: str, rule_id: Any
) -> dict[str, Any]:
    key = format_odata_key(rule_id)
    url = (
        f"{base}/odata/v2/RBPRule({key})"
        f"?$expand=accessGroups,targetGroups&$format=json&company={_cq(company)}"
    )
    r = sess.get(url, timeout=120)
    r.raise_for_status()
    return r.json().get("d") or {}


def extract_role_assignments(
    sess: requests.Session,
    *,
    api_host: str,
    company: str,
    progress: ProgressCb | None = None,
) -> dict[str, Any]:
    base = api_host.rstrip("/")
    entity, id_field = discover_role_entity(sess, base, company)
    role_rows = fetch_all_roles(sess, base, company, entity)
    role_rows.sort(key=lambda r: role_display_name(r).lower())
    assignments: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    total = max(len(role_rows), 1)

    def load_role(rr: dict[str, Any]) -> list[dict[str, Any]]:
        rid = str(role_id_value(rr, id_field)).rstrip("L")
        rname = role_display_name(rr)
        key = format_odata_key(rid)
        url = (
            f"{base}/odata/v2/{entity}({key})"
            f"?$expand=rules,RBPRule&$format=json&company={_cq(company)}"
        )
        r = sess.get(url, timeout=180)
        if r.status_code != 200:
            # PermissionRole may not expand rules; try RBPRole by name/id.
            alt = f"{base}/odata/v2/RBPRole({key})?$expand=rules&$format=json&company={_cq(company)}"
            r = sess.get(alt, timeout=180)
        r.raise_for_status()
        d = r.json().get("d") or {}
        rules = _nav_results(d.get("rules")) or _nav_results(d.get("RBPRule"))
        local: list[dict[str, Any]] = []
        for rule in rules:
            rule_id = rule.get("ruleId") or rule.get("id")
            access = _group_refs(rule.get("accessGroups"))
            target = _group_refs(rule.get("targetGroups"))
            if not access and not target:
                try:
                    full = fetch_rule_with_groups(sess, base, company, rule_id)
                    access = _group_refs(full.get("accessGroups"))
                    target = _group_refs(full.get("targetGroups"))
                    rule = {**rule, **{k: full.get(k) for k in ("status", "relationRole", "accessGroupLevel", "targetGroupLevel", "includeSelf", "excludeSelf", "myFilter") if k in full}}
                except Exception as e:  # noqa: BLE001
                    errors.append({"role_id": rid, "rule_id": str(rule_id), "error": str(e)})
            local.append(
                {
                    "rule_id": str(rule_id).rstrip("L") if rule_id is not None else "",
                    "role_id": rid,
                    "role_name": rname,
                    "role_desc": str(rr.get("roleDesc") or ""),
                    "status": _rule_status(rule.get("status")),
                    "status_raw": rule.get("status"),
                    "relation_role": rule.get("relationRole"),
                    "access_group_level": rule.get("accessGroupLevel"),
                    "target_group_level": rule.get("targetGroupLevel"),
                    "include_self": rule.get("includeSelf"),
                    "exclude_self": rule.get("excludeSelf"),
                    "my_filter": rule.get("myFilter"),
                    "access_groups": access,
                    "target_groups": target,
                    "access_user_type": rule.get("accessUserType"),
                    "target_user_type": rule.get("targetUserType"),
                }
            )
        if not rules:
            local.append(
                {
                    "rule_id": "",
                    "role_id": rid,
                    "role_name": rname,
                    "role_desc": str(rr.get("roleDesc") or ""),
                    "status": "",
                    "status_raw": None,
                    "relation_role": None,
                    "access_group_level": None,
                    "target_group_level": None,
                    "include_self": None,
                    "exclude_self": None,
                    "my_filter": None,
                    "access_groups": [],
                    "target_groups": [],
                    "access_user_type": None,
                    "target_user_type": None,
                    "coverage": "no_assignments",
                }
            )
        return local

    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {ex.submit(load_role, rr): rr for rr in role_rows}
        for fut in as_completed(futs):
            rr = futs[fut]
            try:
                assignments.extend(fut.result())
            except Exception as e:  # noqa: BLE001
                errors.append(
                    {
                        "role_id": str(role_id_value(rr, id_field)),
                        "role_name": role_display_name(rr),
                        "error": str(e),
                    }
                )
            done += 1
            if progress:
                progress("role_assignment", done, total, len(errors))

    assignments.sort(key=lambda a: (a.get("role_name") or "", a.get("rule_id") or ""))
    return {
        "component": "role_assignment",
        "entity": entity,
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "count": len(assignments),
        "error_count": len(errors),
        "errors": errors,
        "assignments": assignments,
        "coverage_note": (
            "Assignment display names are not available via OData. "
            "User-role membership is derived from access group members captured "
            "with this version; it is not effective permission."
        ),
    }


def derived_role_status(assignments: list[dict[str, Any]]) -> str:
    """UI Role Status: Active if any assignment is Active; otherwise Inactive."""

    if any(a.get("status") == "Active" for a in assignments if a.get("rule_id")):
        return "Active"
    return "Inactive"
