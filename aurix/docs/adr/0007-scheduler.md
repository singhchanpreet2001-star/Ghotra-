# ADR 0007 – Reminders, scheduled tasks and notifications inside Core

**Status:** accepted (2026-12-12). Implements the first part of ADR 0004.

## Context
M4 asks for reminders, recurring reports and a notification center. ADR 0004 chose a built-in scheduler over
n8n. The owner talks to AURIX mostly by voice in Dutch, so "AURIX, herinner me morgen om 9 uur aan de factuur"
must just work, and a reminder must be heard, not only shown.

## Decision
* **One `jobs` table** for two kinds: a *reminder* (AURIX says a text) and a *task* (AURIX runs an instruction
  as a normal turn). A schedule is a small dict: local start time plus `none | hourly | daily | weekdays |
  weekly | monthly` and `every n`. Local wall-clock time in the owner's time zone, so 07:00 stays 07:00 across
  daylight saving. No cron syntax: the model and the console both produce the same simple form.
* **Worker inside Core**, checking every 15 s. `next_run` is advanced *before* a job runs, so a crash or restart
  never repeats an occurrence. A run missed while the laptop was off is done late if it is at most
  `AURIX_SCHEDULER_CATCH_UP_HOURS` (6) late, otherwise reported as missed; never more than once.
* **Permissions:** `reminder_set`, `schedule_list`, `schedule_cancel` are Level 1 (a reminder only reminds;
  cancelling only removes). `task_schedule` is Level 2: the owner approves once, seeing instruction and
  schedule, because a task makes AURIX spend money and act on its own later. Every run is an ordinary turn in its
  own conversation ("⏰ title") with the same tools and levels, so any Level-2/3 action in a run waits for
  approval and a notification says so. The owner creating a job in the console is the owner's own decision and
  needs no extra step.
* **Notifications** table; the console shows them on a Planning page with a badge, plays a chime, and shows a
  desktop notification (browser permission). Reminders and task results are spoken through the voice listener
  when the voice is ready (`AURIX_REMINDERS_SPEAK`); without a voice for the language (Punjabi) a short Dutch
  sentence says to look in the console.

## Consequences
* Reminders only fire while `aurix-server` runs: on a laptop that is off they are late or missed (reported).
  The always-on machine of M5 removes this; phone push notifications are M5 as well.
* A scheduled task costs model tokens on each run; its cost is shown per run and counts toward the monthly
  budget, which stops runs when reached.
* Not yet: webhooks and event triggers ("new mail from X"), monitors that compare results between runs, and
  agents; these are M4 part 2.
