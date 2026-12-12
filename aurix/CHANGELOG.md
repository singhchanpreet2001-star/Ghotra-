# Changelog

All notable changes to AURIX. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [0.16.0] – 2026-12-12 — Several mailboxes and Outlook

### Added
- **More than one mailbox**: a second Gmail/IMAP address (`AURIX_MAIL_USER_2`) and **Outlook / Microsoft 365** through Microsoft Graph, all read together. Mail ids carry their mailbox ("1:57", "o:…"); a reply draft is always made in the mailbox the mail came from; `account` / `from_account` choose one.
- Outlook sign-in with a code (`python -m aurix.integrations.outlook login | test | logout`); AURIX asks only Mail.ReadWrite, User.Read and offline_access — **never Mail.Send** — so even the token cannot send. The refresh token stays in `./data/outlook_token.json` on the laptop.

### Fixed
- "Request rejected by the API: role 'system' must precede an 'assistant' message": after a turn broke off before AURIX answered, every next question in that conversation failed. The transcript sent to the model now drops the stale context of such a turn and merges the user messages that then touch.

### Changed
- TMS guide: the TMS is hosted on Vercel (key under Settings → Environment Variables, then redeploy).

## [0.15.0] – 2026-12-12 — Mail and TMS figures (M6 part 2)

### Added
- **Mail** (Gmail / Google Workspace or any IMAP mailbox, with an app password): `mail_inbox`, `mail_search` (Gmail search syntax), `mail_read` (Level 1; reading never marks as read; content wrapped as untrusted data) and `mail_draft` (Level 2: a reply or new mail is put in your Drafts folder, threaded under the original). **There is no send function**: you send drafts yourself from Gmail. Server certificates are verified.
- **Mailassistent** agent 📬: goes through unread mail, saves opportunities and follow-ups, writes reply drafts with [invullen] where you must decide. "Mail doornemen" in Mijn bedrijf: now or every weekday at 8:00.
- **Ghotra TMS totals**: the TMS gets a read-only `GET /api/aurix/summary` (only when `AURIX_READ_KEY` is set on Railway; bearer key, constant-time check, 15-minute block after 10 wrong keys) with counts and amounts only — trips, revenue, open/late invoices, customers, fleet size, Atlas' open questions; no names or personal data. AURIX's `tms_summary` tool uses it; the briefing and the Kansenzoeker too.
- `python -m aurix.integrations.mail test`, `python -m aurix.integrations.tms new-key --save | test`.
- System page: mail and TMS connection status.

## [0.14.0] – 2026-12-12 — Right hand for the business (M6 part 1)

### Added
- **Mijn bedrijf** (new page): a business profile (company, activity, region, customers, means, figures, goals, challenges, which opportunities to look for and which not). AURIX uses a short version in every conversation and every agent, and updates it itself when you tell it something changed ("we hebben nu 14 vrachtwagens").
- **Kansenzoeker** agent 💡: searches tenders, subsidies, customers and partners, prices and new rules for your business and region; saves each opportunity with its source, why it fits, the next step, deadline and value. Never saves what it did not read at the source. "Nu zoeken" or every Monday automatically.
- **Kansen** list: nearest deadline first; "Ik ga ermee aan de slag" (becomes a follow-up) or "Niet interessant". A weekly scan updates known opportunities instead of repeating them.
- **Opvolging**: open work with a date, kept until done; AURIX adds items itself when you decide something or it promises to come back, and brings up overdue items.
- **Briefing** agent 📋: what needs you today, new opportunities, this week, weather, proposals — every weekday at 7:30 if you want.
- AURIX's instructions now make it act as your right hand: use what it knows of your business, take initiative, propose next steps; it still never contacts anyone, buys or commits you without approval.
- Badge on "Mijn bedrijf": new opportunities + follow-ups due.

## [0.13.0] – 2026-12-12 — Faster voice that understands Dutch better

