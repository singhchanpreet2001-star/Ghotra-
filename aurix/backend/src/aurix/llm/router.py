"""Model routing by task complexity (ADR 0003).

Three tiers, each mapped to a configurable model:

  fast      short, simple exchanges (greetings, quick lookups, confirmations)
  standard  default for conversation, tool use and everyday analysis
  deep      long or demanding work: research plans, architecture, financial/tax analysis, code

The owner can force a tier per message. The heuristic is intentionally simple and transparent; the
chosen tier and the reason are returned to the UI so routing is never hidden.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from aurix.config import Settings

TIERS = ("fast", "standard", "deep")
EFFORT = {"fast": "low", "standard": "medium", "deep": "high"}

_DEEP = re.compile(
    r"\b(research|analy[sz]e|analyse|architect\w*|design|strategy|strategie|plan|compare|vergelijk|"
    r"onderzoek|belasting|tax|invest\w*|forecast|prognose|prove|proof|debug|refactor|implement|"
    r"business ?plan|report|rapport|simulat\w*|optimi[sz]e)\b",
    re.IGNORECASE,
)
_FAST = re.compile(
    r"^\s*(hi|hello|hey|hallo|goedemorgen|goedenavond|thanks|thank you|bedankt|dank je|ok(ay)?|yes|no|ja|nee|"
    r"sat sri akal|shukriya|ਸਤ ਸ੍ਰੀ ਅਕਾਲ)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Route:
    tier: str
    model: str
    effort: str
    reason: str


def choose_route(text: str, settings: Settings, forced_tier: str | None = None) -> Route:
    models = {"fast": settings.model_fast, "standard": settings.model_standard, "deep": settings.model_deep}
    if forced_tier in TIERS:
        return Route(forced_tier, models[forced_tier], EFFORT[forced_tier], "chosen by owner")
    words = len(text.split())
    if words > 250 or (_DEEP.search(text) and words > 6):
        return Route("deep", models["deep"], EFFORT["deep"], "long or analytical request")
    if words <= 6 and _FAST.search(text):
        return Route("fast", models["fast"], EFFORT["fast"], "short conversational message")
    tier = settings.default_tier if settings.default_tier in TIERS else "standard"
    return Route(tier, models[tier], EFFORT[tier], "default tier")


def voice_tier(text: str, settings: Settings) -> str | None:
    """Tier for a spoken question: `voice_tier` (fast by default, so AURIX answers quickly), unless the
    question is clearly heavy; then the normal routing decides. None = normal routing."""
    tier = settings.voice_tier if settings.voice_tier in TIERS else None
    if tier and choose_route(text, settings).tier == "deep":
        return None
    return tier
