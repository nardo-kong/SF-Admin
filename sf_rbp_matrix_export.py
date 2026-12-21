#!/usr/bin/env python3
"""
SAP SuccessFactors RBP export aligned with Permission Setting.xlsx / Role sheet:

  Type | Section | Permission | [per-role field columns: Granted, Searchable, View, …]

Optional name filter: SF_RBP_ROLE_FILTER (substring, case-insensitive). Empty = no name filter.

By default exports every role (sorted by role name). Set SF_RBP_MAX_ROLES to a positive integer to cap how many
roles are fetched after the optional name filter (can be slow on large tenants).

Uses RBPRole with $expand=permissions or rules (Latest RBP), then legacy RBPRule/RBPBasicPermission, entity-set fallbacks,
and PermissionRole by name/id with permissionList when needed.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import quote

import requests
from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

from app.logging_config import get_logger
from sf_permission_export import PAGE_SIZE, basic_auth_session

logger = get_logger("sf_rbp_matrix")

# Substring match on role display name (case-insensitive). Empty = no name filter.
ROLE_FILTER_ENV = "SF_RBP_ROLE_FILTER"

# Max roles to export after sort/filter. None = no cap (default when unset).
MAX_ROLES_ENV = "SF_RBP_MAX_ROLES"


def effective_max_roles_export() -> int | None:
    raw = os.environ.get(MAX_ROLES_ENV)
    if raw is None:
        return None
    s = raw.strip().lower()
    if s in ("", "0", "all", "none", "-1"):
        return None
    try:
        n = int(s, 10)
        if n < 1:
            return None
        return n
    except ValueError:
        return None

# (json_row_key, Excel column title under role, OData / API property candidates)
FIELD_DEFS: list[tuple[str, str, tuple[str, ...]]] = [
    ("granted", "Granted", ("granted", "isGranted", "grant", "grantedPermission")),
    ("searchable", "Searchable", ("searchable", "isSearchable", "search")),
    ("view", "View", ("view", "canView", "viewPermission", "viewAccess")),
    ("viewCurrent", "View Current", ("viewCurrent", "viewCurrentPermission", "readCurrent", "currentView")),
    ("viewHistory", "View History", ("viewHistory", "viewHistoryPermission", "readHistory", "historyView")),
    ("manage", "Manage", ("manage", "canManage", "management")),
    ("editInsert", "Edit/Insert", ("editInsert", "edit", "insert", "editPermission", "editInsertPermission")),
    ("correct", "Correct", ("correct", "canCorrect")),
    ("delete", "Delete", ("delete", "canDelete", "deletePermission")),
    ("import", "Import", ("import", "canImport")),
    ("export", "Export", ("export", "canExport")),
]

_JSON_FIELD_KEYS = frozenset(fd[0] for fd in FIELD_DEFS)
_MAPPED_ODATA_LOWER = frozenset(
    name.lower()
    for _k, _t, candidates in FIELD_DEFS
    for name in candidates
)

SKIP_EXTRA_KEYS = frozenset(
    {
        "__metadata",
        "uri",
        "results",
        "permissionList",
        "type",
        "section",
        "permission",
        "permissionType",
        "permissionString",
        "permissionStringValue",
        "permissionLongValue",
        "permType",
        "permString",
        "rbpPermissionType",
        "rbpPermissionString",
    }
) | _JSON_FIELD_KEYS


def _company_q(company: str) -> str:
    return quote(str(company), safe="")


def discover_role_entity(
    sess: requests.Session, base: str, company: str
) -> tuple[str, str]:
    """Prefer PermissionRole first — it supports $expand=permissionList; RBPRole does not."""
    cq = _company_q(company)
    for entity in ("PermissionRole", "RBPRole"):
        url = f"{base}/odata/v2/{entity}?$format=json&$top=1&company={cq}"
        r = sess.get(url, timeout=120)
        if r.status_code != 200:
            logger.info("rbp_entity_probe_failed", entity=entity, status=r.status_code)
            continue
        payload = r.json()
        results = payload.get("d", {}).get("results")
        if results is None:
            continue
        if len(results) == 0:
            logger.info("rbp_entity_empty", entity=entity)
            continue
        row0 = results[0]
        for key in ("permRoleId", "id", "roleId"):
            if key in row0 and row0[key] is not None:
                return entity, key
        return entity, "id"
    raise RuntimeError(
        "Neither PermissionRole nor RBPRole returned rows. "
        "Ensure the OData API user can read permission roles (RBP / admin OData permissions)."
    )


def format_odata_key(raw_id: Any) -> str:
    if raw_id is None:
        raise ValueError("missing role id")
    s = str(raw_id).rstrip("L").strip()
    if re.fullmatch(r"-?\d+", s):
        return f"{int(s)}L"
    esc = s.replace("'", "''")
    return f"'{esc}'"


def fetch_all_roles(
    sess: requests.Session, base: str, company: str, entity: str
) -> list[dict[str, Any]]:
    cq = _company_q(company)
    rows: list[dict[str, Any]] = []
    skip = 0
    while True:
        url = (
            f"{base}/odata/v2/{entity}?$format=json"
            f"&$top={PAGE_SIZE}&$skip={skip}&company={cq}"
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


def role_display_name(row: dict[str, Any]) -> str:
    for key in ("roleName", "name", "mdfgroupname", "mdfGroupName"):
        v = row.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    return str(row.get("id") or row.get("permRoleId") or row.get("roleId") or "?")


def role_id_value(row: dict[str, Any], id_field: str) -> Any:
    v = row.get(id_field)
    if v is not None:
        return v
    for k in ("permRoleId", "id", "roleId"):
        if row.get(k) is not None:
            return row[k]
    raise ValueError("role row has no id field")


def norm_rid(raw: Any) -> str:
    return str(raw).rstrip("L").strip()


def _nav_list(d: dict[str, Any], nav: str) -> list[dict[str, Any]]:
    pl = d.get(nav)
    if pl is None:
        return []
    if isinstance(pl, list):
        return [x for x in pl if isinstance(x, dict)]
    if isinstance(pl, dict):
        if "results" in pl:
            return [x for x in pl["results"] if isinstance(x, dict)]
        if pl.get("__deferred", {}).get("uri"):
            return []
    return []


def extract_permission_list(data: dict[str, Any]) -> list[dict[str, Any]]:
    return _nav_list(data.get("d", data), "permissionList")


def extract_rbp_basic_permissions(data: dict[str, Any]) -> list[dict[str, Any]]:
    d = data.get("d", data)
    for nav in ("RBPBasicPermission", "rbpBasicPermission"):
        got = _nav_list(d, nav)
        if got:
            return got
    return []


def _follow_deferred(sess: requests.Session, base: str, cq: str, d: dict[str, Any], nav: str) -> list[dict[str, Any]]:
    pl = d.get(nav)
    if not isinstance(pl, dict):
        return []
    du = pl.get("__deferred", {}).get("uri")
    if not du:
        return []
    if not du.startswith("http"):
        du = f"{base}{du}" if du.startswith("/") else f"{base}/{du}"
    sep = "&" if "?" in du else "?"
    if "company=" not in du:
        du = f"{du}{sep}company={cq}"
    r2 = sess.get(du, timeout=180)
    r2.raise_for_status()
    j2 = r2.json()
    d2 = j2.get("d")
    if isinstance(d2, list):
        return [x for x in d2 if isinstance(x, dict)]
    if isinstance(d2, dict):
        return [x for x in d2.get("results", []) if isinstance(x, dict)]
    return []


def _all_permission_dicts_from_rule_nodes(
    nodes: list[dict[str, Any]],
    sess: requests.Session,
    base: str,
    cq: str,
) -> list[dict[str, Any]]:
    """Under each rule/node: permissions, permissionList, RBPBasicPermission (inline + deferred)."""
    out: list[dict[str, Any]] = []
    for node in nodes:
        for nav in ("permissions", "permissionList", "RBPBasicPermission", "rbpBasicPermission"):
            out.extend(_nav_list(node, nav))
            out.extend(_follow_deferred(sess, base, cq, node, nav))
    return out


def _rows_look_like_permission_lines(rows: list[dict[str, Any]]) -> bool:
    if not rows:
        return False
    sample = rows[0]
    for k in (
        "permissionString",
        "permissionStringValue",
        "permissionLongValue",
        "rbpPermissionString",
        "rbpPermissionType",
        "permType",
        "permString",
        "sectionName",
        "permissionLabel",
        "permissionName",
        "userPermission",
        "granted",
        "searchable",
        "view",
    ):
        if k in sample and sample[k] is not None:
            return True
    return False


def _rule_like_rows(
    d: dict[str, Any],
    sess: requests.Session,
    base: str,
    cq: str,
) -> list[dict[str, Any]]:
    """Latest RBP uses `rules`; legacy OData uses RBPRule."""
    for nav in ("rules", "RBPRule", "rbpRule"):
        rows = _nav_list(d, nav)
        if rows:
            return rows
    for nav in ("rules", "RBPRule", "rbpRule"):
        rows = _follow_deferred(sess, base, cq, d, nav)
        if rows:
            return rows
    return []


def collect_permission_rows_from_response(
    sess: requests.Session, base: str, cq: str, data: dict[str, Any]
) -> list[dict[str, Any]]:
    """PermissionRole permissionList; RBPRole permissions / rules / legacy RBPRule+RBPBasicPermission."""
    d = data.get("d", data)
    if not isinstance(d, dict):
        return []
    perms = extract_permission_list(data)
    if perms:
        return perms

    perms = _nav_list(d, "permissions")
    if perms:
        return perms
    perms = _follow_deferred(sess, base, cq, d, "permissions")
    if perms:
        return perms

    perms = extract_rbp_basic_permissions(data)
    if perms:
        return perms

    rule_like = _rule_like_rows(d, sess, base, cq)
    if rule_like:
        perms = _all_permission_dicts_from_rule_nodes(rule_like, sess, base, cq)
        if perms:
            return perms
        if _rows_look_like_permission_lines(rule_like):
            return rule_like

    for nav in ("permissionList", "rules", "RBPBasicPermission", "rbpBasicPermission"):
        chunk = _follow_deferred(sess, base, cq, d, nav)
        if not chunk:
            continue
        if nav == "rules":
            perms = _all_permission_dicts_from_rule_nodes(chunk, sess, base, cq)
            if perms:
                return perms
            if _rows_look_like_permission_lines(chunk):
                return chunk
        else:
            return chunk
    return []


def log_empty_role_payload(d: dict[str, Any], role_key: str) -> None:
    keys = [k for k in d.keys() if not str(k).startswith("__")][:40]
    logger.warning("rbp_role_no_permissions_extracted", role_key=role_key, d_keys=keys)


def parse_role_long_id(raw: Any) -> int | None:
    s = str(raw).rstrip("L").strip()
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return None


def fetch_entity_set_filtered(
    sess: requests.Session,
    base: str,
    company: str,
    entity: str,
    filter_expr: str,
) -> tuple[list[dict[str, Any]], int, str]:
    """Paged GET EntitySet?$filter=… Returns (rows, http_status, body_snippet_on_error)."""
    rows: list[dict[str, Any]] = []
    skip = 0
    while True:
        params: dict[str, str | int] = {
            "$format": "json",
            "$top": PAGE_SIZE,
            "$skip": skip,
            "$filter": filter_expr,
            "company": company,
        }
        r = sess.get(f"{base}/odata/v2/{entity}", params=params, timeout=180)
        if r.status_code != 200:
            snippet = ""
            try:
                snippet = r.text[:400]
            except OSError:
                pass
            return [], r.status_code, snippet
        batch = r.json().get("d", {}).get("results", [])
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        skip += PAGE_SIZE
    return rows, 200, ""


def try_permissions_via_entity_sets(
    sess: requests.Session,
    base: str,
    company: str,
    role_numeric: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Last-resort: query RBPBasicPermission / RBPRule with common filters (legacy OData).
    Short-circuits when the tenant metadata does not expose those filter fields (COE_PROPERTY_NOT_FOUND).
    """
    n = role_numeric
    attempts: list[dict[str, Any]] = []
    basic_filters = (
        f"permRoleId eq {n}L",
        f"permRoleId eq {n}",
        f"roleId eq {n}L",
        f"roleId eq {n}",
        f"rbpRoleId eq {n}L",
        f"rbpRoleId eq {n}",
    )
    rule_filters = (
        f"roleId eq {n}L",
        f"roleId eq {n}",
        f"permRoleId eq {n}L",
        f"permRoleId eq {n}",
        f"rbpRoleId eq {n}L",
    )
    cq = _company_q(company)
    abandon_basic = False
    for fe in basic_filters:
        if abandon_basic:
            attempts.append(
                {
                    "entitySet": "RBPBasicPermission",
                    "filter": fe,
                    "skipped": True,
                    "reason": "prior_COE_PROPERTY_NOT_FOUND",
                }
            )
            continue
        got, st, err_snip = fetch_entity_set_filtered(sess, base, company, "RBPBasicPermission", fe)
        attempts.append(
            {
                "entitySet": "RBPBasicPermission",
                "filter": fe,
                "httpStatus": st,
                "rowCount": len(got),
                "errorSnippet": err_snip[:200] if err_snip else None,
            }
        )
        if st == 400 and err_snip and "COE_PROPERTY_NOT_FOUND" in err_snip:
            abandon_basic = True
        if st == 200 and got:
            logger.info("rbp_entity_set_hit", entity="RBPBasicPermission", filter=fe, count=len(got))
            return got, attempts
    abandon_rule = False
    for fe in rule_filters:
        if abandon_rule:
            attempts.append(
                {
                    "entitySet": "RBPRule",
                    "filter": fe,
                    "skipped": True,
                    "reason": "prior_COE_PROPERTY_NOT_FOUND",
                }
            )
            continue
        got, st, err_snip = fetch_entity_set_filtered(sess, base, company, "RBPRule", fe)
        attempts.append(
            {
                "entitySet": "RBPRule",
                "filter": fe,
                "httpStatus": st,
                "rowCount": len(got),
                "errorSnippet": err_snip[:200] if err_snip else None,
            }
        )
        if st == 400 and err_snip and "COE_PROPERTY_NOT_FOUND" in err_snip:
            abandon_rule = True
        if st != 200 or not got:
            continue
        expanded = _all_permission_dicts_from_rule_nodes(got, sess, base, cq)
        if expanded:
            logger.info("rbp_entity_set_rules_expanded", filter=fe, rules=len(got), perms=len(expanded))
            return expanded, attempts
    return [], attempts


