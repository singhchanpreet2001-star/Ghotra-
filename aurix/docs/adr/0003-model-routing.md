# ADR 0003 – Model routing by task complexity

**Status:** accepted (2026-12-11)

## Context
The specification asks for model selection based on task complexity within a €50–100/month budget.

## Decision
Three tiers, each a configurable model and effort level:

| Tier | Default model | Effort | Used for |
|---|---|---|---|
| fast | `claude-haiku-5-5` | low | greetings, confirmations, very short exchanges |
| standard | `claude-sonnet-5-5` | medium | default conversation and tool use |
| deep | `claude-opus-5-5` | high | research, analysis, planning, finance/tax, code, long inputs |

A transparent heuristic (length + keywords in Dutch/English) chooses the tier. The owner can force a tier per message, and the chosen tier, model and reason are shown with every reply. Server-side refusal fallbacks are enabled for the standard and deep models.

## Alternatives
- Always use the most capable model: simplest and highest quality, but ~2× the standard-tier cost; possible within budget at lower volume. Switch by setting `AURIX_DEFAULT_TIER=deep`.
- An LLM classifier for routing: adds a call per turn; revisit if the heuristic misroutes often.

## Consequences
Prompt caches are per model, so switching tiers within a conversation loses cache reuse for that turn. Measure in M2 (usage records hold cache statistics) and tune.
