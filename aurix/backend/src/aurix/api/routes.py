"""HTTP API. Everything except /health requires the owner token."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aurix import __version__
from aurix.agents.profiles import PROFILES
from aurix.agents.service import AgentError, run_to_dict
from aurix.automation.monitors import MonitorError, monitor_to_dict
from aurix.automation.schedule import ScheduleError, validate
from aurix.automation.scheduler import job_to_dict, notification_to_dict
from aurix.automation.webhooks import WebhookError, hook_to_dict
from aurix.backup import list_backups, list_offsite, sqlite_path
from aurix.core.orchestrator import (
    BudgetExceeded,
    ConversationBusy,
    InvalidDecision,
    NotFound,
    approval_to_dict,
)
from aurix.db import ApprovalRequest, AuditEvent, Conversation, MemoryItem, Message
from aurix.documents.extract import SUPPORTED, ExtractionError, extract_text
from aurix.llm.costs import spent_this_month_usd
from aurix.memory.service import KINDS, to_dict
from aurix.security import audit
from aurix.security.auth import require_owner, verify_token
from aurix.security.devices import DeviceError, device_to_dict, passkey_to_dict
from aurix.world.places import EUROPE, REGIONS
from aurix.world.places import region as region_by_id

log = logging.getLogger("aurix.api")
router = APIRouter()
owner = APIRouter(prefix="/api", dependencies=[Depends(require_owner)])


def _errors(e: Exception) -> HTTPException:
    if isinstance(e, NotFound):
        return HTTPException(404, str(e))
    if isinstance(e, ConversationBusy):
        return HTTPException(409, str(e))
    if isinstance(e, BudgetExceeded):
        return HTTPException(402, str(e))
    if isinstance(e, (InvalidDecision, ValueError)):
        return HTTPException(400, str(e))
    raise e


# ------------------------------------------------------------------ health / status


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    return {"status": "ok", "version": __version__}


@owner.get("/health/details")
async def health_details(request: Request) -> dict[str, Any]:
    """What the health panel shows: is the machine fine, are the backups fresh and checked."""
    import platform
    import shutil
    import time

    st = request.app.state
    s = st.settings
    db_file = sqlite_path(s.database_url)
    data_dir = (db_file.parent if db_file else s.backup_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    disk = shutil.disk_usage(data_dir)
    now = datetime.now(UTC)

    def age_h(iso: str | None) -> float | None:
        if not iso:
            return None
        return round((now - datetime.fromisoformat(iso)).total_seconds() / 3600, 1)

    b = st.backups.status
    checks = []
    free_gb = disk.free / 1e9
    checks.append(("disk", "ok" if free_gb >= 5 else "warn" if free_gb >= 1 else "bad", f"{free_gb:.1f} GB vrij"))
    local_age = age_h(b.last_at)
    if not s.backup_enabled:
        checks.append(("backup", "warn", "automatische back-ups staan uit"))
    elif local_age is None or local_age > s.backup_interval_hours * 2 + 1:
        checks.append(("backup", "warn", "geen recente back-up"))
    else:
        checks.append(("backup", "ok", f"laatste back-up {local_age} u geleden"))
    if s.offsite_dir is None:
        checks.append(("offsite", "warn", "nog geen back-up buitenshuis ingesteld"))
    elif b.offsite_error:
        checks.append(("offsite", "bad", b.offsite_error))
    else:
        oa = age_h(b.offsite_at)
        good = oa is not None and oa <= s.backup_interval_hours * 2 + 1
        checks.append(
            (
                "offsite",
                "ok" if good else "warn",
                f"versleuteld + gecontroleerd {oa} u geleden" if oa is not None else "nog geen kopie",
            )
        )
    return {
        "version": __version__,
        "started_at": st.started_at,
        "uptime_hours": round((time.time() - st.started_monotonic) / 3600, 2),
        "host": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "data_dir": str(data_dir),
        "disk_free_gb": round(free_gb, 1),
        "disk_total_gb": round(disk.total / 1e9, 1),
        "database_mb": round(db_file.stat().st_size / 1e6, 2) if db_file and db_file.exists() else None,
        "checks": [{"id": i, "state": state, "text": text} for i, state, text in checks],
    }


@owner.get("/status")
async def status(request: Request) -> dict[str, Any]:
    st = request.app.state
    async with st.db.sessionmaker() as s:
        spent_usd = await spent_this_month_usd(s)
        pending = len((await s.execute(select(ApprovalRequest.id).where(ApprovalRequest.status == "pending"))).all())
        chain = await audit.verify_chain(s)
    return {
        "version": __version__,
        "env": st.settings.env,
        "llm": {
            "provider": st.provider.name,
            "configured": st.provider.configured(),
            "models": {
                "fast": st.settings.model_fast,
                "standard": st.settings.model_standard,
                "deep": st.settings.model_deep,
            },
        },
        "budget": {
            "monthly_eur": st.settings.monthly_budget_eur,
            "spent_eur": round(spent_usd * st.settings.usd_to_eur, 4),
        },
        "approvals_pending": pending,
        "notifications_unread": await st.scheduler.unread(),
        "business": await st.business.counts(),
        "semantic_memory": st.embeddings.status(),
        "voice": {**st.voice.status(), "listener": _listener_dict(st.listener)},
        "backups": vars(st.backups.status),
        "audit": chain,
        "subsystems": {
            "core": "active",
            "memory": _memory_status(st.embeddings),
            "security": "active",
            "voice": _voice_status(st.voice, st.listener),
            "world": "active (web search and fetch, scholarly search, documents, reports)"
            if st.settings.web_tools_enabled
            else "partly active (web tools disabled in settings; scholarly search, documents, reports)",
            "automation": _automation_status(st.scheduler, st.settings),
            "agents": f"active ({', '.join(p.name for p in PROFILES.values())}; at most "
            f"{st.settings.agents_max_parallel} at once)",
            "monitors": "active (web pages checked for changes, no AI cost)"
            if st.monitors.enabled
            else "off (AURIX_MONITORS_ENABLED=false)",
            "summaries": f"active (conversations quiet for {st.settings.summaries_idle_minutes} min are summarized "
            "into memory with the fast model)"
            if st.summaries.enabled
            else "off (AURIX_SUMMARIES_ENABLED=false)",
            "webhooks": "active" if st.webhooks.enabled else "off (AURIX_WEBHOOKS_ENABLED=false)",
            "mcp": _mcp_status(st.mcp),
            "mail": f"connected ({st.mail.user}; read + drafts, no sending)" if st.mail.configured else "not connected",
            "tms": "connected (read-only totals)" if st.tms.configured else "not connected",
            "smart_home": "not built (milestone M6)",
        },
    }


def _mcp_status(mcp: Any) -> str:
    s = mcp.status()
    if s["config_error"]:
        return f"error in the MCP servers file: {s['config_error']}"
    if not s["servers"]:
        return "no MCP servers configured (see mcp_servers.json)"
    ready = [x for x in s["servers"] if x["status"] == "ready"]
    tools = sum(len(x["tools"]) for x in ready)
    return f"{len(ready)} of {len(s['servers'])} MCP servers connected, {tools} tools"


def _automation_status(scheduler: Any, settings: Any) -> str:
    if not scheduler.enabled:
        return "off (AURIX_SCHEDULER_ENABLED=false)"
    if scheduler.last_error:
        return f"error: {scheduler.last_error}"
    spoken = "spoken and " if settings.reminders_speak else ""
    return f"active (reminders and scheduled tasks; results {spoken}shown as notifications)"


def _voice_status(voice: Any, listener: Any) -> str:
    if voice.state == "ready":
        return (
            "active (listening for 'AURIX')" if listener.status.listening else "active (push-to-talk; hands-free off)"
        )
    if voice.state == "loading":
        return "loading (speech models downloading or starting)"
    if voice.state == "off":
        return "off (AURIX_VOICE_ENABLED=false)"
    return f"unavailable: {voice.detail}"


def _memory_status(emb: Any) -> str:
    state = emb.state if emb else "off"
    return {
        "ready": f"active (semantic + keyword search, {emb.model_name if emb else ''})",
        "loading": "active (keyword search; semantic model loading or downloading)",
        "off": "active (keyword search; semantic search switched off in settings)",
    }.get(state, f"active (keyword search; semantic search unavailable: {emb.detail if emb else ''})")


@owner.get("/tools")
async def list_tools(request: Request) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "level": int(t.level), "category": t.category}
        for t in request.app.state.tools.all()
    ]


# ------------------------------------------------------------------ conversation


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=100_000)
    conversation_id: str | None = None
    tier: Literal["fast", "standard", "deep"] | None = None
    # set when the message was spoken (🎤 in the console): the recogniser's language; the reply is kept short,
    # in that one language, ready to be read aloud
    spoken_language: Literal["nl", "en", "pa"] | None = None


def _tier(body: ChatIn, request: Request) -> str | None:
    """The owner's choice; for a spoken message without one, the quick voice tier (heavy questions escalate)."""
    if body.tier or not body.spoken_language:
        return body.tier
    from aurix.llm.router import voice_tier

    return voice_tier(body.message, request.app.state.settings)