### Changed
- **Speech recognition** now uses Whisper `large-v3-turbo` locally (was `small`): far fewer mistakes in Dutch and Flemish. About 1.6 GB, downloaded once on the first start with voice; audio still never leaves the laptop. `AURIX_STT_MODEL=small` brings back the old, lighter model.
- **One recognition pass** instead of two: Whisper detects the language on the same pass that writes the text; a second pass only when AURIX's language choice (Dutch wins when in doubt) differs from Whisper's. Greedy decoding by default (`AURIX_STT_BEAM=1`).
- **AURIX starts talking after the first sentence**: the answer is spoken sentence by sentence while the model is still writing (hands-free and in the console with 🔊), and the next sentence is prepared while the current one plays. `AURIX_VOICE_STREAM_REPLIES`.
- **Spoken questions use the fast model** (`AURIX_VOICE_TIER=fast`); research, analysis and long dictation still get the bigger model. Typed messages are unchanged.
- The end of a spoken sentence is detected after 600 ms of quiet (was 700 ms), `AURIX_VOICE_SILENCE_MS`.

## [0.12.1] – 2026-12-12 — Pair your phone with a code

### Added
- **Koppelcode**: on the laptop, Systeem → Toestellen → "📱 Gsm koppelen" shows a 6-digit code (valid 5 minutes, works once, void after 5 wrong tries). On the phone, type it at "Inloggen met een koppelcode" (the default on small screens): no need to type the long owner token on a phone. `POST /api/devices/pair`, `POST /api/auth/pair`.

## [0.12.0] – 2026-12-12 — AURIX on the phone: app, push, passkeys, devices (M5 part 2)

### Added
- **Installable app (PWA)**: open AURIX on the phone (via Tailscale, https) and choose "Zet op beginscherm" / "App installeren". Own icon, full screen, the app shell keeps opening when the connection drops. The layout is adapted for phones (scrollable top buttons, compact chat bar, full-width pop-ups).
- **Push notifications**: "🔔 Meldingen aanzetten" (Systeem → Toestellen & meldingen). Approvals, reminders, task and agent results, page changes and webhooks then arrive on the phone, also when AURIX is closed; tapping one opens the right place (e.g. Goedkeuringen). Contents are end-to-end encrypted for your device (Web Push, VAPID key made on first start). iPhone: iOS 16.4+, from the home-screen app.
- **Sign-in per device**: signing in with the owner token now gives this device its own session; the browser no longer keeps the owner token. "Toestellen" lists every device with its last activity; a lost phone can be signed out on its own. 🔒 signs this device out. At most 10 failed sign-ins per minute.
- **Passkeys**: "＋ Passkey toevoegen" and then "◉ Ontgrendelen met passkey" (fingerprint, face or PIN). With a passkey on the address in use, Level-3 approvals also ask for it (second factor; `AURIX_L3_REQUIRES_PASSKEY`).
- API: `/api/auth/login`, `/api/auth/logout`, `/api/auth/passkey/*`, `/api/devices`, `/api/passkeys`, `/api/approvals/{id}/passkey-options`, `/api/push/*`. Settings: `AURIX_PUSH_ENABLED`, `AURIX_PUSH_KEY_FILE`, `AURIX_PUSH_CONTACT`, `AURIX_L3_REQUIRES_PASSKEY`. New dependencies: `webauthn`, `pywebpush` (backend), `@simplewebauthn/browser` (console).

## [0.11.0] – 2026-12-12 — Off-site backups, health panel, Tailscale (M5 part 1)

### Added
- **Encrypted off-site backups**: with `AURIX_OFFSITE_DIR` (e.g. a folder in OneDrive or Google Drive) and `AURIX_BACKUP_KEY`, every backup is also written there encrypted (AES-256-GCM, `.aurix` file). Right after, AURIX decrypts the copy in a temporary folder and checks it (zip readable, database integrity check), so you know it can be restored. The cloud cannot read the files. Newest 14 kept (`AURIX_OFFSITE_KEEP`).
- `python -m aurix.security.vault new-key --save` makes the key and writes it into `.env`; `python -m aurix.backup offsite` makes and checks a copy now; `python -m aurix.backup restore <file.aurix> --yes` restores an encrypted copy.
- **Health panel** (Systeem): disk space, age of the last backup and of the last checked off-site copy, uptime, machine, database size. `GET /api/health/details`.
- Installation guide: "AURIX op je gsm (Tailscale)" and "Back-ups buitenshuis".
- New dependency: `cryptography`.

