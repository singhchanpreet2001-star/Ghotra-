/** Mijn bedrijf: the business profile AURIX works from, the opportunities it found, open follow-ups, and the
 * automatic weekly scan and daily briefing. */
import { useCallback, useEffect, useState } from "react";
import { api, type FollowUp, type Job, type Opportunity, type ProfileField } from "../api";

type Tab = "kansen" | "opvolging" | "profiel";

const KIND_NL: Record<string, string> = {
  tender: "🏛 Aanbesteding",
  subsidy: "💶 Subsidie",
  customer: "🤝 Klant",
  partner: "🔗 Partner",
  price: "📈 Prijs",
  regulation: "⚖ Regels",
  news: "📰 Nieuws",
  other: "💡 Kans",
};

const SCAN_TEXT =
  "Zoek nieuwe kansen voor mijn bedrijf: aanbestedingen, subsidies, mogelijke klanten en partners, prijzen en nieuwe regels met een deadline. Bewaar alleen echte, controleerbare kansen.";
const BRIEFING_TEXT = "Maak mijn briefing voor vandaag.";
const MAIL_TEXT =
  "Neem mijn ongelezen mail van de laatste dag door: wat is dringend, bewaar kansen en opvolgpunten, en zet antwoorden klaar als concept waar dat duidelijk nodig is.";

