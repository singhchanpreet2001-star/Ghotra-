"""End-to-end tests through the HTTP API with a scripted model."""

from fastapi.testclient import TestClient

from aurix.llm.base import LLMError, LLMResponse, Usage
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool

from .conftest import ScriptedProvider


def test_health_is_public_but_api_needs_token(client: TestClient) -> None:
    assert client.get("/health", headers={"Authorization": ""}).json()["status"] == "ok"
    assert client.get("/api/status", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
    st = client.get("/api/status").json()
    assert st["llm"]["configured"] is True
    assert st["subsystems"]["voice"].startswith("off")


def test_plain_chat_turn(client: TestClient, provider: ScriptedProvider) -> None:
    provider.reply("Goedemorgen! Waarmee kan ik helpen?", input_tokens=1000, output_tokens=100)
    r = client.post("/api/chat", json={"message": "Goedemorgen, kun je mij helpen met mijn planning?"}).json()
    assert r["state"] == "idle" and r["reply"].startswith("Goedemorgen")
    assert r["language"] == "nl"

    req = provider.requests[0]
    assert req.messages[0]["role"] == "user"
    assert req.messages[1]["role"] == "system" and "Reply in Dutch." in req.messages[1]["content"][0]["text"]
    assert "AURIX" in req.system and "Current time" not in req.system  # volatile context kept out of the prefix
    assert {t["name"] for t in req.tools} >= {"calculate", "memory_save", "workspace_write"}

    conv = client.get(f"/api/conversations/{r['conversation_id']}").json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]  # system context hidden
    assert client.get("/api/status").json()["budget"]["spent_eur"] > 0


def test_level1_tool_runs_autonomously(client: TestClient, provider: ScriptedProvider) -> None:
    provider.tool_call("calculate", {"expression": "1250 * 1.21"}).reply("Inclusief btw: EUR 1512.50")
    r = client.post("/api/chat", json={"message": "Wat is 1250 euro plus 21% btw?"}).json()
    assert r["state"] == "idle"
    roles = [m["role"] for m in client.get(f"/api/conversations/{r['conversation_id']}").json()["messages"]]
    assert roles == ["user", "assistant", "tool", "assistant"]
    assert r["steps"] == [
        {"tool": "calculate", "level": 1, "input": {"expression": "1250 * 1.21"}, "status": "done", "output": "1512.5"}
    ]
    tool_result = provider.requests[1].messages[-1]["content"][0]
    assert tool_result == {"type": "tool_result", "tool_use_id": "tu_1", "content": "1512.5"}


def test_level2_tool_waits_for_approval_then_runs(client: TestClient, provider: ScriptedProvider, settings) -> None:
    provider.tool_call("workspace_write", {"path": "plan.md", "content": "# Plan"}, text="I'll save it.")
    r = client.post("/api/chat", json={"message": "Save a plan file please"}).json()
    assert r["state"] == "awaiting_approval"
    assert len(provider.requests) == 1
    assert not (settings.workspace_dir / "plan.md").exists()  # nothing happened yet
    appr = r["approvals"][0]
    assert appr["level"] == 2 and "plan.md" in appr["summary"]
    assert client.get("/api/approvals").json()[0]["id"] == appr["id"]

    # A new message is refused while the turn is paused.
    assert (
        client.post("/api/chat", json={"message": "hello", "conversation_id": r["conversation_id"]}).status_code == 409
    )

    provider.reply("Saved plan.md.")
    r2 = client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": True}).json()
    assert r2["state"] == "idle" and r2["reply"] == "Saved plan.md."
    assert (settings.workspace_dir / "plan.md").read_text() == "# Plan"
    assert client.post(f"/api/approvals/{appr['id']}/decision", json={"approve": True}).status_code == 400

    actions = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert {"approval.requested", "approval.approved", "tool.executed"} <= set(actions)
    assert client.get("/api/audit").json()["chain"]["ok"] is True


def test_denied_action_is_reported_to_model(client: TestClient, provider: ScriptedProvider, settings) -> None:
    provider.tool_call("workspace_write", {"path": "x.txt", "content": "x"})
    r = client.post("/api/chat", json={"message": "write x"}).json()
    provider.reply("Understood, I did not write the file.")
    r2 = client.post(
        f"/api/approvals/{r['approvals'][0]['id']}/decision", json={"approve": False, "note": "not now"}
    ).json()
    assert r2["state"] == "idle"
    result = provider.requests[-1].messages[-1]["content"][0]
    assert result["is_error"] is True and "declined" in result["content"] and "not now" in result["content"]
    assert not (settings.workspace_dir / "x.txt").exists()


def test_mixed_parallel_calls_return_results_together(client: TestClient, provider: ScriptedProvider) -> None:
    provider.tool_calls(
        [("a", "calculate", {"expression": "2+2"}), ("b", "workspace_write", {"path": "n.txt", "content": "4"})]
    )
    r = client.post("/api/chat", json={"message": "compute and save"}).json()
    assert r["state"] == "awaiting_approval"
    provider.reply("Done.")
    client.post(f"/api/approvals/{r['approvals'][0]['id']}/decision", json={"approve": True})
    results = provider.requests[-1].messages[-1]["content"]
    assert [b["tool_use_id"] for b in results] == ["a", "b"]  # one message, original order
    assert results[0]["content"] == "4"


