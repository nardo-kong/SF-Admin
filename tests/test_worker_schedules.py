from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.configuration import jsonutil, repository as repo
from app.configuration.db import init_db
from app.configuration.recurrence import next_run_after
from app.configuration.worker import enqueue_due_schedules


def test_catch_up_once_and_advance(monkeypatch):
    init_db()
    monkeypatch.setattr("app.configuration.worker.oauth_scheduling_available", lambda: True)
    now = datetime(2026, 12, 21, 12, 0, tzinfo=ZoneInfo("UTC"))
    spec = {"frequency": "daily", "time": "09:00", "mode": "recurring", "timezone": "UTC"}
    past = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sid = repo.insert_schedule(
        {
            "tenant_key": "t1",
            "name": "daily",
            "config_type": "permission",
            "components": jsonutil.dumps(["group"]),
            "mode": "recurring",
            "recurrence": jsonutil.dumps(spec),
            "timezone": "UTC",
            "next_run_at": past,
            "enabled": 1,
            "status": "active",
            "missed_count": 0,
            "api_host": "https://api.example.com",
            "company_id": "ACME",
        }
    )
    created = enqueue_due_schedules(now)
    assert len(created) == 1
    sch = repo.get_schedule(sid)
    assert sch["missed_count"] == 1
    expected = next_run_after(now, spec).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert sch["next_run_at"] == expected
    created2 = enqueue_due_schedules(now)
    assert created2 == []
    jobs = repo.list_jobs("t1")
    assert len(jobs) == 1
