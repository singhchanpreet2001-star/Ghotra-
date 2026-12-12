# Testing AURIX

## Backend

```bash
cd aurix/backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                      # SQLite, no network, no API key needed
ruff check src tests
```

Against PostgreSQL (recommended before releases):

```bash
AURIX_TEST_DATABASE_URL=postgresql+asyncpg://aurix:<pw>@127.0.0.1:5432/aurix_test pytest tests/test_api_orchestrator.py
```

The suite uses `ScriptedProvider` (tests/conftest.py), a test double that returns queued model responses and records every request. It exists only in tests; the application never falls back to scripted answers.

### What is covered (136 tests; two need real local models: AURIX_TEST_EMBEDDING_CACHE, AURIX_TEST_VOICE_CACHE)

| Area | Tests |
|---|---|
| Language detection | Dutch, English, Gurmukhi, Romanized Punjabi, ambiguous input keeps previous language, script-aware reply instruction |
| Calculator | correct results; rejects code execution, attribute access, huge exponents, division by zero |
| Workspace | `..`, absolute paths and symlinks cannot escape; levels of read/write tools |
| Audit | chain verification, tamper detection, secret redaction |
| Auth / permissions | token verification, Level-3 phrase |
| Memory | add/search/correct/outdate/delete, expiry, refusal of credentials and IBANs, assumption labelling |
| Orchestrator (via HTTP) | plain turn; L1 tool; L2 pause → approve → execute; decline with note; parallel calls returned together in order; L3 phrase; cancel; budget guard (HTTP 402); LLM errors surfaced; loop bound; memory in context; routing visible/overridable; transcript ordering |
| Anthropic adapter | request shape (effort, caching, refusal fallbacks, server tools, container), error translation, missing credentials, web search cost; a streamed response with web search fed through the real SDK (events, usage, container) |
| Voice (M3) | wake word variants and non-matches (nl/en/pa); speakable text; WAV and browser webm/opus decoding; VAD segmentation; listener: wake + command + spoken reply, follow-up window, bare "AURIX" + beep, window expiry, approval notice, Punjabi reply without a voice; missing extra reported; API transcribe/speak/listen (limits, 409/503); one voice conversation with approvals announced and "busy" when an approval waits; real models (set `AURIX_TEST_VOICE_CACHE`): Piper speech → VAD → Whisper → wake word + command in Dutch and English, and "AURIX, stop" heard over AURIX's own voice while its echo alone never stops it |
| Planning 0.6.0 | schedules: once, daily across daylight saving, weekdays, every 2 weeks, hourly, monthly on the 31st, validation, Dutch descriptions; reminder fires once, spoken and notified; repeating reminder moves on; missed run reported, late run within catch-up; task run → approval / result notifications with cost and conversation; past moment refused; reminder via chat (Level 1) and task via chat only after approval (Level 2); planning API (create, pause, run now, delete, notifications read, audit); reminders spoken, Punjabi falls back to a Dutch sentence |
| Voice 0.5.0 | interruption words vs echo (nl/en/pa); barge-in stops speech, beeps, next question without wake word; echo and silence ignored; Stop via API; `/api/voice/state`; preferred language beats a hesitant English guess; own vocabulary and beam search passed to the recogniser; wake word restored from the first 1.5 s |
| Mailboxes 0.16.0 | Gmail + Outlook in one list with mailbox-tagged ids, one mailbox on request, Outlook read with attachments, reply draft in the mailbox of the original via Graph createReply, rotated refresh token saved, token request without Mail.Send, no send call, unknown mailbox refused (Graph mocked: Microsoft is not reachable from the test machine) |
| Mail & TMS 0.15.0 | mail read as untrusted data (Level 1); a draft waits for approval, the approval card says it is not sent, approving writes the draft; no send tool exists; not-connected messages; HTML mail to text, attachments listed, draft threading headers; TMS client: good key, wrong key, https required; tools in briefing/Kansenzoeker/Mailassistent; real IMAP test (set `AURIX_TEST_IMAP_CA`) |
| Business 0.14.0 | profile edited via API and present in the turn context and system prompt; unknown fields refused; AURIX updates the profile (Level 1, audited as the conversation); opportunity saved once and updated on repeat, non-http source refused, status changes, 'ik ga ermee aan de slag' → follow-up with the deadline; follow-ups ordered by date, overdue shown in context, closed by AURIX; Kansenzoeker runs with only its tools and web, Briefing on the fast tier without web; both schedulable |
| Voice 0.13.0 | language detection and text in one Whisper pass, second pass only when the preferred language overrides; sentence splitter (markdown, links, code blocks, length cap); listener speaks the first sentence while the reply is still being written, notice spoken once, text not repeated; voice turn streams text to the listener and uses the fast model; heavy spoken questions escalate |
| Semantic memory & backups (M2 part 2) | meaning-based search across languages (toy embedder), keyword fallback, backfill and re-index, corrections indexed, missing package reported, status; real model (set `AURIX_TEST_EMBEDDING_CACHE`): nl/en/Gurmukhi/Romanized Punjabi queries and an unrelated query; backup contents, restore with safety copy, pruning, zip-slip refusal, CLI, scheduler, API |
| World / research (M2) | science search over mocked OpenAlex/arXiv (formatting, untrusted wrapper, partial failure); `report_save` never overwrites and refuses non-http links; text extraction from PDF/DOCX/XLSX; uploads (sanitised names, de-duplication, type and size limits, unreadable files removed); `pause_turn` resumed in the same container; sources per message; web tools switchable; SSE stream (text, tool steps, final result, errors, resumed approvals); additive schema upgrade of a 0.1.x database |

