# ADR 0008 – Agents and page monitors (M4 part 2)

Status: accepted, 2026-12-12

## Context
M4 asks for agents (Research, Personal Assistant, QA) that work on an objective by themselves, plus monitors. They must not get more power than chat already has, must not run up costs, and the owner must be able to follow and stop them.

## Decision
* **An agent run is a normal AURIX conversation** run by the same orchestrator tool loop, with an `AgentSpec`: an extra role instruction, an allow-list of tools (others are not even offered, and a call to one is refused as "Unknown tool"), web search only if the profile allows it, a step limit and a per-run budget in euros. No new execution path, so permission levels, the audit log and the monthly budget apply unchanged.
* **Three profiles** (`agents/profiles.py`): Onderzoeker (web + scholarly search, documents, reports; €0.60, 16 steps), Persoonlijke assistent (reminders, memory, weather; €0.25, 10 steps), Controleur (web, documents, read-only; €0.40, 14 steps). No profile has `agent_start`: agents cannot start agents.
* **Approvals still pause.** A Level-2/3 action inside a run waits for the owner (status "wacht op jou"); deciding resumes the run.
* **Starting:** from the console (the owner's own click, so no extra approval) or from chat via the `agent_start` tool (Level 2: the card shows agent, budget and objective). A scheduled task can be carried out by an agent.
* **Stopping:** checked before every model call; a run waiting for approval stops at once.
* **Concurrency:** at most `AURIX_AGENTS_MAX_PARALLEL` (2) runs at the same time, others queue; a budget above `AURIX_AGENTS_MAX_BUDGET_EUR` (€2) is refused. Runs that were busy when the server stopped are marked "onderbroken" at startup (not silently resumed).
* **Page monitors** do not use the model at all: fetch the page, reduce it to text, compare a hash, notify with a short diff or when a watched word appears. URL checks: http(s) only, no credentials, no internal hosts or private IP addresses (checked again after DNS and at every redirect), 2 MB cap, at most every 30 minutes.

## Consequences
* Cheap and predictable: an agent can never spend more than its run budget (checked before each model call; one call can overshoot by its own cost).
* Agents are as safe as chat, not safer: a prompt-injected web page can still make an agent *propose* an action, which then waits for approval.
* Not yet: webhooks/event triggers, MCP client, conversation summaries into memory (M4 part 3).
