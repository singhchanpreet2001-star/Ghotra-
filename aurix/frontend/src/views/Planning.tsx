import { useCallback, useEffect, useState } from "react";
import { api, type AppNotification, type Job, type Repeat, type AgentId } from "../api";

const ICON: Record<string, string> = { reminder: "⏰", task: "✓", approval: "◆", system: "!" };
const REPEAT: { id: Repeat; label: string }[] = [
  { id: "none", label: "Eenmalig" },
  { id: "daily", label: "Elke dag" },
  { id: "weekdays", label: "Op weekdagen" },
  { id: "weekly", label: "Elke week" },
  { id: "monthly", label: "Elke maand" },
  { id: "hourly", label: "Elk uur" },
];
const STATUS: Record<string, string> = {
  spoken: "uitgesproken",
  notified: "gemeld",
  done: "klaar",
  awaiting_approval: "wacht op goedkeuring",
  error: "mislukt",
  budget: "budget op",
  missed: "gemist",
};

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("nl-BE", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

function localInput(minutesAhead: number): string {
  const d = new Date(Date.now() + minutesAhead * 60_000);
  d.setSeconds(0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function Planning({ onChange, onOpenConversation }: { onChange: () => void; onOpenConversation: (id: string) => void }) {
  const [items, setItems] = useState<AppNotification[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState<Job["kind"]>("reminder");
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [start, setStart] = useState(() => localInput(60));
  const [repeat, setRepeat] = useState<Repeat>("none");
  const [agent, setAgent] = useState<"" | AgentId>("");
  const [perm, setPerm] = useState(typeof Notification === "undefined" ? "unsupported" : Notification.permission);

  const load = useCallback(() => {
    api.notifications().then((n) => setItems(n.items)).catch((e) => setError((e as Error).message));
    api.jobs(showAll).then(setJobs).catch((e) => setError((e as Error).message));
  }, [showAll]);

  useEffect(() => {
    load();
    const t = setInterval(load, 15_000);
    return () => clearInterval(t);
  }, [load]);

  async function act(f: () => Promise<unknown>) {
    setError(null);
    try {
      await f();
    } catch (e) {
      setError((e as Error).message);
    }
    load();
    onChange();
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    await act(async () => {
      await api.createJob({
        kind,
        title: kind === "task" ? title : undefined,
        text,
        start,
        repeat,
        agent: kind === "task" && agent ? agent : null,
      });
      setText("");
      setTitle("");
    });
  }

  const unread = items.filter((n) => !n.read).length;

  return (
    <div className="panel planning">
      <h2>
        Meldingen {unread > 0 && <span className="badge">{unread}</span>}
        {unread > 0 && (
          <button className="ghost small right" onClick={() => act(() => api.readNotifications())}>
            Alles gelezen
          </button>
        )}
      </h2>
      {perm === "default" && (
        <p className="muted small">
          <button className="ghost small" onClick={() => Notification.requestPermission().then(setPerm)}>
            Bureaubladmeldingen aanzetten
          </button>{" "}
          — dan zie je herinneringen ook als de console op de achtergrond staat.
        </p>
      )}
      <div className="card">
        {items.length === 0 && <p className="muted">Nog geen meldingen.</p>}
        <ul className="notifications">
          {items.map((n) => (
            <li key={n.id} className={`${n.read ? "" : "unread"} ${n.kind}`}>
              <span className="n-icon">{ICON[n.kind] ?? "•"}</span>
              <div className="n-main">
                <div className="n-title">
                  {n.title} <span className="muted small">{when(n.created_at)}</span>
                </div>
                {n.body && <div className="n-body">{n.body.length > 600 ? n.body.slice(0, 600) + "…" : n.body}</div>}
                <div className="n-actions">
                  {n.conversation_id && (
                    <button className="link" onClick={() => { api.readNotifications([n.id]); onOpenConversation(n.conversation_id!); }}>
                      Open gesprek →
                    </button>
                  )}
                  {!n.read && (
                    <button className="link" onClick={() => act(() => api.readNotifications([n.id]))}>
                      Gelezen
                    </button>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <h2>
        Gepland
        <label className="small muted right">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> ook afgelopen en gepauzeerd
        </label>
      </h2>
      <div className="card">
        {jobs.length === 0 && (
          <p className="muted">
            Niets gepland. Zeg of typ bijvoorbeeld: “AURIX, herinner me morgen om 9 uur aan de factuur” of “Geef me elke
            werkdag om 7 uur een briefing”.
          </p>
        )}
        <table className="jobs">
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id} className={j.enabled ? "" : "disabled"}>
                <td className="j-kind" title={j.kind === "task" ? "AI-taak" : "Herinnering"}>{j.kind === "task" ? "✦" : "⏰"}</td>
                <td>
                  <strong>{j.title}</strong>
                  {j.kind === "task" && <div className="muted small">{j.text}</div>}
                  <div className="muted small">
                    {j.when}
                    {j.agent && <> · door {{ research: "🔎 Onderzoeker", assistant: "🗂 Assistent", qa: "✅ Controleur", opportunities: "💡 Kansenzoeker", briefing: "📋 Briefing", mail: "📬 Mailassistent" }[j.agent]}</>}
                    {j.runs > 0 && <> · {j.runs}× · laatst: {STATUS[j.last_status ?? ""] ?? j.last_status}</>}
                    {j.last_cost_eur != null && j.last_cost_eur > 0 && <> · €{j.last_cost_eur.toFixed(3)}</>}
                  </div>
                </td>
                <td className="j-next">{j.enabled ? when(j.next_run) : "gepauzeerd"}</td>
                <td className="j-actions">
                  {j.last_conversation_id && (
                    <button className="ghost small" title="Laatste resultaat" onClick={() => onOpenConversation(j.last_conversation_id!)}>
                      ↗
                    </button>
                  )}
                  <button className="ghost small" title="Nu uitvoeren" onClick={() => act(() => api.runJob(j.id))}>▶</button>
                  <button className="ghost small" title={j.enabled ? "Pauzeren" : "Hervatten"} onClick={() => act(() => api.setJobEnabled(j.id, !j.enabled))}>
                    {j.enabled ? "⏸" : "⟳"}
                  </button>
                  <button className="ghost small" title="Verwijderen" onClick={() => confirm(`“${j.title}” verwijderen?`) && act(() => api.deleteJob(j.id))}>
                    🗑
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Nieuw</h2>
      <form className="card job-form" onSubmit={create}>
        <div className="row">
          <select value={kind} onChange={(e) => setKind(e.target.value as Job["kind"])}>
            <option value="reminder">⏰ Herinnering</option>
            <option value="task">✦ AI-taak</option>
          </select>
          {kind === "task" && <input placeholder="Naam (bv. Ochtendbriefing)" value={title} onChange={(e) => setTitle(e.target.value)} />}
          {kind === "task" && (
            <select value={agent} onChange={(e) => setAgent(e.target.value as "" | AgentId)} title="Wie doet de taak?">
              <option value="">AURIX zelf</option>
              <option value="research">🔎 Onderzoeker</option>
              <option value="assistant">🗂 Assistent</option>
              <option value="qa">✅ Controleur</option>
            </select>
          )}
        </div>
        <textarea
          rows={2}
          placeholder={kind === "task" ? "Wat moet AURIX doen? (bv. Vat het nieuws over transport in België samen)" : "Wat moet AURIX zeggen? (bv. Bel de garage)"}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <div className="row">
          <input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} />
          <select value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat)}>
            {REPEAT.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select>
          <button className="primary" disabled={!text.trim() || !start || (kind === "task" && !title.trim())}>Plannen</button>
        </div>
        {kind === "task" && (
          <p className="muted small">
            Een AI-taak laat AURIX zelfstandig werken op dat moment (kost tokens, telt mee in je budget). Acties die
            goedkeuring vragen wachten tot jij ze goedkeurt.
          </p>
        )}
        {error && <p className="error">{error}</p>}
      </form>
    </div>
  );
}
