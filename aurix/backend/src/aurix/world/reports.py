"""Research reports: saved as new Markdown files in workspace/reports. Never overwrites, so it is level 1."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

MAX_REPORT_CHARS = 300_000


def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug[:60].strip("-") or "report"


def _safe_url(url: str) -> bool:
    return urlparse(url).scheme in ("http", "https")


def make_report_tool(workspace: Path, now: Callable[[], datetime] = datetime.now) -> Tool:
    reports = workspace / "reports"

    async def handle(args: dict[str, Any], _ctx: ToolContext) -> str:
        title = str(args.get("title") or "").strip()
        body = str(args.get("body") or "").strip()
        if not title or not body:
            raise ToolError("title and body are required")
        if len(body) > MAX_REPORT_CHARS:
            raise ToolError("report too large")
        sources = args.get("sources") or []
        reports.mkdir(parents=True, exist_ok=True)
        base = f"{now():%Y-%m-%d}-{slugify(title)}"
        path, n = reports / f"{base}.md", 2
        while path.exists():
            path, n = reports / f"{base}-{n}.md", n + 1

        lines = [f"# {title}", "", f"_Saved by AURIX on {now():%Y-%m-%d %H:%M}._", "", body, ""]
        if sources:
            lines += ["## Sources", ""]
            for i, src in enumerate(sources, start=1):
                url = str(src.get("url") or "")
                label = str(src.get("title") or url or "source").replace("]", ")")
                lines.append(f"{i}. [{label}]({url})" if url and _safe_url(url) else f"{i}. {label} {url}".rstrip())
        else:
            lines += ["## Sources", "", "None given."]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rel = path.relative_to(workspace)
        return f"Saved report to workspace file '{rel.as_posix()}' ({len(sources)} sources)."

    return Tool(
        name="report_save",
        description=(
            "Save a research report as a new Markdown file in the workspace 'reports' folder. Never overwrites an "
            "existing file. Include every source you relied on."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "body": {"type": "string", "description": "The report in Markdown, without the title or sources"},
                "sources": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
                        "required": ["title", "url"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["title", "body", "sources"],
            "additionalProperties": False,
        },
        level=PermissionLevel.AUTONOMOUS,
        handler=handle,
        category="world",
    )
