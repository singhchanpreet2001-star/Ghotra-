/** The HUD around the AURIX core (time, weather, next item, latest update) and the zoomed-in command center. */
import { useEffect, type ReactNode } from "react";
import type { AppNotification, Hud, Job } from "../api";
import { STATUS_NL, ago, relative, useHud, useNow } from "../hud";
import { Core } from "./Core";

export type HudView = "conversation" | "planning" | "approvals" | "memory" | "audit" | "system";

const VOICE_NL: Record<string, string> = {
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

/* ------------------------------------------------------------------ compact HUD beside the core */

export function HudLeft() {
  const hud = useHud();
  const now = useNow();
  const w = hud?.weather;
  return (
    <div className="hud-side left">
      <div className="hud-chip">
        <div className="hud-time">{time(now)}<span className="sec">{String(now.getSeconds()).padStart(2, "0")}</span></div>
        <div className="hud-sub">{longDate(now)}</div>
      </div>
      <div className="hud-chip">
        {w ? (
          <>
            <div className="hud-weather"><span className="wx">{w.icon}</span> {deg(w.temperature)}</div>
            <div className="hud-sub">{w.description} · {w.place}</div>
          </>
        ) : (
          <div className="hud-sub">Weer: {hud?.weather_error === "off" ? "uit" : "niet bereikbaar"}</div>
        )}
      </div>
    </div>
  );
}

export function HudRight() {
  const hud = useHud();
  const now = useNow(30_000);
  const next = hud?.upcoming[0];
  const update = hud?.notifications[0];
  return (
    <div className="hud-side right">
      <div className="hud-chip">
        <div className="hud-kicker">Volgende</div>
        {next ? (
          <div className="hud-line"><span>{jobIcon(next)} {next.title}</span><em>{relative(next.next_run, now)}</em></div>
        ) : (
          <div className="hud-sub">Niets gepland</div>
        )}
      </div>
      <div className="hud-chip">
        <div className="hud-kicker">
          Updates {!!hud?.notifications_unread && <span className="badge info">{hud.notifications_unread}</span>}
        </div>
        {update ? (
          <div className="hud-line"><span>{update.title}</span><em>{ago(update.created_at, now)}</em></div>
        ) : (
          <div className="hud-sub">Geen meldingen</div>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ command center (zoomed in) */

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

function ClockWidget({ now, hud }: { now: Date; hud: Hud | null }) {
  return (
    <Widget title="Tijd" icon="◴" i={0}>
      <div className="cc-clock">{time(now, true)}</div>
      <div className="cc-sub cap">{longDate(now)} {now.getFullYear()}</div>
      <div className="cc-sub">Week {week(now)} · {hud?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone}</div>
    </Widget>
  );
}

function WeatherWidget({ hud }: { hud: Hud | null }) {
  const w = hud?.weather;
  return (
    <Widget title={w ? `Weer · ${w.place}` : "Weer"} icon="☁" i={1}>
      {w ? (
        <>
          <div className="cc-weather-now">
            <span className="wx big">{w.icon}</span>
            <div>
              <div className="cc-temp">{deg(w.temperature)}</div>
              <div className="cc-sub cap">{w.description}</div>
            </div>
          </div>
          <div className="cc-sub">Voelt als {deg(w.feels_like)} · wind {w.wind_kmh == null ? "–" : Math.round(w.wind_kmh)} km/u</div>
          <ul className="cc-days">
            {w.days.map((d, i) => (
              <li key={d.date}>
                <span className="cap">{dayName(d.date, i)}</span>
                <span className="wx">{d.icon}</span>
                <span>{deg(d.min)} / {deg(d.max)}</span>
                <span className="muted">{d.rain_chance == null ? "" : `☂ ${d.rain_chance}%`}</span>
              </li>
            ))}
          </ul>
          <div className="cc-source">Bron: Open-Meteo</div>
        </>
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

function SystemWidget({ hud, go }: { hud: Hud | null; go: (v: HudView) => void }) {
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

function PlanningWidget({ hud, now, go }: { hud: Hud | null; now: Date; go: (v: HudView) => void }) {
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

function AgentsWidget({ hud, go }: { hud: Hud | null; go: (v: HudView) => void }) {
  return (
    <Widget title="Agents & taken" icon="◇" i={4} onClick={() => go("planning")} hint="Beheren">
      {hud?.tasks.length ? (
        <ul className="cc-list">
          {hud.tasks.map((t) => (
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
        <p className="cc-sub">
          Nog geen AI-taken. Vraag bv. “AURIX, vat elke ochtend om 7 uur het nieuws samen” — je keurt de taak eerst goed.
        </p>
      )}
      {!!hud?.approvals_pending && (
        <button className="cc-alert" onClick={(e) => (e.stopPropagation(), go("approvals"))}>
          ◆ {hud.approvals_pending} wacht{hud.approvals_pending === 1 ? "" : "en"} op jouw goedkeuring
        </button>
      )}
    </Widget>
  );
}

function UpdatesWidget({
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

export function CommandCenter({
  onClose,
  onNavigate,
  onOpenConversation,
}: {
  onClose: () => void;
  onNavigate: (v: HudView) => void;
  onOpenConversation: (id: string) => void;
}) {
  const hud = useHud();
  const now = useNow();
  const size = Math.round(Math.min(440, Math.max(220, Math.min(window.innerHeight * 0.5, window.innerWidth * 0.3))));
  const go = (v: HudView) => {
    onNavigate(v);
    onClose();
  };
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  return (
    <div className="cc" role="dialog" aria-label="AURIX commandocentrum">
      <div className="cc-top">
        <div className="cc-title">AURIX <span>commandocentrum</span></div>
        <div className="cc-status">
          {VOICE_NL[hud?.voice.phase ?? "off"] ?? hud?.voice.phase} · {hud?.jobs_active ?? 0} actief gepland
        </div>
        <button className="cc-close" onClick={onClose} title="Terug (Esc)">✕</button>
      </div>
      <div className="cc-grid">
        <div className="cc-col">
          <ClockWidget now={now} hud={hud} />
          <WeatherWidget hud={hud} />
          <SystemWidget hud={hud} go={go} />
        </div>
        <div className="cc-center">
          <div className="cc-rings" style={{ width: size * 1.18, height: size * 1.18 }} />
          <button className="cc-core" onClick={() => go("conversation")} title="Terug naar het gesprek">
            <Core size={size} label />
          </button>
          <div className="cc-actions">
            <button onClick={() => go("conversation")}>◉ Gesprek</button>
            <button onClick={() => go("planning")}>⏰ Herinnering</button>
            <button onClick={() => go("memory")}>◈ Geheugen</button>
          </div>
        </div>
        <div className="cc-col">
          <PlanningWidget hud={hud} now={now} go={go} />
          <AgentsWidget hud={hud} go={go} />
          <UpdatesWidget hud={hud} now={now} go={go} openConversation={(id) => { onOpenConversation(id); onClose(); }} />
        </div>
      </div>
    </div>
  );
}
