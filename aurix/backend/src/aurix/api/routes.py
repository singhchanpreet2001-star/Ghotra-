"""HTTP API. Everything except /health requires the owner token."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from aurix import __version__
from aurix.core.orchestrator import (
    BudgetExceeded,
    ConversationBusy,
    InvalidDecision,
    NotFound,
    approval_to_dict,
)
from aurix.db import ApprovalRequest, AuditEvent, Conversation, Message
from aurix.llm.costs import spent_this_month_usd
from aurix.memory.service import KINDS, MemoryService, to_dict
from aurix.security import audit
from aurix.security.auth import require_owner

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
        "audit": chain,
        "subsystems": {
            "core": "active",
            "memory": "active (keyword search)",
            "security": "active",
            "voice": "not built (milestone M3)",
            "world": "not built (milestone M2)",
            "automation": "not built (milestone M4)",
            "smart_home": "not built (milestone M6)",
        },
    }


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


@owner.post("/chat")
async def chat(body: ChatIn, request: Request) -> dict[str, Any]:
    try:
        r = await request.app.state.orchestrator.send(body.message, body.conversation_id, body.tier)
    except Exception as e:
        raise _errors(e) from e
    return r.to_dict()


@owner.get("/conversations")
async def conversations(request: Request) -> list[dict[str, Any]]:
    async with request.app.state.db.sessionmaker() as s:
        rows = (await s.execute(select(Conversation).order_by(Conversation.updated_at.desc()).limit(100))).scalars()
        return [
            {"id": c.id, "title": c.title, "state": c.state, "language": c.language, "updated_at": c.updated_at}
            for c in rows
        ]


def _visible(m: Message) -> dict[str, Any] | None:
    """Owner-facing view of a transcript entry (system context and thinking blocks hidden)."""
    if m.role == "system":
        return None
    texts, tools = [], []
    for b in m.content:
        if b.get("type") == "text":
            texts.append(b.get("text", ""))
        elif b.get("type") == "tool_use":
            tools.append({"kind": "call", "name": b.get("name"), "input": b.get("input")})
        elif b.get("type") == "tool_result":
            c = b.get("content")
            tools.append(
                {
                    "kind": "result",
                    "error": bool(b.get("is_error")),
                    "output": c if isinstance(c, str) else str(c)[:2000],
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


class DecisionIn(BaseModel):
    approve: bool
    confirmation: str | None = None
    note: str | None = Field(default=None, max_length=1000)


@owner.get("/approvals")
async def approvals(request: Request, status: str = "pending") -> list[dict[str, Any]]:
    async with request.app.state.db.sessionmaker() as s:
        q = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).limit(200)
        if status != "all":
            q = q.where(ApprovalRequest.status == status)
        return [approval_to_dict(a) for a in (await s.execute(q)).scalars()]


@owner.post("/approvals/{aid}/decision")
async def decide(aid: str, body: DecisionIn, request: Request) -> dict[str, Any]:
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
        svc = MemoryService(s)
        items = await svc.search(q, 50) if q else await svc.list(include_outdated=include_outdated, kind=kind)
        return [to_dict(i) for i in items]


@owner.post("/memory")
async def memory_add(body: MemoryIn, request: Request) -> dict[str, Any]:
    expires = datetime.now(UTC) + timedelta(hours=body.valid_hours) if body.valid_hours else None
    async with request.app.state.db.sessionmaker() as s:
        try:
            item = await MemoryService(s).add(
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
            item = await MemoryService(s).correct(mid, body.content)
        except KeyError as e:
            raise HTTPException(404, "memory not found") from e
        await audit.record(s, "owner", "memory.corrected", mid, {"new": item.id})
        return to_dict(item)


@owner.post("/memory/{mid}/outdated")
async def memory_outdated(mid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        try:
            item = await MemoryService(s).mark_outdated(mid)
        except KeyError as e:
            raise HTTPException(404, "memory not found") from e
        await audit.record(s, "owner", "memory.outdated", mid, {})
        return to_dict(item)


@owner.delete("/memory/{mid}")
async def memory_delete(mid: str, request: Request) -> dict[str, Any]:
    async with request.app.state.db.sessionmaker() as s:
        if not await MemoryService(s).delete(mid):
            raise HTTPException(404, "memory not found")
        await audit.record(s, "owner", "memory.deleted", mid, {})
    return {"deleted": mid}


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


router.include_router(owner)