def test_level3_requires_authorization_phrase(settings, provider: ScriptedProvider) -> None:
    from aurix.main import build_registry, create_app

    ran: list[dict] = []

    async def pay(args, ctx):
        ran.append(args)
        return "paid"

    reg = build_registry(settings)
    reg.register(
        Tool(
            "test_payment",
            "test only",
            {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
            PermissionLevel.EXPLICIT_AUTHORIZATION,
            pay,
        )
    )
    with TestClient(create_app(settings, provider=provider, registry=reg)) as c:
        c.headers.update({"Authorization": "Bearer test-owner-token"})
        provider.tool_call("test_payment", {})
        r = c.post("/api/chat", json={"message": "pay it"}).json()
        aid = r["approvals"][0]["id"]
        assert c.post(f"/api/approvals/{aid}/decision", json={"approve": True}).status_code == 400
        assert (
            c.post(
                f"/api/approvals/{aid}/decision", json={"approve": True, "confirmation": "AUTHORIZE wrong"}
            ).status_code
            == 400
        )
        assert ran == []
        provider.reply("Payment done.")
        ok = c.post(
            f"/api/approvals/{aid}/decision", json={"approve": True, "confirmation": "AUTHORIZE test_payment"}
        ).json()
        assert ok["reply"] == "Payment done." and ran == [{}]


def test_cancel_paused_turn(client: TestClient, provider: ScriptedProvider) -> None:
    provider.tool_call("workspace_write", {"path": "y.txt", "content": "y"})
    r = client.post("/api/chat", json={"message": "write y"}).json()
    c = client.post(f"/api/conversations/{r['conversation_id']}/cancel").json()
    assert c["state"] == "idle"
    assert client.get("/api/approvals").json() == []
    provider.reply("Okay.")
    r2 = client.post("/api/chat", json={"message": "never mind", "conversation_id": r["conversation_id"]}).json()
    assert r2["reply"] == "Okay."
    roles = [m["role"] for m in provider.requests[-1].messages]
    assert roles == ["user", "system", "assistant", "user", "system"]  # tool result + new message merged


def test_budget_guard_blocks_requests(client: TestClient, provider: ScriptedProvider) -> None:
    # 3M output tokens on Sonnet = $30 > EUR 10 budget.
    provider.queue.append(
        LLMResponse([{"type": "text", "text": "big"}], "end_turn", "claude-sonnet-5-5", Usage(output_tokens=3_000_000))
    )
    client.post("/api/chat", json={"message": "Write a very long essay about logistics"})
    r = client.post("/api/chat", json={"message": "one more"})
    assert r.status_code == 402 and "budget" in r.json()["detail"]


def test_llm_error_is_reported_not_hidden(client: TestClient, provider: ScriptedProvider) -> None:
    provider.queue.append(LLMError("The Anthropic API key was rejected.", code="auth"))
    r = client.post("/api/chat", json={"message": "hello there"}).json()
    assert r["state"] == "idle" and r["reply"] is None and "rejected" in r["notice"]


def test_tool_loop_is_bounded(client: TestClient, provider: ScriptedProvider, settings) -> None:
    for i in range(settings.max_tool_iterations):
        provider.tool_call("calculate", {"expression": "1+1"}, tool_id=f"t{i}")
    r = client.post("/api/chat", json={"message": "loop forever"}).json()
    assert "Stopped after" in r["notice"]


def test_memory_api_and_model_memory_tool(client: TestClient, provider: ScriptedProvider) -> None:
    m = client.post("/api/memory", json={"kind": "preference", "content": "Use metric units"}).json()
    assert client.post("/api/memory", json={"kind": "fact", "content": "password: x"}).status_code == 400
    provider.reply("ok")
    client.post("/api/chat", json={"message": "How far is Brussels from Paris?"})
    assert "Use metric units" in provider.requests[-1].messages[1]["content"][0]["text"]

    provider.tool_call("memory_save", {"kind": "fact", "content": "Owner's fleet has 12 trucks"}).reply("Noted.")
    client.post("/api/chat", json={"message": "Remember: my fleet has 12 trucks"})
    assert any("12 trucks" in i["content"] for i in client.get("/api/memory").json())

    corrected = client.post(f"/api/memory/{m['id']}/correct", json={"content": "Use metric units and EUR"}).json()
    assert corrected["supersedes_id"] == m["id"]
    assert client.delete(f"/api/memory/{corrected['id']}").status_code == 200


def test_routing_is_visible_and_overridable(client: TestClient, provider: ScriptedProvider) -> None:
    provider.reply("hi").reply("analysis").reply("forced")
    assert client.post("/api/chat", json={"message": "hello"}).json()["route"]["tier"] == "fast"
    deep = client.post("/api/chat", json={"message": "Analyse the cash flow of my transport company for 2027"}).json()
    assert deep["route"]["tier"] == "deep" and provider.requests[1].model == "claude-opus-5-5"
    forced = client.post("/api/chat", json={"message": "hello", "tier": "deep"}).json()
    assert forced["route"]["reason"] == "chosen by owner"


def test_missing_timezone_database_falls_back_to_utc(
    client: TestClient, provider: ScriptedProvider, monkeypatch
) -> None:
    from zoneinfo import ZoneInfoNotFoundError

    import aurix.core.orchestrator as orch

    def no_zones(name: str):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr(orch, "ZoneInfo", no_zones)
    provider.reply("ok")
    r = client.post("/api/chat", json={"message": "hallo daar, hoe gaat het?"})
    assert r.status_code == 200 and r.json()["reply"] == "ok"
    assert "(UTC)" in provider.requests[-1].messages[1]["content"][0]["text"]


def test_unexpected_errors_return_readable_json(client: TestClient, provider: ScriptedProvider, monkeypatch) -> None:
    async def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(provider, "complete", boom)
    with TestClient(client.app, raise_server_exceptions=False) as c:
        c.headers.update(client.headers)
        r = c.post("/api/chat", json={"message": "hallo"})
    assert r.status_code == 500 and "RuntimeError: disk full" in r.json()["detail"]
