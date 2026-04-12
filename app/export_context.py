"""Resolve workplace exports for chat context and LLM tool handlers."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from app.logging_config import get_logger
from app.paths import workplace_dir

logger = get_logger("app.export_context")

# Main export files + derived digests/audits (must stay under workplace_dir)
_EXPORT_BASENAME_RE = re.compile(
    r"^(?P<prefix>permission_groups|rbp_matrix)_(?P<rest>[a-zA-Z0-9_\-]+)"
    r"(?P<suffix>\.json|\.xlsx|_digest\.json|_audit\.json)$"
)

LATEST_PERMISSION_GROUPS = "latest_permission_groups.json"
LATEST_RBP_MATRIX = "latest_rbp_matrix.json"

MAX_SYSTEM_EXTRA_CHARS = 14_000
MAX_TOOL_READ_CHARS = 24_000


def is_allowed_export_basename(name: str) -> bool:
    return bool(_EXPORT_BASENAME_RE.match(name))


def safe_workplace_path(basename: str) -> str:
    if not is_allowed_export_basename(basename):
        raise ValueError("Invalid export file name")
    wp = os.path.realpath(workplace_dir())
    path = os.path.realpath(os.path.join(wp, basename))
    if not path.startswith(wp + os.sep) and path != wp:
        raise ValueError("Invalid path")
    return path


def read_json_file(path: str) -> dict[str, Any] | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        logger.debug("read_json_failed", path=path, error=str(e))
        return None
    return data if isinstance(data, dict) else None


def list_local_exports() -> list[dict[str, Any]]:
    """List main .json exports (not digest/audit) sorted by mtime descending."""

    wp = workplace_dir()
    if not os.path.isdir(wp):
        return []
    out: list[tuple[float, dict[str, Any]]] = []
    try:
        for name in os.listdir(wp):
            if not name.endswith(".json"):
                continue
            if name.endswith("_digest.json") or name.endswith("_audit.json"):
                continue
            if "_errors.json" in name:
                continue
            if name in (LATEST_PERMISSION_GROUPS, LATEST_RBP_MATRIX):
                continue
            m = _EXPORT_BASENAME_RE.match(name)
            if not m or not name.endswith(".json"):
                continue
            prefix = m.group("prefix")
            path = os.path.join(wp, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            digest_bn = f"{name[:-5]}_digest.json"
            audit_bn = f"{name[:-5]}_audit.json"
            digest_exists = os.path.isfile(os.path.join(wp, digest_bn))
            audit_exists = os.path.isfile(os.path.join(wp, audit_bn))
            out.append(
                (
                    st.st_mtime,
                    {
                        "json": name,
                        "kind": "permission_groups" if prefix == "permission_groups" else "rbp_matrix",
                        "digest": digest_bn if digest_exists else None,
                        "audit": audit_bn if audit_exists else None,
                        "sizeBytes": st.st_size,
                    },
                )
            )
    except OSError as e:
        logger.warning("list_exports_failed", error=str(e))
        return []
    out.sort(key=lambda x: -x[0])
    return [item[1] for item in out]


def read_latest_pointer(name: str) -> dict[str, Any] | None:
    if name not in (LATEST_PERMISSION_GROUPS, LATEST_RBP_MATRIX):
        return None
    wp = os.path.realpath(workplace_dir())
    path = os.path.realpath(os.path.join(wp, name))
    if not path.startswith(wp + os.sep) and path != wp:
        return None
    if not os.path.isfile(path):
        return None
    return read_json_file(path)


def resolve_json_basename(
    explicit: str | None,
    kind: str | None,
    session_id: str,
) -> str | None:
    """Pick export JSON: explicit basename, or latest pointer matching kind / session heuristic."""

    wp = workplace_dir()
    if explicit:
        try:
            path = safe_workplace_path(explicit)
        except ValueError:
            return None
        if not explicit.endswith(".json") or "_digest" in explicit or "_audit" in explicit:
            return None
        if os.path.isfile(path):
            return explicit
        return None

    sid8 = session_id[:8]

    def _from_latest(ptr_name: str) -> str | None:
        data = read_latest_pointer(ptr_name)
        if not data:
            return None
        j = data.get("json")
        if not isinstance(j, str) or not j.endswith(".json"):
            return None
        try:
            if os.path.isfile(safe_workplace_path(j)):
                return j
        except ValueError:
            return None
        return None

    if kind == "permission_groups":
        return _from_latest(LATEST_PERMISSION_GROUPS)
    if kind == "rbp_matrix":
        return _from_latest(LATEST_RBP_MATRIX)

    # Prefer RBP matrix latest if it belongs to this session, else permission groups
    for ptr in (LATEST_RBP_MATRIX, LATEST_PERMISSION_GROUPS):
        data = read_latest_pointer(ptr)
        if data and str(data.get("session_id", "")) == session_id:
            j = data.get("json")
            if isinstance(j, str) and j.endswith(".json"):
                try:
                    if os.path.isfile(safe_workplace_path(j)):
                        return j
                except ValueError:
                    pass

    # Any latest file
    for ptr in (LATEST_RBP_MATRIX, LATEST_PERMISSION_GROUPS):
        got = _from_latest(ptr)
        if got:
            return got

    # Newest export in dir for this session prefix
    candidates = list_local_exports()
    for c in candidates:
        j = c["json"]
        if f"_{sid8}_" in j:
            return j
    if candidates:
        return candidates[0]["json"]
    return None


def export_kind_from_basename(basename: str) -> str | None:
    m = _EXPORT_BASENAME_RE.match(basename)
    if not m:
        return None
    p = m.group("prefix")
    return "permission_groups" if p == "permission_groups" else "rbp_matrix"


def digest_basename_for_json(json_basename: str) -> str:
    if not json_basename.endswith(".json"):
        return ""
    return f"{json_basename[:-5]}_digest.json"


def audit_basename_for_json(json_basename: str) -> str:
    if not json_basename.endswith(".json"):
        return ""
    return f"{json_basename[:-5]}_audit.json"


def load_digest_text_for_system_extra(json_basename: str) -> str:
    """JSON text of digest for system_extra, capped."""

    dbn = digest_basename_for_json(json_basename)
    if not dbn:
        return ""
    try:
        path = safe_workplace_path(dbn)
    except ValueError:
        return ""
    if not os.path.isfile(path):
        raw_try = safe_workplace_path(json_basename)
        payload = read_json_file(raw_try)
        if payload is None:
            return (
                f"(No digest file `{dbn}` yet; raw `{json_basename}` exists but could not be loaded "
                "for inline summary.)"
            )
        kind = export_kind_from_basename(json_basename) or "permission_groups"
        from app.export_derived import build_permission_group_digest, build_rbp_digest

        if kind == "rbp_matrix":
            mini = build_rbp_digest(payload)
        else:
            mini = build_permission_group_digest(payload)
        blob = json.dumps(mini, indent=2, ensure_ascii=False)
        if len(blob) > MAX_SYSTEM_EXTRA_CHARS:
            return blob[: MAX_SYSTEM_EXTRA_CHARS - 80] + "\n…(truncated)…"
        return blob

    try:
        with open(path, encoding="utf-8") as f:
            blob = f.read()
    except OSError:
        return ""
    if len(blob) > MAX_SYSTEM_EXTRA_CHARS:
        return blob[: MAX_SYSTEM_EXTRA_CHARS - 80] + "\n…(truncated)…"
    return blob


def build_system_extra(
    json_basename: str | None,
    allow_live_sf: bool,
) -> str:
    parts: list[str] = [
        "### Local SuccessFactors snapshot policy",
        "",
        "- Answers must use **downloaded workplace data** (digest, tools) or say you do not have that data.",
        "- Do **not** invent counts, role names, or OData field shapes from general SAP knowledge unless the user "
        "clearly asks for generic documentation.",
        f"- Live SuccessFactors API from this chat: **{'allowed for this message' if allow_live_sf else 'not allowed'}** "
        "(chat-triggered extract requires the user to enable it). Worksheet Export buttons are separate.",
        "",
    ]
    if json_basename:
        parts.append(f"**Active export JSON:** `{json_basename}`")
        parts.append("")
        parts.append("### Active export digest (ground truth summary)")
        parts.append("")
        parts.append(load_digest_text_for_system_extra(json_basename))
    else:
        parts.append(
            "**No active export selected.** Use the `list_local_exports` tool to see downloads, "
            "then `read_export_digest` after the user picks a file, or ask the user to choose a dataset in the UI."
        )
    return "\n".join(parts)


def _tool_list_local_exports() -> str:
    items = list_local_exports()
    return json.dumps({"exports": items}, indent=2)


def _tool_read_export_digest(json_basename: str) -> str:
    if not json_basename.endswith(".json") or "_digest" in json_basename:
        return json.dumps({"error": "Pass the main export .json basename (not _digest/_audit)."})
    dbn = digest_basename_for_json(json_basename)
    try:
        dpath = safe_workplace_path(dbn)
        if os.path.isfile(dpath):
            data = read_json_file(dpath)
            if data is not None:
                return json.dumps({"json_basename": json_basename, "digest": data}, ensure_ascii=False)
    except ValueError:
        pass
    try:
        raw_path = safe_workplace_path(json_basename)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    payload = read_json_file(raw_path)
    if payload is None:
        return json.dumps({"error": f"No digest or raw file for `{json_basename}`"})
    kind = export_kind_from_basename(json_basename) or "permission_groups"
    from app.export_derived import build_permission_group_digest, build_rbp_digest

    mini = build_rbp_digest(payload) if kind == "rbp_matrix" else build_permission_group_digest(payload)
    return json.dumps({"json_basename": json_basename, "digest": mini, "note": "inline digest (file missing)"})


def _tool_read_raw_export_slice(json_basename: str, start_char: int, max_chars: int) -> str:
    if not json_basename.endswith(".json") or "_digest" in json_basename or "_audit" in json_basename:
        return json.dumps({"error": "Invalid basename"})
    try:
        path = safe_workplace_path(json_basename)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    max_chars = max(256, min(max_chars, MAX_TOOL_READ_CHARS))
    start_char = max(0, start_char)
    try:
        with open(path, encoding="utf-8") as f:
            if start_char:
                f.read(start_char)
            chunk = f.read(max_chars)
        st = os.stat(path)
    except OSError as e:
        return json.dumps({"error": str(e)})
    return json.dumps(
        {
            "json_basename": json_basename,
            "startChar": start_char,
            "maxChars": max_chars,
            "fileSize": st.st_size,
            "slice": chunk,
            "truncated": start_char + len(chunk) < st.st_size,
        },
        ensure_ascii=False,
    )


def _tool_read_similarity_audit(json_basename: str) -> str:
    abn = audit_basename_for_json(json_basename)
    if not abn:
        return json.dumps({"error": "Invalid basename"})
    try:
        path = safe_workplace_path(abn)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    if not os.path.isfile(path):
        return json.dumps({"error": f"No audit file `{abn}`; re-export to generate."})
    data = read_json_file(path)
    if data is None:
        return json.dumps({"error": "Could not read audit"})
    blob = json.dumps(data, indent=2, ensure_ascii=False)
    truncated = len(blob) > MAX_TOOL_READ_CHARS
    if truncated:
        blob = blob[: MAX_TOOL_READ_CHARS - 60] + "\n…(truncated)…"
    return json.dumps(
        {"json_basename": json_basename, "auditText": blob, "truncated": truncated},
        ensure_ascii=False,
    )


def _tool_read_rbp_role_permissions(json_basename: str, role_name: str) -> str:
    kind = export_kind_from_basename(json_basename)
    if kind != "rbp_matrix":
        return json.dumps({"error": "This tool applies to rbp_matrix exports only."})
    try:
        path = safe_workplace_path(json_basename)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    payload = read_json_file(path)
    if not payload:
        return json.dumps({"error": "Could not load export"})
    rms = payload.get("roleMatrices")
    if not isinstance(rms, list):
        return json.dumps({"error": "No roleMatrices"})
    for block in rms:
        if not isinstance(block, dict):
            continue
        if block.get("roleName") != role_name:
            continue
        rows = block.get("rows")
        err = block.get("error")
        return json.dumps(
            {
                "roleName": role_name,
                "error": err,
                "rowCount": len(rows) if isinstance(rows, list) else 0,
                "rows": rows if isinstance(rows, list) else [],
            },
            ensure_ascii=False,
        )
    return json.dumps({"error": f"Role not found: {role_name!r}"})


def run_export_tool(
    name: str,
    arguments: dict[str, Any] | None,
    *,
    allow_live_sf: bool,
) -> str:
    """Execute a local export tool. Live SF is never called here."""

    _ = allow_live_sf  # reserved for future gated tools
    args = arguments or {}
    if name == "list_local_exports":
        return _tool_list_local_exports()
    if name == "read_export_digest":
        return _tool_read_export_digest(str(args.get("json_basename", "")))
    if name == "read_raw_export_slice":
        return _tool_read_raw_export_slice(
            str(args.get("json_basename", "")),
            int(args.get("start_char", 0) or 0),
            int(args.get("max_chars", 8000) or 8000),
        )
    if name == "read_similarity_audit":
        return _tool_read_similarity_audit(str(args.get("json_basename", "")))
    if name == "read_rbp_role_permissions":
        return _tool_read_rbp_role_permissions(
            str(args.get("json_basename", "")),
            str(args.get("role_name", "")),
        )
    if name == "request_live_sf_refresh":
        return json.dumps(
            {
                "error": "Live SuccessFactors API is not available via tools. "
                "Ask the user to run Export from the worksheet or enable 'Allow live SuccessFactors' and use "
                "chat extract if applicable.",
            }
        )
    return json.dumps({"error": f"Unknown tool: {name}"})


def export_tools_schema() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "list_local_exports",
                "description": "List downloaded SuccessFactors export JSON files in the workplace with optional digest/audit availability.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_export_digest",
                "description": "Load the LLM digest JSON for a main export file (high-level stats, samples, column keys).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "json_basename": {
                            "type": "string",
                            "description": "Basename of the main export, e.g. rbp_matrix_abc12345_20260101_120000.json",
                        },
                    },
                    "required": ["json_basename"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_raw_export_slice",
                "description": "Read a UTF-8 character slice of the raw export JSON for detailed inspection. Prefer small max_chars.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "json_basename": {"type": "string"},
                        "start_char": {"type": "integer", "default": 0},
                        "max_chars": {"type": "integer", "default": 8000},
                    },
                    "required": ["json_basename"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_similarity_audit",
                "description": "Read precomputed audit: duplicate names / identical settings (permission groups) or role similarity (RBP matrix).",
                "parameters": {
                    "type": "object",
                    "properties": {"json_basename": {"type": "string"}},
                    "required": ["json_basename"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_rbp_role_permissions",
                "description": "For RBP matrix exports only: return all permission rows for one role by exact role name.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "json_basename": {"type": "string"},
                        "role_name": {"type": "string"},
                    },
                    "required": ["json_basename", "role_name"],
                },
            },
        },
    ]
