"""Append-only, hash-chained audit log.

Every event stores the SHA-256 of the previous event, so deleting or editing a past row breaks the
chain and `verify_chain` reports where. This detects tampering; it does not prevent someone with
database access from rewriting the whole chain (see SECURITY.md for the off-host anchoring plan).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aurix.db import AuditEvent

GENESIS = "0" * 64
_REDACT_KEYS = {"password", "token", "api_key", "secret", "authorization", "key"}
_lock = asyncio.Lock()


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("[redacted]" if k.lower() in _REDACT_KEYS else redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _digest(seq: int, at: datetime, actor: str, action: str, target: str | None, detail: Any, prev: str) -> str:
    if at.tzinfo is None:  # SQLite returns naive datetimes; they were written as UTC
        at = at.replace(tzinfo=UTC)
    payload = json.dumps(
        [seq, at.astimezone(UTC).isoformat(), actor, action, target, detail, prev],
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


async def record(
    session: AsyncSession, actor: str, action: str, target: str | None = None, detail: dict | None = None
) -> AuditEvent:
    """Append an event and commit it. Serialised in-process so sequence numbers never collide."""
    async with _lock:
        last = (await session.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1))).scalar()
        seq = (last.seq + 1) if last else 1
        prev = last.hash if last else GENESIS
        at = datetime.now(UTC).replace(microsecond=0)
        clean = redact(detail or {})
        ev = AuditEvent(
            seq=seq,
            at=at,
            actor=actor,
            action=action,
            target=target,
            detail=clean,
            prev_hash=prev,
            hash=_digest(seq, at, actor, action, target, clean, prev),
        )
        session.add(ev)
        await session.commit()
        return ev


async def verify_chain(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(AuditEvent).order_by(AuditEvent.seq))).scalars().all()
    prev, expected_seq = GENESIS, 1
    for ev in rows:
        if ev.seq != expected_seq:
            return {"ok": False, "broken_at": ev.seq, "reason": f"missing event before seq {ev.seq}"}
        if ev.prev_hash != prev:
            return {"ok": False, "broken_at": ev.seq, "reason": "previous-hash mismatch"}
        if _digest(ev.seq, ev.at, ev.actor, ev.action, ev.target, ev.detail, ev.prev_hash) != ev.hash:
            return {"ok": False, "broken_at": ev.seq, "reason": "event content was modified"}
        prev, expected_seq = ev.hash, ev.seq + 1
    count = (await session.execute(select(func.count()).select_from(AuditEvent))).scalar_one()
    return {"ok": True, "events": count, "head": prev}
