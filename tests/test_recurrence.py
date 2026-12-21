from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.configuration.recurrence import describe_skip_policy, next_run_after


HK = ZoneInfo("Asia/Hong_Kong")
UTC = ZoneInfo("UTC")


def test_daily_after_todays_time():
    now = datetime(2026, 12, 21, 10, 0, tzinfo=HK).astimezone(UTC)
    nxt = next_run_after(now, {"mode": "recurring", "frequency": "daily", "time": "09:00", "timezone": "Asia/Hong_Kong"})
    assert nxt.astimezone(HK).day == 22
    assert nxt.astimezone(HK).hour == 9


def test_weekly():
    now = datetime(2026, 12, 21, 8, 0, tzinfo=HK).astimezone(UTC)  # Monday before 09:00
    nxt = next_run_after(now, {"mode": "recurring", "frequency": "weekly", "weekday": "mon", "time": "09:00", "timezone": "Asia/Hong_Kong"})
    local = nxt.astimezone(HK)
    assert local.weekday() == 0
    assert local.day == 21
    later = datetime(2026, 12, 21, 10, 0, tzinfo=HK).astimezone(UTC)
    nxt2 = next_run_after(later, {"mode": "recurring", "frequency": "weekly", "weekday": "mon", "time": "09:00", "timezone": "Asia/Hong_Kong"})
    assert nxt2.astimezone(HK).day == 28


def test_monthly_skips_missing_day():
    now = datetime(2026, 1, 31, 10, 0, tzinfo=HK).astimezone(UTC)
    nxt = next_run_after(
        now,
        {"mode": "recurring", "frequency": "monthly", "day": 31, "time": "09:00", "timezone": "Asia/Hong_Kong"},
    )
    local = nxt.astimezone(HK)
    assert local.month == 3
    assert local.day == 31


def test_once_past_returns_none():
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    nxt = next_run_after(now, {"mode": "once", "run_at": "2026-12-21T08:00:00Z", "timezone": "UTC"})
    assert nxt is None


def test_invalid_timezone():
    with pytest.raises(ValueError):
        next_run_after(datetime.now(UTC), {"mode": "recurring", "frequency": "daily", "time": "09:00", "timezone": "Not/AZone"})


def test_skip_policy_copy():
    note = describe_skip_policy({"frequency": "monthly", "day": 31})
    assert note and "31" in note