def _permission_role_id_field(row: dict[str, Any]) -> str:
    for key in ("permRoleId", "id", "roleId"):
        if key in row and row[key] is not None:
            return key
    return "id"


def fetch_permission_role_permission_list(
    sess: requests.Session,
    base: str,
    company: str,
    pr_row: dict[str, Any],
) -> list[dict[str, Any]]:
    """GET PermissionRole(key)?$expand=permissionList (Latest RBP / UI role sheet)."""
    id_field = _permission_role_id_field(pr_row)
    rid = role_id_value(pr_row, id_field)
    key = format_odata_key(rid)
    cq = _company_q(company)
    url = (
        f"{base}/odata/v2/PermissionRole({key})"
        f"?$expand=permissionList&$format=json&company={cq}"
    )
    r = sess.get(url, timeout=180)
    r.raise_for_status()
    data = r.json()
    return collect_permission_rows_from_response(sess, base, cq, data)


def try_permission_role_fallback(
    sess: requests.Session,
    base: str,
    company: str,
    role_title: str,
    rbprole_raw_id: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    When RBPRole yields no permission rows, the same logical role often exists on PermissionRole
    with $expand=permissionList (discover may have skipped PermissionRole if that set was empty at probe time).
    """
    probes: list[dict[str, Any]] = []
    lit = "'" + str(role_title).replace("'", "''") + "'"
    filters: list[str] = [
        f"roleName eq {lit}",
        f"name eq {lit}",
    ]
    n = parse_role_long_id(rbprole_raw_id)
    if n is not None:
        filters.extend(
            (
                f"id eq {n}L",
                f"id eq {n}",
                f"permRoleId eq {n}L",
                f"permRoleId eq {n}",
            )
        )
    for fe in filters:
        got, st, err_snip = fetch_entity_set_filtered(sess, base, company, "PermissionRole", fe)
        probes.append(
            {
                "entitySet": "PermissionRole",
                "filter": fe,
                "httpStatus": st,
                "rowCount": len(got),
                "errorSnippet": err_snip[:200] if err_snip else None,
            }
        )
        if st != 200 or not got:
            continue
        try:
            perms = fetch_permission_role_permission_list(sess, base, company, got[0])
            probes[-1]["permissionListCount"] = len(perms)
            if perms:
                logger.info(
                    "rbp_permission_role_fallback_ok",
                    filter=fe,
                    permissions=len(perms),
                )
                return perms, probes
        except Exception as e:  # noqa: BLE001
            probes[-1]["expandError"] = str(e)[:300]
    return [], probes


def fetch_role_permissions(
    sess: requests.Session,
    base: str,
    company: str,
    entity: str,
    id_field: str,
    row: dict[str, Any],
    *,
    diagnostics: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]] | None, str | None]:
    rid = role_id_value(row, id_field)
    key = format_odata_key(rid)
    cq = _company_q(company)
    # RBPRole: permissions are usually under RBPRule -> RBPBasicPermission, not top-level permissionList.
    if entity == "PermissionRole":
        expand_opts = ("permissionList",)
    else:
        # Latest RBP RBPRole exposes `permissions` and `rules` (not RBPRule / permissionList).
        expand_opts = (
            "permissions",
            "rules",
            "rules/permissions",
            "RBPRule/RBPBasicPermission",
            "RBPRule",
            "RBPBasicPermission",
            "rbpBasicPermission",
        )

    last_err: str | None = None
    for expand in expand_opts:
        url = (
            f"{base}/odata/v2/{entity}({key})"
            f"?$expand={expand}&$format=json&company={cq}"
        )
        try:
            r = sess.get(url, timeout=180)
            if r.status_code == 400:
                try:
                    body = r.text[:500]
                except OSError:
                    body = ""
                last_err = f"{r.status_code} for expand={expand!r}: {body}"
                logger.info("rbp_expand_failed", entity=entity, role_key=key, detail=last_err)
                continue
            r.raise_for_status()
            data = r.json()
            perms = collect_permission_rows_from_response(sess, base, cq, data)
            if perms:
                return norm_rid(rid), perms, None
        except requests.HTTPError as e:
            last_err = str(e)
            logger.info("rbp_role_fetch_http_error", entity=entity, expand=expand, error=last_err)
            continue
        except Exception as e:  # noqa: BLE001
            return norm_rid(rid), None, str(e)

    try:
        bare_url = f"{base}/odata/v2/{entity}({key})?$format=json&company={cq}"
        r = sess.get(bare_url, timeout=180)
        r.raise_for_status()
        data = r.json()
        perms = collect_permission_rows_from_response(sess, base, cq, data)
        if not perms:
            d = data.get("d", {})
            if isinstance(d, dict):
                log_empty_role_payload(d, key)
                if diagnostics is not None:
                    diagnostics["rolePayloadKeys"] = [
                        k for k in d.keys() if not str(k).startswith("__")
                    ][:50]
            role_num = parse_role_long_id(rid)
            if role_num is not None:
                es_rows, es_log = try_permissions_via_entity_sets(sess, base, company, role_num)
                if diagnostics is not None:
                    diagnostics["entitySetProbes"] = es_log
                if es_rows:
                    return norm_rid(rid), es_rows, None
            if not perms and entity == "RBPRole":
                pr_perms, pr_log = try_permission_role_fallback(
                    sess,
                    base,
                    company,
                    role_display_name(row),
                    rid,
                )
                if diagnostics is not None:
                    diagnostics["permissionRoleFallbackProbes"] = pr_log
                if pr_perms:
                    return norm_rid(rid), pr_perms, None
        return norm_rid(rid), perms, None
    except Exception as e:  # noqa: BLE001
        return norm_rid(rid), None, last_err or str(e)


def _pick_str(p: dict[str, Any], *keys: str, default: str = "") -> str:
    for k in keys:
        if k in p and p[k] is not None and str(p[k]).strip():
            return str(p[k]).strip()
    return default


def _truthy_cell(v: Any) -> bool:
    if v is True:
        return True
    if v is False or v is None:
        return False
    s = str(v).strip().lower()
    if s in ("true", "yes", "1", "x", "y"):
        return True
    # SF sometimes uses -1 / "255" for unrestricted — treat as granted-style positive
    if s in ("-1", "255"):
        return True
    return False


def _flag_yes(p: dict[str, Any], candidates: tuple[str, ...]) -> str:
    for c in candidates:
        if c in p and _truthy_cell(p[c]):
            return "Yes"
    return ""


def permission_type_label(p: dict[str, Any]) -> str:
    raw = _pick_str(
        p,
        "userPermission",
        "permissionCategory",
        "category",
        "rbpType",
        "permissionType",
        "permType",
    ).lower()
    if "admin" in raw:
        return "Administrator Permission"
    if "user" in raw or raw in ("", "permission", "field-permission"):
        return "User Permissions"
    if raw:
        return raw[:1].upper() + raw[1:] if len(raw) > 1 else raw.upper()
    return "User Permissions"


def permission_section_label(p: dict[str, Any]) -> str:
    s = _pick_str(
        p,
        "sectionName",
        "permissionSectionName",
        "section",
        "permissionSection",
        "groupName",
        "processBundleSection",
        "moduleName",
        "parentSectionName",
        "rbpPermissionType",
    )
    if not s:
        s = _pick_str(p, "permissionType", "permType")
    return s


def _looks_like_permission_variable_token(s: str) -> bool:
    """True for OData-style permission codes (e.g. $_accountType_view) we should not prefer over a label."""
    t = s.strip()
    return bool(t) and (t.startswith("$_") or (t.startswith("$") and len(t) > 1))


def permission_name_label(p: dict[str, Any]) -> str:
    """Human-readable permission line; prefers permissionLabel / label (incl. common typos) over technical codes."""
    s = _pick_str(
        p,
        "permissionLabel",
        "permissionlabel",
        "label",
        "lable",
        "localizedLabel",
        "mdfLocalizedLabel",
        "mdfLabel",
        "displayName",
        "permissionDisplayName",
        "permissionName",
        "description",
        "message",
        "permissionDescription",
        "permissionString",
        "permissionStringValue",
        "permString",
        "rbpPermissionString",
        "name",
    )
    if s and _looks_like_permission_variable_token(s):
        s_alt = _pick_str(
            p,
            "permissionLabel",
            "label",
            "lable",
            "localizedLabel",
            "mdfLocalizedLabel",
            "permissionDescription",
            "description",
            "message",
            "displayName",
            "permissionDisplayName",
        )
        if s_alt:
            s = s_alt
    if s:
        return s
    for k in ("permissionString", "permString", "permissionId"):
        v = p.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    oid = p.get("id")
    if oid is not None and str(oid).strip():
        return str(oid).strip()
    return ""


def row_key_tuple(p: dict[str, Any]) -> tuple[str, str, str]:
    return (
        permission_type_label(p),
        permission_section_label(p),
        permission_name_label(p),
    )


def collect_dynamic_flag_keys(perms: list[dict[str, Any]]) -> list[str]:
    """API-only extra boolean-like columns (not already mapped to FIELD_DEFS)."""
    found: set[str] = set()
    for p in perms:
        for k, v in p.items():
            if k in SKIP_EXTRA_KEYS or k.startswith("__"):
                continue
            if k.lower() in _MAPPED_ODATA_LOWER:
                continue
            if isinstance(v, bool):
                found.add(k)
            elif isinstance(v, str) and v.strip().lower() in ("true", "yes", "1", "x"):
                found.add(k)
    return sorted(found)


def flatten_permission(
    p: dict[str, Any], dynamic_keys: tuple[str, ...]
) -> dict[str, str]:
    out: dict[str, str] = {
        "type": permission_type_label(p),
        "section": permission_section_label(p),
        "permission": permission_name_label(p),
    }
    for key, _title, candidates in FIELD_DEFS:
        out[key] = _flag_yes(p, candidates)
    for dk in dynamic_keys:
        out[f"extra_{dk}"] = "Yes" if _truthy_cell(p.get(dk)) else ""
    # RBPBasicPermission often encodes access only in permissionLongValue (no booleans).
    if not any(out[k] == "Yes" for k, _t, _c in FIELD_DEFS):
        plv = p.get("permissionLongValue")
        if plv is not None:
            try:
                lv = int(str(plv).rstrip("L").strip())
            except ValueError:
                lv = None
            if lv == -1:
                out["view"] = "Yes"
            elif lv is not None and lv != 0:
                out["granted"] = "Yes"
    return out


def merge_rows(a: dict[str, str], b: dict[str, str], flag_keys: list[str]) -> dict[str, str]:
    m = dict(a)
    for k in flag_keys:
        if b.get(k) == "Yes":
            m[k] = "Yes"
    return m


def filter_roles_by_name(
    rows: list[dict[str, Any]], substr: str
) -> list[dict[str, Any]]:
    if not substr.strip():
        return rows
    q = substr.strip().lower()
    out = [r for r in rows if q in role_display_name(r).lower()]
    if not out:
        names = [role_display_name(r) for r in rows[:15]]
        raise RuntimeError(
            f"No permission role matches filter {substr!r} (case-insensitive substring). "
            f"Example role names: {names!r}. Set env {ROLE_FILTER_ENV} or clear it for all roles."
        )
    return out


def write_role_assignment_excel(
    path: str,
    role_title: str,
    columns: list[dict[str, str]],
    matrix_rows: list[dict[str, str]],
) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Role"
    n_field = len(columns) - 3
    last_col = 3 + n_field
    # Row 1–2: match Permission Setting.xlsx (Type merged; B/C long label then short)
    ws.merge_cells(start_row=1, start_column=1, end_row=2, end_column=1)
    ws.cell(1, 1, "Type")
    ws.cell(1, 2, "Process Bundle Section Filter")
    ws.cell(2, 2, "Section")
    ws.cell(1, 3, "Permission Filter")
    ws.cell(2, 3, "Permission")
    # Role banner over field columns
    if last_col >= 4:
        ws.merge_cells(
            start_row=1, start_column=4, end_row=1, end_column=last_col
        )
        c = ws.cell(1, 4, role_title)
        c.alignment = Alignment(horizontal="center")
    # Row 2: Granted, Searchable, View, … (and any dynamic API fields)
    for i, col in enumerate(columns[3:], start=4):
        ws.cell(2, i, col.get("title", ""))
    keys = [c["key"] for c in columns]
    for ri, row in enumerate(matrix_rows, start=3):
        for ci, k in enumerate(keys, start=1):
            ws.cell(ri, ci, row.get(k, ""))
    for col in range(1, last_col + 1):
        ws.column_dimensions[get_column_letter(col)].width = min(18, 14 + col // 5)
    wb.save(path)


@dataclass
class RbpMatrixExportResult:
    payload: dict[str, Any]
    json_path: str
    excel_path: str
    error_count: int


def run_rbp_matrix_export(
    api_host: str,
    company: str,
    user: str,
    password: str,
    *,
    raw_json_path: str,
    excel_out_path: str,
    progress_callback: Callable[[int, int, int], None] | None = None,
    role_name_filter: str | None = None,
) -> RbpMatrixExportResult:
    base = api_host.rstrip("/")
    sess = basic_auth_session(user, password, company, base)
    filt = (role_name_filter or os.environ.get(ROLE_FILTER_ENV) or "").strip()

    logger.info("rbp_matrix_started", company=company, role_filter=filt or "(none)", max_roles_env=os.environ.get(MAX_ROLES_ENV))

    entity, id_field = discover_role_entity(sess, base, company)
    logger.info("rbp_entity_selected", entity=entity, id_field=id_field)

    if progress_callback:
        progress_callback(0, 0, 0)

    role_rows = fetch_all_roles(sess, base, company, entity)
    role_rows.sort(key=lambda r: role_display_name(r).lower())
    if filt:
        role_rows = filter_roles_by_name(role_rows, filt)
    max_r = effective_max_roles_export()
    before_cap = len(role_rows)
    if max_r is not None and len(role_rows) > max_r:
        role_rows = role_rows[:max_r]
    total_roles = len(role_rows)
    logger.info(
        "rbp_roles_after_filter",
        count=total_roles,
        filter=filt or None,
        max_roles_cap=max_r,
        before_cap=before_cap,
    )

    if total_roles == 0:
        raise RuntimeError("No permission roles to export after filter.")

    if progress_callback:
        progress_callback(0, max(total_roles, 1), 0)

    errors: list[dict[str, str]] = []
    all_perms: list[dict[str, Any]] = []
    role_titles: list[str] = []
    role_perm_batches: list[tuple[str, list[dict[str, Any]] | None, str | None]] = []
    rbp_diag: dict[str, Any] = {}

    for idx, rr in enumerate(role_rows):
        rtitle = role_display_name(rr)
        role_titles.append(rtitle)
        rid, perms, err = fetch_role_permissions(
            sess,
            base,
            company,
            entity,
            id_field,
            rr,
            diagnostics=rbp_diag if idx == 0 else None,
        )
        if err:
            errors.append({"roleId": rid, "roleName": rtitle, "error": err})
            role_perm_batches.append((rtitle, None, err))
            if progress_callback:
                progress_callback(idx + 1, total_roles, len(errors))
            continue
        assert perms is not None
        if perms and idx == 0:
            logger.info(
                "rbp_permission_sample_keys",
                keys=list(perms[0].keys())[:40],
                count=len(perms),
            )
        all_perms.extend(perms)
        role_perm_batches.append((rtitle, perms, None))
        if progress_callback:
            progress_callback(idx + 1, total_roles, len(errors))

    dynamic = collect_dynamic_flag_keys(all_perms)
    dyn_keys = tuple(dynamic)
    dyn_columns = [{"key": f"extra_{k}", "title": k, "headerGroup": ""} for k in dyn_keys]

    base_columns: list[dict[str, str]] = [
        {"key": "type", "title": "Type", "headerGroup": ""},
        {"key": "section", "title": "Section", "headerGroup": ""},
        {"key": "permission", "title": "Permission", "headerGroup": ""},
    ]
    for key, title, _c in FIELD_DEFS:
        base_columns.append({"key": key, "title": title, "headerGroup": ""})
    columns_meta = base_columns + dyn_columns

    flag_keys = [c["key"] for c in columns_meta[3:]]

    def sort_key_matrix(t: tuple[str, str, str]) -> tuple[int, str, str]:
        ty, sec, perm = t
        ty_order = 0 if ty.lower().startswith("user") else 1
        return (ty_order, sec.lower(), perm.lower())

    def build_ordered_matrix(perms: list[dict[str, Any]]) -> list[dict[str, str]]:
        merged_local: dict[tuple[str, str, str], dict[str, str]] = {}
        order_local: list[tuple[str, str, str]] = []
        for p in perms:
            flat = flatten_permission(p, dyn_keys)
            rk = row_key_tuple(p)
            if not rk[2] and not rk[1]:
                continue
            if rk not in merged_local:
                merged_local[rk] = flat
                order_local.append(rk)
            else:
                merged_local[rk] = merge_rows(merged_local[rk], flat, flag_keys)
        order_local.sort(key=sort_key_matrix)
        return [merged_local[k] for k in order_local]

    merged: dict[tuple[str, str, str], dict[str, str]] = {}
    order: list[tuple[str, str, str]] = []

    for p in all_perms:
        flat = flatten_permission(p, dyn_keys)
        rk = row_key_tuple(p)
        if not rk[2] and not rk[1]:
            continue
        if rk not in merged:
            merged[rk] = flat
            order.append(rk)
        else:
            merged[rk] = merge_rows(merged[rk], flat, flag_keys)

    order.sort(key=sort_key_matrix)
    matrix_rows = [merged[k] for k in order]

    role_matrices: list[dict[str, Any]] = []
    for rtitle, perms, err in role_perm_batches:
        if err is not None:
            role_matrices.append({"roleName": rtitle, "rows": [], "error": err})
        else:
            assert perms is not None
            role_matrices.append({"roleName": rtitle, "rows": build_ordered_matrix(perms)})

    out_payload: dict[str, Any] = {
        "layoutVersion": 3,
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "company": company,
        "apiHost": base,
        "entity": entity,
        "roleFilter": filt or None,
        "roleExportCap": max_r,
        "roleNames": role_titles,
        "columns": columns_meta,
        "rows": matrix_rows,
        "roleMatrices": role_matrices,
        "errors": errors,
        "dynamicFieldKeys": list(dyn_keys),
    }
    diag_out: dict[str, Any] = dict(rbp_diag) if rbp_diag else {}
    if len(matrix_rows) == 0:
        diag_out.setdefault(
            "hint",
            "No permission rows in the matrix. Check permissionRoleFallbackProbes (PermissionRole + permissionList) "
            "and entitySetProbes (RBPBasicPermission / RBPRule). httpStatus 200 with rowCount 0 everywhere usually means "
            "the API user cannot see RBP detail entities. Grant Administrator permissions such as Manage Role-Based "
            "Permission Access (see SAP KBA 3308639 / OData RBP entity access).",
        )
    if diag_out:
        out_payload["diagnostics"] = diag_out

    d = os.path.dirname(raw_json_path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(raw_json_path, "w", encoding="utf-8") as f:
        json.dump(out_payload, f, indent=2, ensure_ascii=False)

    excel_banner = role_titles[0] if len(role_titles) == 1 else "All roles (combined)"
    write_role_assignment_excel(
        excel_out_path,
        excel_banner,
        columns_meta,
        matrix_rows,
    )
    logger.info(
        "rbp_matrix_completed",
        permission_rows=len(matrix_rows),
        roles_exported=len(role_titles),
        dynamic_fields=len(dyn_keys),
        error_count=len(errors),
    )

    return RbpMatrixExportResult(
        payload=out_payload,
        json_path=raw_json_path,
        excel_path=excel_out_path,
        error_count=len(errors),
    )
