from __future__ import annotations

import asyncio
import hashlib
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aurix.config import Settings
from aurix.db import Base, Database
from aurix.llm.base import EventSink, LLMError, LLMRequest, LLMResponse, Usage
from aurix.main import create_app

TOKEN = "test-owner-token"


class ScriptedProvider:
    """Test double: returns queued responses in order and records every request it receives."""

    name = "scripted"

    def __init__(self) -> None:
        self.queue: list[LLMResponse | LLMError] = []
        self.requests: list[LLMRequest] = []

    def configured(self) -> bool:
        return True

    def reply(self, text: str, **usage: int) -> ScriptedProvider:
        self.queue.append(
            LLMResponse([{"type": "text", "text": text}], "end_turn", "claude-sonnet-5-5", Usage(**usage))
        )
        return self

    def tool_call(
        self, name: str, tool_input: dict[str, Any], tool_id: str = "tu_1", text: str | None = None
    ) -> ScriptedProvider:
        content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
        content.append({"type": "tool_use", "id": tool_id, "name": name, "input": tool_input})
        self.queue.append(LLMResponse(content, "tool_use", "claude-sonnet-5-5", Usage(10, 10)))
        return self

    def tool_calls(self, calls: list[tuple[str, str, dict[str, Any]]]) -> ScriptedProvider:
        content = [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
        self.queue.append(LLMResponse(content, "tool_use", "claude-sonnet-5-5", Usage(10, 10)))
        return self

    def raw(self, response: LLMResponse) -> ScriptedProvider:
        self.queue.append(response)
        return self

    async def complete(self, request: LLMRequest, on_event: EventSink | None = None) -> LLMResponse:
        # Snapshot: the orchestrator rebuilds the list each call, but be safe.
        self.requests.append(
            LLMRequest(
                request.model,
                request.system,
                [dict(m) for m in request.messages],
                request.tools,
                request.max_tokens,
                request.effort,
                list(request.server_tools),
                request.container,
            )
        )
        if not self.queue:
            raise AssertionError("ScriptedProvider: no response queued")
        item = self.queue.pop(0)
        if isinstance(item, LLMError):
            raise item
        if on_event:
            # Stream text in two pieces, like the real provider streams deltas.
            for block in item.content:
                if block.get("type") == "text" and block.get("text"):
                    t = block["text"]
                    await on_event({"type": "text", "text": t[: len(t) // 2]})
                    await on_event({"type": "text", "text": t[len(t) // 2 :]})
                elif block.get("type") == "server_tool_use":
                    await on_event({"type": "server_tool", "name": block["name"], "input": block.get("input", {})})
        return item


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        # Set AURIX_TEST_DATABASE_URL (postgresql+asyncpg://...) to run the API tests against PostgreSQL.
        database_url=os.environ.get("AURIX_TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path}/test.db",
        owner_token_sha256=hashlib.sha256(TOKEN.encode()).hexdigest(),
        workspace_dir=tmp_path / "workspace",
        monthly_budget_eur=10.0,
        # No model downloads or background backups in ordinary tests; dedicated tests switch these on.
        semantic_memory=False,
        voice_enabled=False,
        backup_enabled=False,
        backup_dir=tmp_path / "backups",
        scheduler_enabled=False,  # tests drive the scheduler by hand (Scheduler.tick)
        weather_enabled=False,  # no network in tests; test_weather.py fakes Open-Meteo
        mcp_config=None,  # test_mcp.py points this at its own demo server
        push_key_file=tmp_path / "vapid.pem",
        _env_file=None,
    )


@pytest.fixture
def provider() -> ScriptedProvider:
    return ScriptedProvider()


@pytest.fixture
def client(settings: Settings, provider: ScriptedProvider) -> Iterator[TestClient]:
    if settings.database_url.startswith("postgresql"):
        asyncio.run(_reset(settings.database_url))
    app = create_app(settings, provider=provider)
    with TestClient(app) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        yield c


async def _reset(url: str) -> None:
    db = Database(url)
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await db.dispose()
