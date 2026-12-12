"""Tools for monitors. `monitor_add` is Level 2 (AURIX will fetch that address on its own, repeatedly);
listing and removing are Level 1."""

from __future__ import annotations

from typing import Any

from aurix.automation.monitors import MonitorError, MonitorService
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError


def _svc(ctx: ToolContext) -> MonitorService:
    svc = ctx.services.get("monitors")
    if svc is None:
        raise ToolError("monitors are not available")
    return svc


async def _add(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        m = await _svc(ctx).create(
            str(args.get("title") or ""),
            str(args["url"]),
            float(args.get("every_hours") or 6),
            args.get("watch_for"),
            created_by=f"conversation:{ctx.conversation_id}",
        )
    except MonitorError as e:
        raise ToolError(str(e)) from e
    what = f"when “{m.watch_for}” appears" if m.watch_for else "when it changes"
    return f"Monitor {m.id} set: AURIX checks {m.url} every {m.every_hours:g} h and notifies the owner {what}."


async def _list(args: dict[str, Any], ctx: ToolContext) -> str:
    ms = await _svc(ctx).monitors()
    if not ms:
        return "No monitors."
    return "\n".join(
        f"- {m.id} · {m.title} · {m.url} · every {m.every_hours:g} h"
        + (f" · watching for “{m.watch_for}”" if m.watch_for else "")
        + f" · last: {m.last_status or 'not checked yet'}"
        + ("" if m.enabled else " · paused")
        for m in ms
    )


async def _remove(args: dict[str, Any], ctx: ToolContext) -> str:
    if not await _svc(ctx).delete(str(args["id"]), actor=f"conversation:{ctx.conversation_id}"):
        raise ToolError("no monitor with that id")
    return "Monitor removed."


def _summary(a: dict[str, Any]) -> str:
    what = f"notify when “{a['watch_for']}” appears" if a.get("watch_for") else "notify on changes"
    return f"Check {a.get('url')} every {a.get('every_hours') or 6} h and {what}"


monitor_tools = [
    Tool(
        "monitor_add",
        "Watch a public web page: AURIX checks it on a schedule (no AI cost) and notifies the owner when the page "
        "changes, or, with `watch_for`, when that text appears on it (e.g. 'op voorraad', a price, a name). "
        "Needs the owner's approval.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "url": {"type": "string"},
                "every_hours": {"type": "number", "description": "Hours between checks (minimum 0.5; default 6)."},
                "watch_for": {"type": "string", "description": "Only notify when this text appears."},
            },
            "required": ["title", "url"],
            "additionalProperties": False,
        },
        PermissionLevel.CONFIRMATION_REQUIRED,
        _add,
        "automation",
        summarize=_summary,
    ),
    Tool(
        "monitor_list",
        "List the web pages AURIX watches, with their ids and last result.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _list,
        "automation",
    ),
    Tool(
        "monitor_remove",
        "Stop watching a web page (by id from monitor_list).",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _remove,
        "automation",
    ),
]