function localStamp(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** Next occurrence of hh:mm, on a weekday (1 = Monday) if given. */
function next(hour: number, minute: number, weekday?: number): string {
  const d = new Date();
  d.setSeconds(0, 0);
  d.setHours(hour, minute);
  if (d <= new Date()) d.setDate(d.getDate() + 1);
  if (weekday !== undefined) while (d.getDay() !== weekday) d.setDate(d.getDate() + 1);
  return localStamp(d);
}

function daysLeft(deadline: string | null): string {
  if (!deadline) return "";
  const days = Math.ceil((new Date(deadline + "T23:59").getTime() - Date.now()) / 86_400_000);
  if (days < 0) return `deadline verstreken (${deadline})`;
  if (days === 0) return "deadline vandaag";
  return `nog ${days} dag${days === 1 ? "" : "en"} (${deadline})`;
}

function Autopilot({ onChange, mail }: { onChange: () => void; mail: boolean }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const load = useCallback(() => api.jobs().then(setJobs).catch(() => undefined), []);
  useEffect(() => {
    load();
  }, [load]);
  const scan = jobs.find((j) => j.kind === "task" && j.agent === "opportunities");
  const brief = jobs.find((j) => j.kind === "task" && j.agent === "briefing");
  const inbox = jobs.find((j) => j.kind === "task" && j.agent === "mail");
  const act = async (f: () => Promise<unknown>, done: string) => {
    setMsg(null);
    try {
      await f();
      setMsg(done);
    } catch (e) {
      setMsg((e as Error).message);
    }
    load();
    onChange();
  };
  return (
    <div className="biz-auto">
      <div className="biz-auto-row">
        <div>
          <strong>💡 Kansen zoeken</strong>
          <div className="muted small">{scan ? `Automatisch: ${scan.when}` : "Elke maandag om 8 uur, ±€0,80 per keer"}</div>
        </div>
        <button className="chip" onClick={() => act(() => api.startAgent("opportunities", SCAN_TEXT), "De Kansenzoeker is gestart. Je krijgt een melding als hij klaar is.")}>
          Nu zoeken
        </button>
        {scan ? (
          <button className="chip danger" onClick={() => act(() => api.deleteJob(scan.id), "Automatisch zoeken staat uit.")}>Automatisch uit</button>
        ) : (
          <button
            className="chip on"
            onClick={() =>
              act(
                () => api.createJob({ kind: "task", title: "💡 Wekelijks kansen zoeken", text: SCAN_TEXT, start: next(8, 0, 1), repeat: "weekly", agent: "opportunities" }),
                "Elke maandag om 8 uur zoekt AURIX nieuwe kansen.",
              )
            }
          >
            Elke week automatisch
          </button>
        )}
      </div>
      <div className="biz-auto-row">
        <div>
          <strong>📋 Briefing</strong>
          <div className="muted small">{brief ? `Automatisch: ${brief.when}` : "Elke werkdag om 7u30, ±€0,05 per keer"}</div>
        </div>
        <button className="chip" onClick={() => act(() => api.startAgent("briefing", BRIEFING_TEXT), "De briefing wordt gemaakt; je krijgt een melding.")}>
          Nu maken
        </button>
        {brief ? (
          <button className="chip danger" onClick={() => act(() => api.deleteJob(brief.id), "De dagelijkse briefing staat uit.")}>Automatisch uit</button>
        ) : (
          <button
            className="chip on"
            onClick={() =>
              act(
                () => api.createJob({ kind: "task", title: "📋 Dagelijkse briefing", text: BRIEFING_TEXT, start: next(7, 30), repeat: "weekdays", agent: "briefing" }),
                "Elke werkdag om 7u30 krijg je je briefing.",
              )
            }
          >
            Elke werkdag automatisch
          </button>
        )}
      </div>
      <div className="biz-auto-row">
        <div>
          <strong>📬 Mail doornemen</strong>
          <div className="muted small">
            {!mail ? "Mail is nog niet gekoppeld (zie de handleiding: Mail koppelen)" : inbox ? `Automatisch: ${inbox.when}` : "Elke werkdag om 8 uur, ±€0,20 per keer · antwoorden als concept, jij verstuurt"}
          </div>
        </div>
        <button className="chip" disabled={!mail} onClick={() => act(() => api.startAgent("mail", MAIL_TEXT), "De Mailassistent leest je mail. Je krijgt een melding als hij klaar is.")}>
          Nu doornemen
        </button>
        {inbox ? (
          <button className="chip danger" onClick={() => act(() => api.deleteJob(inbox.id), "Automatisch mail doornemen staat uit.")}>Automatisch uit</button>
        ) : (
          <button
            className="chip on"
            disabled={!mail}
            onClick={() =>
              act(
                () => api.createJob({ kind: "task", title: "📬 Mail doornemen", text: MAIL_TEXT, start: next(8, 0), repeat: "weekdays", agent: "mail" }),
                "Elke werkdag om 8 uur neemt AURIX je mail door.",
              )
            }
          >
            Elke werkdag automatisch
          </button>
        )}
      </div>
      {msg && <p className="muted small">{msg}</p>}
    </div>
  );
}

function Opportunities({ onChange }: { onChange: () => void }) {
  const [items, setItems] = useState<Opportunity[]>([]);
  const [show, setShow] = useState<"new" | "interested" | "all">("new");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(
    () => api.opportunities(show === "all" ? undefined : show).then(setItems).catch((e) => setError((e as Error).message)),
    [show],
  );
  useEffect(() => {
    load();
  }, [load]);
  const act = async (f: () => Promise<unknown>) => {
    setError(null);
    try {
      await f();
    } catch (e) {
      setError((e as Error).message);
    }
    load();
    onChange();
  };
  return (
    <>
      <div className="row biz-filter">
        {(["new", "interested", "all"] as const).map((s) => (
          <button key={s} className={`chip${show === s ? " on" : ""}`} onClick={() => setShow(s)}>
            {{ new: "Nieuw", interested: "Mee bezig", all: "Alles" }[s]}
          </button>
        ))}
      </div>
      {error && <p className="error">{error}</p>}
      {items.length === 0 && (
        <p className="muted">
          {show === "new" ? "Geen nieuwe kansen. Klik op “Nu zoeken”, of vraag het: “AURIX, zoek subsidies voor elektrische vrachtwagens”." : "Niets hier."}
        </p>
      )}
      <div className="biz-list">
        {items.map((o) => (
          <article key={o.id} className={`biz-opp ${o.status}`}>
            <header>
              <span className="biz-kind">{KIND_NL[o.kind] ?? KIND_NL.other}</span>
              {o.deadline && <span className="biz-deadline">{daysLeft(o.deadline)}</span>}
              {o.value && <span className="muted small">{o.value}</span>}
            </header>
            <h3>{o.title}</h3>
            {o.summary && <p>{o.summary}</p>}
            {o.why && <p className="muted small"><strong>Waarom voor jou:</strong> {o.why}</p>}
            {o.next_step && <p className="small"><strong>Volgende stap:</strong> {o.next_step}</p>}
            <footer className="row">
              {o.source_url && /^https?:\/\//i.test(o.source_url) && (
                <a className="chip" href={o.source_url} target="_blank" rel="noopener noreferrer">Bron ↗</a>
              )}
              {o.status === "new" && (
                <>
                  <button className="chip on" onClick={() => act(() => api.opportunityFollowup(o.id))}>✓ Ik ga ermee aan de slag</button>
                  <button className="chip danger" onClick={() => act(() => api.setOpportunity(o.id, "dismissed"))}>Niet interessant</button>
                </>
              )}
              {o.status === "interested" && (
                <button className="chip" onClick={() => act(() => api.setOpportunity(o.id, "done"))}>Afgerond</button>
              )}
              {(o.status === "dismissed" || o.status === "done") && <span className="muted small">{o.status === "done" ? "afgerond" : "niet interessant"}</span>}
            </footer>
          </article>
        ))}
      </div>
    </>
  );
}

