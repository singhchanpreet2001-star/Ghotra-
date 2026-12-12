"""Business profile, opportunities and follow-ups (M6, ADR 0011).

The profile is what makes AURIX the owner's right hand instead of a generic assistant: a short version goes into
every turn and every agent run. Opportunities are found by the "Kansen" agent (or in conversation) and kept with
their source, so the owner can act on them, dismiss them, or turn them into a follow-up. Follow-ups are open
work, kept until done, and shown in briefings.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select

from aurix.db import BusinessProfile, Database, FollowUp, Opportunity
from aurix.security import audit

# Profile fields, in the order shown in the console and in the turn context. (key, Dutch label, hint)
FIELDS: list[tuple[str, str, str]] = [
    ("company", "Bedrijf", "naam, rechtsvorm, sinds wanneer"),
    ("activity", "Wat we doen", "diensten en producten, bv. nationaal en internationaal wegtransport"),
    ("region", "Regio", "waar je werkt en rijdt"),
    ("customers", "Klanten", "soorten klanten, grootste klanten, sectoren"),
    ("assets", "Middelen", "vrachtwagens, trailers, chauffeurs, magazijn, software"),
    ("numbers", "Cijfers", "omzet, marge, aantal ritten: wat je wil delen"),
    ("goals", "Doelen", "wat wil je dit jaar en de komende 3 jaar bereiken"),
    ("challenges", "Uitdagingen", "wat loopt niet goed of kost te veel"),
    ("look_for", "Kansen die ik zoek", "bv. aanbestedingen, subsidies, nieuwe klanten, overnames"),
    ("avoid", "Niet interessant", "wat AURIX moet overslaan"),
    ("notes", "Overig", "alles wat AURIX verder moet weten"),
]
FIELD_KEYS = [k for k, _, _ in FIELDS]
MAX_FIELD = 1500
CONTEXT_CHARS = 1400

OPP_KINDS = ("tender", "subsidy", "customer", "partner", "price", "regulation", "news", "other")
OPP_STATUS = ("new", "interested", "dismissed", "done")


class BusinessError(ValueError):
    pass


def _date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError as e:
        raise BusinessError(f"date must be YYYY-MM-DD, got {value!r}") from e


def fingerprint(title: str, url: str | None) -> str:
    """Same opportunity found twice (same page, or same title) gets the same fingerprint."""
    key = (url or "").split("#")[0].rstrip("/").lower() or re.sub(r"\W+", " ", title.lower()).strip()
    return hashlib.sha256(key.encode()).hexdigest()


def opportunity_to_dict(o: Opportunity) -> dict[str, Any]:
    return {
        "id": o.id,
        "kind": o.kind,
        "title": o.title,
        "summary": o.summary,
        "why": o.why,
        "next_step": o.next_step,
        "source_url": o.source_url,
        "deadline": o.deadline,
        "value": o.value,
        "status": o.status,
        "found_by": o.found_by,
        "created_at": o.created_at.isoformat() if o.created_at else None,
    }


def followup_to_dict(f: FollowUp) -> dict[str, Any]:
    return {
        "id": f.id,
        "title": f.title,
        "detail": f.detail,
        "due": f.due,
        "owner_action": f.owner_action,
        "status": f.status,
        "source": f.source,
        "opportunity_id": f.opportunity_id,
        "created_at": f.created_at.isoformat() if f.created_at else None,
        "done_at": f.done_at.isoformat() if f.done_at else None,
    }


class BusinessService:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------ profile

    async def profile(self) -> dict[str, str]:
        async with self.db.sessionmaker() as s:
            row = await s.get(BusinessProfile, "owner")
            return {k: str((row.fields or {}).get(k, "")) for k in FIELD_KEYS} if row else dict.fromkeys(FIELD_KEYS, "")

    async def update_profile(self, changes: dict[str, str], actor: str = "owner") -> dict[str, str]:
        unknown = set(changes) - set(FIELD_KEYS)
        if unknown:
            raise BusinessError(f"unknown profile fields: {', '.join(sorted(unknown))}")
        async with self.db.sessionmaker() as s:
            row = await s.get(BusinessProfile, "owner")
            if row is None:
                row = BusinessProfile(id="owner", fields={})
                s.add(row)
            fields = dict(row.fields or {})
            for k, v in changes.items():
                fields[k] = str(v or "").strip()[:MAX_FIELD]
            row.fields, row.updated_by = fields, actor[:64]
            await audit.record(s, actor, "business.profile", "owner", {"fields": sorted(changes)})
            await s.commit()
        return await self.profile()

    async def context_text(self) -> str:
        """Short profile for the turn context; empty when nothing is filled in."""
        prof = await self.profile()
        lines = [f"  {label}: {' '.join(prof[k].split())}" for k, label, _ in FIELDS if prof.get(k)]
        text = "\n".join(lines)
        return text[:CONTEXT_CHARS] + (" …" if len(text) > CONTEXT_CHARS else "")

    # ------------------------------------------------------------ opportunities

    async def save_opportunity(
        self,
        title: str,
        kind: str = "other",
        summary: str = "",
        why: str = "",
        next_step: str = "",
        source_url: str | None = None,
        deadline: str | None = None,
        value: str | None = None,
        found_by: str = "aurix",
    ) -> tuple[Opportunity, bool]:
        """Returns (opportunity, created). A known one (same source or title) is updated, not duplicated, and
        keeps the owner's status."""
        title = title.strip()[:300]
        if not title:
            raise BusinessError("an opportunity needs a title")
        if kind not in OPP_KINDS:
            kind = "other"
        if source_url and not re.match(r"^https?://", source_url):
            raise BusinessError("source_url must be an http(s) link")
        fp = fingerprint(title, source_url)
        async with self.db.sessionmaker() as s:
            o = (await s.execute(select(Opportunity).where(Opportunity.fingerprint == fp))).scalars().first()
            created = o is None
            if o is None:
                o = Opportunity(fingerprint=fp, found_by=found_by[:64])
                s.add(o)
            o.kind, o.title = kind, title
            o.summary, o.why, o.next_step = summary[:4000], why[:2000], next_step[:2000]
            o.source_url = source_url[:2000] if source_url else o.source_url
            o.deadline = _date(deadline) or o.deadline
            o.value = (value or "")[:200] or o.value
            await s.commit()
            await s.refresh(o)
            return o, created

    async def opportunities(self, status: str | None = None, limit: int = 100) -> list[Opportunity]:
        async with self.db.sessionmaker() as s:
            # nearest deadline first, then the newest
            q = (
                select(Opportunity)
                .order_by(Opportunity.deadline.is_(None), Opportunity.deadline, Opportunity.created_at.desc())
                .limit(limit)
            )
            if status:
                q = q.where(Opportunity.status == status)
            return list((await s.execute(q)).scalars().all())

    async def set_opportunity_status(self, oid: str, status: str) -> Opportunity | None:
        if status not in OPP_STATUS:
            raise BusinessError(f"status must be one of {', '.join(OPP_STATUS)}")
        async with self.db.sessionmaker() as s:
            o = await s.get(Opportunity, oid)
            if o is None:
                return None
            o.status = status
            await s.commit()
            await s.refresh(o)
            return o

    # ------------------------------------------------------------ follow-ups

    async def add_followup(
        self,
        title: str,
        detail: str = "",
        due: str | None = None,
        owner_action: bool = True,
        source: str = "owner",
        opportunity_id: str | None = None,
    ) -> FollowUp:
        title = title.strip()[:300]
        if not title:
            raise BusinessError("a follow-up needs a title")
        async with self.db.sessionmaker() as s:
            f = FollowUp(
                title=title,
                detail=detail[:4000],
                due=_date(due),
                owner_action=owner_action,
                source=source[:64],
                opportunity_id=opportunity_id,
            )
            s.add(f)
            await s.commit()
            await s.refresh(f)
            return f

    async def followups(self, include_closed: bool = False, limit: int = 200) -> list[FollowUp]:
        async with self.db.sessionmaker() as s:
            q = select(FollowUp).order_by(FollowUp.due.is_(None), FollowUp.due, FollowUp.created_at).limit(limit)
            if not include_closed:
                q = q.where(FollowUp.status == "open")
            return list((await s.execute(q)).scalars().all())

    async def close_followup(self, fid: str, status: str = "done") -> FollowUp | None:
        if status not in ("open", "done", "dropped"):
            raise BusinessError("status must be open, done or dropped")
        async with self.db.sessionmaker() as s:
            f = await s.get(FollowUp, fid)
            if f is None:
                return None
            f.status = status
            f.done_at = datetime.now(UTC) if status != "open" else None
            await s.commit()
            await s.refresh(f)
            return f

    async def counts(self) -> dict[str, int]:
        """For the console's badge: new opportunities, follow-ups due today or overdue, profile fields filled."""
        today = date.today().isoformat()
        opps = await self.opportunities("new", limit=500)
        due = [f for f in await self.followups() if f.due and f.due <= today]
        prof = await self.profile()
        return {
            "opportunities_new": len(opps),
            "followups_due": len(due),
            "profile_filled": sum(1 for v in prof.values() if v),
        }

    async def followups_text(self, limit: int = 6) -> str:
        """Open follow-ups for the turn context (overdue first)."""
        today = date.today().isoformat()
        items = (await self.followups())[:limit]
        out = []
        for f in items:
            due = ""
            if f.due:
                due = f" (OVERDUE, was {f.due})" if f.due < today else f" (due {f.due})"
            who = "owner" if f.owner_action else "AURIX"
            out.append(f"  - [{f.id}] {f.title}{due} — {who}")
        return "\n".join(out)