## [0.10.0] – 2026-12-12 — Webhooks, MCP servers, conversation summaries (M4 part 3, M4 complete)

### Added
- **Koppelingen** (new button at the top): webhooks and MCP servers.
- **Webhooks**: an address other systems (Home Assistant, your TMS, a form, a script) can call to trigger AURIX. Per hook you choose: only notify (no AI cost), let AURIX handle it with your instruction, or let an agent handle it. A secret per hook, shown once (AURIX keeps only a hash); the message content is treated as data, never as an instruction; max 64 KB and one call per 10 seconds per hook. `POST /api/hooks/{id}`; management under `/api/webhooks`.
- **MCP servers**: tools of other programs (files, notes, calendars...) as extra AURIX tools. You list servers in `backend/mcp_servers.json` (example: `mcp_servers.example.json`); every tool gets a permission level (default Level 2 = your approval first; 0 = off). The console shows each server, whether it is connected and its tools with their level. `GET /api/mcp`.
- **Conversation summaries into memory**: a conversation that has been quiet for 30 minutes is summarized in a few lines (decisions, facts you gave, open points) and saved in memory, so AURIX knows it in a later conversation. Only your messages and AURIX's answers are used (no web pages or documents). Continuing the conversation replaces the summary. Costs a fraction of a cent with the fast model. `POST /api/conversations/{id}/summarize`.
- Settings: `AURIX_SUMMARIES_ENABLED`, `AURIX_SUMMARIES_IDLE_MINUTES`, `AURIX_WEBHOOKS_ENABLED`, `AURIX_MCP_CONFIG`. New dependency: `mcp` (the official MCP SDK). Design: ADR 0009.

## [0.9.0] – 2026-12-12 — Agents and page monitors (M4 part 2)

### Added
- **Agents** (new button "Agents" at the top, and the "Agents & taken" panel): 🔎 Onderzoeker (researches a subject on the web and in scholarly sources, writes a report with sources), 🗂 Persoonlijke assistent (reminders, memory, weather, overviews) and ✅ Controleur (checks a text, report or claim against sources). Give an objective and a maximum budget; the agent works by itself in its own conversation.
- Follow a run live: status (bezig / wacht op jou / klaar / gestopt / budget op), the steps it takes, the text being written, cost against budget; ■ Stop at any time; "Open gesprek" shows everything. A notification arrives when it is done.
- Each agent only gets its own set of tools and its own budget per run; actions that need approval still wait for you; agents cannot start other agents. At most 2 at the same time (`AURIX_AGENTS_MAX_PARALLEL`), max €2 per run (`AURIX_AGENTS_MAX_BUDGET_EUR`).
- From chat: "Laat de Onderzoeker uitzoeken…" (tool `agent_start`, Level 2) and `agent_runs`.
- Scheduled tasks can be carried out by an agent (Planning form: "Uitgevoerd door").
- **Bewaakte pagina's** (page monitors): AURIX checks a web page every few hours and notifies you when it changes (with the changed lines) or when a word appears (e.g. "op voorraad"). No AI cost. Tools `monitor_add` (Level 2), `monitor_list`, `monitor_remove`. Setting: `AURIX_MONITORS_ENABLED`.
- API: `GET /api/agents`, `GET/POST /api/agents/runs`, `GET /api/agents/runs/{id}`, `POST /api/agents/runs/{id}/stop`, `GET/POST /api/monitors`, `POST /api/monitors/{id}/check`, `PATCH/DELETE /api/monitors/{id}`. Design: ADR 0008.

## [0.8.1] – 2026-12-12 — Smaller pop-ups, Belgium map in the weather panel, Europe

