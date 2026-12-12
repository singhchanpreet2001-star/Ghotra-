# AURIX — Personal AI Operating System

AURIX is a modular personal AI system: one orchestrator that talks with you in **Dutch, English and Punjabi**, uses tools, remembers what matters, and **never takes a consequential action without your approval**.

This directory is self-contained. The rest of the repository (Ghotra Transport TMS) is untouched.

![The AURIX home screen: the core in the middle, panels around it, chat bar below](docs/screenshots/home-0.8.png)

## What works today (v0.12.0, milestones M1–M4, M5 parts 1–2)

| Capability | State |
|---|---|
| Conversation with Claude, model tier chosen per message (fast/standard/deep) and shown to you | built (needs your API key to run live) |
| Dutch / English / Punjabi (Gurmukhi + Romanized) detection; replies in your language and script | built |
| Tools: calculator, clock, memory search/save/forget, workspace files | built |
| Permission levels: L1 autonomous, L2 confirmation, L3 typed authorization; cancel a paused task | built |
| Long-term memory: facts vs assumptions vs temporary, corrections, expiry, deletion | built |
| Hash-chained audit log of every action, visible in the console | built |
| Monthly budget guard and per-call cost tracking | built |
| Console: conversation, approvals, memory, audit, system | built |
| Live (streamed) answers | built |
| Web search and page reading with a source list per answer; scholarly search (OpenAlex, arXiv) | built (first live check on your laptop) |
| Document upload (PDF, Word, Excel, text) and research reports with sources | built |
| Memory search by meaning (Dutch/English/Punjabi, local model) and automatic backups | built |
| Voice: "AURIX, …" hands-free or push-to-talk; understands Dutch, English, Punjabi; speaks Dutch and English (local) | works (owner's laptop, 0.4.0) |
| Voice: interrupt with "AURIX"/"stop" or ■ Stop; replies stay in the spoken language; own vocabulary | works (0.5.0) |
| Living AURIX core: animated sphere that shows what AURIX is doing | works (0.5.0) |
| Reminders ("AURIX, herinner me morgen om 9 uur…"), once or repeating; spoken aloud + notification | built (0.6.0) |
| Scheduled AI tasks (e.g. a weekday morning briefing), approved once; results as notifications | built (0.6.0) |
| Notification center: Planning page, badge, chime, desktop notifications | built (0.6.0) |
| Console 0.7: core always in view (also while chatting), "speaks" the reply as it is written, listens while you type; messages from the bottom; glass design, floating composer; Dutch labels | built (0.7.0) |
| Home screen: the core in the middle with a small chat bar, panels for time, weather, system, planning, agents & tasks and updates; other pages as pop-ups; weather map of Belgium that zooms in from a city to the towns around it; `weather` tool (Open-Meteo) | built (0.8.0) |
| Agents: 🔎 Onderzoeker, 🗂 Persoonlijke assistent, ✅ Controleur — own tools and budget per run, live progress, stop, approvals; also from chat or as a scheduled task | built (0.9.0) |
| Page monitors: notified when a web page changes or a word appears (no AI cost) | built (0.9.0) |
| Webhooks: other systems trigger AURIX (notify, AURIX handles it, or an agent), secret per hook | built (0.10.0) |
| MCP servers as extra tool sources, each tool with its own permission level | built (0.10.0) |
| Conversation summaries saved in memory automatically | built (0.10.0) |
| Encrypted off-site backups (OneDrive/Google Drive folder) with an automatic test restore; health panel | built (0.11.0) |
| Remote access from the phone via Tailscale (documented) | documented (0.11.0) |
| Phone app (PWA) with push notifications; sign-in per device; passkeys, also as second factor for Level 3 | built (0.12.0) |
| Punjabi speech output, finance, smart home, code sandbox | **not built yet** — see [ROADMAP.md](ROADMAP.md) |

## Quick start (development, no Docker)

Windows, stap voor stap in het Nederlands: [docs/INSTALLATIE-WINDOWS.md](docs/INSTALLATIE-WINDOWS.md).

```bash
cd aurix/backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m aurix.security.auth new-token                # prints a token + the hash for .env
cp ../.env.example .env                                # fill in AURIX_OWNER_TOKEN_SHA256 and ANTHROPIC_API_KEY
aurix-server                                           # Core on http://127.0.0.1:8400 (SQLite in ./data)

# second terminal
cd aurix/frontend
npm ci && npm run dev                                  # console on http://localhost:5173
```

Open the console and unlock it with the token.

## Run the full stack (Docker)

```bash
cd aurix
cp .env.example .env        # fill in token hash, API key, POSTGRES_PASSWORD
docker compose up -d --build
```

Console and API: http://127.0.0.1:8400. PostgreSQL is not exposed outside the Docker network.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — system design, subsystems, data model, deployment
- [ROADMAP.md](ROADMAP.md) — milestones M1–M8 and what is done
- [SECURITY.md](SECURITY.md) — threat model, permission levels, privacy
- [TESTING.md](TESTING.md) — how to test, coverage, verification log
- [CHANGELOG.md](CHANGELOG.md)
- [docs/COSTS.md](docs/COSTS.md) — monthly cost estimate (≈ €40–75)
- [docs/OPEN_QUESTIONS.md](docs/OPEN_QUESTIONS.md) — decisions that need the owner
- [docs/ENVIRONMENT_ASSESSMENT.md](docs/ENVIRONMENT_ASSESSMENT.md)
- [docs/CODING_STANDARDS.md](docs/CODING_STANDARDS.md), [docs/adr/](docs/adr/)

## API overview

All `/api/*` routes need `Authorization: Bearer <owner token>`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | liveness (public) |
| GET | `/api/status` | models, budget, audit chain, subsystem states |
| POST | `/api/chat` | `{message, conversation_id?, tier?}` → reply, steps, approvals, route |
| GET | `/api/conversations`, `/api/conversations/{id}` | history |
| POST | `/api/conversations/{id}/cancel` | cancel a paused task |
| GET/POST | `/api/approvals`, `/api/approvals/{id}/decision` | `{approve, confirmation?, note?}` |
| GET/POST/DELETE | `/api/memory`, `/api/memory/{id}/correct`, `/api/memory/{id}/outdated` | memory management |
| GET | `/api/audit` | audit events + chain verification |
| GET | `/api/tools` | tools and their permission levels |
