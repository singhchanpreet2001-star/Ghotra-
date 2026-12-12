"""When does a reminder or task run next? Pure functions, local time zone aware (DST-safe).

A schedule is a small dict, written by the model through a tool or by the owner in the console:

    {"start": "2026-12-13T09:00", "repeat": "none"}                    once, at 09:00 local time
    {"start": "2026-12-13T07:00", "repeat": "weekdays"}                Mon-Fri at 07:00
    {"start": "2026-12-14T18:30", "repeat": "weekly", "every": 2}      every other Monday at 18:30
    {"start": "2026-12-31T10:00", "repeat": "monthly"}                 the 31st, or the month's last day
    {"start": "2026-12-13T08:00", "repeat": "hourly", "every": 3}      every 3 hours

`start` is local wall-clock time in the owner's time zone: "07:00" stays 07:00 in summer and winter.
"""

from __future__ import annotations

import calendar
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

REPEATS = ("none", "hourly", "daily", "weekdays", "weekly", "monthly")
REPEAT_NL = {
    "none": "eenmalig",
    "hourly": "elk uur",
    "daily": "dagelijks",
    "weekdays": "op weekdagen",
    "weekly": "wekelijks",
    "monthly": "maandelijks",
}


DAYS_NL = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")


class ScheduleError(ValueError):
    pass


def parse_start(value: str) -> datetime:
    """Local naive datetime from 'YYYY-MM-DDTHH:MM' (seconds and an offset are accepted and dropped)."""
    try:
        dt = datetime.fromisoformat(value.strip().replace(" ", "T").replace("Z", ""))
    except (ValueError, AttributeError) as e:
        raise ScheduleError(f"invalid date/time {value!r}: use YYYY-MM-DDTHH:MM in local time") from e
    return dt.replace(tzinfo=None, second=0, microsecond=0)


def validate(schedule: dict) -> dict:
    """Normalized copy; raises ScheduleError with a message the model can act on."""
    repeat = str(schedule.get("repeat") or "none")
    if repeat not in REPEATS:
        raise ScheduleError(f"repeat must be one of {', '.join(REPEATS)}")
    every = int(schedule.get("every") or 1)
    if not 1 <= every <= 366:
        raise ScheduleError("every must be between 1 and 366")
    start = parse_start(str(schedule.get("start", "")))
    return {"start": start.strftime("%Y-%m-%dT%H:%M"), "repeat": repeat, "every": every}


def _utc(local: datetime, tz: ZoneInfo) -> datetime:
    return local.replace(tzinfo=tz).astimezone(UTC)


def _add_months(dt: datetime, months: int, day: int) -> datetime:
    m = dt.month - 1 + months
    year, month = dt.year + m // 12, m % 12 + 1
    return dt.replace(year=year, month=month, day=min(day, calendar.monthrange(year, month)[1]))


def next_run(schedule: dict, after: datetime, tz_name: str) -> datetime | None:
    """First run strictly after `after` (aware), as an aware UTC datetime; None when a one-off has passed."""
    sch = validate(schedule)
    tz = ZoneInfo(tz_name)
    start = parse_start(sch["start"])
    repeat, every = sch["repeat"], sch["every"]
    after = after.astimezone(UTC)
    if _utc(start, tz) > after:
        if repeat != "weekdays" or start.weekday() < 5:
            return _utc(start, tz)
    if repeat == "none":
        return None
    if repeat == "hourly":
        step = timedelta(hours=every)
        first = _utc(start, tz)
        k = max(0, int((after - first) / step))
        t = first + k * step
        while t <= after:
            t += step
        return t
    if repeat in ("daily", "weekly"):
        step_days = every * (7 if repeat == "weekly" else 1)
        local_after = after.astimezone(tz).replace(tzinfo=None)
        k = max(0, (local_after - start).days // step_days)
        t = start + timedelta(days=k * step_days)
        while _utc(t, tz) <= after:
            t += timedelta(days=step_days)
        return _utc(t, tz)
    if repeat == "weekdays":
        local_after = after.astimezone(tz).replace(tzinfo=None)
        t = max(start, start.replace(year=local_after.year, month=local_after.month, day=local_after.day))
        for _ in range(10):
            if t.weekday() < 5 and t >= start and _utc(t, tz) > after:
                return _utc(t, tz)
            t += timedelta(days=1)
        raise AssertionError("unreachable")
    # monthly
    local_after = after.astimezone(tz).replace(tzinfo=None)
    k = max(0, ((local_after.year - start.year) * 12 + local_after.month - start.month) // every - 1)
    for i in range(k, k + 4):
        t = _add_months(start, i * every, start.day)
        if _utc(t, tz) > after:
            return _utc(t, tz)
    raise AssertionError("unreachable")


def describe(schedule: dict) -> str:
    """Short Dutch description, e.g. 'op weekdagen om 07:00 (vanaf 2026-12-14)'."""
    sch = validate(schedule)
    start = parse_start(sch["start"])
    every = sch["every"]
    if sch["repeat"] == "none":
        return f"op {start:%d-%m-%Y} om {start:%H:%M}"
    what = REPEAT_NL[sch["repeat"]]
    if every > 1:
        unit = {"hourly": "uur", "daily": "dagen", "weekly": "weken", "monthly": "maanden"}.get(sch["repeat"], "")
        what = f"elke {every} {unit}"
    when = f"om {start:%H:%M}" if sch["repeat"] != "hourly" else f"vanaf {start:%H:%M}"
    if sch["repeat"] == "weekly":
        when = f"op {DAYS_NL[start.weekday()]} " + when
    return f"{what} {when} (vanaf {start:%d-%m-%Y})"
