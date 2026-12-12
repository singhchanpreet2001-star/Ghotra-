"""The scheduler: runs reminders and scheduled AI tasks when they are due, and keeps the notification center.

* Every `check_seconds` it looks for enabled jobs whose `next_run` has passed.
* Before running a job it moves `next_run` on (or disables a one-off), so a crash never runs it twice.
* A reminder becomes a notification and, when the voice is ready, is spoken on the laptop.
* A task runs as a normal AURIX turn in its own conversation ("⏰ title"): same tools, same permission levels.
  Anything that needs approval waits in the console, and a notification says so.
* Missed runs (laptop off or asleep): a reminder missed by less than `catch_up_hours` still fires (marked late);
  older ones are reported as missed. A task is run late only within `catch_up_hours`, otherwise skipped and
  reported. Nothing is ever run more than once to catch up.

See docs/adr/0007-scheduler.md.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from aurix.automation.schedule import describe, next_run, validate
from aurix.db import Database, Job, Notification, utcnow
from aurix.security import audit

log = logging.getLogger("aurix.scheduler")

KINDS = ("reminder", "task")


@dataclass
class TaskOutcome:
    status: str  # done | awaiting_approval | error | budget
    conversation_id: str | None
    reply: str
    cost_eur: float = 0.0


TaskRunner = Callable[[Job], Awaitable[TaskOutcome]]
Announcer = Callable[[str, str, str], Awaitable[bool]]  # (text, language, Dutch fallback) -> spoken?

SAY = {
    "reminder": {"nl": "Herinnering: {text}", "en": "Reminder: {text}", "pa": "ਯਾਦ ਦਿਵਾਉਣਾ: {text}"},
    "late": {"nl": "Herinnering, iets te laat: {text}", "en": "Reminder, a little late: {text}", "pa": "ਯਾਦ: {text}"},
    "task_done": {"nl": "Je geplande taak {title} is klaar.", "en": "Your scheduled task {title} is done.",
                  "pa": "ਤੁਹਾਡਾ ਕੰਮ {title} ਪੂਰਾ ਹੋ ਗਿਆ ਹੈ।"},
    "task_approval": {"nl": "Je geplande taak {title} wacht op je goedkeuring in de console.",
                      "en": "Your scheduled task {title} is waiting for your approval in the console.",
                      "pa": "ਤੁਹਾਡਾ ਕੰਮ {title} ਕੰਸੋਲ ਵਿੱਚ ਮਨਜ਼ੂਰੀ ਦੀ ਉਡੀਕ ਕਰ ਰਿਹਾ ਹੈ।"},
}  # fmt: skip
# said instead when there is no voice for the job's language (Punjabi, for now)
FALLBACK_NL = {
    "reminder": "Je hebt een herinnering. Kijk in de console.",
    "late": "Je hebt een herinnering. Kijk in de console.",
    "task_done": "Een geplande taak is klaar. Kijk in de console.",
    "task_approval": "Een geplande taak wacht op je goedkeuring in de console.",
}


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def job_to_dict(j: Job) -> dict[str, Any]:
    try:
        when = describe(j.schedule)
    except ValueError:
        when = "?"
    return {
        "id": j.id,
        "kind": j.kind,
        "title": j.title,
        "text": j.text,
        "language": j.language,
        "schedule": j.schedule,
        "when": when,
        "next_run": _aware(j.next_run),
        "enabled": j.enabled,
        "created_by": j.created_by,
        "runs": j.runs,
        "last_run": _aware(j.last_run),
        "last_status": j.last_status,
        "last_conversation_id": j.last_conversation_id,
        "last_cost_eur": j.last_cost_eur,
        "agent": j.agent,
        "created_at": _aware(j.created_at),
    }


def notification_to_dict(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "conversation_id": n.conversation_id,
        "job_id": n.job_id,
        "created_at": _aware(n.created_at),
        "read": n.read_at is not None,
    }


class Scheduler:
    def __init__(
        self,
        db: Database,
        timezone: str,
        run_task: TaskRunner | None = None,
        announce: Announcer | None = None,
        check_seconds: float = 15,
        catch_up_hours: float = 6,
        enabled: bool = True,
    ) -> None:
        self.db = db
        self.timezone = timezone
        self.run_task = run_task
        self.announce = announce
        self.check_seconds = check_seconds
        self.catch_up = timedelta(hours=catch_up_hours)
        self.enabled = enabled
        self._task: asyncio.Task[None] | None = None
        self._running: set[str] = set()
        self.last_error: str | None = None
        # called after every new notification (M5: Web Push to the owner's phone)
        self.on_notify: Callable[[Notification], Awaitable[None]] | None = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
                self.last_error = None
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.check_seconds)

    # ------------------------------------------------------------ jobs

    async def create(
        self,
        kind: str,
        title: str,
        text: str,
        schedule: dict[str, Any],
        language: str = "nl",
        created_by: str = "owner",
        agent: str | None = None,
    ) -> Job:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        sch = validate(schedule)
        first = next_run(sch, datetime.now(UTC) - timedelta(seconds=1), self.timezone)
        if first is None:
            raise ValueError(f"that moment ({sch['start']}) has already passed")
        async with self.db.sessionmaker() as s:
            job = Job(
                kind=kind,
                title=title.strip()[:200] or text.strip()[:60],
                text=text.strip(),
                language=language if language in ("nl", "en", "pa") else "nl",
                schedule=sch,
                next_run=first,
                created_by=created_by[:64],
                agent=agent if kind == "task" else None,
            )
            s.add(job)
            await s.commit()
            await audit.record(s, created_by[:64], f"job.created.{kind}", job.id, {"title": job.title, "schedule": sch})
            return job

    async def jobs(self, include_finished: bool = False) -> list[Job]:
        async with self.db.sessionmaker() as s:
            q = select(Job)
            if not include_finished:
                q = q.where(Job.enabled.is_(True))
            rows = (await s.execute(q)).scalars().all()
        far = datetime.max.replace(tzinfo=UTC)
        return sorted(rows, key=lambda j: (_aware(j.next_run) or far, j.created_at))

    async def set_enabled(self, job_id: str, enabled: bool, actor: str = "owner") -> Job | None:
        async with self.db.sessionmaker() as s:
            job = await s.get(Job, job_id)
            if job is None:
                return None
            job.enabled = enabled
            if enabled:
                job.next_run = next_run(job.schedule, datetime.now(UTC), self.timezone)
                if job.next_run is None:
                    job.enabled = False
            await s.commit()
            await audit.record(s, actor, "job.enabled" if job.enabled else "job.disabled", job.id, {})
            return job

    async def delete(self, job_id: str, actor: str = "owner") -> bool:
        async with self.db.sessionmaker() as s:
            job = await s.get(Job, job_id)
            if job is None:
                return False
            await s.delete(job)
            await s.commit()
            await audit.record(s, actor, "job.deleted", job_id, {"title": job.title})
            return True

    # ------------------------------------------------------------ running

    async def tick(self, now: datetime | None = None) -> list[str]:
        """Run every job that is due. Returns the ids of the jobs started."""
        now = now or datetime.now(UTC)
        async with self.db.sessionmaker() as s:
            due = (
                (
                    await s.execute(
                        select(Job).where(Job.enabled.is_(True), Job.next_run.is_not(None), Job.next_run <= now)
                    )
                )
                .scalars()
                .all()
            )
            started: list[tuple[str, datetime]] = []
            for job in due:
                if job.id in self._running:
                    continue
                scheduled = _aware(job.next_run)
                assert scheduled is not None
                # move on first, so a crash or restart never runs the same occurrence twice
                job.next_run = next_run(job.schedule, now, self.timezone)
                if job.next_run is None:
                    job.enabled = False
                started.append((job.id, scheduled))
            await s.commit()
        for job_id, scheduled in started:
            await self.run(job_id, scheduled=scheduled, now=now)
        return [j for j, _ in started]

    async def run(self, job_id: str, scheduled: datetime | None = None, now: datetime | None = None) -> str:
        """Run one job now (`scheduled` is the occurrence being served; None = started by the owner)."""
        now = now or datetime.now(UTC)
        async with self.db.sessionmaker() as s:
            job = await s.get(Job, job_id)
            if job is None:
                return "missing"
            s.expunge(job)
        late = scheduled is not None and now - scheduled > timedelta(minutes=2)
        if late and now - scheduled > self.catch_up:  # type: ignore[operator]
            status = "missed"
            await self.notify(
                job.kind,
                f"Gemist: {job.title}",
                f"Gepland {describe(job.schedule)}; AURIX stond toen niet aan"
                + (f" ({scheduled:%d-%m %H:%M} UTC)." if scheduled else ".")
                + (f" {job.text}" if job.kind == "reminder" else " De taak is overgeslagen."),
                job_id=job.id,
            )
        elif job.kind == "reminder":
            status = await self._remind(job, late)
        else:
            status = await self._task_run(job)
        async with self.db.sessionmaker() as s:
            fresh = await s.get(Job, job_id)
            if fresh is not None:
                fresh.runs += 1
                fresh.last_run, fresh.last_status = now, status
                if job.kind == "task":
                    fresh.last_conversation_id = job.last_conversation_id
                    fresh.last_cost_eur = job.last_cost_eur
                await s.commit()
            await audit.record(s, "aurix", f"job.run.{job.kind}", job_id, {"status": status, "late": late})
        return status

    async def _remind(self, job: Job, late: bool) -> str:
        body = "" if job.text.strip() == job.title.strip() else job.text
        await self.notify("reminder", job.title, body, job_id=job.id)
        spoken = await self._say("late" if late else "reminder", job.language, text=job.text)
        return "spoken" if spoken else "notified"

    async def _task_run(self, job: Job) -> str:
        if self.run_task is None:
            return "error"
        self._running.add(job.id)
        try:
            out = await self.run_task(job)
        except Exception as e:
            log.exception("scheduled task %s failed", job.id)
            out = TaskOutcome("error", None, f"{type(e).__name__}: {e}")
        finally:
            self._running.discard(job.id)
        job.last_conversation_id, job.last_cost_eur = out.conversation_id, round(out.cost_eur, 4)
        if out.status == "awaiting_approval":
            await self.notify(
                "approval",
                f"Goedkeuring nodig: {job.title}",
                out.reply or "De geplande taak wacht op je goedkeuring.",
                out.conversation_id,
                job.id,
            )
            await self._say("task_approval", job.language, title=job.title)
        elif out.status == "done":
            await self.notify("task", job.title, out.reply[:2000], out.conversation_id, job.id)
            await self._say("task_done", job.language, title=job.title)
        else:
            await self.notify("system", f"Taak mislukt: {job.title}", out.reply[:500], out.conversation_id, job.id)
        return out.status

    async def _say(self, key: str, language: str, **values: str) -> bool:
        if self.announce is None:
            return False
        lang = language if language in SAY[key] else "nl"
        try:
            return await self.announce(SAY[key][lang].format(**values), lang, FALLBACK_NL[key])
        except Exception:
            log.exception("could not speak %s", key)
            return False

    # ------------------------------------------------------------ notifications

    async def notify(
        self,
        kind: str,
        title: str,
        body: str = "",
        conversation_id: str | None = None,
        job_id: str | None = None,
    ) -> Notification:
        async with self.db.sessionmaker() as s:
            n = Notification(kind=kind, title=title[:200], body=body, conversation_id=conversation_id, job_id=job_id)
            s.add(n)
            await s.commit()
        if self.on_notify:
            try:
                await self.on_notify(n)
            except Exception as e:  # a push problem must never lose the notification itself
                log.warning("notification hook failed: %s", e)
        return n

    async def notifications(self, limit: int = 50, unread_only: bool = False) -> list[Notification]:
        async with self.db.sessionmaker() as s:
            q = select(Notification).order_by(Notification.created_at.desc()).limit(limit)
            if unread_only:
                q = q.where(Notification.read_at.is_(None))
            return list((await s.execute(q)).scalars().all())

    async def unread(self) -> int:
        async with self.db.sessionmaker() as s:
            q = select(func.count()).select_from(Notification).where(Notification.read_at.is_(None))
            return int((await s.execute(q)).scalar_one())

    async def mark_read(self, ids: list[str] | None = None) -> int:
        async with self.db.sessionmaker() as s:
            q = select(Notification).where(Notification.read_at.is_(None))
            if ids is not None:
                q = q.where(Notification.id.in_(ids))
            rows = (await s.execute(q)).scalars().all()
            for n in rows:
                n.read_at = utcnow()
            await s.commit()
            return len(rows)
