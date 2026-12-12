# ADR 0011 – Right hand: business profile, opportunities, follow-ups, briefing

Status: accepted (2026-12-12, AURIX 0.14.0)

## Context
The owner's goal (ROADMAP "North star"): a JARVIS-like right hand that knows the business, finds opportunities
itself, helps run the business and carries work through — not a generic chatbot. Until 0.13 AURIX knew the business
only through scattered memory items and acted only when asked.

## Decision
* **Business profile** (`business_profile`, one row, 11 fields: company, activity, region, customers, assets,
  numbers, goals, challenges, look_for, avoid, notes). Edited in the console ("Mijn bedrijf") or by AURIX with
  `business_profile_update` when the owner states a change (Level 1, audited with the conversation as actor).
  A compact version (≤1400 characters) goes into the context of every turn and every agent run.
* **Opportunities** (`opportunities`): kind, summary, why it fits, next step, source link (http/https only),
  deadline, value; deduplicated by source URL (or title) so a weekly scan updates instead of repeating; the owner's
  status (new / interested / dismissed / done) is kept. "Ik ga ermee aan de slag" turns one into a follow-up.
* **Follow-ups** (`followups`): open work with an optional due date and who acts (owner or AURIX). Open ones
  (overdue marked) are in the turn context, so AURIX brings them up when relevant.
* **Agents**: *Kansenzoeker* (web on, €0.80, 22 steps) reads the profile and saved opportunities, searches tenders,
  subsidies, customers/partners, prices and rules for this business and region, and saves only opportunities it
  read at the source. *Briefing* (fast tier, no web, €0.15) assembles follow-ups, new opportunities, schedule and
  weather into a two-minute briefing. Both can run on a schedule from "Mijn bedrijf" (weekly Monday 08:00;
  weekdays 07:30) as ordinary scheduled tasks.
* **System prompt**: a "Right hand" section — use the profile, take initiative within permissions, record
  commitments as follow-ups, save concrete opportunities, prepare and propose but never contact, buy or commit
  without the approvals the tools require.
* All new tools are Level 1: they only change AURIX's own notes. Anything that reaches the outside world keeps its
  level (web search is read-only; there is still no mail/messaging/payment tool).

## Consequences
* Every turn carries the profile and open follow-ups: roughly 300–600 extra input tokens per turn when filled in.
* Opportunity quality depends on the web and on the profile; the agent is told never to invent tenders, amounts or
  deadlines and to say what it could not verify. Amounts and deadlines must be checked at the source before acting.
* Profile text goes to the model provider as context, like any message; the console says not to put passwords or
  account numbers in it. TMS data is still not read (OPEN_QUESTIONS #9).
