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
