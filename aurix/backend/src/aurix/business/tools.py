"""Tools for the business profile, opportunities and follow-ups. All Level 1: they only change AURIX's own
notes about the owner's business (audited) and never contact anyone or spend money."""

from __future__ import annotations

from typing import Any

from aurix.business.service import FIELD_KEYS, FIELDS, OPP_KINDS, OPP_STATUS, BusinessError, BusinessService
from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError


def _svc(ctx: ToolContext) -> BusinessService:
    svc = ctx.services.get("business")
    if svc is None:
        raise ToolError("the business profile is not available")
    return svc


def _source(ctx: ToolContext) -> str:
    return f"conversation:{ctx.conversation_id}"[:64]


async def _profile_read(args: dict[str, Any], ctx: ToolContext) -> str:
    prof = await _svc(ctx).profile()
    lines = [f"{label} ({k}): {prof[k] or '—'}" for k, label, _ in FIELDS]
    return "\n".join(lines)


async def _profile_update(args: dict[str, Any], ctx: ToolContext) -> str:
    changes = {k: v for k, v in (args.get("changes") or {}).items() if v is not None}
    if not changes:
        raise ToolError("nothing to change")
    try:
        await _svc(ctx).update_profile(changes, actor=_source(ctx))
    except BusinessError as e:
        raise ToolError(str(e)) from e
    return f"Business profile updated: {', '.join(sorted(changes))}. The owner can see and edit it in 'Mijn bedrijf'."


async def _opp_save(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        o, created = await _svc(ctx).save_opportunity(
            str(args["title"]),
            str(args.get("kind") or "other"),
            str(args.get("summary") or ""),
            str(args.get("why") or ""),
            str(args.get("next_step") or ""),
            args.get("source_url") or None,
            args.get("deadline") or None,
            args.get("value") or None,
            found_by=_source(ctx),
        )
    except BusinessError as e:
        raise ToolError(str(e)) from e
    if created:
        return f"Opportunity {o.id} saved."
    return f"Already known as {o.id} (status {o.status}); details updated."


async def _opp_list(args: dict[str, Any], ctx: ToolContext) -> str:
    items = await _svc(ctx).opportunities(args.get("status") or None, limit=60)
    if not items:
        return "No opportunities saved yet."
    return "\n".join(
        f"- [{o.id}] ({o.kind}, {o.status}) {o.title}"
        + (f" — deadline {o.deadline}" if o.deadline else "")
        + (f" — {o.source_url}" if o.source_url else "")
        for o in items
    )


async def _fu_add(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        f = await _svc(ctx).add_followup(
            str(args["title"]),
            str(args.get("detail") or ""),
            args.get("due") or None,
            bool(args.get("owner_action", True)),
            source=_source(ctx),
            opportunity_id=args.get("opportunity_id") or None,
        )
    except BusinessError as e:
        raise ToolError(str(e)) from e
    return f"Follow-up {f.id} added" + (f", due {f.due}" if f.due else "") + "."


async def _fu_list(args: dict[str, Any], ctx: ToolContext) -> str:
    items = await _svc(ctx).followups(include_closed=bool(args.get("include_closed")))
    if not items:
        return "No open follow-ups."
    return "\n".join(
        f"- [{f.id}] {f.title} ({f.status}"
        + (f", due {f.due}" if f.due else "")
        + (", owner" if f.owner_action else ", AURIX")
        + ")"
        + (f": {f.detail[:200]}" if f.detail else "")
        for f in items
    )


async def _fu_close(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        f = await _svc(ctx).close_followup(str(args["id"]), str(args.get("status") or "done"))
    except BusinessError as e:
        raise ToolError(str(e)) from e
    if f is None:
        raise ToolError("no follow-up with that id")
    return f"Follow-up {f.id} marked {f.status}."


_DATE = {"type": "string", "description": "YYYY-MM-DD"}

business_tools = [
    Tool(
        "business_profile_read",
        "Read the owner's business profile in full (company, activity, customers, assets, goals, what "
        "opportunities to look for and what to avoid).",
        {"type": "object", "properties": {}, "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _profile_read,
        "business",
    ),
    Tool(
        "business_profile_update",
        "Update fields of the owner's business profile when the owner states something new about their "
        "business (e.g. 'we hebben nu 14 vrachtwagens'). Write the full new text of each changed field, keeping "
        "what is still true. Only what the owner said, never guesses.",
        {
            "type": "object",
            "properties": {
                "changes": {
                    "type": "object",
                    "properties": {k: {"type": "string"} for k in FIELD_KEYS},
                    "additionalProperties": False,
                }
            },
            "required": ["changes"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _profile_update,
        "business",
    ),
    Tool(
        "opportunity_save",
        "Save a concrete opportunity for the owner's business (tender, subsidy, potential customer or partner, "
        "price change, regulation with a deadline, relevant news). Include the source link, why it fits this "
        "business, and one concrete next step. Saving the same source again updates it.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "kind": {"type": "string", "enum": list(OPP_KINDS)},
                "summary": {"type": "string"},
                "why": {"type": "string", "description": "Why this fits the owner's business."},
                "next_step": {"type": "string"},
                "source_url": {"type": "string"},
                "deadline": _DATE,
                "value": {"type": "string", "description": "Estimated value or size, if known (e.g. 'subsidie 40%')."},
            },
            "required": ["title", "kind", "summary", "why", "next_step"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _opp_save,
        "business",
    ),
    Tool(
        "opportunity_list",
        "List saved opportunities (to avoid duplicates and to report on them).",
        {
            "type": "object",
            "properties": {"status": {"type": "string", "enum": list(OPP_STATUS)}},
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _opp_list,
        "business",
    ),
    Tool(
        "followup_add",
        "Add open work to the follow-up list: something the owner decided to do, a deadline, or something AURIX "
        "promised to come back to. owner_action=false when AURIX itself will do it.",
        {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "detail": {"type": "string"},
                "due": _DATE,
                "owner_action": {"type": "boolean"},
                "opportunity_id": {"type": "string"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _fu_add,
        "business",
    ),
    Tool(
        "followup_list",
        "List the open follow-ups (or all, with include_closed).",
        {"type": "object", "properties": {"include_closed": {"type": "boolean"}}, "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        _fu_list,
        "business",
    ),
    Tool(
        "followup_close",
        "Mark a follow-up done (or dropped) when the owner says it is finished.",
        {
            "type": "object",
            "properties": {"id": {"type": "string"}, "status": {"type": "string", "enum": ["done", "dropped", "open"]}},
            "required": ["id"],
            "additionalProperties": False,
        },
        PermissionLevel.AUTONOMOUS,
        _fu_close,
        "business",
    ),
]
