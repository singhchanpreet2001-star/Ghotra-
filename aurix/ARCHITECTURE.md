# AURIX Architecture

Status legend: **[built]** exists and is tested · **[next]** designed, scheduled in ROADMAP.md · **[later]** designed at outline level.

## 1. Principles

1. **One orchestrator, many replaceable capabilities.** Everything the model can do is a *tool* with a typed schema and a declared permission level. Subsystems plug in by registering tools or agents; they never call each other directly.
2. **Permissions belong to the tool, not the request.** A model can ask for anything; the orchestrator decides what runs. Level 2/3 actions physically cannot execute without an owner decision.
3. **Local first for always-on sensing.** The microphone, wake word and voice activity detection run on the owner's hardware. Nothing is streamed to a cloud provider until a wake event or explicit action.
4. **Honest state.** The UI and API report what is built and what is not. No placeholder buttons.
5. **Portable deployment.** Same containers on the Windows development laptop (Docker Desktop / WSL2) and on a later always-on server.
6. **Cost is a first-class signal.** Every model call is metered; a monthly budget guard refuses calls before the cap is passed.

## 2. System overview

```mermaid
flowchart TB
  subgraph Interfaces
    UI[Console - React/TS<br/>built]
    PHONE[Phone - PWA + push<br/>next M5]
    VOICE[Voice - local, in Core<br/>M3]
  end

  subgraph Core[AURIX Core - Python/FastAPI]
    AUTH[Auth & sessions<br/>built: owner token]
    ORCH[Orchestrator / agent loop<br/>built]
    ROUTE[Model router<br/>built]
    LANG[Language detection nl/en/pa<br/>built]
    PERM[Permission engine L1/L2/L3<br/>built]
    REG[Tool registry<br/>built]
    AGENTS[Agent runtime<br/>M4]
    SCHED[Scheduler & workflows<br/>next M4]
  end

  subgraph Capabilities
    MEM[Memory<br/>built: keyword · M2: semantic]
    WORLD[World intelligence<br/>M2 part 1]
    FIN[Financial intelligence<br/>later M6]
    LAB[Science lab<br/>later M7]
    SWF[Software factory<br/>later M7]
    COMP[Computer intelligence<br/>later M8]
    HOME[Smart environment<br/>later M6]
    FILES[Workspace files<br/>built]
  end

  subgraph Infra
    PG[(PostgreSQL + pgvector)]
    AUDIT[(Hash-chained audit log<br/>built)]
    SANDBOX[Sandbox runner - Docker<br/>later M7]
    SECRETS[Secrets - env / OS keychain]
  end

  LLM[(Anthropic Claude API<br/>optional: local models)]

  UI --> AUTH
  PHONE --> AUTH
  VOICE -- WebSocket after wake word --> AUTH
  AUTH --> ORCH
  ORCH --> ROUTE --> LLM
  ORCH --> LANG
  ORCH --> PERM --> REG
  REG --> MEM & WORLD & FIN & LAB & SWF & COMP & HOME & FILES
  ORCH --> AGENTS
  SCHED --> ORCH
  ORCH --> AUDIT
  MEM --> PG
  SWF & LAB --> SANDBOX
```

## 3. AURIX Core

### 3.1 Turn lifecycle [built]

```mermaid
sequenceDiagram
  participant O as Owner
  participant C as Core
  participant M as Model
  participant T as Tool
  O->>C: message
  C->>C: detect language, route tier, budget check
  C->>C: append user msg + per-turn context (time, language, relevant memory)
  loop until no tool calls (max 12)
    C->>M: system + transcript + tools
    M-->>C: text / tool_use blocks
    alt Level 1 tool
      C->>T: execute
      T-->>C: result (audited)
    else Level 2/3 tool
      C->>C: store ApprovalRequest, pause turn
      C-->>O: approval card
      O->>C: approve / decline (+ phrase for L3)
      C->>T: execute only if approved (audited)
    end
  end
  C-->>O: reply, steps, route, notices
```

Key decisions:

* **Transcript format** is the Anthropic Messages content-block format, stored verbatim and append-only (`messages` table). This keeps thinking blocks valid and the prompt-cache prefix stable. Other providers translate at their adapter (ADR 0002).
* **Stable vs volatile context.** The system prompt and tool list never change between turns (cacheable). Time, language instruction and recalled memories are appended as a mid-conversation `system` message for that turn.
* **Parallel tool calls** in one model response are executed/approved individually but returned to the model together, in order, in one message.
* **Pausing** stores the already-computed Level-1 results in `conversations.pending_turn`; the loop resumes when the last pending approval is decided. A paused turn can be cancelled; nothing further runs.
* **Bounded autonomy.** `AURIX_MAX_TOOL_ITERATIONS` (default 12) caps tool rounds per turn. Long-running autonomous tasks (M4) get their own task record with objective, permissions, budget, log and cancel.

### 3.2 Model routing [built]

