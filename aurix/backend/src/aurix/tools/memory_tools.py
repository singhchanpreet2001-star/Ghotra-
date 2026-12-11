from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from aurix.memory.service import KINDS, MemoryService
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError


def _svc(ctx: ToolContext) -> MemoryService:
    svc = ctx.services.get("memory")
    if svc is None:
        raise ToolError("memory service unavailable")
    return svc


async def _search(args: dict[str, Any], ctx: ToolContext) -> str:
    items = await _svc(ctx).search(str(args["query"]), limit=10)
    if not items:
        return "No matching memories."
    return "\n".join(f"- [{i.kind}] {i.content} (id {i.id}, confidence {i.confidence:.0%})" for i in items)


async def _save(args: dict[str, Any], ctx: ToolContext) -> str:
    kind = args["kind"]
    expires = None
    if kind == "temporary":
        hours = args.get("valid_hours") or 24
        expires = datetime.now(UTC) + timedelta(hours=float(hours))
    try:
        item = await _svc(ctx).add(
            kind,
            str(args["content"]),
            source=f"conversation:{ctx.conversation_id}",
            confidence=float(args.get("confidence", 1.0 if kind != "assumption" else 0.6)),
            expires_at=expires,
        )
    except ValueError as e:
        raise ToolError(str(e)) from e
    return f"Saved memory {item.id} ({item.kind})."


async def _forget(args: dict[str, Any], ctx: ToolContext) -> str:
    ok = await _svc(ctx).delete(str(args["id"]))
    if not ok:
        raise ToolError("no memory with that id")
    return f"Deleted memory {args['id']}."


memory_tools = [
    Tool(
        "memory_search",
        "Search AURIX's long-term memory about the owner, their projects and decisions. Matches by meaning "
        "(any of Dutch, English, Punjabi) when semantic search is ready, otherwise by keywords.",
        {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _search,
        "memory",
    ),
    Tool(
        "memory_save",
        "Remember something for future conversations. Use kind 'fact' only for things the owner stated or "
        "that a cited source confirms; use 'assumption' for inferences; 'temporary' for short-lived "
        "information (set valid_hours). Never store passwords, keys or other secrets.",
        {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS)},
                "content": {"type": "string"},
                "confidence": {"type": "number"},
                "valid_hours": {"type": "number"},
            },
            "required": ["kind", "content"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _save,
        "memory",
    ),
    Tool(
        "memory_forget",
        "Permanently delete one memory item by id. The owner must approve this.",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
        PermissionLevel.CONFIRMATION_REQUIRED,
        _forget,
        "memory",
        summarize=lambda a: f"Permanently delete memory item {a.get('id')}",
    ),
]
