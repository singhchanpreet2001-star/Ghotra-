"""Agents (M4 part 2): runs with their own tools, step and budget limits, approvals, stop, schedules."""

from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient

from aurix.llm.base import LLMRequest, LLMResponse, Usage

from .conftest import ScriptedProvider


def _wait(client: TestClient, run_id: str, until: set[str], timeout: float = 5.0) -> dict[str, Any]:
    end = time.monotonic() + timeout
    r: dict[str, Any] = {}
    while time.monotonic() < end:
        r = client.get(f"/api/agents/runs/{run_id}").json()
        if r["status"] in until:
            return r
        time.sleep(0.02)
    raise AssertionError(f"run stayed {r.get('status')}: {r.get('notice')}")


def _names(req: LLMRequest) -> set[str]:
    return {t["name"] for t in req.tools}


def test_agent_run_uses_only_its_tools_and_reports(client: TestClient, provider: ScriptedProvider) -> None:
    provider.tool_call("calculate", {"expression": "1450*1.21"}).reply("De prijs is 1754,50 euro incl. btw.")
    r = client.post("/api/agents/runs", json={"agent": "research", "objective": "Bereken 1450 euro plus 21% btw"})
    r = r.json()
    assert r["status"] in {"queued", "running", "done"} and r["agent_name"] == "Onderzoeker"
    done = _wait(client, r["id"], {"done"})
    assert done["result"].startswith("De prijs") and done["spent_eur"] > 0
    assert any("calculate" in s["text"] for s in done["steps"])
    req = provider.requests[0]
    assert "AURIX agent" in req.system and "Role: researcher" in req.system
    assert "calculate" in _names(req) and "agent_start" not in _names(req) and "memory_forget" not in _names(req)
    n = client.get("/api/notifications").json()["items"][0]
    assert n["title"].startswith("🔎 Onderzoeker: klaar") and n["conversation_id"] == done["conversation_id"]
    conv = client.get(f"/api/conversations/{done['conversation_id']}").json()
    assert conv["title"].startswith("🔎 Onderzoeker")
    audit = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert {"agent.started", "agent.done"} <= set(audit)
    hud = client.get("/api/hud").json()
    assert hud["agent_runs"][0]["id"] == r["id"]
    assert [a["id"] for a in client.get("/api/agents").json()] == [
        "research",
        "assistant",
        "qa",
        "opportunities",
        "briefing",
        "mail",
    ]


def test_tool_outside_the_agent_is_refused(client: TestClient, provider: ScriptedProvider) -> None:
    provider.tool_call("memory_forget", {"id": "x"}).reply("Kon niet.")
    r = client.post("/api/agents/runs", json={"agent": "qa", "objective": "Controleer dit"}).json()
    _wait(client, r["id"], {"done"})
    result_block = provider.requests[1].messages[-1]["content"][0]
    assert result_block["is_error"] and "Unknown tool" in result_block["content"]


def test_budget_of_a_run_stops_it(client: TestClient, provider: ScriptedProvider) -> None:
    big = LLMResponse(
        [{"type": "tool_use", "id": "t1", "name": "calculate", "input": {"expression": "2+2"}}],
        "tool_use",
        "claude-sonnet-5-5",
        Usage(input_tokens=200_000, output_tokens=1000),
    )
    provider.raw(big)
    r = client.post("/api/agents/runs", json={"agent": "research", "objective": "Groot onderzoek", "budget_eur": 0.05})
    end = _wait(client, r.json()["id"], {"budget"})
    assert "Budget of this agent run" in end["notice"] and len(provider.requests) == 1
    too_much = {"agent": "research", "objective": "x y z", "budget_eur": 50}
    assert client.post("/api/agents/runs", json=too_much).status_code == 400
    assert client.post("/api/agents/runs", json={"agent": "spy", "objective": "x y z"}).status_code == 422


def test_approval_inside_a_run_then_continue(client: TestClient, provider: ScriptedProvider) -> None:
    mem = client.post("/api/memory", json={"kind": "fact", "content": "Oud adres"}).json()
    provider.tool_call("memory_forget", {"id": mem["id"]}).reply("Oud adres vergeten.")
    r = client.post("/api/agents/runs", json={"agent": "assistant", "objective": "Vergeet mijn oude adres"}).json()
    waiting = _wait(client, r["id"], {"awaiting_approval"})
    assert client.get("/api/notifications").json()["items"][0]["kind"] == "approval"
    appr = client.get("/api/approvals").json()[0]
    assert appr["conversation_id"] == waiting["conversation_id"]
    out = client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": True}).json()
    assert out["reply"] == "Oud adres vergeten."
    done = _wait(client, r["id"], {"done"})
    assert done["result"] == "Oud adres vergeten."
    assert "memory_forget" in _names(provider.requests[1])  # resumed with the agent's own tools


