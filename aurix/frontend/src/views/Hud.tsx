/** The widgets of the AURIX home screen around the core: time, weather, system, planning, agents & tasks, updates. */
import type { ReactNode } from "react";
import type { AppNotification, Hud, Job } from "../api";
import { ACTIVE_RUN, RUN_STATUS_NL, STATUS_NL, ago, relative } from "../hud";
import { MiniBelgium } from "./WeatherMap";

export type HudView = "business" | "planning" | "agents" | "links" | "approvals" | "memory" | "audit" | "system";

export const VOICE_NL: Record<string, string> = {
  off: "spraak uit",
  idle: "stand-by",
  listening: "luistert",
  awake: "wakker",
  thinking: "denkt na",
  speaking: "spreekt",
};

const time = (d: Date, seconds = false) =>
  d.toLocaleTimeString("nl-BE", { hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}) });
const longDate = (d: Date) => d.toLocaleDateString("nl-BE", { weekday: "long", day: "numeric", month: "long" });
const deg = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}°`);

function week(d: Date): number {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  t.setUTCDate(t.getUTCDate() + 4 - (t.getUTCDay() || 7));
  return Math.ceil(((t.getTime() - Date.UTC(t.getUTCFullYear(), 0, 1)) / 86_400_000 + 1) / 7);
}

function dayName(iso: string, i: number): string {
  if (i === 0) return "Vandaag";
  if (i === 1) return "Morgen";
  return new Date(`${iso}T12:00:00`).toLocaleDateString("nl-BE", { weekday: "long" });
}

const jobIcon = (j: Job) => (j.kind === "task" ? "◇" : "⏰");

/* ------------------------------------------------------------------ home widgets */

function Widget({
  title,
  icon,
  i,
  onClick,
  children,
  hint,
}: {
  title: string;
  icon: string;
  i: number;
  onClick?: () => void;
  children: ReactNode;
  hint?: string;
}) {
  return (
    <section
      className={`cc-widget${onClick ? " clickable" : ""}`}
      style={{ ["--i" as string]: i }}
      onClick={onClick}
      onKeyDown={(e) => onClick && (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onClick())}
      tabIndex={onClick ? 0 : undefined}
      role={onClick ? "button" : undefined}
    >
      <header>
        <span className="cc-icon">{icon}</span>
        {title}
        {hint && <span className="cc-hint">{hint} ›</span>}
      </header>
      {children}
    </section>
  );
}

export function ClockWidget({ now, hud }: { now: Date; hud: Hud | null }) {
  return (
    <Widget title="Tijd" icon="◴" i={0}>
      <div className="cc-clock">{time(now, true)}</div>
      <div className="cc-sub cap">{longDate(now)} {now.getFullYear()}</div>
      <div className="cc-sub">Week {week(now)} · {hud?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone}</div>
    </Widget>
  );
}

export function WeatherWidget({ hud, onMap }: { hud: Hud | null; onMap: () => void }) {
  const w = hud?.weather;
  return (
    <Widget title={w ? `Weer · ${w.place}` : "Weer · België"} icon="☁" i={1} onClick={onMap} hint="Kaart">
      {w && (
        <div className="wx-now-line">
          <span className="wx">{w.icon}</span>
          <strong>{deg(w.temperature)}</strong>
          <span className="cap">{w.description}</span>
          <span className="muted">voelt {deg(w.feels_like)} · {w.wind_kmh == null ? "–" : Math.round(w.wind_kmh)} km/u</span>
        </div>
      )}
      <MiniBelgium home={w?.place} />
      {w ? (
        <ul className="wx-days">
          {w.days.map((d, i) => (
            <li key={d.date}>
              <span className="cap">{dayName(d.date, i)}</span>
              <span className="wx">{d.icon}</span>
              <span>{deg(d.min)}/{deg(d.max)}</span>
              <span className="muted">{d.rain_chance == null ? "" : `☂${d.rain_chance}%`}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="cc-sub">
          {hud?.weather_error === "off"
            ? "Weer staat uit (AURIX_WEATHER_ENABLED=false)."
            : "Het weer is nu niet bereikbaar. AURIX probeert het opnieuw."}
        </p>
      )}
    </Widget>
  );
}

export function SystemWidget({ hud, go }: { hud: Hud | null; go: (v: HudView) => void }) {
  const b = hud?.budget;
  const pct = b ? Math.min(100, (b.spent_eur / Math.max(b.monthly_eur, 0.01)) * 100) : 0;
  return (
    <Widget title="Systeem" icon="◎" i={2} onClick={() => go("system")} hint="Details">
      <ul className="cc-stats">
        <li><span className={`dot ${hud?.model_configured ? "on" : "off"}`} /> AI-model {hud?.model_configured ? "klaar" : "niet ingesteld"}</li>
        <li><span className={`dot ${hud?.voice.state === "ready" ? "on" : "off"}`} /> Spraak: {hud?.voice.listening ? "luistert naar “AURIX”" : hud?.voice.state === "ready" ? "druk-om-te-spreken" : "uit"}</li>
        <li><span className="dot on" /> Geheugen: {hud?.memory_items ?? "–"} {hud?.memory_items === 1 ? "feit" : "feiten"}</li>
      </ul>
      <div className="cc-budget">
        <div className="cc-sub">Budget deze maand: €{b?.spent_eur.toFixed(2) ?? "–"} / €{b?.monthly_eur.toFixed(0) ?? "–"}</div>
        <div className="bar"><span style={{ width: `${pct}%` }} className={pct > 80 ? "warn" : ""} /></div>
      </div>
      <div className="cc-source">AURIX {hud?.version}</div>
    </Widget>
  );
}

export function PlanningWidget({ hud, now, go }: { hud: Hud | null; now: Date; go: (v: HudView) => void }) {
  return (
    <Widget title="Planning" icon="◷" i={3} onClick={() => go("planning")} hint="Openen">
      {hud?.upcoming.length ? (
        <ul className="cc-list">
          {hud.upcoming.map((j) => (
            <li key={j.id}>
              <span className="cc-li-main">{jobIcon(j)} {j.title}</span>
              <em>{relative(j.next_run, now)}</em>
              <span className="cc-li-sub">{j.when}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="cc-sub">Niets gepland. Zeg bv. “AURIX, herinner me morgen om 9 uur aan de afspraak”.</p>
      )}
    </Widget>
  );
}

export function AgentsWidget({ hud, go }: { hud: Hud | null; go: (v: HudView) => void }) {
  const runs = hud?.agent_runs ?? [];
  const active = runs.filter((r) => ACTIVE_RUN.has(r.status));
  const recent = runs.filter((r) => !ACTIVE_RUN.has(r.status)).slice(0, Math.max(0, 2 - active.length));
  return (
    <Widget title="Agents & taken" icon="◇" i={4} onClick={() => go("agents")} hint="Openen">
      {active.length + recent.length > 0 && (
        <ul className="cc-list">
          {[...active, ...recent].map((r) => (
            <li key={r.id} className={ACTIVE_RUN.has(r.status) ? "live" : ""}>
              <span className="cc-li-main">
                {r.icon} {r.title}
              </span>
              <em className={`run-st ${r.status}`}>{RUN_STATUS_NL[r.status] ?? r.status}</em>
              <span className="cc-li-sub">
                {ACTIVE_RUN.has(r.status)
                  ? r.steps.length
                    ? r.steps[r.steps.length - 1].text
                    : "start…"
                  : `${r.agent_name} · €${r.spent_eur.toFixed(3)}`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {hud?.tasks.length ? (
        <ul className="cc-list">
          {hud.tasks.slice(0, 3).map((t) => (
            <li key={t.id}>
              <span className="cc-li-main">
                <span className={`dot ${t.last_status === "error" ? "bad" : t.last_status === "awaiting_approval" ? "warn" : t.runs ? "on" : "off"}`} /> {t.title}
              </span>
              <em>{t.runs ? STATUS_NL[t.last_status ?? ""] ?? t.last_status : "nog niet gedraaid"}</em>
              <span className="cc-li-sub">
                {t.when}
                {t.runs > 0 && ` · ${t.runs}×`}
                {t.last_cost_eur != null && ` · €${t.last_cost_eur.toFixed(3)}`}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        !runs.length && (
          <p className="cc-sub">
            Start een agent (🔎 Onderzoeker, 🗂 Assistent, ✅ Controleur) of vraag “AURIX, vat elke ochtend om 7 uur het
            nieuws samen”.
          </p>
        )
      )}
      {!!hud?.monitors && <p className="cc-sub">👁 {hud.monitors} bewaakte pagina{hud.monitors === 1 ? "" : "'s"}</p>}
      {!!hud?.approvals_pending && (
        <button className="cc-alert" onClick={(e) => (e.stopPropagation(), go("approvals"))}>
          ◆ {hud.approvals_pending} wacht{hud.approvals_pending === 1 ? "" : "en"} op jouw goedkeuring
        </button>
      )}
    </Widget>
  );
}

export function UpdatesWidget({
  hud,
  now,
  go,
  openConversation,
}: {
  hud: Hud | null;
  now: Date;
  go: (v: HudView) => void;
  openConversation: (id: string) => void;
}) {
  const open = (n: AppNotification) => (n.conversation_id ? openConversation(n.conversation_id) : go("planning"));
  return (
    <Widget
      title="Updates"
      icon="✦"
      i={5}
      onClick={() => go("planning")}
      hint={hud?.notifications_unread ? `${hud.notifications_unread} nieuw` : "Alles"}
    >
      {hud?.notifications.length ? (
        <ul className="cc-list">
          {hud.notifications.slice(0, 4).map((n) => (
            <li key={n.id} className={n.read ? "" : "unread"} onClick={(e) => (e.stopPropagation(), open(n))}>
              <span className="cc-li-main">{n.title}</span>
              <em>{ago(n.created_at, now)}</em>
              {n.body && <span className="cc-li-sub">{n.body.slice(0, 90)}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="cc-sub">Nog geen meldingen. Resultaten van herinneringen en taken verschijnen hier.</p>
      )}
    </Widget>
  );
}