Three tiers map to configurable models (ADR 0003): `fast` (Claude Haiku 5.5, effort low), `standard` (Claude Sonnet 5.5, effort medium), `deep` (Claude Opus 5.5, effort high). A transparent heuristic picks the tier; the owner can force one per message. The chosen tier, model and reason are returned with every reply. Server-side refusal fallbacks are enabled on models that support them.

### 3.3 Language [built]

Deterministic detection for Dutch, English and Punjabi: Gurmukhi script is unambiguous; Shahmukhi is flagged with lower confidence; Latin text is scored with marker words including Romanized Punjabi. Short/ambiguous messages keep the conversation's previous language. The model is told the language *and script* to answer in. For speech (M3), Whisper's own language ID is combined with this.

### 3.4 Permission engine [built]

| Level | Meaning | Mechanism |
|---|---|---|
| 1 Autonomous | read, calculate, research, draft | runs immediately, audited |
| 2 Confirmation | write files, send messages, install, control devices | `ApprovalRequest`; owner approves/declines with optional note |
| 3 Explicit authorization | money, contracts, account changes, deleting important data | as L2, plus the owner must type `AUTHORIZE <tool>`; later also a fresh second factor (M5) |

A declined action is returned to the model as an error result with the owner's note, and the system prompt forbids working around it.

## 4. Capability subsystems

### Memory [built: M1 · next: M2]
Typed items: `fact`, `preference`, `decision`, `project`, `assumption` (with confidence), `temporary` (with expiry). Corrections create a new item and mark the old one `outdated`; deletion is permanent and owner-controlled. Obvious credentials and IBANs are refused. Retrieval (0.3.0): hybrid keyword + semantic ranking. A local multilingual embedding model (potion-multilingual-128M via fastembed) runs on the machine, so memory content never leaves it for indexing; vectors are stored as JSON and compared in Python (ADR 0005). Without the model, search is keyword-only and the status says so.

Backups (0.3.0): a scheduler in Core zips a consistent database snapshot (SQLite backup API, or `pg_dump`) plus the workspace every 24 h and keeps the newest 7; restore is a command-line action with a safety backup first.

### World intelligence [M2 part 1: built]
Web search and fetch run as Anthropic server tools (`web_search_20260318`, `web_fetch_20260318`): Anthropic executes them, with dynamic filtering of results before they reach the context, and returns the results and citations inside the response. AURIX declares them next to its own tools, stores the blocks verbatim in the transcript, resumes `pause_turn` responses in the same container, costs each search, and derives a per-message source list (cited sources first) for the console. Science search calls OpenAlex and arXiv directly (free, no key); its output is wrapped as untrusted input. Uploaded documents (PDF, DOCX, XLSX, text) live in `workspace/documents`; their text is extracted locally on read and wrapped as untrusted. `report_save` writes Markdown reports with a sources section to `workspace/reports` and never overwrites.

Streaming: the provider takes an optional event sink; with it, the Anthropic adapter uses the SDK's streaming API and forwards text deltas and server-tool activity. The API turns these into server-sent events (`/api/chat/stream`); the turn runs to completion even if the browser disconnects, so the transcript stays consistent.

### Voice intelligence [M3 part 1: built]
The listener runs inside Core (ADR 0006):

```
mic -> Silero VAD -> utterance -> faster-whisper large-v3-turbo, one pass (local; Punjabi -> Punjabi-trained Whisper)
    -> starts with "AURIX"? (fuzzy) -> command -> orchestrator (voice conversation, fast tier unless heavy)
    -> reply streamed sentence by sentence -> Piper (nl_BE / en_GB, local; Punjabi: text only for now) -> speaker
```
Speaking starts after the first sentence; the next sentence is synthesised while the current one plays (0.13.0,
ADR 0010). While AURIX thinks the microphone is ignored; while it speaks only "stop"/"AURIX" is listened for. Push-to-talk and "read aloud" in the console use the same
service through `/api/voice/transcribe` and `/api/voice/speak`. Audio never leaves the machine and is not stored;
only the recognised text enters the conversation (and from there, like any message, goes to the model provider).

### Agent network [M4 part 2, 0.9.0 — ADR 0008]
An agent = name + instructions + allowed tool subset + model tier + budget. Built: an agent run is its own conversation in the same orchestrator loop with an `AgentSpec` (instruction, tool allow-list, web on/off, step limit, euro budget, stop flag), managed by `agents/service.py` (queue, max parallel runs, progress log, notifications). It is started from the console, by the `agent_start` tool (Level 2) or by a scheduled task, and returns its result as the run record and a notification. Page monitors (`automation/monitors.py`) are deterministic, without the model. Agents share context only through explicit handoff payloads and shared memory, never through each other's transcripts. Approval rules are unchanged inside agents. First agents: Research, Personal Assistant, Quality Assurance; then Financial, Software Engineering, Business Strategy, Science, Security.