@owner.post("/chat")
async def chat(body: ChatIn, request: Request) -> dict[str, Any]:
    try:
        r = await request.app.state.orchestrator.send(
            body.message, body.conversation_id, _tier(body, request), spoken_language=body.spoken_language
        )
    except Exception as e:
        raise _errors(e) from e
    return r.to_dict()


@owner.post("/chat/stream")
async def chat_stream(body: ChatIn, request: Request) -> StreamingResponse:
    """Server-sent events: start, text, server_tool, server_tool_result, tool, paused, then done or error."""
    orch = request.app.state.orchestrator
    return _stream(
        lambda emit: orch.send(
            body.message, body.conversation_id, _tier(body, request), emit=emit, spoken_language=body.spoken_language
        )
    )


def _stream(run: Any) -> StreamingResponse:
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def emit(event: dict[str, Any]) -> None:
        await queue.put(event)

    async def worker() -> None:
        try:
            result = await run(emit)
            await queue.put({"type": "done", "result": result.to_dict()})
        except Exception as e:
            try:
                http = _errors(e)
                await queue.put({"type": "error", "status": http.status_code, "detail": http.detail})
            except Exception as unexpected:
                log.exception("streamed turn failed")
                detail = f"Internal error ({type(unexpected).__name__}: {unexpected}). See the AURIX server window."
                await queue.put({"type": "error", "status": 500, "detail": detail})
        finally:
            await queue.put(None)

    async def events() -> AsyncIterator[str]:
        # The turn runs to completion even if the browser disconnects: the transcript must stay consistent.
        task = asyncio.create_task(worker())
        try:
            while (event := await queue.get()) is not None:
                yield f"data: {json.dumps(event, default=str)}\n\n"
        finally:
            if not task.done():
                await asyncio.shield(task)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@owner.get("/conversations")
async def conversations(request: Request) -> list[dict[str, Any]]:
    async with request.app.state.db.sessionmaker() as s:
        rows = (await s.execute(select(Conversation).order_by(Conversation.updated_at.desc()).limit(100))).scalars()
        return [
            {"id": c.id, "title": c.title, "state": c.state, "language": c.language, "updated_at": c.updated_at}
            for c in rows
        ]


_WRAPPER = re.compile(r'^<untrusted-[0-9a-f]+ source="([^"]*)">\n')


def _display_output(text: str) -> str:
    """Show external data as '[from <source>] ...' instead of the raw untrusted-content wrapper."""
    m = _WRAPPER.match(text)
    return f"[from {m.group(1)}] {text[m.end() :]}" if m else text


def _web_url(url: Any) -> str | None:
    return url if isinstance(url, str) and urlparse(url).scheme in ("http", "https") else None


def _add_source(sources: dict[str, dict[str, Any]], url: Any, title: Any, cited: bool) -> None:
    if not (u := _web_url(url)):
        return
    src = sources.setdefault(u, {"url": u, "title": (title or u) if isinstance(title, str) else u, "cited": False})
    src["cited"] = src["cited"] or cited


