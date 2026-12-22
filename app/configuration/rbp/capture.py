"""Capture RBP raw data from SuccessFactors (the only module that does network I/O).

Mirrors the fetch sequence of the sf-odata CLI (``scripts/lib/rbp.js`` +
``rbp-workbook.js``): DynamicGroup, DynamicGroupDefinition, group members,
User displayName sweep, RBPRole with permissions/rules, RBPRule group links and
getPermissionMetadata labels.  Everything is stored as plain JSON so a version's
model and workbook can always be rebuilt from ``raw.json``.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from app.configuration.rbp.labels import fetch_permission_labels
from app.logging_config import get_logger

logger = get_logger("configuration.rbp.capture")

PAGE = 200
CONCURRENCY = 8
ProgressCb = Callable[[str, int, int, int], None]


class CaptureError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _get_json(sess: Any, url: str, *, timeout: int = 120) -> dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            r = sess.get(url, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            err = CaptureError(f"OData {r.status_code} for {url}: {str(r.text)[:300]}", status=r.status_code)
            if r.status_code >= 500 or r.status_code == 429:
                last_err = err
                time.sleep(1 + attempt)
                continue
            raise err
        except CaptureError:
            raise
        except Exception as e:  # noqa: BLE001 - socket level failure: retry
            last_err = e
            time.sleep(1 + attempt)
    raise CaptureError(str(last_err))


def _as_int(value: Any) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _paged(sess: Any, base: str, entity: str, *, select: str | None, orderby: str | None, company: str) -> list[dict[str, Any]]:
    """Fetch every row of an entity with $top/$skip paging.

    SF occasionally answers a mid-stream page with fewer rows than requested (seen on
    DynamicGroupDefinition: 2,383 of 2,510 rows in one capture, 2,510 in the next).
    Stopping at the first short page silently drops the rest, so the total is read from
    $inlinecount and a short page below that total is re-requested before accepting it.
    """
    rows: list[dict[str, Any]] = []
    skip = 0
    total: int | None = None
    retries = 0
    while True:
        params = [f"$top={PAGE}", f"$skip={skip}"]
        if select:
            params.append(f"$select={select}")
        if orderby:
            params.append(f"$orderby={orderby}")
        params.append("$inlinecount=allpages")
        params.append("$format=json")
        params.append(f"company={company}")
        url = f"{base}/odata/v2/{entity}?{'&'.join(params)}"
        data = _get_json(sess, url)
        d = data.get("d") or {}
        batch = d.get("results") or []
        if total is None:
            total = _as_int(d.get("__count"))
        short = len(batch) < PAGE
        if total is not None and short and batch and len(rows) + len(batch) < total and retries < 3:
            retries += 1
            time.sleep(1 + retries)
            continue  # same offset again; do not accept a truncated page
        retries = 0
        rows.extend(batch)
        if total is not None:
            if len(rows) >= total or not batch:
                break
            skip = len(rows)
        else:
            if short or not batch:
                break
            skip += PAGE
    if total is not None and len(rows) < total:
        logger.warning("odata_paged_incomplete", entity=entity, got=len(rows), expected=total)
    return rows


def _map_limit(items: list[Any], limit: int, fn: Callable[[Any], Any]) -> list[Any]:
    if not items:
        return []
    out: list[Any] = [None] * len(items)
    with ThreadPoolExecutor(max_workers=max(1, min(limit, len(items)))) as ex:
        futures = [ex.submit(fn, item) for item in items]
        for i, fut in enumerate(futures):
            out[i] = fut.result()
    return out


def fetch_groups(sess: Any, base: str, company: str) -> list[dict[str, Any]]:
    return _paged(
        sess,
        base,
        "DynamicGroup",
        select=(
            "groupID,groupName,groupType,staticGroup,userType,activeMembershipCount,"
            "totalMemberCount,createdBy,lastModifiedDate"
        ),
        orderby="groupName",
        company=company,
    )


def fetch_group_definitions(sess: Any, base: str, company: str) -> dict[str, dict[str, list[str]]]:
    rows = _paged(
        sess,
        base,
        "DynamicGroupDefinition",
        select=(
            "groupID,includedPeoplePool1,includedPeoplePool2,includedPeoplePool3,includedPeoplePool4,"
            "excludedPeoplePool1,excludedPeoplePool2,excludedPeoplePool3,excludedPeoplePool4"
        ),
        orderby=None,
        company=company,
    )
    by_group: dict[str, dict[str, list[str]]] = {}
    for r in rows:
        by_group[str(r.get("groupID"))] = {
            "include": [str(r.get(f"includedPeoplePool{i}")) for i in (1, 2, 3, 4) if r.get(f"includedPeoplePool{i}")],
            "exclude": [str(r.get(f"excludedPeoplePool{i}")) for i in (1, 2, 3, 4) if r.get(f"excludedPeoplePool{i}")],
        }
    return by_group


def fetch_group_members(sess: Any, base: str, company: str, group_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    def one(gid: str) -> tuple[str, list[dict[str, Any]]]:
        data = _get_json(sess, f"{base}/odata/v2/getUsersByDynamicGroup?groupId={gid}L&$format=json&company={company}", timeout=180)
        d = data.get("d")
        if isinstance(d, list):
            return gid, [x for x in d if isinstance(x, dict)]
        if isinstance(d, dict):
            inner = d.get("results") or d.get("getUsersByDynamicGroup")
            if isinstance(inner, list):
                return gid, [x for x in inner if isinstance(x, dict)]
        return gid, []

    out: dict[str, list[dict[str, Any]]] = {}
    for gid, rows in _map_limit(group_ids, CONCURRENCY, one):
        out[gid] = rows
    return out


def fetch_roles(sess: Any, base: str, company: str) -> list[dict[str, Any]]:
    return _paged(sess, base, "RBPRole", select="roleId,roleName,roleDesc,userType", orderby="roleName", company=company)


def fetch_role_details(
    sess: Any, base: str, company: str, roles: list[dict[str, Any]]
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]], list[str]]:
    def one(role: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        rid = str(role.get("roleId"))
        data = _get_json(sess, f"{base}/odata/v2/RBPRole({rid}L)?$expand=permissions,rules&$format=json&company={company}")
        d = data.get("d") or {}
        perms = ((d.get("permissions") or {}).get("results")) or []
        rules = ((d.get("rules") or {}).get("results")) or []
        return rid, perms, rules, [str(r.get("ruleId")) for r in rules]

    perms_by_role: dict[str, list[dict[str, Any]]] = {}
    rules_by_role: dict[str, list[dict[str, Any]]] = {}
    rule_ids: list[str] = []
    seen: set[str] = set()
    for rid, perms, rules, rids in _map_limit(roles, CONCURRENCY, one):
        perms_by_role[rid] = perms
        rules_by_role[rid] = rules
        for x in rids:
            if x not in seen:
                seen.add(x)
                rule_ids.append(x)
    return perms_by_role, rules_by_role, rule_ids


def fetch_rule_groups(sess: Any, base: str, company: str, rule_ids: list[str]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    def one(rule_id: str) -> tuple[str, dict[str, list[dict[str, Any]]]]:
        data = _get_json(
            sess,
            f"{base}/odata/v2/RBPRule({rule_id}L)?$expand=accessGroups,targetGroups&$format=json&company={company}",
        )
        d = data.get("d") or {}
        return rule_id, {
            "accessGroups": ((d.get("accessGroups") or {}).get("results")) or [],
            "targetGroups": ((d.get("targetGroups") or {}).get("results")) or [],
        }

    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for rule_id, links in _map_limit(rule_ids, CONCURRENCY, one):
        out[rule_id] = links
    return out


def fetch_all_display_names(sess: Any, base: str, company: str, page_size: int = 1000) -> dict[str, str]:
    out: dict[str, str] = {}
    skip = 0
    total: int | None = None
    retries = 0
    while True:
        try:
            data = _get_json(
                sess,
                f"{base}/odata/v2/User?$select=userId,displayName&$top={page_size}&$skip={skip}"
                f"&$orderby=userId&$inlinecount=allpages&$format=json&company={company}",
            )
        except Exception as e:  # noqa: BLE001 - best effort, same as CLI
            logger.warning("display_name_sweep_failed", offset=skip, error=str(e))
            break
        d = data.get("d") or {}
        rows = d.get("results") or []
        if total is None:
            total = _as_int(d.get("__count"))
        short = len(rows) < page_size
        if total is not None and short and rows and len(out) + len(rows) < total and retries < 3:
            retries += 1
            time.sleep(1 + retries)
            continue
        retries = 0
        for u in rows:
            out[str(u.get("userId"))] = u.get("displayName") or ""
        if total is not None:
            if len(out) >= total or not rows:
                break
            skip = len(out)
        elif short or not rows:
            break
        else:
            skip += page_size
    return out


def capture_all(
    sess: Any,
    *,
    api_host: str,
    company: str,
    locale: str = "en_GB",
    progress: ProgressCb | None = None,
) -> dict[str, Any]:
    """Fetch everything the workbook model needs.  Returns the JSON-serialisable raw dict."""
    base = api_host.rstrip("/")
    raw: dict[str, Any] = {"locale": locale, "notes": []}
    notes: list[str] = raw["notes"]

    def tick(component: str, done: int, total: int) -> None:
        if progress:
            progress(component, done, total, 0)

    all_groups = fetch_groups(sess, base, company)
    groups = [g for g in all_groups if g.get("groupType") == "permission"]
    tick("group", 1, 4)
    if len(all_groups) != len(groups):
        notes.append(f"Permission groups: {len(groups)} (of {len(all_groups)}; {len(all_groups) - len(groups)} non-permission skipped)")

    group_defs = fetch_group_definitions(sess, base, company)
    tick("group", 2, 4)

    need_members = [
        str(g.get("groupID"))
        for g in groups
        if not str(g.get("groupName") or "").strip().startswith("$$")
        and (
            g.get("staticGroup")
            or str(g.get("groupID")) not in group_defs
            or any(
                str(p).strip().lower().startswith(("(user =", "(username ="))
                for p in (group_defs.get(str(g.get("groupID"))) or {}).get("include", [])
            )
        )
    ]
    group_members: dict[str, list[dict[str, Any]]] = {}
    if need_members:
        group_members = fetch_group_members(sess, base, company, need_members)
    tick("group", 3, 4)

    display_names: dict[str, str] = {}
    if group_members:
        display_names = fetch_all_display_names(sess, base, company)
        missing: list[str] = []
        for rows in group_members.values():
            if len(rows) > 200:
                continue
            for u in rows:
                uid = str(u.get("userId") or "")
                if uid and uid not in display_names and uid not in missing:
                    missing.append(uid)

        def one(uid: str) -> None:
            try:
                data = _get_json(sess, f"{base}/odata/v2/User('{uid}')?$select=userId,displayName&$format=json&company={company}")
                d = data.get("d") or {}
                if d.get("displayName"):
                    display_names[uid] = d["displayName"]
            except Exception:  # noqa: BLE001 - user deleted from the tenant
                return

        _map_limit(missing, CONCURRENCY, one)
        notes.append(f"displayName sweep: {len(display_names)} users (+{len(missing)} inactive checked)")
    tick("group", 4, 4)

    roles = fetch_roles(sess, base, company)
    notes.append(f"Roles: {len(roles)}")

    perms_by_role: dict[str, list[dict[str, Any]]] = {}
    rules_by_role: dict[str, list[dict[str, Any]]] = {}
    group_links: dict[str, dict[str, list[dict[str, Any]]]] = {}
    if roles:
        perms_by_role, rules_by_role, rule_ids = fetch_role_details(sess, base, company, roles)
        total_perms = sum(len(v) for v in perms_by_role.values())
        notes.append(f"Role permissions: {total_perms} grant rows across {len(rule_ids)} rules")
        tick("role_settings", len(roles), len(roles))
        if rule_ids:
            group_links = fetch_rule_groups(sess, base, company, rule_ids)
            notes.append(f"Access rules resolved: {len(group_links)}")
        tick("role_assignment", len(rule_ids), len(rule_ids))

    perm_labels = fetch_permission_labels(sess, base, company, locale)
    notes.append(f"Permission labels: {len(perm_labels)} entries (getPermissionMetadata)")

    raw.update(
        {
            "groups": groups,
            "groupDefs": group_defs,
            "groupMembers": group_members,
            "displayNames": display_names,
            "roles": roles,
            "permissionsByRole": perms_by_role,
            "rulesByRole": rules_by_role,
            "groupLinks": group_links,
            "permLabels": perm_labels,
        }
    )
    return raw
