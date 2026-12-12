# ADR 0012 – Mail (read + drafts, no sending) and read-only TMS totals

Status: accepted (2026-12-12, AURIX 0.15.0)

## Context
The owner chose: mail = read and write drafts; TMS = totals only, no customer names. The business mail is a
Google mailbox (the Ghotra TMS already reads it over IMAP with an app password). The TMS runs on Railway, has only
cookie logins for people, and its `/api/data` returns everything including drivers' personal data.

## Decision
* **Mail over IMAP with an app password**, not OAuth: no Google Cloud project or consent screen for the owner to
  set up, works for Gmail, Google Workspace and any IMAP mailbox, revocable in one click. Python's imaplib (no new
  dependency) with a verifying TLS context. One connection per call (simple, no idle sockets).
* **No sending at all**: drafts are appended to the special-use `\Drafts` folder (found via LIST; fallback
  `[Gmail]/Drafts`), threaded with In-Reply-To/References. The owner sends from Gmail. This removes the main
  risk of mail access (an injected mail making AURIX send data out) by construction, not by prompt.
* Levels: reading Level 1 (the owner's own data, output wrapped as untrusted), `mail_draft` Level 2 (writes into
  the mailbox; the approval card shows recipient, subject and text and says it will not be sent).
* **TMS**: a dedicated `GET /api/aurix/summary` in the TMS, active only when `AURIX_READ_KEY` is set; bearer key,
  SHA-256 + timingSafeEqual, 10 failures → 15-minute block per address; returns counts and amounts only. AURIX's
  `tms_summary` tool (Level 1) calls it over https.
* New agent **Mailassistent** (no web) and mail/TMS tools for Briefing, Kansenzoeker and the personal assistant.

## Consequences
* The TMS change must be deployed (merge to the branch Railway builds) and the key set on both sides.
* App passwords need 2-step verification; a Workspace admin can disable them (then OAuth would be needed).
* Mail text sent to the model goes to the model provider like any message; AURIX reads only what a task needs.
* Customer-level analysis from the TMS is deliberately not possible with totals only; that needs a new owner
  decision.
