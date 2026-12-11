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
* Anthropic API: inputs/outputs are processed under Anthropic's commercial terms (not used for training by default). Do not paste third-party personal data you are not allowed to process; GDPR obligations for customer data of the transport business still apply.
* The owner can delete any conversation and any memory item; deletions are recorded in the audit log (the log keeps the fact of deletion, not the content).
* The audit log stores tool inputs (redacted for key-like fields) so actions can be reviewed.

## Known limitations (M1)

* Single owner, single static bearer token. The console keeps it in `localStorage`; an XSS bug in the console would expose it. Mitigation now: no third-party scripts, no HTML rendering of model output (plain text only), localhost binding. Planned: passkeys + HttpOnly session cookies (M5).
* Audit chain detects edits/deletions but an attacker with full DB access could rebuild the chain. Planned: periodically anchor the chain head off-host (M5).
* No rate limiting on the API (localhost-only for now).

## Reporting

This is a private project; record security issues as a GitHub issue marked `security` or tell the maintainer directly. Never put secrets in issues.