function FollowUps({ onChange }: { onChange: () => void }) {
  const [items, setItems] = useState<FollowUp[]>([]);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => api.followups().then(setItems).catch((e) => setError((e as Error).message)), []);
  useEffect(() => {
    load();
  }, [load]);
  const today = new Date().toISOString().slice(0, 10);
  const act = async (f: () => Promise<unknown>) => {
    setError(null);
    try {
      await f();
    } catch (e) {
      setError((e as Error).message);
    }
    load();
    onChange();
  };
  return (
    <>
      <form
        className="row biz-add"
        onSubmit={(e) => {
          e.preventDefault();
          if (!title.trim()) return;
          act(() => api.addFollowup({ title, due: due || null })).then(() => {
            setTitle("");
            setDue("");
          });
        }}
      >
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Wat moet er gebeuren? bv. Offerte Colruyt nabellen" />
        <input type="date" value={due} onChange={(e) => setDue(e.target.value)} title="Tegen wanneer (mag leeg)" />
        <button className="primary" type="submit">Toevoegen</button>
      </form>
      {error && <p className="error">{error}</p>}
      {items.length === 0 && <p className="muted">Niets open. AURIX zet hier ook zelf dingen op als je iets beslist of hij iets belooft.</p>}
      <ul className="biz-fu">
        {items.map((f) => (
          <li key={f.id} className={f.due && f.due < today ? "late" : f.due === today ? "today" : ""}>
            <button className="chip on" title="Klaar" onClick={() => act(() => api.setFollowup(f.id, "done"))}>✓</button>
            <div>
              <div>{f.title}</div>
              <div className="muted small">
                {f.due ? (f.due < today ? `te laat (was ${f.due})` : f.due === today ? "vandaag" : `tegen ${f.due}`) : "geen datum"}
                {" · "}
                {f.owner_action ? "jij" : "AURIX"}
                {f.detail && ` · ${f.detail.split("\n")[0].slice(0, 80)}`}
              </div>
            </div>
            <button className="chip danger" title="Laten vallen" onClick={() => act(() => api.setFollowup(f.id, "dropped"))}>✕</button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Profile({ onChange }: { onChange: () => void }) {
  const [fields, setFields] = useState<ProfileField[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    api.businessProfile().then((p) => {
      setFields(p.fields);
      setDraft(Object.fromEntries(p.fields.map((f) => [f.key, f.value])));
    });
  }, []);
  const dirty = fields.some((f) => (draft[f.key] ?? "") !== f.value);
  const save = async () => {
    setSaved(null);
    try {
      const p = await api.saveBusinessProfile(draft);
      setFields(p.fields);
      setSaved("Bewaard. AURIX gebruikt dit vanaf nu in elk gesprek en elke agent.");
      onChange();
    } catch (e) {
      setSaved((e as Error).message);
    }
  };
  return (
    <div className="biz-profile">
      <p className="muted small">
        Hoe beter AURIX je bedrijf kent, hoe beter zijn voorstellen. Vul in wat je wil; alles blijft op je laptop en
        gaat alleen mee naar het AI-model als context bij je vragen. Zet hier geen wachtwoorden of rekeningnummers.
        Je kan het ook gewoon zeggen: “AURIX, we hebben nu 14 vrachtwagens” — dan past hij het zelf aan.
      </p>
      {fields.map((f) => (
        <label key={f.key} className="biz-field">
          <span>{f.label}</span>
          <textarea
            rows={f.key === "notes" || f.key === "goals" ? 3 : 2}
            value={draft[f.key] ?? ""}
            placeholder={f.hint}
            onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))}
          />
        </label>
      ))}
      <div className="row">
        <button className="primary" onClick={save} disabled={!dirty}>Bewaren</button>
        {saved && <span className="muted small">{saved}</span>}
      </div>
    </div>
  );
}

export function Business({ onChange, filled, mail }: { onChange: () => void; filled: number; mail: boolean }) {
  const [tab, setTab] = useState<Tab>(filled ? "kansen" : "profiel");
  return (
    <div className="biz">
      <Autopilot onChange={onChange} mail={mail} />
      <div className="biz-tabs">
        {(
          [
            ["kansen", "💡 Kansen"],
            ["opvolging", "✓ Opvolging"],
            ["profiel", "🏢 Profiel"],
          ] as const
        ).map(([id, label]) => (
          <button key={id} className={`chip${tab === id ? " on" : ""}`} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>
      {!filled && tab !== "profiel" && (
        <p className="biz-hint">Vul eerst je <button className="link" onClick={() => setTab("profiel")}>bedrijfsprofiel</button> in: daar zoekt de Kansenzoeker op.</p>
      )}
      {tab === "kansen" && <Opportunities onChange={onChange} />}
      {tab === "opvolging" && <FollowUps onChange={onChange} />}
      {tab === "profiel" && <Profile onChange={onChange} />}
    </div>
  );
}
