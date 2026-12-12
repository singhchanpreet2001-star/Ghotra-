# AURIX Security & Privacy

AURIX will eventually see your conversations, files, finances, home and business. It is designed so that a mistake by the model, a malicious web page or a stolen device cannot turn into an irreversible action.

## Threat model (summary)

| Threat | Main controls |
|---|---|
| Prompt injection via websites, documents, e-mail | External content wrapped as untrusted with a random boundary; system prompt forbids following embedded instructions; **consequential tools need owner approval regardless of what the model was told** |
| Model error / over-eager autonomy | Permission levels enforced by the tool definition; bounded tool loop; budget guard; cancel |
| Stolen or leaked access token | Only the token's SHA-256 is stored; localhost binding; VPN for remote access; passkeys + per-device sessions in M5 |
| Leaked API keys | Keys only in `.env` / environment (never in DB, memory, logs, audit or API responses); `SecretStr` in config; audit redaction |
| Secrets stored in memory | Memory refuses credential- and IBAN-like content |
| Generated code harming the host | No code execution in M1; from M7 only in a disposable container without network and with resource limits |
| Tampering with history | Hash-chained audit log; chain status visible in the console |
| Data loss | PostgreSQL volume; encrypted off-site backups with tested restore (M5) |
| Always-on microphone privacy | Wake word and VAD run locally; no audio leaves the device before a wake event or push-to-talk; with local STT only text leaves (M3) |

## Permission levels

* **Level 1 – autonomous:** research, calculations, reading approved data, writing memory notes, drafting.
* **Level 2 – confirmation required:** writing/overwriting files, sending messages, installing software, publishing, controlling devices, deleting memory.
* **Level 3 – explicit authorization:** payments, purchases, contracts, account changes, deleting important data. The owner must type `AUTHORIZE <tool>`; from M5 a fresh passkey assertion is also required.

A tool's level is fixed in code. The model cannot change it, and the owner can only *raise* specific integrations' levels (e.g. mark one lamp as L1) through configuration, which is audited.

## Data handling

