"""M4 part 1: schedules, reminders, scheduled tasks, notifications."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aurix.automation.schedule import ScheduleError, describe, next_run, validate
from aurix.automation.scheduler import Scheduler, TaskOutcome
from aurix.db import Database, Job

from .conftest import ScriptedProvider

TZ = "Europe/Brussels"


def utc(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)


# ------------------------------------------------------------------ when


def test_once_in_the_future_and_past() -> None:
    sch = {"start": "2026-12-13T09:00", "repeat": "none"}
    assert next_run(sch, utc(2026, 12, 12, 20, 0), TZ) == utc(2026, 12, 13, 8, 0)  # 09:00 CET
    assert next_run(sch, utc(2026, 12, 13, 8, 0), TZ) is None


def test_daily_keeps_local_time_across_daylight_saving() -> None:
    sch = {"start": "2027-03-26T07:00", "repeat": "daily"}
    assert next_run(sch, utc(2027, 3, 26, 7, 0), TZ) == utc(2027, 3, 27, 6, 0)  # 07:00 CET
    assert next_run(sch, utc(2027, 3, 27, 6, 0), TZ) == utc(2027, 3, 28, 5, 0)  # 07:00 CEST (summer time)


def test_weekdays_skip_the_weekend() -> None:
    sch = {"start": "2026-12-11T07:00", "repeat": "weekdays"}  # a Friday
    assert next_run(sch, utc(2026, 12, 11, 7, 0), TZ) == utc(2026, 12, 14, 6, 0)  # Monday
    sat = {"start": "2026-12-12T07:00", "repeat": "weekdays"}  # starts on a Saturday: first run Monday
    assert next_run(sat, utc(2026, 12, 11, 12, 0), TZ) == utc(2026, 12, 14, 6, 0)


def test_weekly_every_two_weeks_hourly_and_monthly() -> None:
    assert next_run({"start": "2026-12-14T18:30", "repeat": "weekly", "every": 2}, utc(2026, 12, 15), TZ) == utc(
        2026, 12, 28, 17, 30
    )
    assert next_run({"start": "2026-12-13T08:00", "repeat": "hourly", "every": 3}, utc(2026, 12, 13, 9, 30), TZ) == utc(
        2026, 12, 13, 10, 0
    )  # 08:00 CET is 07:00 UTC; every 3 hours: 10:00 UTC
    month_end = {"start": "2027-01-31T10:00", "repeat": "monthly"}
    assert next_run(month_end, utc(2027, 1, 31, 12), TZ) == utc(2027, 2, 28, 9, 0)  # no 31 February
    assert next_run(month_end, utc(2027, 2, 28, 12), TZ) == utc(2027, 3, 31, 8, 0)  # back to the 31st (CEST)


def test_validation_and_description() -> None:
    with pytest.raises(ScheduleError):
        validate({"start": "morgen om negen", "repeat": "none"})
    with pytest.raises(ScheduleError):
        validate({"start": "2026-12-13T09:00", "repeat": "yearly"})
    assert describe({"start": "2026-12-14T07:00", "repeat": "weekdays"}) == "op weekdagen om 07:00 (vanaf 14-12-2026)"
    assert describe({"start": "2026-12-13T09:00", "repeat": "none"}) == "op 13-12-2026 om 09:00"
    assert describe({"start": "2026-12-14T18:30", "repeat": "weekly", "every": 2}).startswith("elke 2 weken op maandag")


# ------------------------------------------------------------------ the scheduler


async def _scheduler(tmp_path: Path, run_task=None):
    db = Database(f"sqlite+aiosqlite:///{tmp_path}/s.db")
    await db.create_all()
    said: list[tuple[str, str]] = []

    async def announce(text: str, lang: str, fallback: str) -> bool:
        said.append((lang, text))
        return True

    return Scheduler(db, TZ, run_task=run_task, announce=announce, enabled=False), said


def _soon(minutes: int = 5) -> str:
    from zoneinfo import ZoneInfo

    return (datetime.now(ZoneInfo(TZ)) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")


async def test_reminder_fires_once_is_spoken_and_notified(tmp_path: Path) -> None:
    sched, said = await _scheduler(tmp_path)
    job = await sched.create(
        "reminder", "Factuur", "Stuur de factuur naar de klant", {"start": _soon(), "repeat": "none"}
    )
    assert await sched.tick() == []  # not due yet
    due = job.next_run
    assert await sched.tick(due + timedelta(seconds=20)) == [job.id]
    assert said == [("nl", "Herinnering: Stuur de factuur naar de klant")]
    assert await sched.tick(due + timedelta(minutes=5)) == []  # never twice
    jobs = await sched.jobs(include_finished=True)
    assert jobs[0].enabled is False and jobs[0].runs == 1 and jobs[0].last_status == "spoken"
    items = await sched.notifications()
    assert [(n.title, n.body) for n in items] == [("Factuur", "Stuur de factuur naar de klant")]
    assert await sched.unread() == 1
    assert await sched.mark_read() == 1 and await sched.unread() == 0
    await sched.db.dispose()


async def test_repeating_reminder_moves_on_and_missed_runs_are_reported(tmp_path: Path) -> None:
    sched, said = await _scheduler(tmp_path)
    job = await sched.create("reminder", "Water", "Drink water", {"start": _soon(), "repeat": "daily"}, language="en")
    first = job.next_run
    await sched.tick(first + timedelta(seconds=5))
    (j,) = await sched.jobs()
    assert j.next_run.replace(tzinfo=UTC) == first + timedelta(days=1) and said == [("en", "Reminder: Drink water")]
    # the laptop was off for 10 hours past the next run: reported as missed, not spoken
    await sched.tick(first + timedelta(days=1, hours=10))
    assert len(said) == 1
    titles = [n.title for n in await sched.notifications()]
    assert titles[0] == "Gemist: Water"
    # 3 hours late (within the 6-hour catch-up): still reminded, marked late
    (j,) = await sched.jobs()
    await sched.tick(j.next_run.replace(tzinfo=UTC) + timedelta(hours=3))
    assert said[-1] == ("en", "Reminder, a little late: Drink water")
    await sched.db.dispose()


async def test_task_runs_and_reports_approval_or_result(tmp_path: Path) -> None:
    outcomes = [
        TaskOutcome("awaiting_approval", "c1", "Ik wil een bestand schrijven.", 0.01),
        TaskOutcome("done", "c2", "Vandaag: 3 ritten gepland.", 0.02),
    ]
    seen: list[Job] = []

    async def run_task(job: Job) -> TaskOutcome:
        seen.append(job)
        return outcomes.pop(0)

    sched, said = await _scheduler(tmp_path, run_task)
    job = await sched.create("task", "Ochtendbriefing", "Maak mijn briefing", {"start": _soon(), "repeat": "daily"})
    await sched.tick(job.next_run + timedelta(seconds=1))
    assert said[-1] == ("nl", "Je geplande taak Ochtendbriefing wacht op je goedkeuring in de console.")
    assert await sched.run(job.id) == "done"  # "run now" from the console
    n = await sched.notifications()
    assert [(x.kind, x.title) for x in n] == [
        ("task", "Ochtendbriefing"),
        ("approval", "Goedkeuring nodig: Ochtendbriefing"),
    ]
    assert n[0].conversation_id == "c2" and n[0].body == "Vandaag: 3 ritten gepland."
    (j,) = await sched.jobs()
    assert j.runs == 2 and j.last_conversation_id == "c2" and j.last_cost_eur == 0.02
    assert seen[0].text == "Maak mijn briefing"
    await sched.db.dispose()


async def test_past_moment_is_refused(tmp_path: Path) -> None:
    sched, _ = await _scheduler(tmp_path)
    with pytest.raises(ValueError, match="already passed"):
        await sched.create("reminder", "x", "x", {"start": "2020-01-01T09:00", "repeat": "none"})
    await sched.db.dispose()


# ------------------------------------------------------------------ through AURIX and the API


def test_reminder_by_conversation_and_task_needs_approval(client: TestClient, provider: ScriptedProvider) -> None:
    when = _soon(60)
    provider.tool_call("reminder_set", {"text": "Bel de garage", "when": when, "repeat": "none", "language": "nl"})
    provider.reply("Goed, ik herinner je eraan.")
    r = client.post("/api/chat", json={"message": "Herinner me over een uur om de garage te bellen"}).json()
    assert r["steps"][0]["tool"] == "reminder_set" and r["steps"][0]["status"] == "done"
    jobs = client.get("/api/jobs").json()
    assert [(j["kind"], j["text"]) for j in jobs] == [("reminder", "Bel de garage")]

    provider.tool_call(
        "task_schedule",
        {
            "title": "Briefing",
            "instruction": "Vat mijn dag samen",
            "when": when,
            "repeat": "weekdays",
            "language": "nl",
        },
        tool_id="tu_2",
    )
    r = client.post("/api/chat", json={"message": "Geef me elke werkdag een briefing"}).json()
    assert r["state"] == "awaiting_approval"
    assert "Scheduled AI task “Briefing”, op weekdagen om" in r["approvals"][0]["summary"]
    assert len(client.get("/api/jobs").json()) == 1  # nothing scheduled before approval

    provider.reply("Ingepland.")
    r = client.post(f"/api/approvals/{r['approvals'][0]['id']}/decision", json={"approve": True}).json()
    assert [j["kind"] for j in client.get("/api/jobs").json()] == ["reminder", "task"]


def test_planning_api(client: TestClient, provider: ScriptedProvider) -> None:
    j = client.post(
        "/api/jobs", json={"kind": "reminder", "text": "Medicijnen", "start": _soon(30), "repeat": "daily"}
    ).json()
    assert j["when"].startswith("dagelijks om") and j["enabled"]
    assert client.post("/api/jobs", json={"kind": "reminder", "text": "x", "start": "gisteren"}).status_code == 400
    assert client.patch(f"/api/jobs/{j['id']}", json={"enabled": False}).json()["enabled"] is False
    assert client.get("/api/jobs").json() == []
    assert len(client.get("/api/jobs?all=true").json()) == 1
    assert client.post(f"/api/jobs/{j['id']}/run").json() == {"status": "notified"}  # voice off: shown only
    n = client.get("/api/notifications").json()
    assert n["unread"] == 1 and n["items"][0]["title"] == "Medicijnen" and n["items"][0]["body"] == ""
    assert client.get("/api/status").json()["notifications_unread"] == 1
    assert client.post("/api/notifications/read", json={}).json() == {"marked": 1}
    assert client.delete(f"/api/jobs/{j['id']}").json() == {"deleted": j["id"]}
    assert client.delete(f"/api/jobs/{j['id']}").status_code == 404
    st = client.get("/api/status").json()["subsystems"]["automation"]
    assert st.startswith("off")  # disabled in tests
    audit = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert {"job.created.reminder", "job.disabled", "job.run.reminder", "job.deleted"} <= set(audit)
