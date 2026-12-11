# AURIX Roadmap

Each milestone ends with an integrated, tested system and updated docs. Nothing is marked done until it has been run end to end.

## M0 – Architecture & foundation ✅ (2026-12-11)
Specification analysis, environment assessment, architecture, technology choices, cost model, security model, repository structure, coding standards.

## M1 – Core foundation ✅ code complete; ⏳ needs live API verification
**Goal:** one honest, secure conversation loop you can actually use.
- [x] FastAPI Core with owner-token auth
- [x] Orchestrator with tool loop, parallel tool calls, bounded iterations
- [x] Permission levels 1/2/3 with approval workflow, decline-with-note, cancel
- [x] Hash-chained audit log with tamper detection and secret redaction
- [x] Model router (fast/standard/deep), visible to the owner, overridable
- [x] Monthly budget guard with per-call cost accounting
- [x] Dutch/English/Punjabi (Gurmukhi + Romanized) language detection and reply instruction
- [x] Typed long-term memory (facts vs assumptions vs temporary), correction, expiry, deletion, credential guard
- [x] Tools: calculator, clock, memory (search/save/forget), sandboxed workspace files
- [x] Console: conversation, inline approvals, approvals, memory browser, audit, system status
- [x] PostgreSQL and SQLite both tested; Docker Compose stack
- [ ] **Run with a real Anthropic API key** (needs the owner's key) and record results in TESTING.md
- [ ] Docker image build verified (blocked here by registry rate limits; verify on the laptop)

## M2 – World intelligence & semantic memory
- Streaming responses to the console (server-sent events)
- Web search/fetch via Anthropic server tools with citation capture; source list per answer
- Science search tools: arXiv, Semantic Scholar, OpenAlex, Crossref
- Research report generator (plan → search → read → compare → report with sources) saved to workspace
- Document ingestion (PDF, DOCX, XLSX) into the workspace with untrusted-content handling
- pgvector embeddings with a local multilingual embedding model; hybrid retrieval
- Conversation summaries into project memory
- Alembic migrations; nightly backup script
- **Exit test:** the "home energy management" research example produces a cited report.

## M3 – Voice
- Voice node: Silero VAD, openWakeWord with a custom-trained "AURIX" model, push-to-talk fallback
- Local speech-to-text with faster-whisper (model size chosen after laptop benchmark)
- Text-to-speech: Piper voices for Dutch and English; Punjabi option chosen by evaluation
- Barge-in (interrupt speech), microphone status and voice activity visualisation in the console
- **Exit test:** wake word false-accept rate measured over 24 h of background audio; end-to-end latency measured.

## M4 – Agents, tasks & automation
- Long-running task records: objective, permission envelope, budget, progress log, cancel
- Agent runtime + Research, Personal Assistant and QA agents
- Scheduler (reminders, recurring reports, monitors), webhooks, notification center
- MCP client so external MCP servers can be added as tool sources (each tool assigned a level)

## M5 – Always-on & mobile
- Migration to an always-on machine; VPN remote access; health dashboard
- Installable PWA for the phone with push notifications for approvals
- Passkey (WebAuthn) login and per-device sessions; second factor for Level 3
- Encrypted off-site backups with a tested restore

## M6 – Finance, business & home
- Financial agent: statement import, cash-flow, forecasts, scenarios; Belgian tax research with citations
- Read-only connector to Ghotra TMS (orders, invoices) for business analysis
- Home Assistant integration with per-entity permission levels

## M7 – Software factory & science lab
- Sandbox runner (Docker, no network, resource limits)
- Software engineering agent: scaffold → implement → test → fix → report
- Science agent: numerical tools, simulations, patent and literature research

## M8 – Computer intelligence
- Playwright browser automation in an isolated profile
- Approved desktop application control on Windows; screenshot understanding

## Continuous
Security reviews per milestone, dependency updates, cost reviews against the €50–100/month budget, model updates as new Claude models ship.
