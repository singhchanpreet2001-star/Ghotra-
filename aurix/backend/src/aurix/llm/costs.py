"""Token cost accounting and the monthly budget guard.

Prices are USD per million tokens (Anthropic list prices, checked 2026-11). Cache writes are billed at
1.25x input and cache reads at the listed cache-read price. Update PRICES when prices change; an
unknown model is costed at the most expensive known rate so the budget guard errs on the safe side.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aurix.db import UsageRecord
from aurix.llm.base import Usage

# model: (input, output, cache_read)
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-fable-5-2": (8.00, 40.00, 0.20),
}
_WORST = (8.00, 40.00, 0.80)
# Server tools: web search is USD 10 per 1,000 searches; web fetch has no fee beyond the tokens it adds.
WEB_SEARCH_USD = 0.01


def cost_usd(model: str, usage: Usage) -> float:
    inp, out, cread = PRICES.get(model, _WORST)
    return (
        usage.input_tokens * inp
        + usage.cache_write_tokens * inp * 1.25
        + usage.cache_read_tokens * cread
        + usage.output_tokens * out
    ) / 1_000_000 + usage.web_search_requests * WEB_SEARCH_USD


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def spent_this_month_usd(session: AsyncSession) -> float:
    q = select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(UsageRecord.at >= month_start())
    return float((await session.execute(q)).scalar_one())


async def conversation_cost_usd(session: AsyncSession, conversation_id: str) -> float:
    q = select(func.coalesce(func.sum(UsageRecord.cost_usd), 0.0)).where(UsageRecord.conversation_id == conversation_id)
    return float((await session.execute(q)).scalar_one())


async def record_usage(
    session: AsyncSession, provider: str, model: str, usage: Usage, conversation_id: str | None
) -> UsageRecord:
    rec = UsageRecord(
        provider=provider,
        model=model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        web_search_requests=usage.web_search_requests,
        cost_usd=cost_usd(model, usage),
        conversation_id=conversation_id,
    )
    session.add(rec)
    await session.commit()
    return rec
