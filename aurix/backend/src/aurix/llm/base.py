"""Provider-neutral interface for language models.

AURIX's internal transcript format is the Anthropic Messages format (content blocks), because it is
the richest one we use (tool use, thinking blocks, documents). Other providers (OpenAI, a local
model server) implement the same interface and translate at their boundary. See ADR 0002.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMError(Exception):
    def __init__(self, message: str, *, code: str = "llm_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: str | None
    model: str
    usage: Usage = field(default_factory=Usage)
    refusal_category: str | None = None

    def text(self) -> str:
        return "\n".join(b.get("text", "") for b in self.content if b.get("type") == "text").strip()

    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]


@dataclass
class LLMRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    max_tokens: int = 16000
    effort: str | None = None


class LLMProvider(Protocol):
    name: str

    def configured(self) -> bool: ...

    async def complete(self, request: LLMRequest) -> LLMResponse: ...
