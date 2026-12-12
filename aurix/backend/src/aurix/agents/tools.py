"""Tools for the main AURIX conversation to use agents.

* `agent_start`: Level 2. An agent works on its own and costs money, so the owner approves it once, seeing the
  agent, the objective and the budget cap. Inside the run every Level-2/3 action still asks approval.
* `agent_runs`: Level 1. Lists runs and their results.
Agents themselves do not have these tools, so an agent cannot start other agents.
"""

from __future__ import annotations

from typing import Any

from aurix.agents.profiles import PROFILES
from aurix.agents.service import AgentError, AgentService
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

_STATUS = {
    "queued": "queued",
    "running": "working",
    "awaiting_approval": "waiting for the owner's approval",
    "done": "done",
    "stopped": "stopped by the owner",
    "budget": "stopped: budget of the run reached",
    "failed": "failed",
    "interrupted": "interrupted (AURIX was stopped)",
}


def _svc(ctx: ToolContext) -> AgentService:
    svc = ctx.services.get("agents")
    if svc is None:
        raise ToolError("agents are not available")
    return svc


async def _start(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        run = await _svc(ctx).start(
            str(args["agent"]),
            str(args["objective"]),
            budget_eur=args.get("budget_eur"),
            created_by=f"conversation:{ctx.conversation_id}"[:64],
        )
    except AgentError as e:
        raise ToolError(str(e)) from e
    p = PROFILES[run.agent]
    return (
        f"Agent run {run.id} started: {p.name}, budget EUR {run.budget_eur:.2f}. It works in the background; the"
        " result arrives as a notification and can be read with agent_runs. Tell the owner it is under way."
    )


async def _runs(args: dict[str, Any], ctx: ToolContext) -> str:
    svc = _svc(ctx)
    if args.get("id"):
        run = await svc.get(str(args["id"]))
        if run is None:
            raise ToolError("no agent run with that id")
        runs = [run]
    else:
        runs = await svc.runs(limit=8)
    if not runs:
        return "No agent runs yet."
    lines = []
    for r in runs:
        p = PROFILES.get(r.agent)
        name = p.name if p else r.agent
        line = f"- {r.id} · {name} · {_STATUS.get(r.status, r.status)} · EUR {r.spent_eur:.3f} · {r.title}"
        if args.get("id") and r.result:
            line += f"\n\nResult:\n{r.result[:6000]}"
        lines.append(line)
    return "\n".join(lines)


def _summary(a: dict[str, Any]) -> str:
    p = PROFILES.get(str(a.get("agent")))
    budget = a.get("budget_eur") or (p.budget_eur if p else None)
    name = p.name if p else a.get("agent")
    return (
        f"Start agent {name} (max EUR {budget:.2f}): {a.get('objective')}"
        if budget
        else f"Start agent {name}: {a.get('objective')}"
    )


_AGENTS = "; ".join(f"{p.id} = {p.name}: {p.description}" for p in PROFILES.values())

agent_tools = [
    Tool(
        "agent_start",
        "Start an AURIX agent that works on its own in the background on one objective, and reports back with a "
        f"notification. Agents: {_AGENTS}. Use it for work that takes many steps (thorough research, checking a "
        "report, practical planning). Needs the owner's approval. Write `objective` self-contained and in the "
        "owner's language: the agent does not see this conversation.",
        {
            "type": "object",
            "properties": {
                "agent": {"type": "string", "enum": list(PROFILES)},
                "objective": {"type": "string"},
                "budget_eur": {"type": "number", "description": "Maximum cost of this run; default per agent."},
            },
            "required": ["agent", "objective"],
            "additionalProperties": False,
        },
        PermissionLevel.CONFIRMATION_REQUIRED,
        _start,
        "agents",
        summarize=_summary,
    ),
    Tool(
        "agent_runs",
        "List recent agent runs with their status and cost, or read one run's result by id.",
        {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _runs,
        "agents",
    ),
]
