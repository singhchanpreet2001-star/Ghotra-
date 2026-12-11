# Changelog

All notable changes to AURIX. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [0.3.0] – 2026-12-11 — Milestone M2, part 2: semantic memory and backups

### Added
- Semantic memory search: a local multilingual embedding model (`minishlab/potion-multilingual-128M`, via `fastembed`) finds memories by meaning across Dutch, English and Punjabi (Gurmukhi and Romanized). Hybrid ranking with keywords; keyword-only fallback while the model loads or when it is not installed. Optional install: `pip install -e ".[semantic]"`. See ADR 0005.
- Existing memories are indexed automatically when the model is ready; memories saved or corrected later are indexed immediately.
- Automatic backups: a zip with a consistent database snapshot (or `pg_dump` for PostgreSQL) and all workspace files, every 24 hours, newest 7 kept. `GET/POST /api/backups`, a Backups card with "Back up now" on the System page, `backup.created`/`backup.failed` audit events.
- `python -m aurix.backup list|create|restore <file> --yes`; restore first saves the current state.
- Status page shows the memory mode (semantic or keyword) and the last backup.
- Settings: `AURIX_SEMANTIC_MEMORY`, `AURIX_EMBEDDING_MODEL`, `AURIX_EMBEDDING_CACHE_DIR`, `AURIX_MEMORY_MIN_SIMILARITY`, `AURIX_BACKUP_ENABLED`, `AURIX_BACKUP_DIR`, `AURIX_BACKUP_INTERVAL_HOURS`, `AURIX_BACKUP_KEEP`.

### Changed
- Database upgrade at startup adds `memory_items.embedding` and `memory_items.embedding_model`.

## [0.2.0] – 2026-12-11 — Milestone M2, part 1: world intelligence

### Added
- Live answers: `POST /api/chat/stream` and `POST /api/approvals/{id}/decision/stream` (server-sent events: text, web activity, tool steps, final result). The console shows text as it is written and what AURIX is doing.
- Web search and web fetch through Anthropic's server tools (`web_search_20260318`, `web_fetch_20260318`, dynamic filtering), localised to Belgium. Long searches that pause are resumed automatically in the same container. Each answer lists its sources (cited first, then pages consulted); links are http/https only.
- Web search cost accounting (USD 0.01 per search) in the monthly budget; `web.used` audit events.
- `science_search` (L1): OpenAlex and arXiv, with authors, year, venue, citation count and abstract; preprints labelled as not peer reviewed.
- `report_save` (L1): Markdown reports with a sources section in `workspace/reports`; never overwrites.
- Document upload (`POST /api/documents`, 📎 in the console): PDF, Word, Excel and text files into `workspace/documents`; `workspace_read` extracts their text and marks it as untrusted.
- Research guidance in the system prompt (search for current facts, weigh sources, cite).
- Settings: `AURIX_WEB_TOOLS_ENABLED`, `AURIX_WEB_MAX_SEARCHES_PER_CALL`, `AURIX_WEB_MAX_FETCHES_PER_CALL`, `AURIX_WEB_FETCH_MAX_TOKENS`, `AURIX_WEB_SEARCH_COUNTRY`, `AURIX_SCIENCE_SEARCH_ENABLED`, `AURIX_OPENALEX_MAILTO`, `AURIX_MAX_UPLOAD_MB`.
- Additive database upgrade at startup: missing columns are added (`usage_records.web_search_requests`); existing data is kept.

### Changed
- Language detection knows more common Dutch and English words (e.g. "Hoeveel is twee plus twee?" is now Dutch).
- New dependencies: httpx, python-multipart, pypdf, python-docx, openpyxl.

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