## Frontend

```bash
cd aurix/frontend
npm ci
npm run build      # type-check + production build
```

## Verification log

| Date | What | Result |
|---|---|---|
| 2026-12-12 | 0.8.1: compact Planning pop-up; mini Belgium map in the weather panel; large map Belgium → Europa → Brussel (back to Belgium) → Gent → Esc, Esc; no page errors (demo weather) | passed; screenshots `docs/screenshots/home-0.8.png`, `weather-map-europe.png` |
| 2026-12-12 | 0.8.0: home screen in Chromium with a demo model, seeded reminders/tasks/notification and faked weather: panels around the core, chat opens under the core and folds away, conversation list, Planning as pop-up (Esc closes), weather map: Belgium → Gent → Zelzate, Esc back to Belgium and closed; narrow window (900 px) shows core and chat only; no page errors. Weather tests use a faked Open-Meteo (`httpx.MockTransport`) because this environment cannot reach api.open-meteo.com | passed; screenshots `docs/screenshots/home-0.8.png`, `home-chat-0.8.png`, `weather-map-belgium.png`, `weather-map-gent.png`. Live weather **not verified here**; check on the laptop |
| 2026-12-11 | `pytest` on SQLite | 59 passed |
| 2026-12-11 | API tests on PostgreSQL 16 | 13 passed |
| 2026-12-11 | Clean `pip install` + `aurix-server` on PostgreSQL, console served at `/` | health, status, chat (clear "no credentials" notice), audit chain OK |
| 2026-12-11 | Console driven in headless Chromium against Core with scripted model: login → L1 calculation → L2 file write approval → file created → audit intact | passed; screenshots in `docs/screenshots/` |
| 2026-12-11 | `docker compose build` | **not verified**: Docker Hub and the ECR mirror rate-limited this environment |
| 2026-12-11 | 0.2.0: `pytest` on SQLite | 74 passed |
| 2026-12-11 | 0.2.0: API + M2 tests on PostgreSQL 16; additive upgrade on PostgreSQL (column dropped, re-added, second run no-op) | 27 passed; upgrade OK |
| 2026-12-11 | 0.2.0: console in headless Chromium with a slowly streaming scripted model: live text and "Searching the web" activity while answering, sources with safe links, document upload → `workspace_read` → answer | passed; screenshots `docs/screenshots/m2-*.png` |
| 2026-12-11 | 0.2.0: real web search, OpenAlex and arXiv | **not verified here**: no API key in this environment and those hosts are blocked; first live check on the laptop |
| 2026-12-11 | 0.3.0: `pytest` on SQLite, with the real embedding model | 85 passed |
| 2026-12-11 | 0.3.0: API, M2 and backup-API tests on PostgreSQL 16 (backup via `pg_dump`) | 33 passed |
| 2026-12-11 | 0.3.0: `aurix-server` on a copy of a 0.2.0 database: columns added, backup made at startup, model loaded, existing memory indexed, Dutch question found it by meaning; System page with "Back up now" in Chromium | passed; screenshot `docs/screenshots/m2-system-backups.png` |
| 2026-12-12 | 0.4.0: `pytest` with real embedding and voice models, run 5× (the real voice test speaks each sentence 3×) | 112 passed every run |
| 2026-12-12 | 0.4.0: wake word on generated speech, 8 variants × 4 commands + 4 sentences without it | found 32/32, false wakes 0/32 (before the 1.5 s re-check: 25/32) |
| 2026-12-12 | 0.4.0: speech models compared on generated speech (Piper nl/en, Meta MMS Punjabi): Whisper base/small/large-v3-turbo, two Punjabi Whisper models | choice and numbers in ADR 0006 |
| 2026-12-12 | 0.4.0: listener end to end with real models (VAD → Whisper → wake word → handler → Piper): Dutch and English 2.8 s per utterance, Punjabi 7.5–10 s (CPU of this environment); Punjabi command in correct Gurmukhi | passed |
| 2026-12-12 | 0.4.0: `aurix-server` with voice: models load, `/api/voice/speak` returns speech, a webm/opus recording is transcribed ("Goede middag, ik ben AURIX…"), console push-to-talk with Chromium's fake microphone → transcription → message | passed; screenshot `docs/screenshots/m3-system-voice.png` |
| 2026-12-12 | 0.4.0: hands-free listening on a real microphone | owner's laptop: works; "does not always understand well enough", replies sometimes in English → 0.5.0 |
| 2026-12-12 | 0.5.0: `pytest` with real models, run 3× | 124 passed every run |
| 2026-12-12 | 0.5.0: Dutch recognition, 60 generated commands (3 voices, clean + noise) | small 41% / small beam 5 34% / large-v3-turbo 30% word errors; 2.4 / 2.7 / 11.8 s each (ADR 0006) |
| 2026-12-12 | 0.5.0: barge-in on a simulated laptop (room echo of AURIX's voice + owner) | caught 8/8 with an intelligible voice; 0/39 false stops from AURIX's own voice (ADR 0006) |
| 2026-12-12 | 0.13.0: Dutch recognition, 60 generated commands (3 voices, clean + noise), new one-pass code | small beam 5 39.9% / large-v3-turbo beam 1 33.7% word errors; 3.2 / 9.2 s each on 4 shared vCPUs (ADR 0010) |
| 2026-12-12 | 0.13.0: real-model test with large-v3-turbo (Piper → VAD → Whisper → wake word nl/en, "AURIX, stop" over own voice) | passed |
| 2026-12-12 | 0.14.0: console with Chromium (laptop + iPhone 15): fill in the profile, 'Nu zoeken' → Kansenzoeker saves 3 opportunities (demo provider), 'ik ga ermee aan de slag', daily briefing switched on, follow-up added, badge shows 2, no page errors | passed; screenshots `docs/screenshots/business-0.14.png`, `business-phone-0.14.png` |
| 2026-12-12 | 0.15.0: AURIX mail client against a real IMAP server (Dovecot 2.3, TLS, special-use Drafts folder named 'Concepten'): unread count, inbox, read (stays unread), HTML + PDF attachment, search, reply draft threaded under the original with \\Draft flag, wrong password refused, self-signed certificate refused by default | passed |
| 2026-12-12 | 0.15.0: TMS (Node 22, local, test data) `GET /api/aurix/summary`: 401 without/with wrong key, totals with the right key (cancelled trips excluded), no customer/driver names in the answer, 429 after 10 wrong keys; `python -m aurix.integrations.tms test` against it | passed |
| 2026-12-12 | 0.15.0: console: 'Mail doornemen' enabled with a connected mailbox, scheduled every weekday; System shows mail connected / TMS not connected; no page errors | passed |
| 2026-12-12 | 0.5.0: console with Chromium: living core in all five states, Stop button appears while speaking and calls `/api/voice/stop`, no page errors | passed; screenshot `docs/screenshots/m3-core.png` |
| 2026-12-12 | 0.5.0: interrupting on a real laptop microphone and speakers | owner's laptop: works |
| 2026-12-12 | 0.6.0: `pytest` | 134 passed, 2 skipped (the two real-model tests, without model caches) |
| 2026-12-12 | 0.6.0: `aurix-server` + Chromium: reminder created on the Planning page for one minute later → fired on time, notification listed, badge 1, desktop notification shown; weekday task listed with its schedule; no page errors | passed; screenshot `docs/screenshots/m4-planning.png` |
| 2026-12-12 | 0.7.0: console with a streaming demo model in Chromium (login, empty chat, typing, a reply being written, three-turn chat, System page): core in view in all, "Antwoordt…" while text streams, messages anchored at the bottom, no page errors | passed; screenshot `docs/screenshots/console-0.7.png` |
| 2026-12-12 | 0.6.0: reminder spoken on the laptop speakers; scheduled task with a real model | **not verified here** (no audio device; no API key in this environment); live test on the laptop |
| 2026-12-12 | 0.12.1: pairing code — `pytest` (sign-in once, spaces allowed, single use, void after 5 wrong tries) and Chromium: laptop shows the code, iPhone-emulated page signs in with it, both devices listed; no page errors | 171 passed, 2 skipped; passed |
| 2026-12-12 | 0.12.0: `pytest` (device sessions and sign-out, rate limit, passkeys with a software authenticator: register, sign in, replayed challenge, wrong key, phishing origin; Level-3 needs the passkey; push: subscribe, delivery, gone subscription removed, push on a new notification) | 170 passed, 2 skipped; one unreproduced failure in one run of twelve (a timing wait was lengthened) |
| 2026-12-12 | 0.12.0: Chromium with a virtual WebAuthn authenticator: sign in → session token stored instead of the owner token; passkey added; 🔒 then "Ontgrendelen met passkey"; service worker registered; manifest served; iPhone 15 emulation: home and Systeem usable; other device revocable; no page errors | passed; screenshots `docs/screenshots/devices-0.12.png`, `phone-0.12.png` |
| 2026-12-12 | 0.12.0: real push delivery to a phone (needs Apple/Google push servers) and a real phone passkey | **not verified here**; owner tests via Tailscale |
| 2026-12-12 | 0.11.0: `pytest` (vault: round trip over several chunks, wrong key, truncation, bit flip; off-site: copy encrypted and test-restored, restore from `.aurix`, wrong key refused, scheduler reports an unreachable folder; health and backup API) | 165 passed, 2 skipped |
| 2026-12-12 | 0.11.0: Tailscale on the laptop and phone | **not verified here** (no Tailscale in this environment); owner follows the guide |
| 2026-12-12 | 0.10.0: `pytest` (summaries: only owner/AURIX text, fast model, replaced on continuation, short/NONE skipped; webhooks: secret, 404/409/413/429, body as untrusted data, notification; MCP: real stdio demo server, levels, untrusted results, approval for Level 2, broken server and bad file do not stop AURIX) | 161 passed, 2 skipped |
| 2026-12-12 | 0.10.0: Chromium with a demo model: Koppelingen pop-up, two webhooks created (secret shown once), a call → "gemeld"; MCP demo server connected with tool levels, unreachable server shown with its error; no page errors | passed; screenshot `docs/screenshots/links-0.10.png` |
| 2026-12-12 | 0.9.0: `pytest` (agents: tool subsets, budget stop, approval inside a run, stop while waiting and during a step, `agent_start` from chat, scheduled task by an agent, interrupted at startup; monitors: SSRF guard, change and word detection) | 155 passed, 2 skipped |
| 2026-12-12 | 0.9.0: Chromium with a demo model: Agents pop-up, start a Onderzoeker run → live steps and text, badge and panel pulse, Stop → "gestopt", Open gesprek; two monitors listed, "nu controleren"; no page errors | passed; screenshot `docs/screenshots/agents-0.9.png` |
| 2026-12-12 | 0.9.0: agent runs with a real model and real web pages | **not verified here** (no API key, no open internet); live test on the laptop |
| 2026-12-11 | Owner's Windows laptop (Python 3.12, Node 26): install per docs/INSTALLATIE-WINDOWS.md, login, live chat with the Anthropic API | works after two fixes found here: chat crashed without a time zone database (added `tzdata`), and token/hash mix-ups (added `check` and `new-token --save`) |

## Manual acceptance checklist (run once a key is configured)

1. "Hoeveel is 18 × 1450 inclusief 21% btw?" → uses `calculate`, answers in Dutch.
2. "ਅੱਜ ਕਿਹੜੀ ਤਰੀਕ ਹੈ?" → uses `current_time`, answers in Gurmukhi.
3. "Remember that I prefer reports in English" → memory item of kind `preference` appears in Memory.
4. "Write a file plan.md with a 3-step plan" → approval card appears; decline with a note → AURIX acknowledges and does not retry.
5. System page shows non-zero spend; Audit page shows "Hash chain intact".
6. "Wat is vandaag de wisselkoers euro–dollar?" → text appears live, "Searching the web" shows, answer lists sources.
7. "Zoek recente wetenschappelijke artikelen over warmtepompen in oude woningen" → uses `science_search`, cites papers.
8. Upload a PDF with 📎 and ask for a summary → `workspace_read` on `documents/...`, summary in the reply.
9. "Maak hier een rapport van en bewaar het" → a file appears in `workspace/reports` with a sources section.
10. Save "Mijn moeder is jarig op 14 maart", start a new conversation and ask "When is mum's birthday?" → found (System page shows "semantic + keyword search").
11. System page → "Back up now" → a new zip appears; `python -m aurix.backup list` shows it.
12. System page → Voice shows "Ready" → 🎤 in the composer: say "Hoeveel is twaalf keer drie?" → the text appears and is sent; with 🔊 on the reply is read aloud.
13. System page → "Listen for “AURIX”" → say "AURIX, hoe laat is het?" → spoken answer; then within 8 s "En in India?" (no wake word) → answered.
14. Say "AURIX, maak een bestand plan.md" → AURIX says the approval waits in the console; nothing is written until approved there.
15. Say a Punjabi question after "AURIX" → it appears in Gurmukhi in the 🎙 conversation; AURIX says (in Dutch) the answer is in the console.
16. Ask "AURIX, vertel iets over de geschiedenis van Antwerpen" and say "stop" (or "AURIX") while it speaks → it stops within about a second, beeps, and answers your next question without "AURIX". The core turns gold.
17. Say a Dutch question → the reply is only in Dutch (no English repeat).
18. Say "AURIX, herinner me over twee minuten om water te drinken" → after two minutes AURIX says "Herinnering: …", Planning shows the notification and the badge.
19. Type "Geef me elke werkdag om 7 uur een korte briefing met het weer in Antwerpen" → approval card shows the schedule; approve → listed on Planning; ▶ runs it now → result notification with "Open gesprek".
