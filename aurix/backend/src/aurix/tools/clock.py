from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError


def make_clock_tool(default_tz: str) -> Tool:
    async def handle(args: dict[str, Any], _ctx: ToolContext) -> str:
        tz_name = args.get("timezone") or default_tz
        try:
            now = datetime.now(ZoneInfo(tz_name))
        except ZoneInfoNotFoundError as e:
            raise ToolError(f"unknown time zone {tz_name!r}") from e
        return f"{now.strftime('%A %Y-%m-%d %H:%M:%S')} ({tz_name}, UTC{now.strftime('%z')})"

    return Tool(
        name="current_time",
        description="Get the current date and time. Defaults to the owner's time zone.",
        input_schema={
            "type": "object",
            "properties": {"timezone": {"type": "string", "description": "IANA zone, e.g. Asia/Kolkata"}},
            "required": [],
            "additionalProperties": False,
        },
        level=PermissionLevel.AUTONOMOUS,
        handler=handle,
        category="system",
    )
