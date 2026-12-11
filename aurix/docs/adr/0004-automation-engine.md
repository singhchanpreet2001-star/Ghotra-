# ADR 0004 – Automation engine: built-in scheduler first, n8n deferred

**Status:** accepted (2026-12-11)

## Context
AURIX needs scheduled tasks, event-driven workflows, reminders and monitors (M4). n8n is a capable workflow engine but is a second application with its own users, credentials store, database and security surface.

## Decision
Implement a small PostgreSQL-backed scheduler inside Core: a `jobs` table, an async worker, time/webhook/event triggers. Every automation runs through the orchestrator with a permission envelope fixed at creation, so approvals and auditing work identically to interactive use.

## Consequences
- One permission model and one audit trail for everything.
- Integrations with many SaaS products are not available out of the box; MCP servers (M4) cover much of that. If a specific integration is only practical in n8n, run n8n later as an isolated tool source called through a Level-2 tool.
