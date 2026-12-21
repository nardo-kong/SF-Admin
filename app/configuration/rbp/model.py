"""Pure model assembly for the RBP permission workbook.

Python port of the model builder in sf-odata ``scripts/commands/rbp-workbook.js``
(``assembleModel`` + ``mapRuleToGrant`` + ``splitPermission`` + ``parsePools``).
No network access here: the input is the ``raw`` dictionary captured by
:mod:`app.configuration.rbp.capture`, and the output is the same model dict the
CLI builds — the sheet renderers and the UI both read it.
"""

from __future__ import annotations

import re
from typing import Any

# --------------------------------------------------------------------- constants

# Final Permission Setting sub-columns (order matters: it is the Excel order).
SETTING_SUBCOLUMNS = [
    "view", "Edit or Edit/Insert", "View History", "View Current", "Correct", "Delete",
    "All", "Import or Import/Export", "Create", "Searchable",
    "Allow overwrite for NO_OVERWRITE fields", "Target Population", "Forward Propagation",
    "Grant", "Business Rules", "Workflows",
]

# SF action label → workbook column.  Anything unmapped lands in Grant.
ACTION_TO_COLUMN = {
    "View": "view",
    "Edit": "Edit or Edit/Insert",
    "Edit/Insert": "Edit or Edit/Insert",
    "Insert": "Edit or Edit/Insert",
    "View History": "View History",
    "View Current": "View Current",
    "Correct": "Correct",
    "Delete": "Delete",
    "All": "All",
    "Import": "Import or Import/Export",
    "Create": "Create",
    "Searchable": "Searchable",
    "Allow overwrite for NO_OVERWRITE fields": "Allow overwrite for NO_OVERWRITE fields",
    "Target Population": "Target Population",
    "Forward Propagation": "Forward Propagation",
    "Business Rules": "Business Rules",
    "Workflows": "Workflows",
    "Grant": "Grant",
    "Use": "Grant",
    "Granted": "Grant",
}

# Level 3 heading for EC field permissions when SF's permission metadata carries no group label.
# The labels are the EntitySet sap:label values from $metadata (e.g. EmpJob = Job Information).
ENTITY_LABELS = {
    "jobInfo": "Job Information",
    "employmentInfo": "Employment Information",
    "compInfo": "Compensation Information",
    "personalInfo": "Personal Information",
    "homeAddress": "Address Information",
    "jobRelationsInfo": "Job Relationships",
    "personRelationshipInfo": "Dependants",
    "nationalIdCard": "National ID Information",
    "workPermitInfo": "Work Permit Information",
    "phoneInfo": "Phone Information",
    "emailInfo": "Email Information",
    "emergencyContactPrimary": "Primary Emergency Contact",
    "globalInfo": "Global Information",
    "globalAssignmentInfo": "Secondment Information",
    "payComp": "Pay Components",
    "payCompGroup": "Pay Component Group",
    "payComponentNonRecurring": "Pay Component Non Recurring",
    "eventReason": "Event Reasons",
}

RELATION_LABELS = {
    "EM": "Manager",
    "EH": "HR Manager",
    "EX": "Matrix Manager",
    "EA": "Second Manager",
    "EC": "Custom Manager",
    "DELEGATE1": "Delegate",
    "GA_HOME": "Global Assignment Home Manager",
    "GA_HOST": "Global Assignment Host Manager",
    "GA_HOME_HR": "Global Assignment Home HR Manager",
    "GA_HOST_HR": "Global Assignment Host HR Manager",
}

FILTER_LABELS = {
    "SELF": "Granted User (Self)",
    "DIVISION": "Granted Users Division / First Level Department",
    "DEPARTMENT": "Granted Users Department / Second Level Department",
    "LOCATION": "Granted Users Location",
}

