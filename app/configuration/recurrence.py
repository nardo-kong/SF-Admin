"""Schedule recurrence helpers (IANA timezone, skip missing monthly days)."""

from __future__ import annotations

from datetime import datetime, timedelta, time as dt_time
from typing import Any
from zoneinfo import ZoneInfo

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Unknown timezone: {name}") from e


def parse_hhmm(value: str) -> dt_time:
    parts = (value or "").strip().split(":")
    if len(parts) < 2:
        raise ValueError("time must be HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("time must be a valid HH:MM")
    return dt_time(hour, minute)


def localize(dt: datetime, tz_name: str) -> datetime:
    tz = _tz(tz_name)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def next_run_after(now_utc: datetime, spec: dict[str, Any]) -> datetime | None:
    """Return the next UTC run strictly after now_utc, or None if the schedule is exhausted."""

    mode = spec.get("mode") or spec.get("kind")
    tz_name = str(spec.get("timezone") or "Asia/Hong_Kong")
    tz = _tz(tz_name)
    now_local = now_utc.astimezone(tz) if now_utc.tzinfo else now_utc.replace(tzinfo=tz)

    if mode == "once":
        when = spec.get("run_at") or spec.get("at")
        if not when:
            raise ValueError("once schedule requires run_at")
        run_at = datetime.fromisoformat(str(when).replace("Z", "+00:00"))
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=tz)
        run_utc = run_at.astimezone(ZoneInfo("UTC"))
        if run_utc <= now_utc.astimezone(ZoneInfo("UTC")):
            return None
        return run_utc

    if mode != "recurring":
        raise ValueError(f"unsupported schedule mode: {mode}")

    freq = str(spec.get("frequency") or "").lower()
    clock = parse_hhmm(str(spec.get("time") or "09:00"))
    local_now = now_local

    def combine(day: datetime) -> datetime:
        return datetime(
            day.year, day.month, day.day, clock.hour, clock.minute, tzinfo=tz
        )

    if freq == "daily":
        candidate = combine(local_now)
        if candidate <= local_now:
            candidate = combine(local_now + timedelta(days=1))
        return candidate.astimezone(ZoneInfo("UTC"))

    if freq == "weekly":
        wd = str(spec.get("weekday") or "").lower()[:3]
        if wd not in WEEKDAYS:
            raise ValueError("weekly schedule requires weekday (mon–sun)")
        target = WEEKDAYS.index(wd)
        days_ahead = (target - local_now.weekday()) % 7
        candidate = combine(local_now + timedelta(days=days_ahead))
        if candidate <= local_now:
            candidate = combine(local_now + timedelta(days=7))
        return candidate.astimezone(ZoneInfo("UTC"))

    if freq == "monthly":
        day = int(spec.get("day") or 0)
        if day < 1 or day > 31:
            raise ValueError("monthly schedule requires day 1–31")
        year, month = local_now.year, local_now.month
        for _ in range(48):
            try:
                candidate = datetime(year, month, day, clock.hour, clock.minute, tzinfo=tz)
            except ValueError:
                year, month = (year + 1, 1) if month == 12 else (year, month + 1)
                continue
            if candidate > local_now:
                return candidate.astimezone(ZoneInfo("UTC"))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        raise ValueError("could not find next monthly run")

    raise ValueError(f"unsupported frequency: {freq}")


def describe_skip_policy(spec: dict[str, Any]) -> str | None:
    if (spec.get("frequency") or "").lower() != "monthly":
        return None
    day = int(spec.get("day") or 0)
    if day >= 29:
        return (
            f"Months without day {day} are skipped; the job runs on the next month "
            "that has this calendar day."
        )
    return None
