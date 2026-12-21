"""Data access for configuration management entities."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from app.configuration import jsonutil
from app.configuration.db import connect, init_db, transaction


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _row(r: Any) -> dict[str, Any]:
    return dict(r) if r is not None else {}


def next_sequence(tenant_key: str, config_type: str) -> int:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT MAX(sequence) AS m FROM configuration_version WHERE tenant_key=? AND config_type=?",
            (tenant_key, config_type),
        ).fetchone()
        return int(row["m"] or 0) + 1
    finally:
        conn.close()


def insert_job(fields: dict[str, Any]) -> str:
    job_id = fields.get("id") or new_id("job")
    fields = {**fields, "id": job_id}
    cols = [
        "id",
        "tenant_key",
        "config_type",
        "components",
        "trigger",
        "schedule_id",
        "actor",
        "status",
        "progress_done",
        "progress_total",
        "stage",
        "error_code",
        "error_message",
        "started_at",
        "finished_at",
        "version_id",
        "idempotency_key",
        "attempt",
        "lease_owner",
        "lease_until",
        "credential_mode",
        "api_host",
        "company_id",
    ]
    values = [fields.get(c) for c in cols]
    with transaction() as conn:
        placeholders = ",".join("?" for _ in cols)
        conn.execute(
            f"INSERT INTO configuration_job ({','.join(cols)}) VALUES ({placeholders})",
            values,
        )
    return job_id


def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE configuration_job SET {assigns} WHERE id=?",
            [*fields.values(), job_id],
        )


def get_job(job_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM configuration_job WHERE id=?", (job_id,)).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def list_jobs(tenant_key: str, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM configuration_job WHERE tenant_key=? ORDER BY started_at DESC, id DESC LIMIT ? OFFSET ?",
            (tenant_key, limit, offset),
        ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def claim_queued_job(worker: str, lease_until: str) -> dict[str, Any] | None:
    with transaction() as conn:
        row = conn.execute(
            """
            SELECT * FROM configuration_job
            WHERE status='queued'
               OR (status='running' AND lease_until IS NOT NULL AND lease_until < ?)
            ORDER BY started_at IS NULL DESC, started_at ASC
            LIMIT 1
            """,
            (utcnow(),),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            """
            UPDATE configuration_job
            SET status='running', lease_owner=?, lease_until=?, started_at=COALESCE(started_at, ?)
            WHERE id=?
            """,
            (worker, lease_until, utcnow(), row["id"]),
        )
        return _row(row)


def insert_version(fields: dict[str, Any]) -> None:
    cols = [
        "id",
        "tenant_key",
        "config_type",
        "sequence",
        "components",
        "schema_version",
        "capture_started_at",
        "capture_finished_at",
        "created_by",
        "job_id",
        "manifest",
        "artifact_refs",
        "checksum",
        "status",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO configuration_version ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )


def get_version(version_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT * FROM configuration_version WHERE id=?", (version_id,)
        ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def list_versions(
    tenant_key: str, config_type: str, *, status: str | None = "ready", limit: int = 50, offset: int = 0
) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        if status:
            rows = conn.execute(
                """
                SELECT * FROM configuration_version
                WHERE tenant_key=? AND config_type=? AND status=?
                ORDER BY sequence DESC LIMIT ? OFFSET ?
                """,
                (tenant_key, config_type, status, limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM configuration_version
                WHERE tenant_key=? AND config_type=?
                ORDER BY sequence DESC LIMIT ? OFFSET ?
                """,
                (tenant_key, config_type, limit, offset),
            ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def insert_schedule(fields: dict[str, Any]) -> str:
    sid = fields.get("id") or new_id("sch")
    fields = {**fields, "id": sid}
    cols = [
        "id",
        "tenant_key",
        "name",
        "config_type",
        "components",
        "mode",
        "recurrence",
        "timezone",
        "next_run_at",
        "enabled",
        "credential_ref",
        "created_by",
        "updated_at",
        "last_run_at",
        "last_job_id",
        "missed_count",
        "status",
        "api_host",
        "company_id",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO configuration_schedule ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return sid


def update_schedule(schedule_id: str, **fields: Any) -> None:
    if not fields:
        return
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE configuration_schedule SET {assigns} WHERE id=?",
            [*fields.values(), schedule_id],
        )


