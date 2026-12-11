# ADR 0002 – Internal transcript format

**Status:** accepted (2026-12-11)

## Context
The orchestrator needs one internal representation of conversations that supports text, tool calls, tool results, documents and model reasoning blocks.

## Decision
Use the Anthropic Messages content-block format as the internal format, stored **verbatim and append-only**. Per-turn context (time, language, recalled memories) is appended as a mid-conversation `system` message instead of editing the top-level system prompt.

## Consequences
- History can be replayed to Claude unchanged, which keeps thinking blocks valid and maximises prompt-cache hits (lower cost).
- Other providers need an adapter that translates blocks at the boundary.
- History cannot be edited in place; corrections and summaries are new entries (M2 summaries start new context windows rather than rewriting old turns).