LEVEL_SUFFIXES = [
    ("business_rules_for_ec_imports", "Business Rules"),
    ("no_overwrite_for_ec_imports", "Allow overwrite for NO_OVERWRITE fields"),
    ("forward_propagation_for_ec_imports", "Forward Propagation"),
    ("workflows_for_ec_imports", "Workflows"),
    ("rbp_for_imports_types", "Target Population"),
    ("view_current", "View Current"),
    ("view_history", "View History"),
    ("edit_insert", "Edit/Insert"),
    ("import_export", "Import or Import/Export"),
    ("edit_or_insert", "Edit or Edit/Insert"),
    ("searchable", "Searchable"),
    ("search", "Searchable"),
    ("import", "Import or Import/Export"),
    ("correct", "Correct"),
    ("create", "Create"),
    ("delete", "Delete"),
    ("view", "View"),
    ("read", "View"),
    ("write", "Edit or Edit/Insert"),
    ("edit", "Edit or Edit/Insert"),
]

# --------------------------------------------------------------------- collation

# ICU root collation for ASCII, as JavaScript's String.prototype.localeCompare uses:
# punctuation before digits before letters, case-insensitive at the primary level with
# lowercase sorting before uppercase as the tertiary tie-break.  Implemented locally so
# the ordering is identical on macOS and Linux regardless of the system locale.
_COLLATE_ORDER = " _-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$0123456789"
_COLLATE_SPECIAL = {
    "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u00a0": " ",
}
_COLLATE_WEIGHTS: dict[str, int] = {}


def _build_weights() -> None:
    rank = 0
    for ch in _COLLATE_ORDER:
        _COLLATE_WEIGHTS[ch] = rank
        rank += 1
    for ch in "abcdefghijklmnopqrstuvwxyz":
        _COLLATE_WEIGHTS[ch] = rank
        _COLLATE_WEIGHTS[ch.upper()] = rank
        rank += 1


_build_weights()


def _collate_base(ch: str) -> str:
    import unicodedata

    if ch in _COLLATE_SPECIAL:
        ch = _COLLATE_SPECIAL[ch]
    decomp = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
    return decomp if len(decomp) == 1 else ch