### Event triggers, MCP tool sources, conversation summaries [M4 part 3, 0.10.0 — ADR 0009]
* `automation/webhooks.py`: owner-created hooks at `/api/hooks/{id}` (own secret, hashed); the event body is wrapped as untrusted data under the owner's instruction and handed to a notification, a normal turn or an agent run.
* `integrations/mcp_client.py`: servers from `mcp_servers.json`, one long-lived session each; their tools are registered in the same `ToolRegistry` as `mcp_<server>_<tool>` with an owner-chosen level, so the orchestrator, approvals and audit treat them like built-in tools.
* `memory/summaries.py`: quiet conversations are summarized by the fast model into one `project` memory item (text of owner and AURIX only), replaced when the conversation continues.
### Automation engine [M4 part 1 built: reminders, scheduled tasks, notifications — ADR 0007]
Built (0.6.0): `automation/` with a `jobs` table (reminder | task, local-time schedule), a worker in Core that runs due jobs every 15 s (advancing `next_run` first: at most once per occurrence), Level-1 reminder tools and a Level-2 `task_schedule` tool, and a `notifications` table shown on the console's Planning page (badge, chime, desktop notification) and spoken through the voice listener. A task run is an ordinary orchestrator turn in its own conversation, so approvals and audit work as everywhere else.

Planned (part 2): PostgreSQL-backed scheduler (jobs table + async worker) for reminders, recurring reports and monitors. Triggers: time, webhook, and event (e.g. "new mail from X"). Each automation runs as a task with a fixed permission envelope set when it was created; L2/L3 steps queue approvals and notify the phone. n8n is deferred (ADR 0004).

### Financial intelligence [later: M6]
Read-only first: imported bank CSV/CODA statements, invoices, and the existing Ghotra TMS data via a read-only API key. Deterministic Python calculations (cash flow, forecasts, scenario models) with the model explaining, never computing in its head. Belgian tax research through World intelligence with mandatory citations and an "interpretation, verify with your accountant" label. No payment capability until explicitly designed and approved (L3).

### Science & innovation lab, Software factory [later: M7]
Code runs only in a sandbox runner: a throw-away Docker container, no network by default, CPU/memory/time limits, a mounted project directory. The Software factory uses it for generate → test → fix loops; the lab for numerical work (NumPy/SciPy/SymPy) and simulations.

### Computer intelligence [later: M8]
Browser automation with Playwright in a dedicated profile (L1 read, L2 for any form submit). Desktop control on Windows is limited to approved applications and gated at L2; screen understanding uses the model's vision on screenshots taken on request.

### Smart environment [later: M6]
Home Assistant is the integration hub (its REST/WebSocket API, or its MCP server). AURIX reads states at L1; switching lights/climate at L2 (owner can mark specific low-risk entities as L1); locks, alarms and cameras at L3.

## 5. Data model (M1)

| Table | Purpose |
|---|---|
| `conversations` | title, detected language, state (`idle`/`running`/`awaiting_approval`), paused turn state |
| `messages` | verbatim transcript blocks, sequence-ordered, append-only |
| `memory_items` | typed long-term memory with status, confidence, expiry, supersedes link |
| `approval_requests` | pending/decided L2/L3 actions with exact input and summary |
| `audit_events` | hash-chained log of every consequential event |
| `usage_records` | tokens and cost per model call (budget guard) |

Schema is created at startup in M1. Alembic migrations are introduced before the first production deployment (M2), when data must survive upgrades.

## 6. Deployment

**Phase A – development laptop (now).** `docker compose up` (PostgreSQL + Core) or SQLite without Docker. Console served by Core on `http://127.0.0.1:8400`.

**Phase B – always-on server (M5).** Same compose file on a low-power machine (mini PC, ~10-15 W idle) or a NAS that runs Docker. `restart: unless-stopped` + Docker health checks provide supervision and recovery; nightly encrypted `pg_dump` to off-site storage. Remote and phone access through a WireGuard-based VPN (Tailscale), never by exposing the port to the internet. The voice node runs wherever the microphone is and connects to Core over the VPN.

## 7. Repository layout

```
aurix/
  backend/            Python package `aurix` (FastAPI)
    src/aurix/
      api/            HTTP routes
      core/           orchestrator (turn loop, approvals)
      llm/            provider interface, Anthropic adapter, router, costs
      language/       nl/en/pa detection
      memory/         memory service
      security/       auth, permissions, audit chain, untrusted-content wrapper
      tools/          tool base + built-in tools
    tests/
  frontend/           React + TypeScript console (Vite)
  docs/               ADRs, costs, environment assessment, open questions, standards
  Dockerfile, docker-compose.yml, .env.example
  README, ARCHITECTURE, ROADMAP, SECURITY, TESTING, CHANGELOG
```
Planned additions: `voice/` (voice node, M3), `sandbox/` (runner image, M7), `.../integrations/`.
