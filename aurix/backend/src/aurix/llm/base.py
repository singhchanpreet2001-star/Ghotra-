"""Provider-neutral interface for language models.

AURIX's internal transcript format is the Anthropic Messages format (content blocks), because it is
the richest one we use (tool use, thinking blocks, documents). Other providers (OpenAI, a local
model server) implement the same interface and translate at their boundary. See ADR 0002.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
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
    web_search_requests: int = 0
    web_fetch_requests: int = 0


@dataclass
class LLMResponse:
    content: list[dict[str, Any]]
    stop_reason: str | None
    model: str
    usage: Usage = field(default_factory=Usage)
    refusal_category: str | None = None
    # Server-side tools (web search/fetch with dynamic filtering) run in a container; a paused turn must resume
    # in the same one.
    container_id: str | None = None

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
    # Provider-executed tools, e.g. {"type": "web_search_20260318", "name": "web_search"}.
    server_tools: list[dict[str, Any]] = field(default_factory=list)
    container: str | None = None


# Progress events while a response is generated:
#   {"type": "text", "text": "..."}                                   a piece of the answer
#   {"type": "server_tool", "name": "web_search", "input": {...}}      the model started a web search/fetch
#   {"type": "server_tool_result", "name": "...", "count": n, "error": str | None}
EventSink = Callable[[dict[str, Any]], Awaitable[None]]


class LLMProvider(Protocol):
    name: str

    def configured(self) -> bool: ...

    async def complete(self, request: LLMRequest, on_event: EventSink | None = None) -> LLMResponse: ...