def _visible(m: Message) -> dict[str, Any] | None:
    """Owner-facing view of a transcript entry (system context and thinking blocks hidden)."""
    if m.role == "system":
        return None
    texts, tools = [], []
    sources: dict[str, dict[str, Any]] = {}
    for b in m.content:
        btype = b.get("type")
        if btype == "text":
            texts.append(b.get("text", ""))
            for c in b.get("citations") or []:
                _add_source(sources, c.get("url"), c.get("title") or c.get("document_title"), cited=True)
        elif btype == "server_tool_use":
            tools.append({"kind": "call", "name": b.get("name"), "input": b.get("input"), "server": True})
        elif btype == "web_search_tool_result":
            c = b.get("content")
            if isinstance(c, list):
                for r in c:
                    _add_source(sources, r.get("url"), r.get("title"), cited=False)
                tools.append({"kind": "result", "error": False, "output": f"{len(c)} web results", "server": True})
            else:
                code = (c or {}).get("error_code", "unknown") if isinstance(c, dict) else "unknown"
                tools.append({"kind": "result", "error": True, "output": f"web search failed: {code}", "server": True})
        elif btype == "web_fetch_tool_result":
            c = b.get("content") or {}
            if c.get("type") == "web_fetch_result":
                title = ((c.get("content") or {}).get("title")) if isinstance(c.get("content"), dict) else None
                _add_source(sources, c.get("url"), title, cited=False)
                tools.append({"kind": "result", "error": False, "output": f"read {c.get('url')}", "server": True})
            else:
                code = c.get("error_code", "unknown")
                tools.append({"kind": "result", "error": True, "output": f"web fetch failed: {code}", "server": True})
        elif btype == "tool_use":
            tools.append({"kind": "call", "name": b.get("name"), "input": b.get("input")})
        elif b.get("type") == "tool_result":
            c = b.get("content")
            tools.append(
                {
                    "kind": "result",
                    "error": bool(b.get("is_error")),
                    "output": _display_output(c)[:2000] if isinstance(c, str) else str(c)[:2000],
                }
            )
    if not texts and not tools:
        return None
    # Tool results travel as "user" turns in the API format, but they are AURIX's own work.
    role = "tool" if m.role == "user" and not texts else m.role
    return {
        "id": m.id,
        "role": role,
        "text": "\n".join(texts).strip(),
        "tools": tools,
        # Cited sources first; other pages the model looked at follow.
        "sources": sorted(sources.values(), key=lambda x: not x["cited"]),
        "model": m.model,
        "created_at": m.created_at,
    }


@owner.get("/conversations/{cid}")
async def conversation(cid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        c = await s.get(Conversation, cid)
        if c is None:
            raise HTTPException(404, "conversation not found")
        msgs = (await s.execute(select(Message).where(Message.conversation_id == cid).order_by(Message.seq))).scalars()
        pending = (
            await s.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.conversation_id == cid, ApprovalRequest.status == "pending"
                )
            )
        ).scalars()
        return {
            "id": c.id,
            "title": c.title,
            "state": c.state,
            "language": c.language,
            "messages": [v for m in msgs if (v := _visible(m))],
            "approvals": [approval_to_dict(a) for a in pending],
        }


@owner.post("/conversations/{cid}/cancel")
async def cancel(cid: str, request: Request) -> dict[str, Any]:
    try:
        return (await request.app.state.orchestrator.cancel(cid)).to_dict()
    except Exception as e:
        raise _errors(e) from e


@owner.delete("/conversations/{cid}")
async def delete_conversation(cid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        c = await s.get(Conversation, cid)
        if c is None:
            raise HTTPException(404, "conversation not found")
        await s.delete(c)
        await s.commit()
        await audit.record(s, "owner", "conversation.deleted", cid, {})
    return {"deleted": cid}


# ------------------------------------------------------------------ approvals


class PasskeyProof(BaseModel):
    challenge_id: str
    credential: dict[str, Any]


class DecisionIn(BaseModel):
    approve: bool
    confirmation: str | None = None
    note: str | None = Field(default=None, max_length=1000)
    passkey: PasskeyProof | None = None


async def _second_factor(request: Request, aid: str, body: DecisionIn) -> None:
    """Level 3 + a passkey for this address exists: approving also needs a fresh passkey check (M5)."""
    st = request.app.state
    if not body.approve or not st.settings.l3_requires_passkey:
        return
    async with st.db.sessionmaker() as s:
        appr = await s.get(ApprovalRequest, aid)
    if appr is None or appr.level < 3:
        return
    origin, rp_id = _origin(request)
    if not await st.devices.passkeys(rp_id):
        return
    if body.passkey is None:
        raise HTTPException(428, "passkey required: confirm this Level-3 action with your passkey")
    try:
        await st.devices.assertion_verify(body.passkey.challenge_id, body.passkey.credential, origin, f"confirm:{aid}")
    except DeviceError as e:
        raise HTTPException(403, str(e)) from e
    async with st.db.sessionmaker() as s:
        await audit.record(s, "owner", "approval.passkey", aid, {"rp_id": rp_id})


@owner.get("/approvals")
async def approvals(request: Request, status: str = "pending") -> list[dict[str, Any]]:
    async with request.app.state.db.sessionmaker() as s:
        q = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).limit(200)
        if status != "all":
            q = q.where(ApprovalRequest.status == status)
        return [approval_to_dict(a) for a in (await s.execute(q)).scalars()]


@owner.post("/approvals/{aid}/decision/stream")
async def decide_stream(aid: str, body: DecisionIn, request: Request) -> StreamingResponse:
    orch = request.app.state.orchestrator
    await _second_factor(request, aid, body)
    return _stream(lambda emit: orch.decide(aid, body.approve, body.confirmation, body.note, emit=emit))


@owner.post("/approvals/{aid}/decision")
async def decide(aid: str, body: DecisionIn, request: Request) -> dict[str, Any]:
    await _second_factor(request, aid, body)
    try:
        r = await request.app.state.orchestrator.decide(aid, body.approve, body.confirmation, body.note)
    except Exception as e:
        raise _errors(e) from e
    return r.to_dict()


# ------------------------------------------------------------------ memory


class MemoryIn(BaseModel):
    kind: Literal[KINDS]  # type: ignore[valid-type]
    content: str = Field(min_length=1, max_length=4000)
    confidence: float = Field(default=1.0, ge=0, le=1)
    tags: list[str] = []
    valid_hours: float | None = Field(default=None, gt=0)


class MemoryCorrectIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


@owner.get("/memory")
async def memory_list(
    request: Request, include_outdated: bool = False, q: str | None = None, kind: str | None = None
) -> list[dict[str, Any]]:
    async with request.app.state.db.sessionmaker() as s:
        svc = request.app.state.orchestrator.memory(s)
        items = await svc.search(q, 50) if q else await svc.list(include_outdated=include_outdated, kind=kind)
        return [to_dict(i) for i in items]