def get_schedule(schedule_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT * FROM configuration_schedule WHERE id=?", (schedule_id,)
        ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def list_schedules(tenant_key: str) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM configuration_schedule WHERE tenant_key=? ORDER BY updated_at DESC",
            (tenant_key,),
        ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def due_schedules(now_iso: str) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT * FROM configuration_schedule
            WHERE enabled=1 AND status IN ('active','once')
              AND next_run_at IS NOT NULL AND next_run_at <= ?
            """,
            (now_iso,),
        ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def delete_schedule(schedule_id: str) -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM configuration_schedule WHERE id=?", (schedule_id,))


def insert_comparison(fields: dict[str, Any]) -> str:
    cid = fields.get("id") or new_id("cmp")
    fields = {**fields, "id": cid}
    cols = [
        "id",
        "tenant_key",
        "config_type",
        "base_version_id",
        "target_version_id",
        "components",
        "scope",
        "user_id",
        "role_ids",
        "summary",
        "artifact_path",
        "created_at",
        "created_by",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO configuration_comparison ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return cid


def get_comparison(comparison_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT * FROM configuration_comparison WHERE id=?", (comparison_id,)
        ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def insert_scan(fields: dict[str, Any]) -> str:
    sid = fields.get("id") or new_id("scan")
    fields = {**fields, "id": sid}
    cols = [
        "id",
        "tenant_key",
        "config_type",
        "object_type",
        "scanned_at",
        "status",
        "result",
        "operator",
        "expires_at",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO cleanup_scan ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return sid


def update_scan(scan_id: str, **fields: Any) -> None:
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE cleanup_scan SET {assigns} WHERE id=?",
            [*fields.values(), scan_id],
        )


def get_scan(scan_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM cleanup_scan WHERE id=?", (scan_id,)).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def insert_operation(fields: dict[str, Any]) -> str:
    oid = fields.get("id") or new_id("op")
    fields = {**fields, "id": oid}
    cols = [
        "id",
        "tenant_key",
        "scan_id",
        "actor",
        "object_type",
        "status",
        "created_at",
        "confirmation",
        "idempotency_key",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO cleanup_operation ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return oid


def insert_item(fields: dict[str, Any]) -> str:
    iid = fields.get("id") or new_id("item")
    fields = {**fields, "id": iid}
    cols = [
        "id",
        "operation_id",
        "object_id",
        "object_name",
        "status",
        "evidence",
        "archive_id",
        "error",
        "finished_at",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO cleanup_item ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return iid


def list_history(
    tenant_key: str, *, object_type: str | None = None, limit: int = 50, offset: int = 0
) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        if object_type:
            rows = conn.execute(
                """
                SELECT i.*, o.actor, o.object_type, o.created_at AS deleted_at, o.tenant_key
                FROM cleanup_item i
                JOIN cleanup_operation o ON o.id = i.operation_id
                WHERE o.tenant_key=? AND o.object_type=?
                ORDER BY o.created_at DESC LIMIT ? OFFSET ?
                """,
                (tenant_key, object_type, limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT i.*, o.actor, o.object_type, o.created_at AS deleted_at, o.tenant_key
                FROM cleanup_item i
                JOIN cleanup_operation o ON o.id = i.operation_id
                WHERE o.tenant_key=?
                ORDER BY o.created_at DESC LIMIT ? OFFSET ?
                """,
                (tenant_key, limit, offset),
            ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def get_history_item(item_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            """
            SELECT i.*, o.actor, o.object_type, o.created_at AS deleted_at, o.tenant_key, o.scan_id
            FROM cleanup_item i
            JOIN cleanup_operation o ON o.id = i.operation_id
            WHERE i.id=?
            """,
            (item_id,),
        ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def insert_archive(fields: dict[str, Any]) -> str:
    aid = fields.get("id") or new_id("arch")
    fields = {**fields, "id": aid}
    cols = [
        "id",
        "tenant_key",
        "original_id",
        "definition",
        "schema_version",
        "checksum",
        "created_at",
        "restore_state",
        "new_id",
    ]
    with transaction() as conn:
        conn.execute(
            f"INSERT INTO group_archive ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            [fields.get(c) for c in cols],
        )
    return aid


def get_archive(archive_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM group_archive WHERE id=?", (archive_id,)).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def update_archive(archive_id: str, **fields: Any) -> None:
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE group_archive SET {assigns} WHERE id=?",
            [*fields.values(), archive_id],
        )


def get_job_by_idempotency(key: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute(
            "SELECT * FROM configuration_job WHERE idempotency_key=?", (key,)
        ).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def list_comparisons(tenant_key: str, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        rows = conn.execute(
            """
            SELECT * FROM configuration_comparison
            WHERE tenant_key=? ORDER BY created_at DESC LIMIT ? OFFSET ?
            """,
            (tenant_key, limit, offset),
        ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def get_operation(operation_id: str) -> dict[str, Any] | None:
    init_db()
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM cleanup_operation WHERE id=?", (operation_id,)).fetchone()
        return _row(row) if row else None
    finally:
        conn.close()


def update_operation(operation_id: str, **fields: Any) -> None:
    if not fields:
        return
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE cleanup_operation SET {assigns} WHERE id=?",
            [*fields.values(), operation_id],
        )


def list_items(operation_id: str) -> list[dict[str, Any]]:
    init_db()
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT * FROM cleanup_item WHERE operation_id=? ORDER BY id",
            (operation_id,),
        ).fetchall()
        return [_row(r) for r in rows]
    finally:
        conn.close()


def update_item(item_id: str, **fields: Any) -> None:
    if not fields:
        return
    assigns = ", ".join(f"{k}=?" for k in fields)
    with transaction() as conn:
        conn.execute(
            f"UPDATE cleanup_item SET {assigns} WHERE id=?",
            [*fields.values(), item_id],
        )


def insert_audit(**fields: Any) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO audit_event (id, tenant_key, kind, actor, payload, created_at) VALUES (?,?,?,?,?,?)",
            (
                new_id("aud"),
                fields.get("tenant_key"),
                fields.get("kind"),
                fields.get("actor"),
                jsonutil.dumps(fields.get("payload") or {}),
                utcnow(),
            ),
        )
