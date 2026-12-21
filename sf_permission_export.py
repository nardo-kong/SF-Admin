#!/usr/bin/env python3
"""
SAP SuccessFactors permission Dynamic Groups export (OData v2).

Auth: HTTP Basic with username@company_id:password (see SAP OData docs).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Literal
from urllib.parse import quote

import requests
from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from sf_defaults import DEFAULT_API_HOST, DEFAULT_COMPANY_ID
from app.logging_config import get_logger

logger = get_logger("sf_export")

PAGE_SIZE = 500
MAX_WORKERS = 6


def basic_auth_session(
    user: str, password: str, company_id: str, base: str = ""
) -> requests.Session:
    """SuccessFactors HTTP session.

    SuccessFactors no longer accepts basic auth against the API, so when an
    OAuth2 client certificate is configured (``.configure/sf_oauth.json``) this
    returns a bearer-token session instead.  ``password`` is then only a marker
    (``app.sf_oauth.SENTINEL``) and is never sent anywhere.
    """

    try:
        from app.sf_oauth import SENTINEL, is_enabled, oauth_session

        if password == SENTINEL or is_enabled():
            return oauth_session(api_host=base, company=company_id, user_id=user)
    except ImportError:  # CLI use outside the app package
        pass

    s = requests.Session()
    s.auth = (f"{user}@{company_id}", password)
    s.headers.update({"Accept": "application/json"})
    return s


def fetch_permission_groups_meta(
    sess: requests.Session, base: str, company: str, max_rows: int = 0
) -> list[dict[str, Any]]:
    """Return rows with groupID, groupName, userType, staticGroup (permission groups only)."""
    rows: list[dict[str, Any]] = []
    skip = 0
    while True:
        url = (
            f"{base}/odata/v2/DynamicGroup"
            f"?$format=json&$filter=groupType%20eq%20'permission'"
            f"&$select=groupID,groupName,userType,staticGroup"
            f"&$orderby=groupID&$top={PAGE_SIZE}&$skip={skip}"
            f"&company={company}"
        )
        r = sess.get(url, timeout=120)
        r.raise_for_status()
        data = r.json()
        batch = data.get("d", {}).get("results", [])
        if not batch:
            break
        for row in batch:
            rows.append(row)
            if max_rows and len(rows) >= max_rows:
                return rows
        if len(batch) < PAGE_SIZE:
            break
        skip += PAGE_SIZE
    return rows


def fetch_expanded_group(
    sess: requests.Session, base: str, company: str, group_id: str
) -> dict[str, Any]:
    url = f"{base}/odata/v2/getExpandedDynamicGroupById?groupId={group_id}L&$format=json&company={company}"
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = sess.get(url, timeout=120)
            if r.status_code in (429, 503) and attempt < 3:
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < 3:
                time.sleep(1.5 * (attempt + 1))
    assert last_err is not None
    raise last_err


def fetch_static_group_members(
    sess: requests.Session, base: str, company: str, group_id: str
) -> list[dict[str, Any]]:
    """Members for static permission groups (getExpanded is not available)."""
    url = (
        f"{base}/odata/v2/getUsersByDynamicGroup"
        f"?groupId={group_id}L&activeOnly=false&$format=json&company={company}"
    )
    r = sess.get(url, timeout=120)
    r.raise_for_status()
    data = r.json()
    return data.get("d", []) if isinstance(data.get("d"), list) else []


def row_from_meta_only(meta: dict[str, Any]) -> dict[str, Any]:
    """When expanded definition is unavailable (e.g. API: no basic filter)."""
    user_type = meta.get("userType")
    user_type_s = "" if user_type is None else str(user_type)
    static = meta.get("staticGroup")
    static_or_dyn = "Static" if static is True else "Dynamic" if static is False else ""
    return {
        "groupName": meta.get("groupName") or "",
        "grantedTarget": "",
        "userType": user_type_s,
        "staticOrDynamic": static_or_dyn,
        "locked": "",
        "includePeoplePool": "",
        "includeValues": "",
        "excludePeoplePool": "",
        "excludeValues": "",
        "comments": "",
    }


class LabelResolver:
    """Resolve Dynamic Group DGFieldValue IDs to human-readable labels via OData."""

    def __init__(
        self,
        user: str,
        password: str,
        company: str,
        base: str,
        locale: str = "en_US",
    ) -> None:
        self._user = user
        self._password = password
        self.company = company
        self.base = base.rstrip("/")
        self.locale = locale
        self._tls = threading.local()
        self._lock = threading.Lock()
        self._cache: dict[str, str] = {}
        self._miss: set[str] = set()

    def _thread_session(self) -> requests.Session:
        s = getattr(self._tls, "session", None)
        if s is None:
            self._tls.session = basic_auth_session(
                self._user, self._password, self.company, self.base
            )
        return self._tls.session  # type: ignore[return-value]

    def _cached(self, key: str) -> str | None | Literal[False]:
        """Return str if resolved, None if known miss, False if not yet tried."""
        with self._lock:
            if key in self._miss:
                return None
            if key in self._cache:
                return self._cache[key]
        return False

    def _store(self, key: str, value: str | None) -> None:
        with self._lock:
            if value:
                self._cache[key] = value
            else:
                self._miss.add(key)

    def _get(self, path: str) -> dict[str, Any] | None:
        sep = "&" if "?" in path else "?"
        if "company=" not in path:
            path = f"{path}{sep}company={self.company}"
        url = f"{self.base}{path}"
        r = self._thread_session().get(url, timeout=120)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def _pick_label_from_labels(self, results: list[dict[str, Any]]) -> str:
        by_loc = {x.get("locale"): x.get("label") for x in results}
        for loc in (self.locale, "en_US", "en_GB"):
            if loc in by_loc and by_loc[loc]:
                return str(by_loc[loc])
        for x in results:
            if x.get("label"):
                return str(x["label"])
        return ""

    def _fo_name(self, row: dict[str, Any]) -> str:
        for k in (
            "name_localized",
            "name_defaultValue",
            "name_en_GB",
            "name",
            "cust_legacyName_localized",
            "cust_legacyName_defaultValue",
            "cust_legacyName_en_GB",
        ):
            v = row.get(k)
            if v and str(v).strip():
                return str(v).strip()
        return ""

    def _query_fo_entity(
        self, entity: str, external_code: str, cache_prefix: str
    ) -> str | None:
        ec = external_code.replace("'", "''")
        key = f"{cache_prefix}:{external_code}"
        hit = self._cached(key)
        if hit is not False:
            return hit
        filt = f"externalCode eq '{ec}' and status eq 'A'"
        if entity == "FODivision":
            sel = (
                "name,name_defaultValue,name_en_GB,name_localized,"
                "cust_legacyName_localized,cust_legacyName_defaultValue,cust_legacyName_en_GB,externalCode"
            )
        elif entity == "FODepartment":
            sel = "name,name_localized,name_defaultValue,name_en_GB,externalCode"
        else:
            sel = "name,name_localized,name_defaultValue,name_en_GB,externalCode"
        q = (
            f"/odata/v2/{entity}?$format=json&$filter={quote(filt)}"
            f"&$orderby=startDate desc&$top=1&$select={sel}"
        )
        data = self._get(q)
        rows = (data or {}).get("d", {}).get("results") or []
        if not rows:
            self._store(key, None)
            return None
        name = self._fo_name(rows[0])
        ext = rows[0].get("externalCode") or external_code
        out = f"{name} ({ext})" if name else f"({ext})"
        self._store(key, out)
        return out

    def _grade_group(self, external_code: str) -> str | None:
        key = f"grade:{external_code}"
        hit = self._cached(key)
        if hit is not False:
            return hit
        ec = external_code.replace("'", "''")
        filt = f"externalCode eq '{ec}'"
        q = (
            f"/odata/v2/cust_GradeGroup?$format=json&$filter={quote(filt)}"
            f"&$orderby=effectiveStartDate desc&$top=1"
            f"&$select=externalCode,externalName_defaultValue,externalName_localized,externalName_en_GB"
        )
        data = self._get(q)
        rows = (data or {}).get("d", {}).get("results") or []
        if not rows:
            self._store(key, None)
            return None
        row = rows[0]
        nm = (
            row.get("externalName_defaultValue")
            or row.get("externalName_localized")
            or row.get("externalName_en_GB")
            or ""
        )
        ext = row.get("externalCode") or external_code
        out = f"{str(nm).strip()} ({ext})" if nm else f"({ext})"
        self._store(key, out)
        return out

    def _picklist_option(
        self, option_id: str, *, include_external_code: bool = True
    ) -> str | None:
        key = f"po:{option_id}:{'1' if include_external_code else '0'}"
        hit = self._cached(key)
        if hit is not False:
            return hit
        q = (
            f"/odata/v2/PicklistOption({option_id}L)?$format=json"
            f"&$expand=picklistLabels&$select=id,externalCode,localeLabel"
        )
        data = self._get(q)
        if not data or "d" not in data:
            self._store(key, None)
            return None
        d = data["d"]
        ext = str(d.get("externalCode") or "").strip()
        loc_label = (d.get("localeLabel") or "").strip()
        labels = (d.get("picklistLabels") or {}).get("results") or []
        label = self._pick_label_from_labels(labels) if labels else loc_label
        if not label and not ext:
            self._store(key, None)
            return None
        if include_external_code and label and ext:
            out = f"{label} ({ext})"
        elif label:
            out = label
        else:
            out = f"({ext})"
        self._store(key, out)
        return out

    def format_dg_field_value(self, field: dict[str, Any], val: dict[str, Any]) -> str:
        fv_raw = val.get("fieldValue")
        fv = "" if fv_raw is None else str(fv_raw).strip()
        ec_raw = val.get("externalCode")
        ecs = None if ec_raw is None else str(ec_raw).strip()
        if ecs == "":
            ecs = None

        picklist_id = field.get("picklistId")
        fname = (field.get("name") or "").lower()
        label = (field.get("label") or "").lower()
        dtype = (field.get("dataType") or "").lower()

        if dtype == "boolean":
            return "Yes" if fv in ("true", "True", "1") else "No" if fv else fv

        if dtype == "string" and fv and not fv.isdigit():
            return fv

        if picklist_id and fv.isdigit():
            emp_cls = picklist_id == "EMPLOYEECLASS" or "employee class" in label
            resolved = self._picklist_option(
                fv, include_external_code=not emp_cls
            )
            if resolved:
                return resolved

        if fname.endswith("$company") or "legal entity" in label:
            if ecs:
                r = self._query_fo_entity("FOCompany", ecs, "foco")
                if r:
                    return r
            return fv or (ecs or "")

        if "custom-string13" in fname or "grade group" in label:
            if ecs:
                r = self._grade_group(ecs)
                if r:
                    return r
            return fv or (ecs or "")

        if fname.endswith("$division") or (
            "division" in label and "first level" in label
        ):
            if ecs:
                r = self._query_fo_entity("FODivision", ecs, "fodiv")
                if r:
                    return r
            return fv or (ecs or "")

        if fname.endswith("$department") or (
            "department" in label and "second level" in label
        ):
            if ecs:
                r = self._query_fo_entity("FODepartment", ecs, "fodep")
                if r:
                    return r
            return fv or (ecs or "")

        if fv.isdigit():
            resolved = self._picklist_option(fv)
            if resolved:
                return resolved

        if ecs and fv:
            return f"{ecs} ({fv})"
        return fv or ecs or ""


def row_from_static_group(
    meta: dict[str, Any], members: list[dict[str, Any]]
) -> dict[str, Any]:
    user_type = meta.get("userType")
    user_type_s = "" if user_type is None else str(user_type)
    # Prefer person GUID without dashes (matches common SF workbooks); fallback to userId
    vals: list[str] = []
    for m in members:
        g = m.get("personGUID")
        if g:
            vals.append(str(g).replace("-", "").upper())
        else:
            uid = m.get("userId") or m.get("userName")
            if uid:
                vals.append(str(uid))
    joined = ", ".join(vals)
    max_cell = 32000
    if len(joined) > max_cell:
        joined = joined[: max_cell - 40] + f"... (truncated, {len(vals)} members)"

    return {
        "groupName": meta.get("groupName") or "",
        "grantedTarget": "",
        "userType": user_type_s,
        "staticOrDynamic": "Static",
        "locked": "",
        "includePeoplePool": "User ID",
        "includeValues": joined,
        "excludePeoplePool": "",
        "excludeValues": "",
        "comments": "",
    }


def collect_pool_columns(
    pools_block: dict[str, Any] | None, resolver: LabelResolver
) -> tuple[str, str]:
    """Return (people_pool_labels, people_pool_values) for template columns H/I or J/K."""
    if not pools_block:
        return "", ""
    results = pools_block.get("results") or pools_block.get("d", {}).get("results")
    if not results:
        return "", ""

    segments_label: list[str] = []
    segments_value: list[str] = []

    for pool in results:
        filters = (pool.get("filters") or {}).get("results") or []
        for filt in filters:
            field = filt.get("field") or {}
            label = (field.get("label") or field.get("name") or "").strip()
            values: list[str] = []
            for expr in (filt.get("expressions") or {}).get("results") or []:
                for v in (expr.get("values") or {}).get("results") or []:
                    fv = v.get("fieldValue")
                    ext = v.get("externalCode")
                    if fv is not None and str(fv).strip():
                        values.append(resolver.format_dg_field_value(field, v))
                    elif ext is not None and str(ext).strip():
                        values.append(resolver.format_dg_field_value(field, v))
            # de-dupe preserving order
            seen: set[str] = set()
            uniq = []
            for x in values:
                if x not in seen:
                    seen.add(x)
                    uniq.append(x)
            if label or uniq:
                segments_label.append(label or "(pool)")
                segments_value.append(", ".join(uniq) if uniq else "")

    if not segments_label:
        return "", ""

    return " | ".join(segments_label), " | ".join(segments_value)


def row_from_expanded(payload: dict[str, Any], resolver: LabelResolver) -> dict[str, Any]:
    d = payload.get("d", payload)
    name = d.get("groupName") or ""
    user_type = d.get("userType")
    user_type_s = "" if user_type is None else str(user_type)
    static = d.get("staticGroup")
    static_or_dyn = "Static" if static is True else "Dynamic" if static is False else ""

    inc_h, inc_i = collect_pool_columns(d.get("dgIncludePools"), resolver)
    exc_j, exc_k = collect_pool_columns(d.get("dgExcludePools"), resolver)

    return {
        "groupName": name,
        "grantedTarget": "",
        "userType": user_type_s,
        "staticOrDynamic": static_or_dyn,
        "locked": "",
        "includePeoplePool": inc_h,
        "includeValues": inc_i,
        "excludePeoplePool": exc_j,
        "excludeValues": exc_k,
        "comments": "",
    }


def apply_permission_group_headers(ws: Worksheet) -> None:
    """Rows 1–4 match the SAPSF workbook Permission Group tab layout."""
    ws.cell(1, 1, "JUMP BACK TO TOC")
    ws.cell(2, 1, "Permission Group")
    ws.cell(3, 3, "Group Name")
    ws.cell(3, 4, "Granted / Target")
    ws.cell(3, 5, "User Type")
    ws.cell(3, 6, "Static Or Dynamic")
    ws.cell(3, 7, "Locked")
    ws.cell(3, 8, "Choose Group Members")
    ws.cell(3, 10, "Exclude these people from the group")
    ws.cell(3, 12, "Comments")
    ws.cell(4, 8, "People Pool")
    ws.cell(4, 10, "People Pool")


def write_excel(out_path: str, rows: list[dict[str, Any]]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Permission Group"
    apply_permission_group_headers(ws)
    start_row = 5
    for i, row in enumerate(rows):
        r = start_row + i
        ws.cell(r, 3, row["groupName"])
        ws.cell(r, 4, row["grantedTarget"] or None)
        ws.cell(r, 5, row["userType"] or None)
        ws.cell(r, 6, row["staticOrDynamic"] or None)
        ws.cell(r, 7, row["locked"] or None)
        ws.cell(r, 8, row["includePeoplePool"] or None)
        ws.cell(r, 9, row["includeValues"] or None)
        ws.cell(r, 10, row["excludePeoplePool"] or None)
        ws.cell(r, 11, row["excludeValues"] or None)
        ws.cell(r, 12, row["comments"] or None)
    wb.save(out_path)


def write_text_summary(out_path: str, rows: list[dict[str, Any]]) -> None:
    lines = [
        "SAP SuccessFactors — Permission Groups (groupType=permission)",
        "Columns: GroupName | UserType | StaticOrDynamic | IncludePool | IncludeValues | ExcludePool | ExcludeValues",
        "",
    ]
    for row in rows:
        lines.append(
            "\t".join(
                [
                    str(row.get("groupName", "")),
                    str(row.get("userType", "")),
                    str(row.get("staticOrDynamic", "")),
                    str(row.get("includePeoplePool", "")),
                    str(row.get("includeValues", "")),
                    str(row.get("excludePeoplePool", "")),
                    str(row.get("excludeValues", "")),
                ]
            )
        )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


@dataclass
class PermissionGroupExportResult:
    payload: dict[str, Any]
    excel_rows: list[dict[str, Any]]
    json_path: str
    excel_path: str
    txt_path: str
    error_count: int


def ping_sf_credentials(
    api_host: str, company: str, user: str, password: str
) -> None:
    """Verify credentials with a minimal DynamicGroup OData request."""
    base = api_host.rstrip("/")
    sess = basic_auth_session(user, password, company, base)
    fetch_permission_groups_meta(sess, base, company, max_rows=1)


def run_permission_group_export(
    api_host: str,
    company: str,
    user: str,
    password: str,
    *,
    raw_json_path: str,
    raw_txt_path: str,
    excel_out_path: str,
    workers: int = MAX_WORKERS,
    limit: int = 0,
    omit_full_odata: bool = False,
    progress_callback: Callable[[int, int, int], None] | None = None,
    log_print: Callable[[str], None] | None = None,
) -> PermissionGroupExportResult:
    """
    Fetch permission groups and write JSON, text summary, and Excel.
    progress_callback(done, total, error_count) optional.
    """
    base = api_host.rstrip("/")
    logger.info("export_started", company=company, api_host=base, limit=limit if limit else "unlimited")
    for p in (raw_json_path, raw_txt_path, excel_out_path):
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)

    sess = basic_auth_session(user, password, company, base)
    resolver = LabelResolver(user, password, company, base)

    logger.info("fetching_permission_groups")
    metas = fetch_permission_groups_meta(
        sess, base, company, max_rows=limit if limit else 0
    )
    logger.info("permission_groups_found", count=len(metas))
    total_groups = len(metas)
    if progress_callback:
        progress_callback(0, total_groups, 0)

    raw_records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    lock = threading.Lock()
    total = total_groups

    def job(meta: dict[str, Any]) -> tuple[str, dict[str, Any] | None, str | None]:
        gid = str(meta.get("groupID", ""))
        try:
            if meta.get("staticGroup") is True:
                members = fetch_static_group_members(sess, base, company, gid)
                row = row_from_static_group(meta, members)
                payload = {
                    "d": {
                        "source": "static",
                        "groupID": gid,
                        "members": members,
                    }
                }
                return gid, {"row": row, "payload": payload}, None
            try:
                payload = fetch_expanded_group(sess, base, company, gid)
                row = row_from_expanded(payload, resolver)
                return gid, {"row": row, "payload": payload}, None
            except requests.HTTPError as he:
                body = ""
                if he.response is not None:
                    body = he.response.text or ""
                if he.response is not None and he.response.status_code == 400:
                    if "no basic filter" in body.lower():
                        row = row_from_meta_only(meta)
                        payload = {
                            "d": {
                                "source": "meta_only",
                                "reason": "no_basic_filter",
                                "groupID": gid,
                            }
                        }
                        return gid, {"row": row, "payload": payload}, None
                raise
        except Exception as e:  # noqa: BLE001
            return gid, None, str(e)

    done = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(job, meta): meta for meta in metas}
        for fut in as_completed(futs):
            gid, result, err = fut.result()
            with lock:
                done += 1
                cur = done
            if err:
                with lock:
                    errors.append({"groupID": gid, "error": err})
                if progress_callback:
                    progress_callback(cur, total, len(errors))
                if cur % 50 == 0 or cur == total:
                    elapsed = time.time() - t0
                    logger.info("export_progress", done=cur, total=total, elapsed_sec=round(elapsed), error_count=len(errors))
                continue
            assert result is not None
            row = result["row"]
            payload = result["payload"]
            if omit_full_odata:
                rec = {"groupID": gid, "excelRow": row}
            else:
                rec = {"groupID": gid, "odata": payload, "excelRow": row}
            with lock:
                raw_records.append(rec)
            if progress_callback:
                progress_callback(cur, total, len(errors))
            if cur % 50 == 0 or cur == total:
                elapsed = time.time() - t0
                with lock:
                    ec = len(errors)
                logger.info("export_progress", done=cur, total=total, elapsed_sec=round(elapsed), error_count=ec)

    raw_records.sort(key=lambda x: int(x["groupID"]))

    groups_out: list[dict[str, Any]] = []
    for rec in raw_records:
        if omit_full_odata:
            groups_out.append({"groupID": rec["groupID"], "excelRow": rec["excelRow"]})
        else:
            groups_out.append(rec)

    out_payload = {
        "exportedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "company": company,
        "apiHost": base,
        "count": len(raw_records),
        "errors": errors,
        "groups": groups_out,
    }
    with open(raw_json_path, "w", encoding="utf-8") as f:
        json.dump(out_payload, f, indent=2, ensure_ascii=False)

    logger.info("export_json_written", path=raw_json_path)
    if errors:
        err_path = raw_json_path.replace(".json", "_errors.json")
        with open(err_path, "w", encoding="utf-8") as f:
            json.dump(errors, f, indent=2, ensure_ascii=False)
        logger.warning("export_errors_written", path=err_path, count=len(errors))

    excel_rows = [x["excelRow"] for x in raw_records]
    write_text_summary(raw_txt_path, excel_rows)
    logger.info("export_txt_written", path=raw_txt_path)
    write_excel(excel_out_path, excel_rows)
    logger.info("export_excel_written", path=excel_out_path, row_count=len(excel_rows))

    logger.info("export_completed", total_groups=len(raw_records), error_count=len(errors))
    return PermissionGroupExportResult(
        payload=out_payload,
        excel_rows=excel_rows,
        json_path=raw_json_path,
        excel_path=excel_out_path,
        txt_path=raw_txt_path,
        error_count=len(errors),
    )
