# Changelog

All notable changes to AURIX. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [0.1.1] – 2026-12-11

### Fixed
- Chat returned HTTP 500 on Windows: no time zone database. `tzdata` is now a dependency, with a UTC fallback.
- `.env` saved by Notepad with a byte-order mark is read correctly; the configured token hash tolerates copy-paste spaces and line breaks.

### Added
- `python -m aurix.security.auth check`: checks `.env`, the API key and the owner token without showing secrets.
- `python -m aurix.security.auth new-token --save`: writes the hash into `.env` itself.
- Unexpected server errors return a readable message instead of a bare 500.
- Dutch step-by-step Windows installation guide (`docs/INSTALLATIE-WINDOWS.md`).

## [0.1.0] – 2026-12-11 — Milestone M1: Core foundation

### Added
- Architecture, roadmap, security model, cost model, environment assessment, open questions, coding standards and ADRs 0001–0004.
- AURIX Core (Python/FastAPI): orchestrator with tool loop, parallel tool calls, approval pause/resume, cancel, iteration bound.
- Permission levels 1/2/3 with approval workflow; Level 3 requires a typed authorization phrase.
- Hash-chained audit log with tamper detection and secret redaction.
- Anthropic Claude adapter (official SDK): adaptive thinking, per-tier effort, prompt caching, server-side refusal fallbacks, typed error translation.
- Model router (fast/standard/deep) and monthly budget guard with per-call cost accounting.
- Language detection for Dutch, English and Punjabi (Gurmukhi, Shahmukhi, Romanized).
- Typed long-term memory with correction history, expiry, deletion and credential guard.
- Tools: `calculate`, `current_time`, `memory_search`, `memory_save`, `memory_forget` (L2), `workspace_list`, `workspace_read`, `workspace_write` (L2).
- Console (React/TypeScript): conversation with inline approvals, approvals, memory browser, audit log, system status.
- Docker Compose stack (PostgreSQL with pgvector + Core), `.env.example`.
- 54 automated tests.
