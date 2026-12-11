"""File tools confined to the AURIX workspace directory.

Reading and listing are level 1. Writing changes files, so it is level 2 (owner confirmation).
Paths are resolved and must stay inside the workspace: '..', absolute paths and symlinks that
escape it are refused.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

MAX_READ_BYTES = 200_000
MAX_WRITE_BYTES = 1_000_000


def resolve_inside(root: Path, rel: str) -> Path:
    root = root.resolve()
    if not rel or Path(rel).is_absolute():
        raise ToolError("path must be relative to the workspace")
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise ToolError("path escapes the workspace")
    return target


def make_workspace_tools(root: Path) -> list[Tool]:
    root.mkdir(parents=True, exist_ok=True)
    path_schema = {"type": "string", "description": "Path relative to the workspace root"}

    async def list_files(args: dict[str, Any], _ctx: ToolContext) -> str:
        base = resolve_inside(root, args.get("path") or ".")
        if not base.is_dir():
            raise ToolError("not a directory")
        entries = sorted(base.iterdir())[:500]
        lines = [
            f"{'dir ' if p.is_dir() else 'file'}  {p.relative_to(root.resolve())}"
            + ("" if p.is_dir() else f"  ({p.stat().st_size} bytes)")
            for p in entries
        ]
        return "\n".join(lines) or "(empty)"

    async def read_file(args: dict[str, Any], _ctx: ToolContext) -> str:
        p = resolve_inside(root, args["path"])
        if not p.is_file():
            raise ToolError("file not found")
        data = p.read_bytes()[:MAX_READ_BYTES]
        text = data.decode("utf-8", errors="replace")
        return text + ("\n[truncated]" if p.stat().st_size > MAX_READ_BYTES else "")

    async def write_file(args: dict[str, Any], _ctx: ToolContext) -> str:
        p = resolve_inside(root, args["path"])
        content = str(args["content"])
        if len(content.encode()) > MAX_WRITE_BYTES:
            raise ToolError("content too large")
        p.parent.mkdir(parents=True, exist_ok=True)
        existed = p.exists()
        p.write_text(content, encoding="utf-8")
        return f"{'Overwrote' if existed else 'Created'} {args['path']} ({len(content)} characters)"

    return [
        Tool(
            "workspace_list",
            "List files in the AURIX workspace folder.",
            {"type": "object", "properties": {"path": path_schema}, "required": [], "additionalProperties": False},
            PermissionLevel.AUTONOMOUS,
            list_files,
            "files",
        ),
        Tool(
            "workspace_read",
            "Read a UTF-8 text file from the AURIX workspace folder.",
            {
                "type": "object",
                "properties": {"path": path_schema},
                "required": ["path"],
                "additionalProperties": False,
            },
            PermissionLevel.AUTONOMOUS,
            read_file,
            "files",
        ),
        Tool(
            "workspace_write",
            "Create or overwrite a text file in the AURIX workspace folder. The owner must approve this.",
            {
                "type": "object",
                "properties": {"path": path_schema, "content": {"type": "string"}},
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            PermissionLevel.CONFIRMATION_REQUIRED,
            write_file,
            "files",
            summarize=lambda a: (
                f"Write {len(str(a.get('content', '')))} characters to workspace file '{a.get('path')}'"
            ),
        ),
    ]