def test_stop_while_waiting_for_approval(client: TestClient, provider: ScriptedProvider) -> None:
    mem = client.post("/api/memory", json={"kind": "fact", "content": "Iets"}).json()
    provider.tool_call("memory_forget", {"id": mem["id"]})
    r = client.post("/api/agents/runs", json={"agent": "assistant", "objective": "Vergeet iets"}).json()
    _wait(client, r["id"], {"awaiting_approval"})
    stopped = client.post(f"/api/agents/runs/{r['id']}/stop").json()
    assert stopped["status"] == "stopped"
    assert client.get("/api/approvals").json() == []


def test_stop_during_a_step(client: TestClient) -> None:
    agents = client.app.state.agents  # type: ignore[attr-defined]

    class StopAfterFirst(ScriptedProvider):
        async def complete(self, request: LLMRequest, on_event: Any = None) -> LLMResponse:
            out = await super().complete(request, on_event)
            for run in await agents.runs(active_only=True):
                await agents.cancel(run.id)
            return out

    p = StopAfterFirst()
    p.tool_call("calculate", {"expression": "1+1"})
    client.app.state.orchestrator.provider = p  # type: ignore[attr-defined]
    r = client.post("/api/agents/runs", json={"agent": "qa", "objective": "Controleer 1+1"}).json()
    end = _wait(client, r["id"], {"stopped"})
    assert len(p.requests) == 1 and end["finished_at"]


def test_agent_start_from_chat_needs_approval(client: TestClient) -> None:
    class Routing(ScriptedProvider):
        def __init__(self) -> None:
            super().__init__()
            self.agent = ScriptedProvider()

        async def complete(self, request: LLMRequest, on_event: Any = None) -> LLMResponse:
            if "AURIX agent" in request.system:
                return await self.agent.complete(request, on_event)
            return await super().complete(request, on_event)

    p = Routing()
    client.app.state.orchestrator.provider = p  # type: ignore[attr-defined]
    p.tool_call("agent_start", {"agent": "research", "objective": "Zoek de btw-tarieven in België"})
    p.reply("De Onderzoeker is gestart.")
    p.agent.reply("Tarieven: 21%, 12%, 6%.")
    r = client.post("/api/chat", json={"message": "Laat een agent de btw-tarieven uitzoeken"}).json()
    assert r["state"] == "awaiting_approval"
    assert "Start agent Onderzoeker" in r["approvals"][0]["summary"]
    out = client.post(f"/api/approvals/{r['approvals'][0]['id']}/decision", json={"approve": True}).json()
    assert out["reply"] == "De Onderzoeker is gestart."
    run = client.get("/api/agents/runs").json()[0]
    assert run["created_by"].startswith("conversation:")
    assert _wait(client, run["id"], {"done"})["result"].startswith("Tarieven")


def test_scheduled_task_by_an_agent(client: TestClient, provider: ScriptedProvider) -> None:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    soon = (datetime.now(ZoneInfo("Europe/Brussels")) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    job = {"kind": "task", "title": "Btw-check", "text": "Controleer de btw-tarieven", "start": soon, "agent": "qa"}
    j = client.post("/api/jobs", json=job).json()
    assert j["agent"] == "qa"
    provider.reply("Alles klopt.")
    assert client.post(f"/api/jobs/{j['id']}/run").json()["status"] == "done"
    items = client.get("/api/notifications").json()["items"]
    assert len(items) == 1 and items[0]["body"] == "Alles klopt."  # reported once, by the scheduler
    run = client.get("/api/agents/runs").json()[0]
    assert run["job_id"] == j["id"] and run["agent"] == "qa"


def test_interrupted_runs_are_marked_at_startup(settings, provider: ScriptedProvider) -> None:
    import asyncio

    from aurix.db import AgentRun, Database
    from aurix.main import create_app

    async def seed() -> None:
        db = Database(settings.database_url)
        await db.create_all()
        async with db.sessionmaker() as s:
            s.add(
                AgentRun(
                    agent="research",
                    objective="x",
                    title="x",
                    conversation_id="c1",
                    status="running",
                    budget_eur=0.5,
                    max_steps=5,
                )
            )
            await s.commit()
        await db.dispose()

    asyncio.run(seed())
    with TestClient(create_app(settings, provider=provider)) as c:
        c.headers.update({"Authorization": "Bearer test-owner-token"})
        assert c.get("/api/agents/runs").json()[0]["status"] == "interrupted"
