# AURIX Roadmap

Each milestone ends with an integrated, tested system and updated docs. Nothing is marked done until it has been run end to end.

## North star (owner, 2026-12-12)
> "Ik wil echt een assistent die alles voor mij kan doen: opzoeken, zelf opportuniteiten zoeken, mijn business
> helpen. Echt een right hand, niet gewoon een random systeem."

Every milestone is judged against this: AURIX should know the owner's business and goals, take initiative
(find opportunities, follow up, prepare decisions) and carry work through to the end, while the owner keeps the
final say on money, messages to others and anything irreversible (approval levels stay). Concretely this pulls
forward, in M6: a **business profile** in memory (company, customers, fleet, goals, constraints) that every agent
uses; a **proactive "kansen" agent** that scans on a schedule (tenders, subsidies, new customers, prices, news in
the sector) and brings back a short list with sources and a suggested next step; a **daily/weekly briefing**
(what changed, what needs a decision, what AURIX did); and a **follow-up loop** so started work is tracked until it
is done.

## M0 – Architecture & foundation ✅ (2026-12-11)
Specification analysis, environment assessment, architecture, technology choices, cost model, security model, repository structure, coding standards.

## M1 – Core foundation ✅ (live on the owner's laptop 2026-12-11)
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
- [x] Run with a real Anthropic API key on the owner's Windows laptop
- [ ] Docker image build verified (blocked here by registry rate limits; verify on the laptop)

