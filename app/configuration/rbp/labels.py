"""Permission label dictionary from SF's ``getPermissionMetadata`` function import.

Python port of sf-odata ``scripts/lib/rbp-labels.js``.  ``RBPRole?$expand=permissions``
returns only the permission-table values (``permissionType`` / ``permissionStringValue``);
the human labels the SF screens show come from

    GET /odata/v2/getPermissionMetadata?locale='en_GB'&$format=json

whose payload is one ~4 MB XML string.  Two indexes are returned as a plain dict keyed by
``"<permType>|<stringValue>"`` (raw and suffix-stripped), each value shaped::

    {"section": ..., "permission": ..., "level": ..., "sub": ...,
     "group": ..., "entity": ...}
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.logging_config import get_logger

logger = get_logger("configuration.rbp.labels")

LEVELS = [
    # EC import permissions carry their own action words; matched before the generic ones.
    "business_rules_for_ec_imports", "no_overwrite_for_ec_imports",
    "forward_propagation_for_ec_imports", "workflows_for_ec_imports",
    "rbp_for_imports_types",
    "view_current", "view_history", "edit_insert", "import_export", "edit_or_insert",
    "searchable", "search", "import", "correct", "create", "delete", "view", "read", "write", "edit",
]

_EC_RE = re.compile(r"^(.*_ec_comp_int)_(read|write)$", re.IGNORECASE)
_CDATA_RE = re.compile(r'<content language="[^"]*"><!\[CDATA\[([\s\S]*?)\]\]></content>')


def strip_level(value: str) -> tuple[str, str]:
    """Return (base, suffix) — ``$_personalInfo_read`` -> (``$_personalInfo``, ``read``)."""
    low = str(value).lower()
    ec = _EC_RE.match(str(value))
    if ec:
        return ec.group(1), ec.group(2).lower()
    for suffix in LEVELS:
        if low.endswith(f"_{suffix}") and len(value) > len(suffix) + 1:
            return value[: -(len(suffix) + 1)], suffix
    return value, ""


def decode_xml_string(raw: str) -> str:
    return str(raw).replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")


def _cdata(block: str) -> str:
    m = _CDATA_RE.search(block or "")
    return m.group(1).strip() if m else ""


_CATEGORY_RE = re.compile(r'<category name="([^"]+)">([\s\S]*?)</category>')
_GROUP_RE = re.compile(r"<none-all-other-permission>([\s\S]*?)</none-all-other-permission>")
_CONTENT_RE = re.compile(r'<content language="[^"]*"><!\[CDATA\[[\s\S]*?\]\]></content>')
_ITEM_RE = re.compile(r"<permission-item ([^>]*)>([\s\S]*?)</permission-item>")
_PERM_TYPE_RE = re.compile(r'perm-type="([^"]*)"')
_PERM_VALUE_RE = re.compile(r'permission-string-value="([^"]*)"')
_FIELD_RE = re.compile(r"<field-permission>([\s\S]*?)</field-permission>")
_FIELD_ID_RE = re.compile(r'<field-id id="([^"]+)">([\s\S]*?)</field-id>')
_FIELD_ACTION_RE = re.compile(r'<field-action id="([^"]+)"[^>]*>([\s\S]*?)</field-action>')
_OBJECT_RE = re.compile(r"<object-permission>([\s\S]*?)</object-permission>")
_OBJECT_ID_RE = re.compile(r'<object-id id="([^"]+)">([\s\S]*?)</object-id>')
_OBJECT_ACTION_RE = re.compile(r'<object-action type="([^"]+)"[^>]*>([\s\S]*?)</object-action>')


def parse_permission_metadata(xml: str) -> dict[str, dict[str, Any]]:
    """Parse the getPermissionMetadata XML into a label index (plain dict)."""
    raw: dict[str, dict[str, Any]] = {}

    for cat in _CATEGORY_RE.finditer(xml):
        body = cat.group(2)
        tail = body.split("</permissions>")[-1] if "</permissions>" in body else ""
        section_label = _cdata(tail) or cat.group(1)

        def add(
            type_: str,
            value: str,
            permission: str,
            level: str,
            extra: dict[str, Any] | None = None,
        ) -> None:
            if not type_ or not value:
                return
            base, suffix = strip_level(value)
            sub = re.sub(r"^\$_", "", base)
            if not sub or re.fullmatch(r"all", sub, re.IGNORECASE):
                sub = type_
            info: dict[str, Any] = {
                "section": section_label,
                "permission": permission,
                "level": level,
                "sub": sub,
            }
            if extra:
                info.update(extra)
            key = f"{type_}|{value}"
            if key not in raw:
                raw[key] = info
            base_key = f"{type_}|{base}"
            if base_key not in raw:
                raw[base_key] = {**info, "level": level or suffix or "Granted"}

        # -- <none-all-other-permission> groups: the group label is the LAST message ------
        group_of: dict[str, dict[str, Any]] = {}
        for gb in _GROUP_RE.finditer(body):
            block = gb.group(1)
            msgs = _CONTENT_RE.findall(block)
            group_label = _cdata(msgs[-1]) if msgs else ""
            a_start = block.find("<all-permission>")
            a_end = block.find("</all-permission>")
            for im in _ITEM_RE.finditer(block):
                v = _PERM_VALUE_RE.search(im.group(1))
                t = _PERM_TYPE_RE.search(im.group(1))
                if not v or not t:
                    continue
                is_all = a_start >= 0 and a_end > a_start and a_start < im.start() < a_end
                group_of[f"{t.group(1)}|{v.group(1)}"] = {"label": group_label, "isAll": is_all}

        # -- field-level (MDF) permissions -------------------------------------------------
        for fm in _FIELD_RE.finditer(body):
            fb = fm.group(1)
            fid = _FIELD_ID_RE.search(fb)
            field_label = _cdata(fid.group(2)) if fid else ""
            actions = [
                {"index": a.start(), "end": a.end(), "label": _cdata(a.group(2))}
                for a in _FIELD_ACTION_RE.finditer(fb)
            ]
            for idx, act in enumerate(actions):
                stop = actions[idx + 1]["index"] if idx + 1 < len(actions) else len(fb)
                scope = fb[act["end"]:stop]
                for it in _ITEM_RE.finditer(scope):
                    tm = _PERM_TYPE_RE.search(it.group(1))
                    vm = _PERM_VALUE_RE.search(it.group(1))
                    if not tm or not vm:
                        continue
                    item_label = _cdata(it.group(2))
                    add(
                        tm.group(1),
                        vm.group(1),
                        field_label or act["label"],
                        item_label or act["label"],
                        {"entity": (fid.group(1).split("_")[0] if fid else "")},
                    )

        # -- EC import / object permissions ------------------------------------------------
        for om in _OBJECT_RE.finditer(body):
            ob = om.group(1)
            oid = _OBJECT_ID_RE.search(ob)
            object_label = _cdata(oid.group(2)) if oid else ""
            for am in _OBJECT_ACTION_RE.finditer(ob):
                action_label = _cdata(am.group(2))
                scope = ob[am.start():]
                for it in _ITEM_RE.finditer(scope):
                    tm = _PERM_TYPE_RE.search(it.group(1))
                    vm = _PERM_VALUE_RE.search(it.group(1))
                    if not tm or not vm:
                        continue
                    item_label = _cdata(it.group(2))
                    add(tm.group(1), vm.group(1), object_label or action_label, item_label or action_label)

        # -- plain permission items --------------------------------------------------------
        for it in _ITEM_RE.finditer(body):
            tm = _PERM_TYPE_RE.search(it.group(1))
            vm = _PERM_VALUE_RE.search(it.group(1))
            if not tm or not vm:
                continue
            group = group_of.get(f"{tm.group(1)}|{vm.group(1)}")
            if group and group["isAll"]:
                # Level 3 = group ("Functional Permissions"), level 4 = "All".
                add(tm.group(1), vm.group(1), "All", "All", {"group": group["label"]})
            elif group:
                add(tm.group(1), vm.group(1), _cdata(it.group(2)), "Granted", {"group": group["label"]})
            else:
                add(tm.group(1), vm.group(1), _cdata(it.group(2)), "Granted")

    return raw


def fetch_permission_labels(sess: Any, base: str, company: str, locale: str = "en_GB") -> dict[str, dict[str, Any]]:
    """Fetch getPermissionMetadata from SF and return the parsed label index."""
    url = f"{base.rstrip('/')}/odata/v2/getPermissionMetadata?locale='{locale}'&$format=json&company={company}"
    r = sess.get(url, timeout=180)
    if r.status_code != 200:
        raise RuntimeError(f"getPermissionMetadata HTTP {r.status_code}: {str(r.text)[:200]}")
    payload = r.json()
    xml = decode_xml_string((payload.get("d") or {}).get("getPermissionMetadata") or "")
    return parse_permission_metadata(xml)