@owner.post("/memory")
async def memory_add(body: MemoryIn, request: Request) -> dict[str, Any]:
    expires = datetime.now(UTC) + timedelta(hours=body.valid_hours) if body.valid_hours else None
    async with request.app.state.db.sessionmaker() as s:
        try:
            item = await request.app.state.orchestrator.memory(s).add(
                body.kind, body.content, source="owner", confidence=body.confidence, tags=body.tags, expires_at=expires
            )
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        await audit.record(s, "owner", "memory.added", item.id, {"kind": item.kind})
        return to_dict(item)


@owner.post("/memory/{mid}/correct")
async def memory_correct(mid: str, body: MemoryCorrectIn, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        try:
            item = await request.app.state.orchestrator.memory(s).correct(mid, body.content)
        except KeyError as e:
            raise HTTPException(404, "memory not found") from e
        await audit.record(s, "owner", "memory.corrected", mid, {"new": item.id})
        return to_dict(item)


@owner.post("/memory/{mid}/outdated")
async def memory_outdated(mid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        try:
            item = await request.app.state.orchestrator.memory(s).mark_outdated(mid)
        except KeyError as e:
            raise HTTPException(404, "memory not found") from e
        await audit.record(s, "owner", "memory.outdated", mid, {})
        return to_dict(item)


@owner.delete("/memory/{mid}")
async def memory_delete(mid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        if not await request.app.state.orchestrator.memory(s).delete(mid):
            raise HTTPException(404, "memory not found")
        await audit.record(s, "owner", "memory.deleted", mid, {})
    return {"deleted": mid}


# ------------------------------------------------------------------ documents


def safe_filename(name: str) -> str:
    base = re.sub(r"[^\w.\- ]+", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return base[:120] or "document"


@owner.post("/documents")
async def upload_document(file: UploadFile, request: Request) -> dict[str, Any]:
    st = request.app.state.settings
    name = safe_filename(file.filename or "")
    suffix = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if suffix not in SUPPORTED:
        raise HTTPException(
            400, f"unsupported file type {suffix or '(none)'}; supported: {', '.join(sorted(SUPPORTED))}"
        )
    limit = st.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"file is larger than {st.max_upload_mb} MB")
    folder = (st.workspace_dir / "documents").resolve()
    folder.mkdir(parents=True, exist_ok=True)
    stem, n = name[: -len(suffix)], 2
    target = folder / name
    while target.exists():
        target, n = folder / f"{stem}-{n}{suffix}", n + 1
    target.write_bytes(data)
    try:
        text = await asyncio.to_thread(extract_text, target)
    except ExtractionError as e:
        target.unlink(missing_ok=True)
        raise HTTPException(400, str(e)) from e
    rel = f"documents/{target.name}"
    async with request.app.state.db.sessionmaker() as s:
        await audit.record(s, "owner", "document.uploaded", rel, {"bytes": len(data), "chars": len(text)})
    return {"path": rel, "bytes": len(data), "chars": len(text), "preview": text[:300]}


@owner.get("/documents")
async def list_documents(request: Request) -> list[dict[str, Any]]:
    folder = request.app.state.settings.workspace_dir / "documents"
    if not folder.is_dir():
        return []
    return [{"path": f"documents/{p.name}", "bytes": p.stat().st_size} for p in sorted(folder.iterdir()) if p.is_file()]


# ------------------------------------------------------------------ voice


def _listener_dict(listener: Any) -> dict[str, Any]:
    st = listener.status
    return {
        "listening": st.listening,
        "phase": st.phase,
        "last_heard": st.last_heard,
        "last_command": st.last_command,
        "error": st.error,
        "interruptions": st.interruptions,
        "history": st.history,
    }


@owner.get("/voice")
async def voice_status(request: Request) -> dict[str, Any]:
    st = request.app.state
    return {**st.voice.status(), "listener": _listener_dict(st.listener)}


@owner.post("/voice/transcribe")
async def voice_transcribe(file: UploadFile, request: Request) -> dict[str, Any]:
    st = request.app.state
    if not st.voice.ready:
        raise HTTPException(503, f"Voice is {st.voice.state}. {st.voice.detail}".strip())
    limit = st.settings.max_audio_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"recording is larger than {st.settings.max_audio_mb} MB")
    try:
        t = await st.voice.transcribe(data)
    except Exception as e:
        raise HTTPException(400, f"could not understand the recording ({type(e).__name__})") from e
    return {"text": t.text, "language": t.language, "probability": t.probability, "seconds": t.seconds}


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    language: Literal["nl", "en", "pa"]


@owner.post("/voice/speak")
async def voice_speak(body: SpeakIn, request: Request) -> Response:
    voice = request.app.state.voice
    if not voice.ready:
        raise HTTPException(503, f"Voice is {voice.state}. {voice.detail}".strip())
    if not voice.can_speak(body.language):
        raise HTTPException(409, f"No voice installed for language '{body.language}'.")
    wav = await voice.wav_for(body.text, body.language)
    if wav is None:
        raise HTTPException(400, "nothing to speak")
    return Response(content=wav, media_type="audio/wav")


@owner.get("/voice/state")
async def voice_state(request: Request) -> dict[str, Any]:
    """Small, frequently polled state for the console's living AURIX core: phase and microphone level."""
    lis = request.app.state.listener
    level = lis.output_level() if lis.status.phase == "speaking" else (lis.level if lis.status.listening else 0.0)
    return {"phase": lis.status.phase, "level": round(level, 3), "listening": lis.status.listening}


@owner.post("/voice/stop")
async def voice_stop(request: Request) -> dict[str, Any]:
    """Stop AURIX speaking now (the console's Stop button; saying "AURIX" or "stop" does the same)."""
    return {"stopped": request.app.state.listener.interrupt()}


class ListenIn(BaseModel):
    on: bool


@owner.post("/voice/listen")
async def voice_listen(body: ListenIn, request: Request) -> dict[str, Any]:
    st = request.app.state
    try:
        if body.on:
            await st.listener.start()
        else:
            await st.listener.stop()
    except Exception as e:
        raise HTTPException(409, f"Could not start listening: {e}") from e
    async with st.db.sessionmaker() as s:
        await audit.record(s, "owner", "voice.listen.on" if body.on else "voice.listen.off", None, {})
    return _listener_dict(st.listener)


# ------------------------------------------------------------------ planning: reminders, tasks, notifications


class JobIn(BaseModel):
    kind: Literal["reminder", "task"]
    title: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=10_000)
    start: str  # local time, YYYY-MM-DDTHH:MM
    repeat: Literal["none", "hourly", "daily", "weekdays", "weekly", "monthly"] = "none"
    every: int = Field(default=1, ge=1, le=366)
    language: Literal["nl", "en", "pa"] = "nl"
    agent: Literal["research", "assistant", "qa", "opportunities", "briefing", "mail"] | None = None


class JobPatch(BaseModel):
    enabled: bool


@owner.get("/jobs")
async def list_jobs(request: Request, all: bool = False) -> list[dict[str, Any]]:
    return [job_to_dict(j) for j in await request.app.state.scheduler.jobs(include_finished=all)]


@owner.post("/jobs")
async def create_job(body: JobIn, request: Request) -> dict[str, Any]:
    """The owner creates a reminder or task directly in the console: that is the owner's own decision, so no
    separate approval step (a task proposed by AURIX in a conversation needs one)."""
    try:
        sch = validate({"start": body.start, "repeat": body.repeat, "every": body.every})
        job = await request.app.state.scheduler.create(
            body.kind, body.title or body.text[:60], body.text, sch, body.language, created_by="owner", agent=body.agent
        )
    except (ScheduleError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    return job_to_dict(job)


@owner.patch("/jobs/{job_id}")
async def patch_job(job_id: str, body: JobPatch, request: Request) -> dict[str, Any]:
    job = await request.app.state.scheduler.set_enabled(job_id, body.enabled)
    if job is None:
        raise HTTPException(404, "not found")
    return job_to_dict(job)


@owner.delete("/jobs/{job_id}")
async def delete_job(job_id: str, request: Request) -> dict[str, Any]:
    if not await request.app.state.scheduler.delete(job_id):
        raise HTTPException(404, "not found")
    return {"deleted": job_id}


@owner.post("/jobs/{job_id}/run")
async def run_job(job_id: str, request: Request) -> dict[str, Any]:
    """Run now, outside the schedule (the schedule itself is unchanged)."""
    sched = request.app.state.scheduler
    status = await sched.run(job_id)
    if status == "missing":
        raise HTTPException(404, "not found")
    return {"status": status}


@owner.get("/notifications")
async def list_notifications(request: Request, unread: bool = False, limit: int = 50) -> dict[str, Any]:
    sched = request.app.state.scheduler
    items = await sched.notifications(limit=min(max(limit, 1), 200), unread_only=unread)
    return {"unread": await sched.unread(), "items": [notification_to_dict(n) for n in items]}


class ReadIn(BaseModel):
    ids: list[str] | None = None  # None = all


@owner.post("/notifications/read")
async def read_notifications(body: ReadIn, request: Request) -> dict[str, Any]:
    return {"marked": await request.app.state.scheduler.mark_read(body.ids)}


# ------------------------------------------------------------------ HUD / command center


@owner.get("/hud")
async def hud(request: Request) -> dict[str, Any]:
    """Everything the console shows around the AURIX core and in the command center, in one call.

    Weather comes from Open-Meteo (cached 15 minutes); everything else is AURIX's own data."""
    st = request.app.state
    sched = st.scheduler
    jobs = await sched.jobs()
    notes = await sched.notifications(limit=6)
    async with st.db.sessionmaker() as s:
        spent_usd = await spent_this_month_usd(s)
        pending = (
            await s.execute(select(func.count(ApprovalRequest.id)).where(ApprovalRequest.status == "pending"))
        ).scalar_one()
        memories = (
            await s.execute(select(func.count(MemoryItem.id)).where(MemoryItem.status == "active"))
        ).scalar_one()
    wsvc = getattr(st, "weather", None)
    weather = await wsvc.current() if wsvc else None
    weather_error = (
        None if weather else ("off" if wsvc is None or not getattr(wsvc, "enabled", True) else wsvc.last_error)
    )
    lis = st.listener
    return {
        "version": __version__,
        "now": datetime.now(UTC),
        "timezone": st.settings.timezone,
        "weather": weather,
        "weather_error": weather_error,
        "upcoming": [job_to_dict(j) for j in jobs if j.next_run is not None][:4],
        "tasks": [job_to_dict(j) for j in jobs if j.kind == "task"][:6],
        "agent_runs": [_run_brief(st.agents, r) for r in await st.agents.runs(limit=5)],
        "monitors": len(await st.monitors.monitors()),
        "jobs_active": len(jobs),
        "notifications": [notification_to_dict(n) for n in notes],
        "notifications_unread": await sched.unread(),
        "approvals_pending": pending,
        "memory_items": memories,
        "budget": {
            "monthly_eur": st.settings.monthly_budget_eur,
            "spent_eur": round(spent_usd * st.settings.usd_to_eur, 4),
        },
        "voice": {"phase": lis.status.phase, "listening": lis.status.listening, "state": st.voice.state},
        "model_configured": st.provider.configured(),
    }


@owner.get("/weather/map")
async def weather_map(request: Request, region: str | None = None) -> dict[str, Any]:
    """The console's weather map of Belgium: the large cities, or with ?region= the towns around one city."""
    wsvc = getattr(request.app.state, "weather", None)
    if region is None:
        places: list[dict[str, Any]] = [
            {"name": r["name"], "lat": r["lat"], "lon": r["lon"], "id": r["id"]} for r in REGIONS
        ]
        info = None
    elif region == "europe":
        places = [dict(p) for p in EUROPE]
        info = {"id": "europe", "name": "Europa", "lat": 50.0, "lon": 10.0}
    else:
        r = region_by_id(region)
        if r is None:
            raise HTTPException(404, "unknown region")
        places = [{"name": r["name"], "lat": r["lat"], "lon": r["lon"], "id": r["id"]}, *r["towns"]]
        info = {"id": r["id"], "name": r["name"], "lat": r["lat"], "lon": r["lon"]}
    data = await wsvc.places(places) if wsvc else []
    for d, p in zip(data, places, strict=False):
        if "id" in p:
            d["id"] = p["id"]
    if not data:
        error = "off" if wsvc is None or not wsvc.enabled else (wsvc.last_error or "unavailable")
        return {"region": info, "places": [], "error": error, "source": "Open-Meteo"}
    return {"region": info, "places": data, "error": None, "source": "Open-Meteo"}


# ------------------------------------------------------------------ agents and monitors (M4 part 2)


def _run_brief(agents: Any, r: Any) -> dict[str, Any]:
    d = run_to_dict(r)
    d["steps"] = d["steps"][-3:]
    d["result"] = (d["result"] or "")[:300] or None
    d["live"] = agents.live_text(r.id)[-200:]
    return d


@owner.get("/agents")
async def agent_profiles(request: Request) -> list[dict[str, Any]]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "icon": p.icon,
            "description": p.description,
            "budget_eur": p.budget_eur,
            "max_steps": p.max_steps,
        }
        for p in PROFILES.values()
    ]