### Changed
- Pop-ups (Planning, Goedkeuringen, Geheugen; Audit and Systeem a little wider) are now compact cards just under the top buttons, over a lightly dimmed home screen.
- The weather panel next to AURIX shows a small map of Belgium with the weather in the large cities, plus today and the next two days.

### Added
- The weather map zooms out to Europe (button "Europa"): 30 large European cities with their weather. Click Brussel or Belgium to zoom back in. European borders from Natural Earth (public domain), bundled with AURIX.
- `GET /api/weather/map?region=europe`.

## [0.8.0] – 2026-12-12 — Home screen with the command center, weather map of Belgium

### Changed
- New home screen: AURIX large in the middle with a small chat bar under it, and glass panels around it: time (date, week number), weather (now and 3 days), system (AI model, voice, memory, budget bar, version), planning (next items, "over 25 min"), agents & tasks (each AI task with its last result, runs and cost, plus waiting approvals) and updates (an update opens its conversation).
- The side menu is gone. Planning, Goedkeuringen, Geheugen, Audit and Systeem are buttons at the top and open as pop-ups over the home screen (Esc or ✕ to close); the panels open them too.
- Chatting: when you send a message, the core moves up and gets smaller and the conversation appears under it; "▾ Inklappen" (or a click on the core) folds it away again. "☰ Gesprekken" shows earlier conversations, "＋ Nieuw" starts a new one.
- The ■ Stop button sits under the core.

