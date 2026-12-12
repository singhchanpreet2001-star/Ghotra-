"""The agents AURIX can run (M4 part 2). Each is plain AURIX with a focused instruction, a subset of the tools,
a step limit and a budget per run. They cannot start other agents. See docs/adr/0008-agents.md."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    id: str
    name: str  # Dutch, shown in the console
    icon: str
    description: str  # Dutch, shown in the console
    instruction: str  # added to the system prompt
    tools: frozenset[str]
    web: bool
    budget_eur: float
    max_steps: int
    tier: str | None = None


COMMON = (
    "You are running as an AURIX agent: the owner gave you one objective and is not watching. Work through it on"
    " your own, step by step, with the tools you have. You cannot ask questions; when something is unclear, make a"
    " sensible, stated assumption. Actions that need approval wait for the owner. Stop when the objective is met."
    " Finish with a clear result for the owner: what you found or did, what is uncertain, and the sources. Write the"
    " result in the language of the objective."
)

PROFILES: dict[str, Profile] = {
    p.id: p
    for p in [
        Profile(
            "research",
            "Onderzoeker",
            "🔎",
            "Zoekt een onderwerp grondig uit op het web en in wetenschappelijke bronnen, vergelijkt bronnen en "
            "bewaart een rapport met alle bronnen.",
            COMMON + " Role: researcher. Search broadly first, then read the best sources (web_fetch, science_search,"
            " uploaded documents). Prefer official and primary sources; compare where they disagree. Use calculate"
            " for numbers. Save a report with report_save, listing every source, then summarise it for the owner"
            " in at most 12 lines with the report's file name.",
            frozenset(
                {
                    "science_search",
                    "workspace_list",
                    "workspace_read",
                    "report_save",
                    "memory_search",
                    "calculate",
                    "current_time",
                    "weather",
                }
            ),
            web=True,
            budget_eur=0.60,
            max_steps=16,
        ),
        Profile(
            "assistant",
            "Persoonlijke assistent",
            "🗂",
            "Regelt praktische zaken: plant herinneringen, zoekt iets op, gebruikt je geheugen en het weer, en "
            "maakt een overzicht of briefing.",
            COMMON
            + " Role: personal assistant. Use memory to know the owner's context, and remember new durable facts."
            " Plan reminders with reminder_set when the objective asks for it. Keep the result short and practical.",
            frozenset(
                {
                    "memory_search",
                    "memory_save",
                    "memory_forget",
                    "reminder_set",
                    "schedule_list",
                    "weather",
                    "calculate",
                    "current_time",
                    "workspace_list",
                    "workspace_read",
                }
            ),
            web=True,
            budget_eur=0.25,
            max_steps=10,
        ),
        Profile(
            "qa",
            "Controleur",
            "✅",
            "Controleert een tekst, rapport of bewering: wat klopt, wat niet, wat ontbreekt — met bronnen. Een "
            "tweede mening op het werk van AURIX of van iemand anders.",
            COMMON
            + " Role: quality checker. Check the material in the objective (or the workspace file it names) claim by"
            " claim: verify facts and numbers against reliable sources and recompute figures with calculate. Report"
            " per claim: correct / incorrect / unverifiable, with the source; then what is missing and an overall"
            " verdict. Do not rewrite the material unless asked.",
            frozenset({"science_search", "workspace_list", "workspace_read", "calculate", "current_time"}),
            web=True,
            budget_eur=0.40,
            max_steps=14,
        ),
    ]
}