class AgentIn(BaseModel):
    agent: Literal["research", "assistant", "qa", "opportunities", "briefing", "mail"]
    objective: str = Field(min_length=3, max_length=10_000)
    budget_eur: float | None = Field(default=None, gt=0)
    tier: Literal["fast", "standard", "deep"] | None = None


@owner.post("/agents/runs")
async def start_agent(body: AgentIn, request: Request) -> dict[str, Any]:
    """The owner starts an agent in the console: their own decision, so no separate approval step."""
    try:
        run = await request.app.state.agents.start(body.agent, body.objective, body.budget_eur, body.tier)
    except AgentError as e:
        raise HTTPException(400, str(e)) from e
    return run_to_dict(run)


@owner.get("/agents/runs")
async def agent_runs(request: Request, limit: int = 30) -> list[dict[str, Any]]:
    agents = request.app.state.agents
    runs = await agents.runs(limit=min(max(limit, 1), 100))
    return [{**run_to_dict(r), "live": agents.live_text(r.id)[-400:]} for r in runs]


@owner.get("/agents/runs/{run_id}")
async def agent_run(run_id: str, request: Request) -> dict[str, Any]:
    agents = request.app.state.agents
    run = await agents.get(run_id)
    if run is None:
        raise HTTPException(404, "not found")
    return {**run_to_dict(run), "live": agents.live_text(run_id)}


