"""Checks the request the Anthropic provider builds, without calling the network."""

from typing import Any

import anthropic
import httpx2
import pytest

from aurix.llm.anthropic_provider import AnthropicProvider
from aurix.llm.base import LLMError, LLMRequest, Usage
from aurix.llm.costs import cost_usd


class _Msg:
    def to_dict(self, mode: str = "python") -> dict[str, Any]:
        return {
            "content": [{"type": "text", "text": "hoi"}],
            "stop_reason": "end_turn",
            "model": "claude-opus-5-5",
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": 0,
            },
        }


async def test_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    p = AnthropicProvider("sk-test")
    seen: dict[str, Any] = {}

    async def fake_create(**kw: Any) -> _Msg:
        seen.update(kw)
        return _Msg()

    monkeypatch.setattr(p._client.beta.messages, "create", fake_create)
    r = await p.complete(
        LLMRequest("claude-opus-5-5", "sys", [{"role": "user", "content": "hi"}], [{"name": "t"}], 1000, "high")
    )
    assert r.text() == "hoi" and r.usage.cache_read_tokens == 100
    assert seen["fallbacks"] == "default" and seen["betas"] == ["server-side-fallback-2026-07-01"]
    assert seen["output_config"] == {"effort": "high"} and seen["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in seen  # adaptive by default; disabling is rejected on these models

    seen.clear()
    await p.complete(LLMRequest("claude-haiku-5-5", "sys", [{"role": "user", "content": "hi"}]))
    assert "fallbacks" not in seen and "tools" not in seen


async def test_auth_error_is_translated(monkeypatch: pytest.MonkeyPatch) -> None:
    p = AnthropicProvider("sk-test")
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

    async def fail(**kw: Any) -> None:
        raise anthropic.AuthenticationError("bad key", response=httpx2.Response(401, request=req), body=None)

    monkeypatch.setattr(p._client.beta.messages, "create", fail)
    with pytest.raises(LLMError) as e:
        await p.complete(LLMRequest("claude-sonnet-5-5", "s", []))
    assert e.value.code == "auth"


def test_costs() -> None:
    assert cost_usd("claude-sonnet-5-5", Usage(1_000_000, 0)) == pytest.approx(2.0)
    assert cost_usd("claude-opus-5-5", Usage(0, 1_000_000)) == pytest.approx(20.0)
    assert cost_usd("unknown-model", Usage(1_000_000, 0)) == pytest.approx(8.0)


async def test_missing_credentials_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/nonexistent")
    p = AnthropicProvider(None)
    assert not p.configured()
    with pytest.raises(LLMError) as e:
        await p.complete(LLMRequest("claude-sonnet-5-5", "s", [{"role": "user", "content": "hi"}]))
    assert e.value.code == "not_configured"


def test_web_search_is_costed_per_search() -> None:
    assert cost_usd("claude-sonnet-5-5", Usage(web_search_requests=3)) == pytest.approx(0.03)


def _sse(events: list[dict[str, Any]]) -> bytes:
    import json

    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


async def test_streaming_with_server_tools_through_the_real_sdk() -> None:
    """Feed a recorded-shape SSE stream through the SDK and check AURIX's events, usage and container."""
    search_input = {"query": "Belgische btw tarief 2026"}
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 1},
                "container": {"id": "cntr_1", "expires_at": "2026-12-11T12:00:00Z"},
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '{"query": "Belgische btw tarief 2026"}'},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "content_block_start",
            "index": 1,
            "content_block": {
                "type": "web_search_tool_result",
                "tool_use_id": "srvtoolu_1",
                "content": [
                    {
                        "type": "web_search_result",
                        "url": "https://finance.belgium.be/btw",
                        "title": "Btw-tarieven",
                        "encrypted_content": "abc",
                        "page_age": None,
                    }
                ],
            },
        },
        {"type": "content_block_stop", "index": 1},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "text_delta", "text": "Het normale "}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "text_delta", "text": "tarief is 21%."}},
        {"type": "content_block_stop", "index": 2},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 40, "server_tool_use": {"web_search_requests": 1}},
        },
        {"type": "message_stop"},
    ]

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=_sse(events))

    p = AnthropicProvider("sk-test")
    p._client = anthropic.AsyncAnthropic(
        api_key="sk-test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    got: list[dict[str, Any]] = []

    async def sink(e: dict[str, Any]) -> None:
        got.append(e)

    r = await p.complete(
        LLMRequest(
            "claude-sonnet-5-5",
            "sys",
            [{"role": "user", "content": "btw?"}],
            server_tools=[{"type": "web_search_20260318", "name": "web_search"}],
        ),
        sink,
    )
    assert {"type": "server_tool", "name": "web_search", "input": search_input} in got
    assert {"type": "server_tool_result", "name": "web_search", "count": 1, "error": None} in got
    assert "".join(e["text"] for e in got if e["type"] == "text") == "Het normale tarief is 21%."
    assert r.text() == "Het normale tarief is 21%."
    assert r.usage.web_search_requests == 1 and r.container_id == "cntr_1"
    assert [b["type"] for b in r.content] == ["server_tool_use", "web_search_tool_result", "text"]


async def test_server_tools_and_container_in_request(monkeypatch: pytest.MonkeyPatch) -> None:
    p = AnthropicProvider("sk-test")
    seen: dict[str, Any] = {}

    async def fake_create(**kw: Any) -> _Msg:
        seen.update(kw)
        return _Msg()

    monkeypatch.setattr(p._client.beta.messages, "create", fake_create)
    web = {"type": "web_search_20260318", "name": "web_search"}
    await p.complete(LLMRequest("claude-sonnet-5-5", "s", [], [{"name": "t"}], server_tools=[web], container="c1"))
    assert seen["tools"] == [{"name": "t"}, web] and seen["container"] == "c1"