### Added
- Weather map of Belgium (click the weather panel): the provinces with the weather in Brugge, Gent, Antwerpen, Brussel, Hasselt, Luik, Namen and Aarlen. Click a city to zoom in on the towns around it (e.g. Gent → Zelzate, Eeklo, Lokeren, Sint-Niklaas, Aalst...), click a town for details (today's min/max, chance of rain, wind). The borders come with AURIX (official Belgian open data); no map tiles are loaded from the internet.
- Weather from Open-Meteo (free, no account or key), cached for 15 minutes, all places of a map view in one request; also the `weather` tool (Level 1), e.g. for a morning briefing. Default place: Gent. Settings: `AURIX_WEATHER_ENABLED`, `AURIX_WEATHER_PLACE`, `AURIX_WEATHER_LATITUDE`, `AURIX_WEATHER_LONGITUDE`.
- `GET /api/hud` (everything the home screen shows, in one call) and `GET /api/weather/map[?region=]`.

## [0.7.0] – 2026-12-12 — Console: AURIX always in view

### Changed
- The living core stays in view above every conversation (larger on an empty one); messages start at the bottom, just above the composer, and grow upwards, so AURIX is always visible.
- While a reply is written, the core "speaks" it: a wave ring and the heart move with the rhythm of the words (syllables, pauses at punctuation); while you type, it visibly listens; while a tool runs, it thinks.
- More advanced core: orbits with travelling lights, turning HUD arcs and tick ring, a voice waveform around the sphere; also on the login screen.
- New look throughout: deep-space background with a faint HUD grid, glass panels, glowing active states, a floating rounded composer with round icon buttons and a round send button, an auto-growing message box, gradient message bubbles with a soft entrance.
- Navigation, status and main headings in Dutch.
- The core shows "Klaar" (ready) whenever AURIX Core is reachable, also with voice switched off; it only "sleeps" when Core cannot be reached.

## [0.6.0] – 2026-12-12 — Milestone M4, part 1: reminders, scheduled tasks, notifications

### Added
- Reminders by voice, chat or console: "AURIX, herinner me morgen om 9 uur aan de factuur", once or repeating (hourly, daily, weekdays, weekly, monthly; every n). At the moment itself AURIX says it aloud and shows a notification. Local time, also across summer/winter time.
- Scheduled AI tasks, e.g. a weekday morning briefing: approved once (Level 2), then each run is a normal AURIX turn in its own "⏰" conversation with the same tools and approvals; the result (with its cost) or an approval request arrives as a notification and is announced.
- Missed runs while the laptop was off: done late within 6 hours, otherwise reported as "Gemist".
- Planning page in the console: notifications with "Open gesprek", everything scheduled (run now, pause, delete), and a form to plan a reminder or task yourself; badge in the menu, chime and desktop notifications.
- Tools `reminder_set`, `schedule_list`, `schedule_cancel` (Level 1) and `task_schedule` (Level 2). API: `/api/jobs`, `/api/notifications`. Settings: `AURIX_SCHEDULER_ENABLED`, `AURIX_SCHEDULER_CATCH_UP_HOURS`, `AURIX_REMINDERS_SPEAK`.
- ADR 0007.

## [0.5.0] – 2026-12-12 — Milestone M3, part 2: better voice, interrupting, living core

### Added
- Interrupt AURIX while it speaks: say "AURIX" or "stop" (also "wacht", "stil", "genoeg", "ਬੱਸ"); it stops at once and listens for your new question without the wake word. Its own voice is not mistaken for you (a word that is in its own sentence is ignored). ■ Stop button in the console; `POST /api/voice/stop`.
- Living AURIX core in the console: a turning sphere of neurons around a beating heart of light — calm and breathing when idle, cyan and rippling with your voice when listening, gold when it heard "AURIX", violet with sparks when thinking, swelling with its own voice when speaking. Also in the sidebar and on the System page. `GET /api/voice/state` (phase and loudness).
- Settings: `AURIX_VOICE_LANGUAGE` (your main language, default nl), `AURIX_STT_VOCABULARY` (names and words you use), `AURIX_VOICE_VOLUME`, `AURIX_VOICE_BARGE_IN`.

### Changed
- Dutch recognition: beam search (fewer errors, measured 41% → 34% word errors on generated speech).
- Spoken turns (hands-free and 🎤) keep the language you spoke: Dutch stays Dutch even when the recogniser hesitates, and the reply is in that one language only — short, without lists or links, never repeated in English.

## [0.4.0] – 2026-12-12 — Milestone M3, part 1: voice

### Added
- Hands-free voice: say "AURIX, …" and get a spoken answer. Local voice activity detection (Silero), local speech recognition (faster-whisper `small`), wake word found in the transcript (also "Aurics", "Oryx", "ORIX", "ਔਰਿਕਸ"; optionally after "hey"/"ok"). "AURIX" alone gives a beep and waits for the question; after a reply a follow-up needs no wake word for 8 seconds.
- When Whisper drops the wake word at the start of a sentence, the first 1.5 s are checked again; on generated test speech the wake word is now found 32/32 times (was 25/32), with no false wakes.
- Punjabi speech recognition with a Punjabi-trained Whisper model (`aipanjab/faster-whisper-medium-pa`, downloaded on first Punjabi use).
- Local speech synthesis with Piper (Belgian Dutch "Nathalie", British English "Alba"); links and markdown are not read aloud; long answers end with "the rest is in the console". Punjabi replies stay text for now (see OPEN_QUESTIONS #4).
- Console: 🎤 push-to-talk, 🔊 read replies aloud, Voice card on the System page (hands-free on/off, what AURIX heard, recent voice exchanges), voice status in the sidebar.
- API: `GET /api/voice`, `POST /api/voice/transcribe`, `POST /api/voice/speak`, `POST /api/voice/listen`.
- Voice turns go into one "🎙" conversation (continued for 15 minutes); approvals are announced, never given by voice.
- Settings: `AURIX_VOICE_ENABLED`, `AURIX_VOICE_LISTEN`, `AURIX_STT_MODEL`, `AURIX_STT_MODEL_PA`, `AURIX_TTS_VOICE_NL`, `AURIX_TTS_VOICE_EN`, `AURIX_TTS_VOICE_PA`, `AURIX_VOICE_CACHE_DIR`, `AURIX_VOICE_FOLLOW_UP_SECONDS`, `AURIX_VOICE_INPUT_DEVICE`, `AURIX_MAX_AUDIO_MB`.
- Optional install: `pip install -e ".[voice]"` (faster-whisper, piper-tts, sounddevice).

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
