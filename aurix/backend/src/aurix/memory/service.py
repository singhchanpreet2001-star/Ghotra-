"""Long-term memory.

Every memory item has a kind that says how much to trust it:

  fact        confirmed by the owner or a cited source
  preference  how the owner likes things done
  decision    a decision the owner made (with date, so it can be revisited)
  project     project state worth carrying between conversations
  assumption  inferred, not confirmed; shown to the model as such
  temporary   valid until `expires_at`, then ignored automatically

Items are never silently overwritten: a correction creates a new item and marks the old one
`outdated` (kept for history until the owner deletes it). Deletion is permanent.

Retrieval is hybrid: keyword matches plus, when the local embedding model is ready, semantic similarity
(so "wanneer is mama jarig" finds "mother's birthday is 14 March"). Without the model it is keyword-only.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from aurix.db import MemoryItem
from aurix.memory.embeddings import EmbeddingService, cosine

KINDS = ("fact", "preference", "decision", "project", "assumption", "temporary")
# Refuse obvious credentials: secrets belong in the secret store, never in memory.
_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:password|wachtwoord|passwd|pin)\s*[:=]"
    r"|\b(?:api[_ -]?key|token|secret)\s*[:=]\s*\S{8,}|\bBE\d{2}(?:\s?\d{4}){3}\b)",
    re.IGNORECASE,
)


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text))


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def is_live(item: MemoryItem, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    exp = _aware(item.expires_at)
    return item.status == "active" and (exp is None or exp > now)


class MemoryService:
    def __init__(
        self, session: AsyncSession, embeddings: EmbeddingService | None = None, min_similarity: float = 0.5
    ) -> None:
        self.s = session
        self.emb = embeddings
        self.min_similarity = min_similarity

    @property
    def semantic(self) -> bool:
        return bool(self.emb and self.emb.ready)

    async def _embed_item(self, item: MemoryItem) -> None:
        if self.semantic:
            vectors = await self.emb.embed([item.content], "passage")  # type: ignore[union-attr]
            if vectors:
                item.embedding, item.embedding_model = vectors[0], self.emb.model_name  # type: ignore[union-attr]

    async def backfill(self, batch: int = 32) -> int:
        """Embed every item that has no vector from the current model. Returns how many were embedded."""
        if not self.semantic:
            return 0
        model = self.emb.model_name  # type: ignore[union-attr]
        q = select(MemoryItem).where(or_(MemoryItem.embedding_model.is_(None), MemoryItem.embedding_model != model))
        items = list((await self.s.execute(q)).scalars().all())
        for i in range(0, len(items), batch):
            chunk = items[i : i + batch]
            vectors = await self.emb.embed([it.content for it in chunk], "passage")  # type: ignore[union-attr]
            if not vectors:
                break
            for it, v in zip(chunk, vectors, strict=True):
                it.embedding, it.embedding_model = v, model
            await self.s.commit()
        return len(items)

    async def add(
        self,
        kind: str,
        content: str,
        *,
        source: str = "owner",
        confidence: float = 1.0,
        tags: list[str] | None = None,
        expires_at: datetime | None = None,
    ) -> MemoryItem:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        if kind == "temporary" and expires_at is None:
            raise ValueError("temporary memories need expires_at")
        content = content.strip()
        if not content:
            raise ValueError("content is empty")
        if looks_secret(content):
            raise ValueError(
                "this looks like a credential or bank account number; AURIX does not store those in memory"
            )
        item = MemoryItem(
            kind=kind,
            content=content[:4000],
            source=source[:200],
            confidence=max(0.0, min(1.0, confidence)),
            tags=tags or [],
            expires_at=expires_at,
        )
        await self._embed_item(item)
        self.s.add(item)
        await self.s.commit()
        return item

    async def get(self, item_id: str) -> MemoryItem | None:
        return await self.s.get(MemoryItem, item_id)

    async def correct(self, item_id: str, new_content: str, *, source: str = "owner") -> MemoryItem:
        old = await self.get(item_id)
        if old is None:
            raise KeyError(item_id)
        new = MemoryItem(
            kind="fact" if old.kind == "assumption" and source == "owner" else old.kind,
            content=new_content.strip()[:4000],
            source=source,
            confidence=1.0,
            tags=list(old.tags or []),
            expires_at=old.expires_at,
            supersedes_id=old.id,
        )
        await self._embed_item(new)
        old.status = "outdated"
        self.s.add(new)
        await self.s.commit()
        return new

    async def mark_outdated(self, item_id: str) -> MemoryItem:
        item = await self.get(item_id)
        if item is None:
            raise KeyError(item_id)
        item.status = "outdated"
        await self.s.commit()
        return item

    async def delete(self, item_id: str) -> bool:
        res = await self.s.execute(delete(MemoryItem).where(MemoryItem.id == item_id))
        await self.s.commit()
        return (res.rowcount or 0) > 0

    async def list(
        self, *, include_outdated: bool = False, kind: str | None = None, limit: int = 200
    ) -> list[MemoryItem]:
        q = select(MemoryItem).order_by(MemoryItem.created_at.desc()).limit(limit)
        if not include_outdated:
            q = q.where(MemoryItem.status == "active")
        if kind:
            q = q.where(MemoryItem.kind == kind)
        items = (await self.s.execute(q)).scalars().all()
        return [i for i in items if include_outdated or is_live(i)]

    async def search(self, query: str, limit: int = 10) -> list[MemoryItem]:
        return [item for item, _ in await self.search_scored(query, limit)]

    async def search_scored(self, query: str, limit: int = 10) -> list[tuple[MemoryItem, float]]:
        """Hybrid search. Score = semantic similarity (0..1, when available) + 0.2 per matching keyword."""
        words = [w for w in re.findall(r"\w{3,}", query.lower())][:12]
        candidates: dict[str, MemoryItem] = {}
        if words:
            q = (
                select(MemoryItem)
                .where(MemoryItem.status == "active")
                .where(or_(*[MemoryItem.content.ilike(f"%{w}%") for w in words]))
            )
            candidates.update({i.id: i for i in (await self.s.execute(q)).scalars().all()})

        similarity: dict[str, float] = {}
        if self.semantic and query.strip():
            vectors = await self.emb.embed([query], "query")  # type: ignore[union-attr]
            if vectors:
                model = self.emb.model_name  # type: ignore[union-attr]
                q = select(MemoryItem).where(MemoryItem.status == "active", MemoryItem.embedding_model == model)
                for item in (await self.s.execute(q)).scalars().all():
                    sim = cosine(vectors[0], item.embedding or [])
                    if sim >= self.min_similarity:
                        similarity[item.id] = sim
                        candidates[item.id] = item

        def score(i: MemoryItem) -> float:
            text = i.content.lower()
            return similarity.get(i.id, 0.0) + 0.2 * sum(1 for w in words if w in text) + 0.05 * i.confidence

        live = [i for i in candidates.values() if is_live(i)]
        return sorted(((i, round(score(i), 4)) for i in live), key=lambda x: x[1], reverse=True)[:limit]

    async def context_block(self, query: str, limit: int = 12) -> str:
        """Memories relevant to `query` plus all preferences, formatted for the system prompt."""
        prefs = await self.list(kind="preference", limit=20)
        hits = await self.search(query, limit=limit)
        seen: set[str] = set()
        lines: list[str] = []
        for item in [*prefs, *hits]:
            if item.id in seen:
                continue
            seen.add(item.id)
            label = item.kind.upper()
            if item.kind == "assumption":
                label += f" (unconfirmed, confidence {item.confidence:.0%})"
            if item.expires_at:
                label += f" (valid until {_aware(item.expires_at):%Y-%m-%d %H:%M} UTC)"
            lines.append(f"- [{label}] {item.content} (id {item.id}, added {item.created_at:%Y-%m-%d})")
        return "\n".join(lines)


def to_dict(item: MemoryItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "kind": item.kind,
        "content": item.content,
        "status": item.status,
        "live": is_live(item),
        "source": item.source,
        "confidence": item.confidence,
        "tags": item.tags,
        "expires_at": _aware(item.expires_at),
        "supersedes_id": item.supersedes_id,
        "created_at": _aware(item.created_at),
        "updated_at": _aware(item.updated_at),
    }
