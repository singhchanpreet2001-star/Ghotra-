"""MCP client: external MCP servers as extra AURIX tool sources (M4 part 3).

The owner lists servers in a JSON file (default `mcp_servers.json` next to `.env`); AURIX never adds one
itself, because starting a server means running a program. Example:

    {
      "servers": {
        "files": {
          "command": "npx",
          "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Documents/AURIX"],
          "default_level": 2,
          "tools": {"read_text_file": 1, "list_directory": 1}
        },
        "notes": {"url": "http://127.0.0.1:9000/mcp", "default_level": 2}
      }
    }

Every tool of a server becomes an AURIX tool named `mcp_<server>_<tool>` with a permission level: the
level in `tools`, else `default_level`, else Level 2 (approval). A tool can be switched off with level 0.
What a server returns is external, untrusted data and is wrapped as such. Local servers get only a minimal
environment (PATH and the like), plus the `env` you list for that server: no AURIX keys.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aurix.security.permissions import PermissionLevel
from aurix.security.untrusted import wrap_untrusted
from aurix.tools.base import Tool, ToolContext, ToolError, ToolRegistry

log = logging.getLogger("aurix.mcp")

_NAME = re.compile(r"[^a-zA-Z0-9_]+")
CALL_TIMEOUT = 120.0
CONNECT_TIMEOUT = 45.0
MAX_RESULT = 60_000


def tool_name(server: str, tool: str) -> str:
    return ("mcp_" + _NAME.sub("_", server).strip("_") + "_" + _NAME.sub("_", tool).strip("_"))[:64].lower()


@dataclass
class ServerConfig:
    name: str
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    default_level: int = 2
    tools: dict[str, int] = field(default_factory=dict)
    enabled: bool = True


def load_config(path: Path | None) -> tuple[list[ServerConfig], str | None]:
    """Read the servers file. Returns (servers, error). A missing file means no servers, not an error."""
    if path is None or not path.exists():
        return [], None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [], f"{path.name}: {e}"
    servers = data.get("servers", data.get("mcpServers", {}))
    if not isinstance(servers, dict):
        return [], f"{path.name}: 'servers' must be an object"
    out: list[ServerConfig] = []
    for name, c in servers.items():
        if not isinstance(c, dict) or not (c.get("command") or c.get("url")):
            return [], f"{path.name}: server {name!r} needs 'command' or 'url'"
        out.append(
            ServerConfig(
                name=str(name),
                command=c.get("command"),
                args=[str(a) for a in c.get("args", [])],
                env={str(k): str(v) for k, v in (c.get("env") or {}).items()},
                url=c.get("url"),
                default_level=int(c.get("default_level", 2)),
                tools={str(k): int(v) for k, v in (c.get("tools") or {}).items()},
                enabled=bool(c.get("enabled", True)),
            )
        )
    return out, None


def _level(n: int) -> PermissionLevel | None:
    return {
        1: PermissionLevel.AUTONOMOUS,
        2: PermissionLevel.CONFIRMATION_REQUIRED,
        3: PermissionLevel.EXPLICIT_AUTHORIZATION,
    }.get(n)


def _schema(s: dict[str, Any] | None) -> dict[str, Any]:
    s = dict(s or {})
    s.setdefault("type", "object")
    s.setdefault("properties", {})
    return s


def result_text(result: Any) -> tuple[str, bool]:
    parts: list[str] = []
    for c in getattr(result, "content", None) or []:
        kind = getattr(c, "type", "")
        if kind == "text":
            parts.append(c.text)
        elif kind == "resource" and getattr(getattr(c, "resource", None), "text", None):
            parts.append(c.resource.text)
        else:
            parts.append(f"[{kind} content not shown]")
    if not parts and getattr(result, "structured_content", None) is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return "\n".join(parts)[:MAX_RESULT], bool(getattr(result, "is_error", False))


@dataclass
class ServerState:
    config: ServerConfig
    status: str = "starting"  # starting | ready | error | off
    error: str | None = None
    tools: list[dict[str, Any]] = field(default_factory=list)
    session: Any = None


class MCPManager:
    """Keeps one session per configured server open in its own task (MCP sessions are bound to the task that
    opened them) and registers the servers' tools in the AURIX tool registry."""

    def __init__(self, registry: ToolRegistry, config_path: Path | None) -> None:
        self.registry = registry
        self.config_path = config_path
        self.servers: dict[str, ServerState] = {}
        self.config_error: str | None = None
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()

    async def start(self) -> None:
        configs, self.config_error = load_config(self.config_path)
        if self.config_error:
            log.warning("MCP config: %s", self.config_error)
        waits = []
        for c in configs:
            st = ServerState(c)
            self.servers[c.name] = st
            if not c.enabled:
                st.status = "off"
                continue
            ready = asyncio.Event()
            self._tasks.append(asyncio.create_task(self._serve(st, ready)))
            waits.append(ready.wait())
        if waits:
            await asyncio.wait_for(asyncio.gather(*waits), CONNECT_TIMEOUT + 5)

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            try:
                await asyncio.wait_for(t, 10)
            except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: S110 - best effort shutdown
                t.cancel()
        self._tasks.clear()

    async def _serve(self, st: ServerState, ready: asyncio.Event) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        c = st.config
        try:
            async with AsyncExitStack() as stack:
                if c.url:
                    from mcp.client.streamable_http import streamable_http_client

                    streams = await stack.enter_async_context(streamable_http_client(c.url))
                    read, write = streams[0], streams[1]
                else:
                    params = StdioServerParameters(command=c.command or "", args=c.args, env=c.env or None)
                    read, write = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read, write))
                await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT)
                listed = await asyncio.wait_for(session.list_tools(), CONNECT_TIMEOUT)
                st.session = session
                self._register(st, listed.tools)
                st.status = "ready"
                ready.set()
                await self._stop.wait()
        except Exception as e:  # a broken server must not stop AURIX
            while isinstance(e, BaseExceptionGroup) and e.exceptions:  # show the real cause, not the task group
                e = e.exceptions[0]
            st.status, st.error = "error", f"{type(e).__name__}: {e}"[:500]
            log.warning("MCP server %s: %s", c.name, st.error)
        finally:
            st.session = None
            if st.status == "ready":
                st.status = "off"
            ready.set()

    def _register(self, st: ServerState, tools: list[Any]) -> None:
        c = st.config
        for t in tools:
            n = c.tools.get(t.name, c.default_level)
            level = _level(n)
            name = tool_name(c.name, t.name)
            entry = {"name": t.name, "aurix_name": name, "level": n, "description": (t.description or "")[:300]}
            st.tools.append(entry)
            if level is None:
                continue  # switched off by the owner (level 0)
            if self.registry.get(name):
                entry["level"] = 0
                entry["error"] = "name already in use"
                continue
            self.registry.register(
                Tool(
                    name,
                    f"[MCP server '{c.name}'] {(t.description or t.name)[:900]}",
                    _schema(t.input_schema),
                    level,
                    self._handler(st, t.name),
                    "mcp",
                    summarize=lambda inp, s=c.name, tn=t.name: (
                        f"MCP {s}: {tn} {json.dumps(inp, ensure_ascii=False)[:300]}"
                    ),
                    strict=False,
                )
            )

    def _handler(self, st: ServerState, remote: str):
        async def call(inp: dict[str, Any], ctx: ToolContext) -> str:
            if st.session is None:
                raise ToolError(f"MCP server '{st.config.name}' is not connected ({st.error or st.status})")
            try:
                res = await asyncio.wait_for(st.session.call_tool(remote, inp), CALL_TIMEOUT)
            except TimeoutError as e:
                raise ToolError(f"MCP tool {remote} did not answer within {CALL_TIMEOUT:.0f} s") from e
            except Exception as e:
                raise ToolError(f"MCP tool {remote} failed: {type(e).__name__}: {e}") from e
            text, is_error = result_text(res)
            if is_error:
                raise ToolError(f"MCP tool {remote} reported an error: {text[:2000]}")
            return wrap_untrusted(text or "(no output)", f"MCP server {st.config.name}, tool {remote}")

        return call

    def status(self) -> dict[str, Any]:
        return {
            "config": str(self.config_path) if self.config_path else None,
            "config_error": self.config_error,
            "servers": [
                {
                    "name": s.config.name,
                    "kind": "http" if s.config.url else "local",
                    "status": s.status,
                    "error": s.error,
                    "tools": s.tools,
                }
                for s in self.servers.values()
            ],
        }
