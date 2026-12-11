"""Anthropic Claude provider (official `anthropic` SDK, async client)."""

from __future__ import annotations

import os
from typing import Any

import anthropic

from aurix.llm.base import LLMError, LLMRequest, LLMResponse, Usage

# Models that accept the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1")
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None = None, *, refusal_fallbacks: bool = True, timeout: float = 300.0) -> None:
        self._api_key = api_key
        self._fallbacks = refusal_fallbacks
        # With no explicit key the SDK resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an `ant auth login`
        # profile on its own.
        kwargs: dict[str, Any] = {"timeout": timeout, "max_retries": 2}
        if api_key:
            kwargs["api_key"] = api_key
        self._client = anthropic.AsyncAnthropic(**kwargs)

    def configured(self) -> bool:
        return bool(self._api_key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))

    async def complete(self, request: LLMRequest) -> LLMResponse:
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": request.messages,
            # Cache the stable prefix (tools + system + earlier turns) automatically.
            "cache_control": {"type": "ephemeral"},
        }
        if request.tools:
            params["tools"] = request.tools
        if request.effort:
            params["output_config"] = {"effort": request.effort}
        if self._fallbacks and request.model in _FALLBACK_MODELS:
            params["betas"] = [_FALLBACK_BETA]
            params["fallbacks"] = "default"

        try:
            msg = await self._client.beta.messages.create(**params)
        except anthropic.AuthenticationError as e:
            raise LLMError("The Anthropic API key was rejected.", code="auth") from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("The Anthropic API key lacks permission for this request.", code="permission") from e
        except anthropic.NotFoundError as e:
            raise LLMError(f"Model or endpoint not found ({request.model}).", code="not_found") from e
        except anthropic.RateLimitError as e:
            raise LLMError(
                "Anthropic rate limit reached; try again shortly.", code="rate_limited", retryable=True
            ) from e
        except anthropic.BadRequestError as e:
            raise LLMError(f"Request rejected by the API: {e.message}", code="bad_request") from e
        except anthropic.APIStatusError as e:
            raise LLMError(
                f"Anthropic API error {e.status_code}.", code="api_error", retryable=e.status_code >= 500
            ) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API.", code="connection", retryable=True) from e
        except TypeError as e:
            # The SDK raises TypeError when it finds no API key, auth token or `ant auth login` profile.
            if "authentication" not in str(e):
                raise
            raise LLMError(
                "No Anthropic credentials are configured. Set ANTHROPIC_API_KEY in .env.", code="not_configured"
            ) from e
        except anthropic.AnthropicError as e:
            raise LLMError(f"Anthropic client error: {e}", code="client_error") from e

        data = msg.to_dict(mode="json")
        u = data.get("usage") or {}
        details = data.get("stop_details") or {}
        return LLMResponse(
            content=list(data.get("content") or []),
            stop_reason=data.get("stop_reason"),
            model=data.get("model") or request.model,
            usage=Usage(
                input_tokens=int(u.get("input_tokens") or 0),
                output_tokens=int(u.get("output_tokens") or 0),
                cache_read_tokens=int(u.get("cache_read_input_tokens") or 0),
                cache_write_tokens=int(u.get("cache_creation_input_tokens") or 0),
            ),
            refusal_category=details.get("category") if data.get("stop_reason") == "refusal" else None,
        )
