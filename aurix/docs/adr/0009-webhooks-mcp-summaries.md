# ADR 0009 – Webhooks, MCP servers and conversation summaries (M4 part 3)

Status: accepted, 2026-12-12

## Context
The last part of M4: other systems must be able to trigger AURIX (event triggers), AURIX must be able to use tools from external MCP servers, and what was said in a conversation should carry over to later ones.

## Decisions
**Webhooks.** The owner creates a hook in the console with an action: only notify (no AI), let AURIX handle it (a normal turn in a new conversation), or let an agent handle it. A caller POSTs to `/api/hooks/{id}` with the hook's secret (`X-AURIX-Secret` or `Authorization: Bearer`). The secret is 32 random bytes, shown once; only its SHA-256 is stored and compared in constant time. An unknown hook and a wrong secret both answer 404. Body max 64 KB, at most one call per 10 s per hook. The body is wrapped as untrusted data after the owner's own instruction; it never becomes the instruction. Everything AURIX then wants to do goes through the permission levels. Hooks are created only by the owner in the console (no chat tool), because a hook is a standing entry point.

**MCP client.** Servers are listed by the owner in `mcp_servers.json` (same shape as other MCP clients use). AURIX never adds a server itself: a local server is a program it starts. Each server gets its own long-lived session in its own task (the SDK binds sessions to the task that opened them). Every tool becomes `mcp_<server>_<tool>` with a level from the file (default Level 2, 0 = off); results are wrapped as untrusted; the API's strict schema mode is off for these tools because AURIX does not control their schemas. Local servers get the SDK's minimal environment plus the `env` given for that server, so AURIX's keys are not passed on. A server that fails to start is reported in the console and the status page; AURIX starts anyway. Agents do not get MCP tools (their tool lists are fixed per profile).

**Conversation summaries.** A conversation that has been quiet for `AURIX_SUMMARIES_IDLE_MINUTES` (30) with at least two owner messages is summarized by the fast model into one `project` memory item (source `summary:<conversation>`, tag `summary`). Only the visible text of owner and AURIX messages is sent: no tool results, so web pages and documents cannot plant memories. The model may answer NONE. When the conversation continues, the new summary replaces the old one (the old item stays as `outdated`). Agent runs are skipped. Respects the monthly budget. Also on demand: `POST /api/conversations/{id}/summarize`.

## Consequences
* AURIX on the laptop listens on 127.0.0.1 by default, so webhooks work from the same machine (scripts, Home Assistant on the laptop). From other devices it needs the M5 remote-access work (VPN); this is documented, not hidden.
* An MCP server can do whatever its program can do; the levels limit what AURIX asks it to do without approval, not the server itself. Owners should only add servers they trust.
* Summaries cost a fraction of a cent each and can be switched off (`AURIX_SUMMARIES_ENABLED=false`).