@owner.post("/agents/runs/{run_id}/stop")
async def stop_agent(run_id: str, request: Request) -> dict[str, Any]:
    run = await request.app.state.agents.cancel(run_id)
    if run is None:
        raise HTTPException(404, "not found")
    return run_to_dict(run)


class MonitorIn(BaseModel):
    title: str = Field(default="", max_length=200)
    url: str = Field(min_length=8, max_length=2000)
    every_hours: float = Field(default=6.0, ge=0.5, le=744)
    watch_for: str | None = Field(default=None, max_length=200)


@owner.get("/monitors")
async def list_monitors(request: Request) -> list[dict[str, Any]]:
    return [monitor_to_dict(m) for m in await request.app.state.monitors.monitors()]


@owner.post("/monitors")
async def create_monitor(body: MonitorIn, request: Request) -> dict[str, Any]:
    try:
        m = await request.app.state.monitors.create(body.title, body.url, body.every_hours, body.watch_for)
    except MonitorError as e:
        raise HTTPException(400, str(e)) from e
    return monitor_to_dict(m)


@owner.post("/monitors/{monitor_id}/check")
async def check_monitor(monitor_id: str, request: Request) -> dict[str, Any]:
    status = await request.app.state.monitors.check(monitor_id)
    if status == "missing":
        raise HTTPException(404, "not found")
    return {"status": status}


@owner.patch("/monitors/{monitor_id}")
async def patch_monitor(monitor_id: str, body: JobPatch, request: Request) -> dict[str, Any]:
    m = await request.app.state.monitors.set_enabled(monitor_id, body.enabled)
    if m is None:
        raise HTTPException(404, "not found")
    return monitor_to_dict(m)


@owner.delete("/monitors/{monitor_id}")
async def delete_monitor(monitor_id: str, request: Request) -> dict[str, Any]:
    if not await request.app.state.monitors.delete(monitor_id):
        raise HTTPException(404, "not found")
    return {"deleted": monitor_id}


# ------------------------------------------------------------------ webhooks, summaries, MCP (M4 part 3)


class WebhookIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    action: Literal["notify", "task", "agent"] = "notify"
    instruction: str = Field(default="", max_length=4000)
    agent: Literal["research", "assistant", "qa", "opportunities", "briefing", "mail"] | None = None


@owner.get("/webhooks")
async def list_webhooks(request: Request) -> list[dict[str, Any]]:
    return [hook_to_dict(h) for h in await request.app.state.webhooks.hooks()]


@owner.post("/webhooks")
async def create_webhook(body: WebhookIn, request: Request) -> dict[str, Any]:
    """The secret is returned only here, once; AURIX keeps only its hash."""
    try:
        h, secret = await request.app.state.webhooks.create(body.title, body.action, body.instruction, body.agent)
    except WebhookError as e:
        raise HTTPException(400, str(e)) from e
    return {**hook_to_dict(h), "secret": secret}


@owner.patch("/webhooks/{hook_id}")
async def patch_webhook(hook_id: str, body: JobPatch, request: Request) -> dict[str, Any]:
    h = await request.app.state.webhooks.set_enabled(hook_id, body.enabled)
    if h is None:
        raise HTTPException(404, "not found")
    return hook_to_dict(h)


@owner.delete("/webhooks/{hook_id}")
async def delete_webhook(hook_id: str, request: Request) -> dict[str, Any]:
    if not await request.app.state.webhooks.delete(hook_id):
        raise HTTPException(404, "not found")
    return {"deleted": hook_id}


@router.post("/api/hooks/{hook_id}", status_code=202)
async def receive_webhook(hook_id: str, request: Request) -> Response:
    """Called by external systems: authenticated by the hook's own secret, not the owner token."""
    secret = request.headers.get("x-aurix-secret")
    auth = request.headers.get("authorization", "")
    if not secret and auth.lower().startswith("bearer "):
        secret = auth[7:].strip()
    if int(request.headers.get("content-length") or 0) > 64 * 1024:
        return Response(json.dumps({"status": "body too large (max 64 KB)"}), status_code=413)
    body = await request.body()
    status, message = await request.app.state.webhooks.receive(
        hook_id, secret, body[: 64 * 1024 + 1], request.headers.get("content-type", "")
    )
    return Response(json.dumps({"status": message}), status_code=status, media_type="application/json")


@owner.post("/conversations/{conversation_id}/summarize")
async def summarize_conversation(conversation_id: str, request: Request) -> dict[str, Any]:
    status = await request.app.state.summaries.summarize(conversation_id, force=True)
    if status == "missing":
        raise HTTPException(404, "not found")
    return {"status": status}


@owner.get("/mcp")
async def mcp_status(request: Request) -> dict[str, Any]:
    return request.app.state.mcp.status()


# ------------------------------------------------------------------ devices, passkeys, push (M5)


