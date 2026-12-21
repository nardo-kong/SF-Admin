"""Background worker: due schedules, job leases, generation execution."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app import sf_oauth
from app.configuration import jsonutil, repository as repo
from app.configuration.generation import run_generation_job
from app.configuration.recurrence import next_run_after
from app.configuration.settings import oauth_scheduling_available, worker_id
from app.configuration.tenant import tenant_key as make_tenant_key
from app.logging_config import get_logger

logger = get_logger("configuration.worker")

_lock = threading.Lock()
_session_creds: dict[str, dict[str, str]] = {}
_stop = threading.Event()
_thread: threading.Thread | None = None


def register_session_credentials(job_id: str, creds: dict[str, str]) -> None:
    with _lock:
        _session_creds[job_id] = creds


def pop_session_credentials(job_id: str) -> dict[str, str] | None:
    with _lock:
        return _session_creds.pop(job_id, None)


def peek_session_credentials(job_id: str) -> dict[str, str] | None:
    with _lock:
        return _session_creds.get(job_id)


def _fail(job_id: str, code: str, message: str) -> None:
    repo.update_job(
        job_id,
        status="failed",
        stage="validate",
        error_code=code,
        error_message=message,
        finished_at=repo.utcnow(),
        lease_owner=None,
        lease_until=None,
    )


def enqueue_due_schedules(now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    created: list[str] = []
    if not oauth_scheduling_available():
        return created
    for sch in repo.due_schedules(now_iso):
        occurrence = sch.get("next_run_at") or now_iso
        idem = f"{sch['id']}:{occurrence}"
        if repo.get_job_by_idempotency(idem):
            _advance_schedule(sch, now)
            continue
        missed = 0
        spec = jsonutil.loads(sch.get("recurrence"), {}) or {}
        spec["mode"] = sch.get("mode")
        spec["timezone"] = sch.get("timezone") or spec.get("timezone") or "Asia/Hong_Kong"
        try:
            nxt = next_run_after(now, spec)
        except Exception as e:  # noqa: BLE001
            logger.error("schedule_advance_failed", schedule_id=sch["id"], error=str(e))
            repo.update_schedule(sch["id"], status="blocked", updated_at=repo.utcnow())
            continue
        # Catch-up once: enqueue this due occurrence, then jump to the next future slot.
        if occurrence < now_iso:
            missed = 1
        job_id = repo.insert_job(
            {
                "tenant_key": sch["tenant_key"],
                "config_type": sch["config_type"],
                "components": sch["components"],
                "trigger": "scheduled",
                "schedule_id": sch["id"],
                "actor": sch.get("created_by"),
                "status": "queued",
                "stage": "queued",
                "idempotency_key": idem,
                "credential_mode": "oauth",
                "api_host": sch.get("api_host"),
                "company_id": sch.get("company_id"),
            }
        )
        created.append(job_id)
        repo.update_schedule(
            sch["id"],
            last_run_at=now_iso,
            last_job_id=job_id,
            missed_count=int(sch.get("missed_count") or 0) + missed,
            updated_at=repo.utcnow(),
        )
        _advance_schedule(sch, now, next_dt=nxt)
        logger.info("schedule_enqueued", schedule_id=sch["id"], job_id=job_id, missed=missed)
    return created


def _advance_schedule(sch: dict[str, Any], now: datetime, next_dt: datetime | None = None) -> None:
    spec = jsonutil.loads(sch.get("recurrence"), {}) or {}
    spec["mode"] = sch.get("mode")
    spec["timezone"] = sch.get("timezone") or spec.get("timezone") or "Asia/Hong_Kong"
    if sch.get("mode") == "once":
        repo.update_schedule(
            sch["id"],
            enabled=0,
            status="completed",
            next_run_at=None,
            updated_at=repo.utcnow(),
        )
        return
    nxt = next_dt
    if nxt is None:
        try:
            nxt = next_run_after(now, spec)
        except Exception as e:  # noqa: BLE001
            repo.update_schedule(sch["id"], status="blocked", updated_at=repo.utcnow())
            logger.error("schedule_next_failed", schedule_id=sch["id"], error=str(e))
            return
    repo.update_schedule(
        sch["id"],
        next_run_at=nxt.strftime("%Y-%m-%dT%H:%M:%SZ") if nxt else None,
        status="active" if nxt else "completed",
        enabled=1 if nxt else 0,
        updated_at=repo.utcnow(),
    )


def process_job(job: dict[str, Any]) -> None:
    job_id = job["id"]
    mode = job.get("credential_mode") or "session"
    api_host = job.get("api_host") or ""
    company_id = job.get("company_id") or ""
    actor = job.get("actor") or "system"
    username = ""
    password = ""
    if mode == "oauth":
        if not oauth_scheduling_available():
            _fail(
                job_id,
                "oauth_unavailable",
                "Live capture requires persistent OAuth credentials.",
            )
            return
        cfg = sf_oauth.load_config() or {}
        username = str(cfg.get("user_id") or "")
        password = sf_oauth.SENTINEL
        api_host = api_host or str(cfg.get("api_host") or "")
        company_id = company_id or str(cfg.get("company_id") or "")
        try:
            expected = make_tenant_key(api_host, company_id)
        except Exception as e:  # noqa: BLE001
            _fail(job_id, "tenant_mismatch", str(e))
            return
        if expected != job["tenant_key"]:
            _fail(
                job_id,
                "tenant_mismatch",
                "OAuth service credential tenant does not match this schedule's tenant.",
            )
            return
        try:
            sf_oauth.oauth_session(api_host=api_host, company=company_id, user_id=username)
        except Exception as e:  # noqa: BLE001
            _fail(job_id, "credentials_expired", str(e))
            return
    else:
        creds = pop_session_credentials(job_id)
        if not creds:
            _fail(
                job_id,
                "credentials_unavailable",
                "Run Now credentials were not available (browser session ended or server restarted).",
            )
            return
        username = creds["username"]
        password = creds["password"]
        api_host = creds["api_host"]
        company_id = creds["company_id"]
    run_generation_job(
        job_id,
        api_host=api_host,
        company_id=company_id,
        username=username,
        password=password,
        created_by=actor,
    )


def tick() -> None:
    enqueue_due_schedules()
    lease_until = (datetime.now(timezone.utc) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
    job = repo.claim_queued_job(worker_id(), lease_until)
    if job:
        try:
            process_job(job)
        except Exception as e:  # noqa: BLE001
            logger.error("job_tick_failed", job_id=job.get("id"), error=str(e), exc_info=True)
            _fail(job["id"], "worker_crash", str(e))


def _loop() -> None:
    logger.info("configuration_worker_started", worker=worker_id())
    while not _stop.is_set():
        try:
            tick()
        except Exception as e:  # noqa: BLE001
            logger.error("worker_tick_error", error=str(e), exc_info=True)
        _stop.wait(1.5)
    logger.info("configuration_worker_stopped")


def start_worker() -> None:
    global _thread
    _stop.clear()
    if _thread and _thread.is_alive():
        return
    _thread = threading.Thread(target=_loop, name="sf-ops-worker", daemon=True)
    _thread.start()


def stop_worker() -> None:
    _stop.set()
    t = _thread
    if t and t.is_alive():
        t.join(timeout=3)
