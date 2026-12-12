"""Tool definitions and registry.

A tool is a typed capability the orchestrator can offer to a model. Each tool declares its own
permission level; the orchestrator enforces it (see aurix.security.permissions).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from aurix.security.permissions import PermissionLevel


class ToolError(Exception):
    """A tool failed in a way the model should be told about (returned as is_error=True)."""


@dataclass
class ToolContext:
    """What a running tool may use. Kept small on purpose: tools get capabilities, not the app."""

    conversation_id: str | None
    services: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    level: PermissionLevel
    handler: Handler
    category: str = "general"
    # Human-readable description of a pending call, for approval cards.
    summarize: Callable[[dict[str, Any]], str] | None = None
    # Strict schema validation by the API; off for tools whose schema AURIX does not control (MCP servers).
    strict: bool = True

    def to_api(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "strict": self.strict,
        }

    def describe_call(self, tool_input: dict[str, Any]) -> str:
        if self.summarize:
            try:
                return self.summarize(tool_input)
            except Exception:  # noqa: S110 - fall back to the generic text below
                pass
        return f"{self.name}({tool_input})"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        # Sorted so the tool list (and therefore the prompt-cache prefix) is deterministic.
        return [self._tools[k] for k in sorted(self._tools)]

    def api_definitions(self) -> list[dict[str, Any]]:
        return [t.to_api() for t in self.all()]