## M2 – World intelligence & semantic memory
Part 1 ✅ (0.2.0, 2026-12-11, verified with a scripted model; first live run on the laptop pending):
- [x] Streaming responses to the console (server-sent events), including resumed turns after an approval
- [x] Web search/fetch via Anthropic server tools (dynamic filtering) with citation capture; source list per answer; `pause_turn` resumed in the same container; searches costed at USD 0.01
- [x] Science search tool: OpenAlex + arXiv (Semantic Scholar and Crossref not added: OpenAlex covers Crossref's DOI metadata; Semantic Scholar needs an API key for reliable rates)
- [x] `report_save`: research reports with a sources section, saved to `workspace/reports`, never overwriting
- [x] Document upload (PDF, DOCX, XLSX, text) into `workspace/documents`, read as untrusted content
- [x] Additive schema upgrade at startup (adds new columns to an existing database)

Part 2 ✅ (0.3.0, 2026-12-11, verified here with the real embedding model):
- [x] Semantic memory: local multilingual embedding model (potion-multilingual-128M via fastembed), hybrid keyword + meaning ranking, keyword fallback, automatic re-indexing (ADR 0005). Vectors in JSON instead of pgvector: enough at personal scale.
- [x] Automatic backups (database + workspace, every 24 h, newest 7 kept), "Back up now" in the console, restore command with a safety backup first
- [x] Schema upgrades: the additive upgrader covers every change so far. Alembic will be introduced with the first change it cannot handle (rename, type change).
- Moved to M4: automatic conversation summaries into project memory (fits the agents/task work; costs a model call per summary).
- **Exit test:** the "home energy management" research example produces a cited report.

## M3 – Voice
Part 1 ✅ (0.4.0, 2026-12-12; verified here with real models on generated speech, first live test on the laptop pending). Design: ADR 0006.
- [x] Hands-free: Silero VAD + local Whisper; wake word "AURIX" detected in the transcript (fuzzy, nl/en/pa); beep on bare "AURIX"; follow-up window
- [x] Local speech-to-text: faster-whisper `small`; Punjabi re-transcribed with a Punjabi-trained Whisper model
- [x] Text-to-speech: Piper voices nl_BE (Nathalie) and en_GB (Alba); spoken notices for approvals, long answers and errors
- [x] Console: push-to-talk 🎤, "read replies aloud" 🔊, hands-free switch and live status on the System page

Part 2 ✅ (0.5.0, 2026-12-12; after the owner's first live test: "does not always understand well enough", "must not repeat in English", "interrupting").
- [x] Better Dutch recognition: beam search (word errors 41% → 34% on generated Dutch, +14% time), wake word re-check, preferred language (`AURIX_VOICE_LANGUAGE`), own names and words (`AURIX_STT_VOCABULARY`)
- [x] Voice replies in the spoken language only, short and speakable (no repetition or translation into another language)
- [x] Barge-in: say "AURIX" or "stop" (also "wacht", "stil", "ਬੱਸ") while AURIX speaks; ■ Stop button in the console; adjustable voice volume
- [x] Living AURIX core in the console: animated neural sphere with a beating heart that shows idle / listening / heard "AURIX" / thinking / speaking and moves with the voice
- [x] Faster voice: large-v3-turbo in one pass, answers spoken sentence by sentence while they are written, fast model for spoken questions (0.13.0)
- [ ] Punjabi voice output (owner decision, OPEN_QUESTIONS #4)
- [ ] Custom openWakeWord model, only if transcription-based wake detection proves too CPU-hungry or unreliable
- **Exit test:** wake word false-accept rate measured over 24 h of background audio; end-to-end latency measured.

## M4 – Agents, tasks & automation
✅ Complete (0.6.0–0.10.0, 2026-12-12). Design: ADR 0007, 0008, 0009.
- [x] Reminders by voice, chat or console: once or repeating (hourly, daily, weekdays, weekly, monthly), spoken aloud and shown as notifications; missed runs reported
- [x] Scheduled AI tasks (approved once, Level 2): each run is a normal turn with the same tools and approvals; result, cost and approval requests as notifications
- [x] Notification center: Planning page with badge, chime and desktop notifications
- [x] Home screen / command center (0.8.0): panels for time, weather, system, planning, tasks and updates around the core, chat bar, pages as pop-ups, weather map of Belgium (Open-Meteo, `weather` tool)
- [x] Part 2 (0.9.0): agents Onderzoeker / Persoonlijke assistent / Controleur with own tool sets, per-run budget, live progress, stop, approvals; agents from chat and for scheduled tasks; page monitors (ADR 0008)
- [x] Part 3 (0.10.0): webhooks (notify / AURIX / agent, secret per hook), MCP client (external tool servers, each tool a level), conversation summaries into memory (ADR 0009). **M4 complete.**

Original scope:
- Long-running task records: objective, permission envelope, budget, progress log, cancel
- Agent runtime + Research, Personal Assistant and QA agents
- Scheduler (reminders, recurring reports, monitors), webhooks, notification center
- MCP client so external MCP servers can be added as tool sources (each tool assigned a level)

## M5 – Always-on & mobile
Owner's choices (2026-12-12): always-on machine decided later; remote access via Tailscale; off-site backups in a OneDrive/Google Drive folder.
- [x] Encrypted off-site backups with an automatic test restore after every copy (0.11.0)
- [x] Health panel: disk space, backup and off-site freshness, uptime (0.11.0)
- [x] Remote access via Tailscale documented (`tailscale serve`: HTTPS, nothing opened on the router) (0.11.0)
- [x] Installable PWA for the phone with push notifications for approvals (0.12.0)
- [x] Passkey (WebAuthn) login and per-device sessions; passkey as second factor for Level 3 (0.12.0)
- [ ] Migration to the always-on machine (once chosen)

## M6 – Right hand for the business, finance & home
- [x] Business profile ("Mijn bedrijf"), used in every turn and agent, kept current by AURIX (0.14.0)
- [x] Opportunity agent ("Kansenzoeker"): scheduled scans for tenders, subsidies, customers, prices and rules; list with sources + next step (0.14.0)
- [x] Daily briefing agent and a follow-up list of open work (0.14.0)
- [x] Mail: read, search, reply drafts in Gmail (never sends); Mailassistent agent (0.15.0)
- [x] Read-only TMS totals (no personal data) in briefing, Kansenzoeker and conversations (0.15.0)
- [ ] Calendar (Google Calendar): appointments in the briefing, propose times
- Financial agent: statement import, cash-flow, forecasts, scenarios; Belgian tax research with citations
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
