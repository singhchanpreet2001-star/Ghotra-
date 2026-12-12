"""M6 part 1: business profile, opportunities, follow-ups, the Kansenzoeker and Briefing agents."""

from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi.testclient import TestClient

from .conftest import ScriptedProvider
from .test_agents import _names, _wait


def _context(provider: ScriptedProvider) -> str:
    """The system-context message AURIX adds to the last turn."""
    msgs = provider.requests[-1].messages
    texts = [b.get("text", "") for m in msgs for b in (m["content"] if isinstance(m["content"], list) else [])]
    return "\n".join(t for t in texts if t.startswith("Context for this turn"))


def test_profile_is_edited_in_the_console_and_used_in_every_turn(
    client: TestClient, provider: ScriptedProvider
) -> None:
    empty = client.get("/api/business/profile").json()
    assert empty["filled"] == 0 and empty["fields"][0]["key"] == "company"
    r = client.put(
        "/api/business/profile",
        json={"fields": {"company": "Ghotra Transport BV", "assets": "12 vrachtwagens", "look_for": "aanbestedingen"}},
    )
    assert r.status_code == 200 and r.json()["filled"] == 3
    assert client.put("/api/business/profile", json={"fields": {"password": "x"}}).status_code == 400

    provider.reply("Ok.")
    client.post("/api/chat", json={"message": "Wat kan ik dit jaar beter doen?"})
    ctx = _context(provider)
    assert "The owner's business" in ctx and "Ghotra Transport BV" in ctx and "12 vrachtwagens" in ctx
    assert "right hand" in provider.requests[-1].system
    assert {"business_profile_update", "opportunity_save", "followup_add"} <= _names(provider.requests[-1])


def test_aurix_updates_the_profile_when_told(client: TestClient, provider: ScriptedProvider) -> None:
    client.put("/api/business/profile", json={"fields": {"assets": "12 vrachtwagens"}})
    provider.tool_call("business_profile_update", {"changes": {"assets": "14 vrachtwagens, 20 trailers"}}).reply(
        "Genoteerd."
    )
    r = client.post("/api/chat", json={"message": "We hebben nu 14 vrachtwagens en 20 trailers"}).json()
    assert r["state"] == "idle" and r["steps"][0]["status"] == "done"  # Level 1: no approval
    fields = {f["key"]: f["value"] for f in client.get("/api/business/profile").json()["fields"]}
    assert fields["assets"] == "14 vrachtwagens, 20 trailers"
    audit = client.get("/api/audit").json()["events"]
    assert any(e["action"] == "business.profile" and e["actor"].startswith("conversation:") for e in audit)


def test_opportunities_are_saved_once_and_become_follow_ups(client: TestClient, provider: ScriptedProvider) -> None:
    opp = {
        "title": "Aanbesteding afvaltransport Stad Gent",
        "kind": "tender",
        "summary": "Raamcontract 4 jaar",
        "why": "Past bij jullie vloot in Oost-Vlaanderen",
        "next_step": "Bestek downloaden en vragen indienen",
        "source_url": "https://example.org/tender/123",
        "deadline": "2027-01-20",
    }
    provider.tool_call("opportunity_save", opp).tool_call(
        "opportunity_save", {**opp, "summary": "Raamcontract 4 jaar, 3 percelen"}, "tu_2"
    ).reply("Klaar.")
    client.post("/api/chat", json={"message": "Zoek aanbestedingen"})
    items = client.get("/api/business/opportunities").json()
    assert len(items) == 1 and items[0]["summary"].endswith("3 percelen") and items[0]["status"] == "new"
    second = provider.requests[2].messages[-1]["content"][0]["content"]
    assert "Already known" in second

    oid = items[0]["id"]
    f = client.post(f"/api/business/opportunities/{oid}/followup").json()
    assert (
        f["title"] == "Bestek downloaden en vragen indienen" and f["due"] == "2027-01-20" and f["opportunity_id"] == oid
    )
    assert client.get("/api/business/opportunities?status=interested").json()[0]["id"] == oid
    assert client.patch(f"/api/business/opportunities/{oid}", json={"status": "nope"}).status_code == 400
    bad = {**opp, "source_url": "javascript:alert(1)", "title": "x"}
    provider.tool_call("opportunity_save", bad).reply("Ok.")
    client.post("/api/chat", json={"message": "nog een"})
    assert provider.requests[-1].messages[-1]["content"][0]["is_error"]