def _origin(request: Request) -> tuple[str, str]:
    """The browser's origin and the WebAuthn RP ID (its host name) for the address the owner uses."""
    origin = request.headers.get("origin") or f"{request.url.scheme}://{request.url.netloc}"
    return origin, (urlparse(origin).hostname or "localhost")


_login_failures: list[float] = []


def _too_many_failures() -> bool:
    import time

    now = time.monotonic()
    _login_failures[:] = [t for t in _login_failures if now - t < 60]
    return len(_login_failures) >= 10


class LoginIn(BaseModel):
    token: str = Field(min_length=1, max_length=500)
    device_name: str = Field(default="", max_length=100)


@router.post("/api/auth/login")
async def login(body: LoginIn, request: Request) -> dict[str, Any]:
    """Owner token -> a session token for this device (the owner token is not kept by the browser)."""
    import time

    st = request.app.state
    if _too_many_failures():
        raise HTTPException(429, "Te veel mislukte pogingen. Wacht een minuut.")
    if not verify_token(body.token, st.settings.owner_token_sha256):
        _login_failures.append(time.monotonic())
        async with st.db.sessionmaker() as s:
            await audit.record(s, "unknown", "auth.failed", None, {"method": "token"})
        raise HTTPException(401, "Dat token werd niet aanvaard.")
    d, token = await st.devices.create(body.device_name, request.headers.get("user-agent", ""), "token")
    return {"session_token": token, "device": device_to_dict(d, d.id)}


class PairIn(BaseModel):
    code: str = Field(min_length=6, max_length=12)
    device_name: str = Field(default="", max_length=100)


@router.post("/api/auth/pair")
async def pair(body: PairIn, request: Request) -> dict[str, Any]:
    """Sign in a new device with the 6-digit code shown on a device that is already signed in."""
    import time

    st = request.app.state
    if _too_many_failures():
        raise HTTPException(429, "Te veel mislukte pogingen. Wacht een minuut.")
    if not st.devices.use_pairing_code(body.code):
        _login_failures.append(time.monotonic())
        async with st.db.sessionmaker() as s:
            await audit.record(s, "unknown", "auth.failed", None, {"method": "pairing code"})
        raise HTTPException(401, "Die koppelcode klopt niet of is verlopen. Vraag een nieuwe op de laptop.")
    d, token = await st.devices.create(body.device_name, request.headers.get("user-agent", ""), "pairing")
    return {"session_token": token, "device": device_to_dict(d, d.id)}


@owner.post("/devices/pair")
async def pairing_code(request: Request) -> dict[str, Any]:
    code, ttl = request.app.state.devices.new_pairing_code()
    async with request.app.state.db.sessionmaker() as s:
        await audit.record(s, "owner", "device.pairing_code", request.state.device_id, {"valid_seconds": int(ttl)})
    return {"code": code, "valid_seconds": int(ttl)}


@router.get("/api/auth/passkey/available")
async def passkey_available(request: Request) -> dict[str, Any]:
    _, rp_id = _origin(request)
    return {"available": bool(await request.app.state.devices.passkeys(rp_id)), "rp_id": rp_id}


@router.post("/api/auth/passkey/login/options")
async def passkey_login_options(request: Request) -> dict[str, Any]:
    _, rp_id = _origin(request)
    try:
        return await request.app.state.devices.assertion_options(rp_id, "login")
    except DeviceError as e:
        raise HTTPException(400, str(e)) from e


class PasskeyLoginIn(PasskeyProof):
    device_name: str = Field(default="", max_length=100)


@router.post("/api/auth/passkey/login")
async def passkey_login(body: PasskeyLoginIn, request: Request) -> dict[str, Any]:
    import time

    st = request.app.state
    if _too_many_failures():
        raise HTTPException(429, "Te veel mislukte pogingen. Wacht een minuut.")
    origin, _ = _origin(request)
    try:
        await st.devices.assertion_verify(body.challenge_id, body.credential, origin, "login")
    except DeviceError as e:
        _login_failures.append(time.monotonic())
        raise HTTPException(401, str(e)) from e
    d, token = await st.devices.create(body.device_name, request.headers.get("user-agent", ""), "passkey")
    return {"session_token": token, "device": device_to_dict(d, d.id)}


@owner.post("/auth/logout")
async def logout(request: Request) -> dict[str, Any]:
    if request.state.device_id:
        await request.app.state.devices.revoke(request.state.device_id)
    return {"ok": True}


@owner.get("/devices")
async def devices_list(request: Request) -> dict[str, Any]:
    st = request.app.state
    _, rp_id = _origin(request)
    return {
        "current": request.state.device_id,
        "rp_id": rp_id,
        "devices": [device_to_dict(d, request.state.device_id) for d in await st.devices.devices()],
        "passkeys": [passkey_to_dict(p) for p in await st.devices.passkeys()],
        "push": {
            "ready": st.push.ready,
            "public_key": st.push.public_key,
            "error": st.push.error,
            "subscriptions": [
                {
                    "id": p.id,
                    "name": p.name,
                    "device_id": p.device_id,
                    "last_ok": p.last_ok,
                    "endpoint_host": urlparse(p.endpoint).hostname,
                }
                for p in await st.push.subscriptions()
            ],
        },
    }


@owner.delete("/devices/{device_id}")
async def devices_revoke(device_id: str, request: Request) -> dict[str, Any]:
    if not await request.app.state.devices.revoke(device_id):
        raise HTTPException(404, "not found")
    return {"revoked": device_id}


@owner.post("/passkeys/options")
async def passkey_register_options(request: Request) -> dict[str, Any]:
    _, rp_id = _origin(request)
    return await request.app.state.devices.register_options(rp_id)


class PasskeyRegisterIn(PasskeyProof):
    name: str = Field(default="", max_length=100)


@owner.post("/passkeys")
async def passkey_register(body: PasskeyRegisterIn, request: Request) -> dict[str, Any]:
    origin, _ = _origin(request)
    try:
        p = await request.app.state.devices.register_verify(body.challenge_id, body.credential, origin, body.name)
    except DeviceError as e:
        raise HTTPException(400, str(e)) from e
    return passkey_to_dict(p)


@owner.delete("/passkeys/{passkey_id}")
async def passkey_delete(passkey_id: str, request: Request) -> dict[str, Any]:
    if not await request.app.state.devices.delete_passkey(passkey_id):
        raise HTTPException(404, "not found")
    return {"deleted": passkey_id}


