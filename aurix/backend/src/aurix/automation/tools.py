"""Tools for reminders and scheduled tasks.

* `reminder_set`, `schedule_list`, `schedule_cancel`: Level 1. A reminder only reminds the owner; cancelling
  only removes something.
* `task_schedule`: Level 2. A scheduled task makes AURIX work on its own later (model calls, tools, cost), so
  the owner approves it once, seeing the instruction and the schedule. Each run still asks approval for any
  Level-2/3 action it wants to take.
"""

from __future__ import annotations

from typing import Any

from aurix.agents.profiles import AGENT_IDS
from aurix.automation.schedule import REPEATS, ScheduleError, describe, validate
from aurix.automation.scheduler import Scheduler
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

_WHEN = {
    "type": "string",
    "description": "First time, in the owner's local time zone, as YYYY-MM-DDTHH:MM (use the current time from "
    "the turn context to resolve 'tomorrow at 9', 'in 20 minutes', 'every Monday').",
}
_REPEAT = {"type": "string", "enum": list(REPEATS), "description": "none = once."}
_EVERY = {"type": "integer", "description": "Repeat every N hours/days/weeks/months (default 1)."}
_LANG = {"type": "string", "enum": ["nl", "en", "pa"], "description": "Language the owner used."}


def _svc(ctx: ToolContext) -> Scheduler:
    svc = ctx.services.get("scheduler")
    if svc is None:
        raise ToolError("the scheduler is not available")
    return svc


def _raw(args: dict[str, Any]) -> dict[str, Any]:
    return {"start": args.get("when", ""), "repeat": args.get("repeat", "none"), "every": args.get("every") or 1}


def _schedule(args: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate(_raw(args))
    except ScheduleError as e:
        raise ToolError(str(e)) from e


async def _reminder(args: dict[str, Any], ctx: ToolContext) -> str:
    sch = _schedule(args)
    try:
        job = await _svc(ctx).create(
            "reminder",
            str(args["text"])[:60],
            str(args["text"]),
            sch,
            language=str(args.get("language") or "nl"),
            created_by=f"conversation:{ctx.conversation_id}"[:64],
        )
    except ValueError as e:
        raise ToolError(str(e)) from e
    return f"Reminder {job.id} set: {describe(sch)}. AURIX will say it aloud and show a notification."


async def _task(args: dict[str, Any], ctx: ToolContext) -> str:
    sch = _schedule(args)
    try:
        job = await _svc(ctx).create(
            "task",
            str(args["title"]),
            str(args["instruction"]),
            sch,
            language=str(args.get("language") or "nl"),
            created_by=f"conversation:{ctx.conversation_id}"[:64],
            agent=args.get("agent") or None,
        )
    except ValueError as e:
        raise ToolError(str(e)) from e
    return f"Scheduled task {job.id} created: {describe(sch)}. Results appear as notifications."


async def _list(args: dict[str, Any], ctx: ToolContext) -> str:
    jobs = await _svc(ctx).jobs()
    if not jobs:
        return "Nothing scheduled."
    return "\n".join(
        f"- {j.kind} {j.id}: {j.title} — {describe(j.schedule)}; next {j.next_run:%Y-%m-%d %H:%M} UTC"
        if j.next_run
        else f"- {j.kind} {j.id}: {j.title}"
        for j in jobs
    )


async def _cancel(args: dict[str, Any], ctx: ToolContext) -> str:
    if not await _svc(ctx).delete(str(args["id"]), actor=f"conversation:{ctx.conversation_id}"[:64]):
        raise ToolError("nothing scheduled with that id (use schedule_list)")
    return f"Cancelled {args['id']}."


def _task_summary(a: dict[str, Any]) -> str:
    try:
        when = describe(_raw(a))
    except ScheduleError:
        when = f"{a.get('when')} ({a.get('repeat')})"
    by = f" (agent: {a['agent']})" if a.get("agent") else ""
    return f"Scheduled AI task{by} “{a.get('title')}”, {when}: {a.get('instruction')}"


automation_tools = [
    Tool(
        "reminder_set",
        "Set a reminder for the owner, once or repeating. At that moment AURIX says it aloud on the laptop (when "
        "voice is on) and shows a notification. Write `text` as what should be said, in the owner's language.",
        {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "when": _WHEN,
                "repeat": _REPEAT,
                "every": _EVERY,
                "language": _LANG,
            },
            "required": ["text", "when", "repeat", "language"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _reminder,
        "automation",
    ),
    Tool(
        "task_schedule",
        "Schedule an AI task that AURIX runs on its own at a set time, once or repeating (e.g. a morning briefing, "
        "a weekly summary, checking a web page). Each run is a new conversation with the same tools and permission "
        "levels; its result arrives as a notification. Needs the owner's approval. `instruction` must be "
        "self-contained: the run does not see this conversation.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "instruction": {"type": "string"},
                "when": _WHEN,
                "repeat": _REPEAT,
                "every": _EVERY,
                "language": _LANG,
                "agent": {
                    "type": "string",
                    "enum": list(AGENT_IDS),
                    "description": "Optional: let this agent do each run (research = thorough research with a "
                    "report, assistant = practical planning, qa = checking). Leave out for plain AURIX.",
                },
            },
            "required": ["title", "instruction", "when", "repeat", "language"],
            "additionalProperties": False,
        },
        PermissionLevel.CONFIRMATION_REQUIRED,
        _task,
        "automation",
        summarize=_task_summary,
    ),
    Tool(
        "schedule_list",
        "List the owner's upcoming reminders and scheduled tasks, with their ids.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _list,
        "automation",
    ),
    Tool(
        "schedule_cancel",
        "Cancel (delete) a reminder or scheduled task by id (get ids with schedule_list).",
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _cancel,
        "automation",
    ),
]
