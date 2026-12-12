"""Webhooks: let other systems trigger AURIX (M4 part 3).

The owner creates a hook in the console with an action:

  notify  show the event as a notification (no AI, no cost)
  task    AURIX handles the event in a new conversation, following the owner's instruction
  agent   one of the agents handles it (own tools and budget)

A caller POSTs to /api/hooks/{id} with the hook's secret in the `X-AURIX-Secret` header (or
`Authorization: Bearer`). Only a SHA-256 hash of the secret is stored; it is shown once at creation.
The event body is external, untrusted data: it is wrapped as such and never becomes an instruction;
the instruction is the owner's text written at creation. Every action AURIX then wants to take goes
through the normal permission levels. Calls are rate-limited per hook and capped at 64 KB.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from aurix.db import Database, Webhook
from aurix.security import audit
from aurix.security.untrusted import wrap_untrusted

ACTIONS = ("notify", "task", "agent")
MAX_BODY = 64 * 1024
MIN_INTERVAL_S = 10.0


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt


def hook_to_dict(h: Webhook) -> dict[str, Any]:
    return {
        "id": h.id,
        "title": h.title,
        "action": h.action,
        "instruction": h.instruction,
        "agent": h.agent,
        "enabled": h.enabled,
        "path": f"/api/hooks/{h.id}",
        "calls": h.calls,
        "last_call": _aware(h.last_call),
        "last_status": h.last_status,
        "last_conversation_id": h.last_conversation_id,
        "created_at": _aware(h.created_at),
    }


def payload_text(body: bytes, content_type: str) -> str:
    """Readable text of an event body: pretty JSON when it is JSON, else the decoded text."""
    raw = body.decode("utf-8", errors="replace")
    if "json" in content_type or raw.lstrip().startswith(("{", "[")):
        try:
            return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)[:20_000]
        except ValueError:
            pass
    return raw[:20_000]


class WebhookError(ValueError):
    pass


class WebhookService:
    def __init__(
        self,
        db: Database,
        notify: Callable[..., Awaitable[None]],
        run_task: Callable[[str, str], Awaitable[str | None]],
        start_agent: Callable[[str, str, str], Awaitable[str | None]],
        enabled: bool = True,
    ) -> None:
        self.db = db
        self.notify = notify
        self.run_task = run_task  # (title, text) -> conversation id
        self.start_agent = start_agent  # (agent, text, created_by) -> conversation id
        self.enabled = enabled
        self._last: dict[str, float] = {}
        self._tasks: set[asyncio.Task] = set()

    async def create(
        self, title: str, action: str, instruction: str = "", agent: str | None = None, created_by: str = "owner"
    ) -> tuple[Webhook, str]:
        title = title.strip()[:200]
        if not title:
            raise WebhookError("give the webhook a name")
        if action not in ACTIONS:
            raise WebhookError(f"action must be one of {ACTIONS}")
        if action in ("task", "agent") and len(instruction.strip()) < 3:
            raise WebhookError("say what AURIX should do with the event")
        if action == "agent" and not agent:
            raise WebhookError("choose an agent")
        secret = secrets.token_urlsafe(32)
        async with self.db.sessionmaker() as s:
            h = Webhook(
                title=title,
                secret_sha256=_hash(secret),
                action=action,
                instruction=instruction.strip()[:4000],
                agent=agent if action == "agent" else None,
                created_by=created_by,
            )
            s.add(h)
            await s.commit()
            await audit.record(s, created_by, "webhook.create", h.id, {"title": title, "action": action})
            await s.refresh(h)
        return h, secret

    async def hooks(self) -> list[Webhook]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(Webhook).order_by(Webhook.created_at.desc()))).scalars().all())

    async def set_enabled(self, hook_id: str, enabled: bool) -> Webhook | None:
        async with self.db.sessionmaker() as s:
            h = await s.get(Webhook, hook_id)
            if h is None:
                return None
            h.enabled = enabled
            await s.commit()
            await audit.record(s, "owner", "webhook.enable" if enabled else "webhook.pause", hook_id, {})
            await s.refresh(h)
            return h

    async def delete(self, hook_id: str) -> bool:
        async with self.db.sessionmaker() as s:
            h = await s.get(Webhook, hook_id)
            if h is None:
                return False
            await s.delete(h)
            await s.commit()
            await audit.record(s, "owner", "webhook.delete", hook_id, {"title": h.title})
            return True

    async def receive(self, hook_id: str, secret: str | None, body: bytes, content_type: str) -> tuple[int, str]:
        """Handle a call. Returns (HTTP status, short message). Unknown hook and wrong secret look the same."""
        if not self.enabled:
            return 404, "not found"
        async with self.db.sessionmaker() as s:
            h = await s.get(Webhook, hook_id)
            if h is None or not secret or not hmac.compare_digest(h.secret_sha256, _hash(secret)):
                return 404, "not found"
            if not h.enabled:
                return 409, "paused"
            if len(body) > MAX_BODY:
                return 413, "body too large (max 64 KB)"
            loop = asyncio.get_running_loop()
            if loop.time() - self._last.get(hook_id, -1e9) < MIN_INTERVAL_S:
                return 429, "too many calls; wait a few seconds"
            self._last[hook_id] = loop.time()
            h.calls += 1
            h.last_call = datetime.now(UTC)
            h.last_status = "received"
            await s.commit()
            await audit.record(s, "webhook", "webhook.call", hook_id, {"bytes": len(body), "action": h.action})
            title, action, instruction, agent = h.title, h.action, h.instruction, h.agent
        data = payload_text(body, content_type)
        if action == "notify":
            await self.notify("system", f"🔗 {title}", data[:1500] or "(leeg bericht)")
            await self._status(hook_id, "notified", None)
            return 202, "notified"
        text = f"{instruction}\n\nAn event arrived on the webhook “{title}”. Its content:\n" + wrap_untrusted(
            data or "(empty)", f"webhook {title}"
        )
        task = asyncio.create_task(self._handle(hook_id, title, action, text, agent))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return 202, "accepted"

    async def _handle(self, hook_id: str, title: str, action: str, text: str, agent: str | None) -> None:
        try:
            if action == "agent" and agent:
                cid = await self.start_agent(agent, text, f"webhook:{hook_id}")
            else:
                cid = await self.run_task(f"🔗 {title}", text)
            await self._status(hook_id, "handled", cid)
        except Exception as e:  # report, never crash the server
            await self._status(hook_id, "error", None)
            await self.notify("system", f"🔗 {title}: mislukt", f"{type(e).__name__}: {e}"[:500])

    async def _status(self, hook_id: str, status: str, conversation_id: str | None) -> None:
        async with self.db.sessionmaker() as s:
            h = await s.get(Webhook, hook_id)
            if h is not None:
                h.last_status = status
                if conversation_id:
                    h.last_conversation_id = conversation_id
                await s.commit()

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