def test_follow_ups_are_kept_until_done_and_overdue_ones_are_shown(
    client: TestClient, provider: ScriptedProvider
) -> None:
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    a = client.post("/api/business/followups", json={"title": "Offerte Colruyt nabellen", "due": yesterday}).json()
    client.post("/api/business/followups", json={"title": "Verzekering vergelijken"})
    assert client.post("/api/business/followups", json={"title": "x", "due": "morgen"}).status_code == 400
    items = client.get("/api/business/followups").json()
    assert [i["title"] for i in items] == ["Offerte Colruyt nabellen", "Verzekering vergelijken"]  # dated first

    provider.reply("Ok.")
    client.post("/api/chat", json={"message": "Wat moet ik nog doen?"})
    assert f"[{a['id']}] Offerte Colruyt nabellen (OVERDUE, was {yesterday})" in _context(provider)

    provider.tool_call("followup_close", {"id": a["id"]}).reply("Afgevinkt.")
    client.post("/api/chat", json={"message": "Colruyt is gebeld"})
    assert [i["title"] for i in client.get("/api/business/followups").json()] == ["Verzekering vergelijken"]
    assert client.get("/api/business/followups?all=true").json()[0]["status"] in {"done", "open"}
    assert client.patch("/api/business/followups/nope", json={"status": "done"}).status_code == 404


def test_kansenzoeker_and_briefing_agents(client: TestClient, provider: ScriptedProvider) -> None:
    client.put("/api/business/profile", json={"fields": {"activity": "wegtransport", "region": "België"}})
    provider.tool_call("business_profile_read", {}).tool_call(
        "opportunity_save",
        {
            "title": "VLAIO subsidie",
            "kind": "subsidy",
            "summary": "s",
            "why": "w",
            "next_step": "aanvragen",
            "source_url": "https://example.org/vlaio",
        },
        "tu_2",
    ).reply("1. VLAIO subsidie: aanvragen.")
    r = client.post(
        "/api/agents/runs", json={"agent": "opportunities", "objective": "Zoek kansen voor deze week"}
    ).json()
    done = _wait(client, r["id"], {"done"})
    assert done["agent_name"] == "Kansenzoeker" and done["result"].startswith("1. VLAIO")
    req = provider.requests[0]
    assert "business development scout" in req.system and req.server_tools  # web on
    assert {"opportunity_save", "opportunity_list", "business_profile_read"} <= _names(req)
    assert "memory_forget" not in _names(req) and "business_profile_update" not in _names(req)
    assert client.get("/api/business/opportunities").json()[0]["title"] == "VLAIO subsidie"

    provider.reply("Vandaag: niets dringends.")
    r = client.post("/api/agents/runs", json={"agent": "briefing", "objective": "Briefing van vandaag"}).json()
    done = _wait(client, r["id"], {"done"})
    req = provider.requests[-1]
    assert "chief of staff" in req.system and not req.server_tools and req.model == "claude-haiku-5-5"

    # a weekly scan and a daily briefing are ordinary scheduled tasks done by these agents
    for agent in ("opportunities", "briefing"):
        job = client.post(
            "/api/jobs",
            json={"kind": "task", "text": "x", "start": "2027-01-04T07:30", "repeat": "weekly", "agent": agent},
        )
        assert job.status_code == 200 and job.json()["agent"] == agent
    assert json.dumps(client.get("/api/agents").json()).count("Kansenzoeker") == 1