@owner.post("/approvals/{aid}/passkey-options")
async def approval_passkey_options(aid: str, request: Request) -> dict[str, Any]:
    _, rp_id = _origin(request)
    try:
        return await request.app.state.devices.assertion_options(rp_id, f"confirm:{aid}")
    except DeviceError as e:
        raise HTTPException(400, str(e)) from e


class PushSubIn(BaseModel):
    subscription: dict[str, Any]
    name: str = Field(default="", max_length=100)


@owner.post("/push/subscribe")
async def push_subscribe(body: PushSubIn, request: Request) -> dict[str, Any]:
    st = request.app.state
    if not st.push.ready:
        raise HTTPException(503, f"push is not available: {st.push.error or 'switched off'}")
    try:
        sub = await st.push.subscribe(body.subscription, body.name, request.state.device_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"id": sub.id}


class PushUnsubIn(BaseModel):
    endpoint: str | None = None
    id: str | None = None


@owner.post("/push/unsubscribe")
async def push_unsubscribe(body: PushUnsubIn, request: Request) -> dict[str, Any]:
    return {"removed": await request.app.state.push.unsubscribe(body.endpoint, body.id)}


@owner.post("/push/test")
async def push_test(request: Request) -> dict[str, Any]:
    return await request.app.state.push.send(
        {"title": "✦ AURIX", "body": "Testmelding: meldingen op dit toestel werken.", "url": "/", "tag": "test"}
    )


# ------------------------------------------------------------------ backups


@owner.get("/backups")
async def backups(request: Request) -> dict[str, Any]:
    st = request.app.state
    files = list_backups(st.settings.backup_dir)
    return {
        **vars(st.backups.status),
        "interval_hours": st.settings.backup_interval_hours,
        "keep": st.settings.backup_keep,
        "offsite_configured": st.settings.offsite_dir is not None,
        "key_configured": bool(st.settings.backup_key and st.settings.backup_key.get_secret_value()),
        "offsite_keep": st.settings.offsite_keep,
        "offsite": [
            {"name": p.name, "bytes": p.stat().st_size, "created_at": datetime.fromtimestamp(p.stat().st_mtime, UTC)}
            for p in list_offsite(st.settings.offsite_dir)
        ],
        "backups": [
            {
                "name": p.name,
                "bytes": p.stat().st_size,
                "created_at": datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat(),
            }
            for p in files
        ],
    }


@owner.post("/backups")
async def backup_now(request: Request) -> dict[str, Any]:
    try:
        path = await request.app.state.backups.run_now()
    except Exception as e:
        raise HTTPException(500, f"Backup failed: {e}") from e
    return {"name": path.name, "bytes": path.stat().st_size}


# ------------------------------------------------------------------ audit


@owner.get("/audit")
async def audit_list(request: Request, limit: int = 200) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        rows = (await s.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(min(limit, 1000)))).scalars()
        events = [
            {"seq": e.seq, "at": e.at, "actor": e.actor, "action": e.action, "target": e.target, "detail": e.detail}
            for e in rows
        ]
        return {"chain": await audit.verify_chain(s), "events": events}


# ------------------------------------------------------------------ business: profile, opportunities, follow-ups (M6)


class ProfileIn(BaseModel):
    fields: dict[str, str]


class StatusIn(BaseModel):
    status: str


class FollowUpIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    detail: str = Field(default="", max_length=4000)
    due: str | None = None
    owner_action: bool = True


@owner.get("/business/profile")
async def business_profile(request: Request) -> dict[str, Any]:
    from aurix.business.service import FIELDS

    prof = await request.app.state.business.profile()
    return {
        "fields": [{"key": k, "label": label, "hint": hint, "value": prof[k]} for k, label, hint in FIELDS],
        "filled": sum(1 for v in prof.values() if v),
    }


@owner.put("/business/profile")
async def save_business_profile(body: ProfileIn, request: Request) -> dict[str, Any]:
    from aurix.business.service import BusinessError

    try:
        await request.app.state.business.update_profile(body.fields, actor="owner")
    except BusinessError as e:
        raise HTTPException(400, str(e)) from e
    return await business_profile(request)


@owner.get("/business/opportunities")
async def list_opportunities(request: Request, status: str | None = None) -> list[dict[str, Any]]:
    from aurix.business.service import opportunity_to_dict

    return [opportunity_to_dict(o) for o in await request.app.state.business.opportunities(status)]


@owner.patch("/business/opportunities/{oid}")
async def patch_opportunity(oid: str, body: StatusIn, request: Request) -> dict[str, Any]:
    from aurix.business.service import BusinessError, opportunity_to_dict

    try:
        o = await request.app.state.business.set_opportunity_status(oid, body.status)
    except BusinessError as e:
        raise HTTPException(400, str(e)) from e
    if o is None:
        raise HTTPException(404, "not found")
    return opportunity_to_dict(o)


@owner.post("/business/opportunities/{oid}/followup")
async def opportunity_followup(oid: str, request: Request) -> dict[str, Any]:
    """'Ik ga ermee aan de slag': the opportunity becomes a follow-up (its next step) and is marked interested."""
    from aurix.business.service import followup_to_dict

    biz = request.app.state.business
    o = await biz.set_opportunity_status(oid, "interested")
    if o is None:
        raise HTTPException(404, "not found")
    f = await biz.add_followup(
        o.next_step or o.title, f"{o.title}\n{o.source_url or ''}".strip(), o.deadline, True, "owner", o.id
    )
    return followup_to_dict(f)


@owner.get("/business/followups")
async def list_followups(request: Request, all: bool = False) -> list[dict[str, Any]]:  # noqa: A002
    from aurix.business.service import followup_to_dict

    return [followup_to_dict(f) for f in await request.app.state.business.followups(include_closed=all)]


@owner.post("/business/followups")
async def create_followup(body: FollowUpIn, request: Request) -> dict[str, Any]:
    from aurix.business.service import BusinessError, followup_to_dict

    try:
        f = await request.app.state.business.add_followup(body.title, body.detail, body.due, body.owner_action)
    except BusinessError as e:
        raise HTTPException(400, str(e)) from e
    return followup_to_dict(f)


@owner.patch("/business/followups/{fid}")
async def patch_followup(fid: str, body: StatusIn, request: Request) -> dict[str, Any]:
    from aurix.business.service import BusinessError, followup_to_dict

    try:
        f = await request.app.state.business.close_followup(fid, body.status)
    except BusinessError as e:
        raise HTTPException(400, str(e)) from e
    if f is None:
        raise HTTPException(404, "not found")
    return followup_to_dict(f)


router.include_router(owner)
