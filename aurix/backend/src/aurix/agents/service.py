"""Runs agents in the background: start, live progress, approvals, cancel, result and notification."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from aurix.agents.profiles import PROFILES, Profile
from aurix.core.orchestrator import AgentSpec, BudgetExceeded, TurnResult
from aurix.db import AgentRun, Conversation, Database
from aurix.llm.costs import conversation_cost_usd
from aurix.security import audit

log = logging.getLogger("aurix.agents")

FINAL = {"done", "stopped", "budget", "failed", "interrupted"}
MAX_LOG = 80


def run_to_dict(r: AgentRun) -> dict[str, Any]:
    p = PROFILES.get(r.agent)

    def aware(dt: datetime | None) -> datetime | None:
        return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt

    return {
        "id": r.id,
        "agent": r.agent,
        "agent_name": p.name if p else r.agent,
        "icon": p.icon if p else "🤖",
        "title": r.title,
        "objective": r.objective,
        "status": r.status,
        "budget_eur": r.budget_eur,
        "spent_eur": round(r.spent_eur, 4),
        "max_steps": r.max_steps,
        "steps": r.steps or [],
        "result": r.result,
        "notice": r.notice,
        "conversation_id": r.conversation_id,
        "created_by": r.created_by,
        "job_id": r.job_id,
        "created_at": aware(r.created_at),
        "finished_at": aware(r.finished_at),
    }


class AgentError(ValueError):
    pass


class AgentService:
    def __init__(
        self,
        db: Database,
        orchestrator: Any,
        usd_to_eur: float,
        notify: Callable[[str, str, str, str | None], Awaitable[None]],
        max_parallel: int = 2,
        max_budget_eur: float = 2.0,
    ) -> None:
        self.db = db
        self.orch = orchestrator
        self.usd_to_eur = usd_to_eur
        self.notify = notify  # (kind, title, body, conversation_id)
        self.max_parallel = max_parallel
        self.max_budget_eur = max_budget_eur
        self._cancel: set[str] = set()  # run ids
        self._by_conv: dict[str, str] = {}  # conversation id -> run id (cache)
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._text: dict[str, str] = {}
        orchestrator.agent_lookup = self.spec_for
        orchestrator.on_turn_end = self.turn_ended

    # ------------------------------------------------------------------ lifecycle

    async def recover(self) -> int:
        """At startup: runs that were busy when AURIX stopped cannot continue; mark them interrupted."""
        async with self.db.sessionmaker() as s:
            rows = (await s.execute(select(AgentRun).where(AgentRun.status.in_(["queued", "running"])))).scalars().all()
            for r in rows:
                r.status, r.notice, r.finished_at = "interrupted", "AURIX was stopped during this run.", _now()
            await s.commit()
        return len(rows)

    async def stop(self) -> None:
        for t in list(self._tasks.values()):
            t.cancel()

    # ------------------------------------------------------------------ public API

    async def start(
        self,
        agent: str,
        objective: str,
        budget_eur: float | None = None,
        tier: str | None = None,
        created_by: str = "owner",
        job_id: str | None = None,
        wait: bool = False,
    ) -> AgentRun:
        profile = PROFILES.get(agent)
        if profile is None:
            raise AgentError(f"unknown agent {agent!r}; choose one of: {', '.join(PROFILES)}")
        objective = objective.strip()
        if not objective:
            raise AgentError("the objective is empty")
        budget = profile.budget_eur if budget_eur is None else float(budget_eur)
        if not 0.01 <= budget <= self.max_budget_eur:
            raise AgentError(f"budget per run must be between EUR 0.01 and {self.max_budget_eur:.2f}")
        if len([t for t in self._tasks.values() if not t.done()]) >= self.max_parallel:
            raise AgentError(f"already {self.max_parallel} agents working; wait or stop one first")
        title = objective.splitlines()[0][:90]
        async with self.db.sessionmaker() as s:
            conv = Conversation(title=f"{profile.icon} {profile.name}: {title}"[:60])
            s.add(conv)
            await s.commit()
            run = AgentRun(
                agent=agent,
                objective=objective,
                title=title,
                conversation_id=conv.id,
                budget_eur=budget,
                max_steps=profile.max_steps,
                tier=tier or profile.tier,
                created_by=created_by,
                job_id=job_id,
                steps=[_entry("start", f"{profile.name} start: {title}")],
            )
            s.add(run)
            await s.commit()
            await audit.record(
                s, created_by, "agent.started", run.id, {"agent": agent, "budget_eur": budget, "chars": len(objective)}
            )
        self._by_conv[conv.id] = run.id
        task = asyncio.create_task(self._work(run.id, conv.id, objective, run.tier))
        self._tasks[run.id] = task
        task.add_done_callback(lambda _t, rid=run.id: self._tasks.pop(rid, None))
        if wait:
            await task
            return await self.get(run.id) or run
        return run

    async def cancel(self, run_id: str, actor: str = "owner") -> AgentRun | None:
        run = await self.get(run_id)
        if run is None:
            return None
        if run.status in FINAL:
            return run
        self._cancel.add(run_id)
        async with self.db.sessionmaker() as s:
            await audit.record(s, actor, "agent.stop", run_id, {"agent": run.agent})
        if run.status == "awaiting_approval":
            await self.orch.cancel(run.conversation_id)  # withdraws the approvals; turn_ended records "stopped"
        else:
            await self._log(run_id, "stop", "Stoppen gevraagd: stopt na de huidige stap.")
        return await self.get(run_id)

    async def get(self, run_id: str) -> AgentRun | None:
        async with self.db.sessionmaker() as s:
            return await s.get(AgentRun, run_id)

    async def runs(self, limit: int = 30, active_only: bool = False) -> list[AgentRun]:
        async with self.db.sessionmaker() as s:
            q = select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)
            if active_only:
                q = q.where(AgentRun.status.in_(["queued", "running", "awaiting_approval"]))
            return list((await s.execute(q)).scalars().all())

    # ------------------------------------------------------------------ orchestrator hooks

    async def _run_for(self, conversation_id: str) -> AgentRun | None:
        async with self.db.sessionmaker() as s:
            rid = self._by_conv.get(conversation_id)
            if rid:
                return await s.get(AgentRun, rid)
            run = (
                await s.execute(select(AgentRun).where(AgentRun.conversation_id == conversation_id))
            ).scalar_one_or_none()
        if run:
            self._by_conv[conversation_id] = run.id
        return run

    async def spec_for(self, conversation_id: str) -> AgentSpec | None:
        run = await self._run_for(conversation_id)
        if run is None:
            return None
        p = PROFILES[run.agent]
        rid = run.id
        if run.status in ("awaiting_approval", "queued"):
            await self._set(rid, status="running")
        return AgentSpec(
            p.name, p.instruction, p.tools, p.web, run.max_steps, run.budget_eur, lambda: rid in self._cancel
        )

    async def turn_ended(self, result: TurnResult) -> None:
        run = await self._run_for(result.conversation_id)
        if run is None or run.status in FINAL:
            return
        p: Profile = PROFILES[run.agent]
        async with self.db.sessionmaker() as s:
            spent = await conversation_cost_usd(s, run.conversation_id) * self.usd_to_eur
        for st in result.steps:
            await self._log(run.id, "tool", f"{st.tool}: {_step_text(st.status)}")
        if result.state == "awaiting_approval":
            await self._set(run.id, status="awaiting_approval", spent_eur=spent)
            await self._log(run.id, "approval", "Wacht op jouw goedkeuring.")
            if run.job_id is None:  # a scheduled run is reported by the scheduler
                await self.notify("approval", f"{p.icon} {p.name} wacht op goedkeuring", run.title, run.conversation_id)
            return
        notice = result.notice
        if run.id in self._cancel or (notice and "stopped by the owner" in notice) or notice == "Task cancelled.":
            status = "stopped"
        elif notice and notice.startswith("Budget of this agent run"):
            status = "budget"
        elif result.reply:
            status = "done"
        else:
            status = "failed"
        self._cancel.discard(run.id)
        await self._log(run.id, "end", _END_NL[status] + (f" ({notice})" if notice and status != "done" else ""))
        async with self.db.sessionmaker() as s:
            await audit.record(
                s, "aurix", f"agent.{status}", run.id, {"agent": run.agent, "spent_eur": round(spent, 4)}
            )
        body = (result.reply or notice or "")[:600]
        if run.job_id is None:
            await self.notify(
                "task", f"{p.icon} {p.name}: {_END_NL[status].lower()} — {run.title}"[:200], body, run.conversation_id
            )
        # last, so a run shown as finished already has its log, audit entry and notification
        await self._set(run.id, status=status, spent_eur=spent, result=result.reply, notice=notice, finished_at=_now())

    # ------------------------------------------------------------------ internals

    async def _work(self, run_id: str, conversation_id: str, objective: str, tier: str | None) -> None:
        await self._set(run_id, status="running")

        async def emit(e: dict[str, Any]) -> None:
            kind = e.get("type")
            if kind == "tool" and e.get("status") == "running":
                await self._log(run_id, "tool", f"{e['name']} …")
            elif kind == "server_tool":
                q = (e.get("input") or {}).get("query") or (e.get("input") or {}).get("url") or ""
                label = "zoekt op het web" if e.get("name") == "web_search" else "leest een pagina"
                await self._log(run_id, "web", f"{label}: {str(q)[:120]}")
            elif kind == "text":
                self._text[run_id] = (self._text.get(run_id, "") + e.get("text", ""))[-400:]

        try:
            await self.orch.send(objective, conversation_id, tier=tier, emit=emit)
        except BudgetExceeded as e:
            await self._finish_error(run_id, "budget", str(e))
        except asyncio.CancelledError:
            await self._finish_error(run_id, "interrupted", "AURIX was stopped during this run.")
            raise
        except Exception as e:
            log.exception("agent run %s failed", run_id)
            await self._finish_error(run_id, "failed", f"{type(e).__name__}: {e}")
        finally:
            self._text.pop(run_id, None)

    async def _finish_error(self, run_id: str, status: str, notice: str) -> None:
        run = await self.get(run_id)
        if run is None or run.status in FINAL:
            return
        await self._log(run_id, "end", f"{_END_NL[status]} ({notice})")
        p = PROFILES[run.agent]
        if run.job_id is None:
            await self.notify(
                "task", f"{p.icon} {p.name}: {_END_NL[status].lower()} — {run.title}"[:200], notice, run.conversation_id
            )
        await self._set(run_id, status=status, notice=notice, finished_at=_now())

    async def _set(self, run_id: str, **fields: Any) -> None:
        async with self.db.sessionmaker() as s:
            run = await s.get(AgentRun, run_id)
            if run is None:
                return
            for k, v in fields.items():
                setattr(run, k, v)
            await s.commit()

    async def _log(self, run_id: str, kind: str, text: str) -> None:
        async with self.db.sessionmaker() as s:
            run = await s.get(AgentRun, run_id)
            if run is None:
                return
            run.steps = [*(run.steps or []), _entry(kind, text)][-MAX_LOG:]
            await s.commit()

    def live_text(self, run_id: str) -> str:
        return self._text.get(run_id, "")


_END_NL = {
    "done": "Klaar",
    "stopped": "Gestopt",
    "budget": "Budget op",
    "failed": "Mislukt",
    "interrupted": "Onderbroken",
}


def _step_text(status: str) -> str:
    return {"done": "klaar", "error": "fout", "declined": "geweigerd", "awaiting_approval": "wacht op goedkeuring"}.get(
        status, status
    )


def _entry(kind: str, text: str) -> dict[str, Any]:
    return {"at": _now().isoformat(), "kind": kind, "text": text[:300]}


def _now() -> datetime:
    return datetime.now(UTC)