def collate_key(value: Any) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Sort key matching JS ``String.prototype.localeCompare`` (ICU root, ASCII)."""
    text = str(value if value is not None else "")
    primary: list[int] = []
    tertiary: list[int] = []
    for ch in text:
        base = _collate_base(ch)
        weight = _COLLATE_WEIGHTS.get(base)
        primary.append(weight if weight is not None else 1000 + ord(base))
        tertiary.append(1 if base.isupper() else 0)
    return tuple(primary), tuple(tertiary)


def collate_sort(values: list[str]) -> list[str]:
    return sorted(values, key=collate_key)


# --------------------------------------------------------------------- helpers


def sf_date(v: Any) -> str:
    m = re.search(r"/Date\((-?\d+)\)/", str(v or ""))
    if not m:
        return ""
    import datetime

    return datetime.datetime.fromtimestamp(
        int(m.group(1)) / 1000, tz=datetime.timezone.utc
    ).strftime("%Y-%m-%d")


def join_names(items: list[dict[str, Any]] | None, field: str = "groupName") -> str:
    names = [str(g.get(field)) for g in (items or []) if g.get(field)]
    return ",\n".join(names) if names else ""


def relation_label(code: str) -> str:
    return RELATION_LABELS.get(code, code)


def yes_no(v: Any) -> str:
    if v is True:
        return "Yes"
    if v is False:
        return "No"
    return ""


def _level(v: Any) -> str:
    if v is None:
        return ""
    if not isinstance(v, bool) and v == 32767:
        return "All"
    return str(v)


def is_admin_permission_type(type_: str | None) -> bool:
    t = str(type_ or "").lower()
    return bool(re.search(r"admin|^sys_|_sys_|^api_|manage_|^actionsearch|^sac_|^ad_hoc_|^analytics", t))


def split_permission(raw: Any) -> dict[str, str]:
    value = str(raw or "")
    ec = re.match(r"^(.*_ec_comp_int)_(read|write)$", value, re.IGNORECASE)
    if ec:
        return {
            "base": ec.group(1),
            "level": "View" if ec.group(2).lower() == "read" else "Edit or Edit/Insert",
        }
    low = value.lower()
    for suffix, column in LEVEL_SUFFIXES:
        if low.endswith(f"_{suffix}") and len(value) > len(suffix) + 1:
            return {"base": value[: -(len(suffix) + 1)], "level": column}
    return {"base": value, "level": "Granted"}


_COND_RE = re.compile(r"^(.*?)\s*(<=|>=|<>|!=|=|<|>)\s*(.*)$")


def parse_pools(pools: list[str] | None) -> dict[str, str]:
    slot_kinds: list[str] = []
    slot_values: list[str] = []
    for raw in pools or []:
        parts = re.split(r"\s+AND\s+", str(raw).strip())
        kinds: list[str] = []
        values: list[str] = []
        for part in parts:
            text = part.strip()
            if text.startswith("(") and text.endswith(")"):
                text = text[1:-1]
            cond = _COND_RE.match(text)
            if not cond:
                kinds.append(text.strip())
                continue
            field, op, value = cond.group(1), cond.group(2), cond.group(3)
            kinds.append(field.strip() if op == "=" else f"{field.strip()} {op}")
            if value.strip():
                values.append(value.strip())
        slot_kinds.append(" (AND) ".join(kinds))
        slot_values.append(" (AND) ".join(values))

    def dedupe(lst: list[str]) -> list[str]:
        out: list[str] = []
        for v in lst:
            if v and v not in out:
                out.append(v)
        return out

    return {"kinds": " (OR) ".join(dedupe(slot_kinds)), "values": " (OR) ".join(dedupe(slot_values))}


def member_cell(names: list[str]) -> str:
    if len(names) <= 200:
        return " , ".join(names)
    return f"（共 {len(names)} 人，人數過多未列出）"


def map_rule_to_grant(rule: dict[str, Any], links: dict[str, Any] | None) -> dict[str, Any]:
    links = links or {}
    access = links.get("accessGroups") or []
    target = links.get("targetGroups") or []
    status = rule.get("status")
    status_text = "Active" if status in (1, "1", True) else "Inactive" if status in (0, "0", False) else ""
    return {
        "groupName": join_names(access),
        "everyone": "",
        "levelsUp": _level(rule.get("accessGroupLevel")),
        "targetPopulationOf": join_names(target),
        "excludeSelf": yes_no(rule.get("excludeSelf")),
        "targetRoleName": "",
        "relationRole": rule.get("relationRole") or "",
        "all": "",
        "onlyGroupsBelow": "",
        "levelsDown": _level(rule.get("targetGroupLevel")),
        "includeSelf": yes_no(rule.get("includeSelf")),
        "targetExcludeSelf": "",
        "ruleId": str(rule.get("ruleId")),
        "status": status_text,
        "effectiveFrom": rule.get("effectiveDateFrom") or "",
        "effectiveTo": rule.get("effectiveDateTo") or "",
        "myFilter": rule.get("myFilter") or "",
    }


def assemble_model(raw: dict[str, Any]) -> dict[str, Any]:
    """Build the workbook model from captured raw data (same shape as the CLI model)."""
    groups = raw.get("groups") or []
    roles = raw.get("roles") or []
    permissions_by_role: dict[str, list[dict[str, Any]]] = raw.get("permissionsByRole") or {}
    rules_by_role: dict[str, list[dict[str, Any]]] = raw.get("rulesByRole") or {}
    group_links: dict[str, dict[str, Any]] = raw.get("groupLinks") or {}
    group_defs: dict[str, dict[str, list[str]]] = raw.get("groupDefs") or {}
    group_members: dict[str, list[dict[str, Any]]] = raw.get("groupMembers") or {}
    display_names: dict[str, str] = raw.get("displayNames") or {}
    perm_labels: dict[str, dict[str, Any]] = raw.get("permLabels") or {}
    labels = raw.get("labels") or None

    def from_meta(key: str) -> dict[str, Any] | None:
        return perm_labels.get(key) or None

    def label_for(p: dict[str, Any], base: str) -> dict[str, Any] | None:
        raw_key = f"{p.get('permissionType')}|{p.get('permissionStringValue')}"
        base_key = f"{p.get('permissionType')}|{base}"
        return (
            from_meta(raw_key)
            or from_meta(base_key)
            or ((labels or {}).get(raw_key) or (labels or {}).get(base_key) or None)
        )

    role_rows: list[dict[str, Any]] = []
    for role in roles:
        rid = str(role.get("roleId"))
        role_rules = rules_by_role.get(rid) or []
        role_rows.append(
            {
                "roleId": rid,
                "roleName": role.get("roleName"),
                "roleDesc": role.get("roleDesc") or "",
                "userType": role.get("userType") or "",
                "groups": [map_rule_to_grant(rule, group_links.get(str(rule.get("ruleId"))) or {}) for rule in role_rules],
                "permissionCount": len(permissions_by_role.get(rid) or []),
            }
        )

    # "Granted / Target": which roles reference this group (walked from the rules).
    roles_by_group: dict[str, set[str]] = {}

    def note_group(name: Any, role_name: str) -> None:
        key = str(name or "").strip()
        if not key:
            return
        roles_by_group.setdefault(key, set()).add(role_name)

    for role in roles:
        for rule in rules_by_role.get(str(role.get("roleId"))) or []:
            links = group_links.get(str(rule.get("ruleId"))) or {}
            for g in links.get("accessGroups") or []:
                note_group(g.get("groupName"), role.get("roleName"))
            for g in links.get("targetGroups") or []:
                note_group(g.get("groupName"), role.get("roleName"))

    # $$EVERYONE$$ / $$EVERYONE_ONB$$ are SAP built-in targets, not permission groups.
    real_groups = [g for g in groups if not str(g.get("groupName") or "").strip().startswith("$$")]
    skipped_builtin = len(groups) - len(real_groups)
    if skipped_builtin:
        raw.setdefault("_notes", []).append(f"Skipped {skipped_builtin} built-in target group(s) ($$...)")

    group_rows: list[dict[str, Any]] = []
    for g in real_groups:
        gid = str(g.get("groupID"))
        defn = group_defs.get(gid) or {"include": [], "exclude": []}
        inc = parse_pools(defn.get("include"))
        exc = parse_pools(defn.get("exclude"))
        members = group_members.get(gid)
        names = [
            " ".join(x for x in (u.get("firstName"), u.get("middleName"), u.get("lastName")) if x).strip()
            or str(u.get("userName") or "")
            for u in (members or [])
        ]
        resolved: list[str] = []
        for u in members or []:
            uid = str(u.get("userId") or "")
            last = u.get("lastName")
            name = " ".join(x for x in (f"{last}," if last else "", u.get("firstName")) if x).strip()
            tail = " ".join(x for x in (uid, name) if x)
            display_name = display_names.get(uid) or u.get("displayName") or ""
            resolved.append(f"{display_name} ({tail})" if display_name and tail else (display_name or tail))
        resolved = [r for r in resolved if r]

        if g.get("staticGroup") and names:
            inc["kinds"] = f"Static members ({len(names)})"
            inc["values"] = member_cell(names)
        elif not g.get("staticGroup") and not defn.get("include") and defn.get("exclude"):
            inc["kinds"] = "Everyone (no include criteria)"
            inc["values"] = ""
        elif not g.get("staticGroup") and not defn.get("include") and names:
            active = g.get("activeMembershipCount")
            try:
                active_num = float(active)
            except (TypeError, ValueError):
                active_num = float("nan")
            active_ok = active_num == active_num and active_num > 0
            inc["kinds"] = f"Resolved members ({int(active_num) if active_ok else len(names)})"
            if active_ok and int(active_num) != len(names):
                inc["values"] = (
                    f"（活躍成員 {int(active_num)} 人；API 解析到 {len(names)} 筆，差額為離職／非活躍，未列出姓名）"
                )
            else:
                inc["values"] = member_cell(names)

        refs = collate_sort(list(roles_by_group.get(str(g.get("groupName") or "").strip()) or []))
        active_count = g.get("activeMembershipCount")
        total_count = g.get("totalMemberCount")
        comments = (
            f"{'' if active_count is None else active_count}/{'' if total_count is None else total_count} active members"
            + (f"; created by {g.get('createdBy')}" if g.get("createdBy") else "")
            + (f"; modified {sf_date(g.get('lastModifiedDate'))}" if g.get("lastModifiedDate") else "")
        )
        group_rows.append(
            {
                "groupId": gid,
                "groupName": g.get("groupName"),
                "grantedTarget": ",\n".join(refs),
                "userType": "External Onboarding User" if g.get("userType") == "ONB" else (g.get("userType") or "Employee"),
                "staticGroup": g.get("staticGroup"),
                "locked": "No",
                "includePoolType": inc["kinds"],
                "includePoolValue": inc["values"],
                "excludePoolType": exc["kinds"],
                "excludePoolValue": exc["values"],
                "resolvedMembers": resolved if len(resolved) <= 200 else [],
                "resolvedCount": len(resolved),
                "memberCount": "" if active_count is None else int(active_count),
                "totalMemberCount": "" if total_count is None else int(total_count),
                "comments": comments,
                "groupType": g.get("groupType"),
            }
        )

    # ---------------------------------------------------------- permission catalogue
    catalog_map: dict[str, dict[str, Any]] = {}
    labelled = 0
    roles_by_id = {str(r.get("roleId")): r for r in roles}
    for role_id, perms in permissions_by_role.items():
        role = roles_by_id.get(str(role_id))
        if not role:
            continue
        for p in perms:
            split = split_permission(p.get("permissionStringValue"))
            base = split["base"]
            key = f"{p.get('permissionType')}|{base}"
            meta = label_for(p, base)
            level = (meta or {}).get("level") or split["level"]
            if key not in catalog_map:
                label = meta
                if label:
                    labelled += 1
                entity = (label or {}).get("entity")
                catalog_map[key] = {
                    "type": (label or {}).get("type")
                    or ("Administrator Permissions" if is_admin_permission_type(p.get("permissionType")) else "User Permissions"),
                    "section": (label or {}).get("section") or p.get("permissionType"),
                    "permission": (label or {}).get("permission") or base,
                    "sub": (label or {}).get("sub") or p.get("permissionType"),
                    "parent": ((label or {}).get("group") or ENTITY_LABELS.get(entity or "")) or "",
                    "child": (label or {}).get("permission") or "",
                    "filter": (label or {}).get("filter") or "",
                    "key": key,
                    "labelled": bool(label),
                    "grants": {},
                }
            entry = catalog_map[key]
            grants = entry["grants"].setdefault(role.get("roleName"), {})
            permission_label = (meta or {}).get("permission") or ""
            column = "All" if permission_label == "All" else (ACTION_TO_COLUMN.get(level) or "Grant")
            grants[column] = ((meta or {}).get("sub") or entry["sub"] or base) if column == "All" else True

    # A parent heading is kept only when the row under it stays unique.
    pair_count: dict[str, int] = {}
    for e in catalog_map.values():
        if not e["parent"]:
            continue
        k = f"{e['type']}|{e['section']}|{e['parent']}|{e['child']}"
        pair_count[k] = pair_count.get(k, 0) + 1
    for e in catalog_map.values():
        if not e["parent"]:
            continue
        k = f"{e['type']}|{e['section']}|{e['parent']}|{e['child']}"
        if pair_count.get(k, 0) > 1:
            e["parent"] = ""

    catalog = sorted(
        catalog_map.values(),
        key=lambda e: (
            collate_key(f"{e['type']}|{e['section']}|{e['permission']}"),
            # Tie-break: the CLI's order within identical type/section/permission keys depends
            # on async Map insertion order (non-deterministic across runs); sort on the
            # displayed level-3/level-4 columns instead so every capture is reproducible.
            collate_key(e["parent"]),
            collate_key(e["child"]),
            collate_key(e["sub"]),
            collate_key(e["key"]),
        ),
    )

    return {
        "groups": group_rows,
        "roles": role_rows,
        "catalog": catalog,
        "coverage": {"totalKeys": len(catalog), "labelledKeys": labelled},
        "summary": {},
    }