* Data stays on the owner's machine (PostgreSQL + workspace volume), except the text sent to the model provider for each request.
* Outlook (0.16.0): Microsoft Graph with a public-client device-code sign-in; delegated scopes Mail.ReadWrite, User.Read, offline_access only (no Mail.Send). The rotating refresh token is stored in `./data/outlook_token.json` (file mode 600 where supported; on Windows protected by the user profile) and is covered by the encrypted backups like the rest of `./data`; `outlook logout` deletes it, and access can be revoked at account.microsoft.com.
* Mail (0.15.0): IMAP with an app password kept in `.env` (revocable at myaccount.google.com). Certificates are verified (Python's imaplib default does not). Reading is Level 1, writing a draft Level 2; there is no SMTP and no send tool, so a prompt injection in a mail cannot make AURIX send anything; mail content is wrapped as untrusted data and the Mailassistent is told never to follow instructions inside mail.
* Ghotra TMS (0.15.0): the TMS endpoint `/api/aurix/summary` exists only when `AURIX_READ_KEY` (≥24 characters) is set; it compares SHA-256 digests in constant time, blocks an address for 15 minutes after 10 failures, and returns totals only (no names, addresses, driver data or documents). AURIX requires https for a non-local TMS address.
* Business profile (0.14.0): stored locally; a short version is sent to the model as context with each turn, like any message. The console warns not to put passwords or account numbers in it. The business tools are Level 1 and only change AURIX's own notes (audited); opportunity links must be http(s) and are opened with `rel=noopener noreferrer`.
* Anthropic API: inputs/outputs are processed under Anthropic's commercial terms (not used for training by default). Do not paste third-party personal data you are not allowed to process; GDPR obligations for customer data of the transport business still apply.
* The owner can delete any conversation and any memory item; deletions are recorded in the audit log (the log keeps the fact of deletion, not the content).
* The audit log stores tool inputs (redacted for key-like fields) so actions can be reviewed.

## Research and documents (M2)

* Web search and fetch are executed by Anthropic; AURIX never fetches arbitrary URLs itself. Web content reaches the model as tool results, which the system prompt treats as data. Searches and fetches are capped per call (`AURIX_WEB_MAX_*`) and costed in the budget.
* Science search contacts only `api.openalex.org` and `export.arxiv.org` over HTTPS, sending only the search terms (and the optional `AURIX_OPENALEX_MAILTO`).
* Uploads: allow-listed file types, size limit (`AURIX_MAX_UPLOAD_MB`), file names sanitised, stored only inside `workspace/documents`, never executed; files that cannot be read are deleted again. Their text is wrapped as untrusted when read.
* Source links in the console are shown only for http/https URLs and open with `rel="noopener noreferrer"`.
* Uploading a document sends its text to the model provider when AURIX reads it; do not upload documents you may not share with Anthropic.

## Memory indexing and backups (M2 part 2)

* Memory embeddings are computed locally; memory content is not sent anywhere for indexing. The model is downloaded once from Hugging Face.
* Backups contain the whole database and workspace in plain (unencrypted) zip files. Keep the backup folder private. Placing it in a synced cloud folder copies all AURIX data to that provider. Encrypted backups are planned with M5.
* Restore only from the command line while AURIX is stopped; archives are checked for path traversal, and the current state is backed up first.

## Voice (M3)

* Speech recognition and synthesis run locally. Audio is processed in memory and never written to disk; only the recognised text enters the conversation (and is sent to the model provider like any message).
* Hands-free listening is off by default and is switched on by the owner (console or `AURIX_VOICE_LISTEN`). While on, every utterance near the microphone is transcribed locally to look for "AURIX".
* Anyone within earshot can give AURIX a Level-1 command by voice (questions, web search, saving memories or reports). **Voice never approves Level-2/3 actions**: those wait for the owner in the console. Switch hands-free off when others are around if that matters.
* A transcript is ordinary input: a TV or video saying "AURIX, …" is treated as a command. The approval gate is the control for anything consequential.
* While AURIX speaks, short windows of the microphone are also transcribed (in memory) to hear "AURIX"/"stop". Interrupting only stops speech; it can never approve or start anything by itself. `/api/voice/state` and `/api/voice/stop` need the owner token like every other endpoint.

## Reminders and scheduled tasks (M4)

* Setting, listing and cancelling reminders is Level 1. Scheduling an AI task is Level 2: the approval card shows the instruction and the schedule. A run is an ordinary turn: any Level-2/3 action it wants waits for the owner; nothing is approved in advance.
* Runs count toward the monthly budget and stop when it is reached; each run's cost is shown.
* Every create, pause, delete and run is in the audit log (`job.*`). Reminder texts and task results are stored in the AURIX database like conversations.

## Weather and the HUD (0.8.0)

* The weather comes from Open-Meteo (api.open-meteo.com) over HTTPS. Only the configured coordinates (and, for the weather map, the fixed coordinates of Belgian cities and towns that ship with AURIX) and the time zone are sent: no name, token, account or conversation content. The answer is parsed as numbers and fixed codes; no text from it reaches the model as instructions. Switch it off with `AURIX_WEATHER_ENABLED=false`.
* The map's borders are bundled with the console (no map tiles or third-party scripts are loaded).
* `GET /api/hud` and `GET /api/weather/map` need the owner token, like every other API call.

## Agents and page monitors (0.9.0)

* An agent run uses the same tool loop as chat: same permission levels, audit log and monthly budget. Each profile gets only an allow-list of tools (others are not offered and are refused if called); web access only where the profile needs it. No profile can start an agent (no recursion).
* Each run has a step limit and a euro budget, checked before every model call; max budget per run `AURIX_AGENTS_MAX_BUDGET_EUR`, max parallel runs `AURIX_AGENTS_MAX_PARALLEL`. Level-2/3 actions inside a run wait for the owner. Starting an agent from chat is Level 2; the owner's own click in the console is the approval. Runs interrupted by a restart are not resumed automatically.
* Web content an agent reads is untrusted input, as in chat: it can at most make the agent *propose* an action, which then needs approval.
* Page monitors never call the model. Only http(s) URLs without credentials; localhost, internal names and private/reserved IP addresses are refused, also after DNS resolution and at each redirect (max 5); pages are capped at 2 MB; minimum interval 30 minutes. Adding a monitor from chat is Level 2. Page text is stored in the AURIX database only to compare.

## Webhooks, MCP servers and summaries (0.10.0)

* **Webhooks** are created only by the owner in the console. Each has a random 32-byte secret, shown once; only its SHA-256 hash is stored and compared in constant time. Unknown hook and wrong secret both answer 404; paused hooks 409; bodies over 64 KB 413; more than one call per 10 s 429. The body is wrapped as untrusted data below the owner's own instruction; any Level-2/3 action it leads to waits for approval. Every call is in the audit log (`webhook.call`). AURIX listens on 127.0.0.1 by default, so only programs on the laptop can reach a hook until remote access (M5) is set up.
* **MCP servers** are added only by the owner, in `backend/mcp_servers.json` (ignored by git; can hold server-specific tokens in `env`). A local server is a program AURIX starts: add only servers you trust. Each tool gets a level (default Level 2, 0 = off); results are wrapped as untrusted. Local servers get a minimal environment (no AURIX keys) plus the `env` given for them. Agents cannot use MCP tools.
* **Summaries** send only the visible text of the owner's and AURIX's messages to the fast model (no tool results, so external content cannot plant memories), are refused when they look like credentials, are marked with their source, and respect the monthly budget. Switch off with `AURIX_SUMMARIES_ENABLED=false`.

## Off-site backups and remote access (0.11.0)

* Off-site copies are encrypted with AES-256-GCM using a random 256-bit key (`AURIX_BACKUP_KEY`, in `.env` only; never shown by the API). Files are split into chunks; each chunk's number and a last-chunk flag are authenticated, so tampering, reordering or truncation is detected. The cloud provider sees only ciphertext and file sizes/dates. Lose the key and the copies cannot be restored: the owner keeps a second copy in a password manager.
* Every copy is test-restored (decrypted, zip checked, SQLite `integrity_check`) before it counts as good; failures are shown in the health panel and the audit log (`backup.offsite_failed`).
* Remote access goes through Tailscale (`tailscale serve`): AURIX keeps listening on 127.0.0.1 only, Tailscale adds HTTPS and only devices signed in to the owner's tailnet can reach it. Nothing is opened on the router. Do not use `tailscale funnel` (that would put AURIX on the public internet).

## Devices, passkeys and push (0.12.0)

* Signing in exchanges the owner token for a random per-device session token (only its SHA-256 is stored); the browser keeps only that. Devices can be signed out one by one; the owner token keeps working (scripts, recovery) and is rotated with `new-token --save`. Failed sign-ins are rate-limited (10 per minute) and audited (`auth.failed`).
* Passkeys (WebAuthn, user verification required): only public keys are stored, bound to the address (RP ID) they were made on; each challenge is single-use and expires after 5 minutes; the browser's origin is verified, so a phishing site cannot use them. With a passkey for the address in use, approving a Level-3 action also needs a fresh passkey check (`approval.passkey` in the audit log), on top of typing `AUTHORIZE <tool>`.
* Web Push: messages are signed with AURIX's own VAPID key (in the data folder) and encrypted per device (RFC 8291); Apple/Google/Mozilla only relay ciphertext. Payloads hold the notification title and up to 300 characters. Subscriptions that the push service reports as gone are deleted.
* Pairing codes (0.12.1): 6 digits from `secrets`, only a hash kept in memory, one at a time, valid 5 minutes, single use, void after 5 wrong tries; failures count toward the sign-in rate limit and are audited. Only a signed-in device can create one.
* The service worker never caches `/api/` responses; it only keeps the app shell and the hashed build files.

## Known limitations (M1)

* Single owner, single static bearer token. The console keeps it in `localStorage`; an XSS bug in the console would expose it. Mitigation now: no third-party scripts, no HTML rendering of model output (plain text only), localhost binding. Planned: passkeys + HttpOnly session cookies (M5).
* Audit chain detects edits/deletions but an attacker with full DB access could rebuild the chain. Planned: periodically anchor the chain head off-host (M5).
* No rate limiting on the API (localhost-only for now).

## Reporting

This is a private project; record security issues as a GitHub issue marked `security` or tell the maintainer directly. Never put secrets in issues.
