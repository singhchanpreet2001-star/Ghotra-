/** Agents pop-up: start an agent, follow its progress live, stop it, read the result; and watched web pages. */
import { useCallback, useEffect, useState } from "react";
import { api, type AgentId, type AgentProfile, type AgentRun, type Monitor } from "../api";
import { ACTIVE_RUN as ACTIVE, RUN_STATUS_NL as RUN_NL, ago, useNow } from "../hud";

const EXAMPLES: Record<AgentId, string> = {
  research: "Zoek uit welke subsidies er in 2027 in Vlaanderen zijn voor elektrische bestelwagens, met bronnen.",
  assistant: "Plan voor volgende week herinneringen voor de btw-aangifte en de keuring van de vrachtwagen.",
  qa: "Controleer het rapport documents/offerte.pdf: kloppen de bedragen en de btw?",
  opportunities: "Zoek nieuwe aanbestedingen en subsidies voor mijn transportbedrijf met een deadline in de komende 2 maanden.",
  briefing: "Maak mijn briefing voor vandaag.",
  mail: "Neem mijn ongelezen mail van de laatste 2 dagen door en zet antwoorden klaar als concept.",
};

function RunCard({ run, onStop, onOpen, now }: { run: AgentRun; onStop: () => void; onOpen: () => void; now: Date }) {
  const [open, setOpen] = useState(false);
  const active = ACTIVE.has(run.status);
  const pct = Math.min(100, (run.spent_eur / Math.max(run.budget_eur, 0.01)) * 100);
  const steps = open ? run.steps : run.steps.slice(-3);
  return (
    <li className={`run ${run.status}`}>
      <div className="run-head">
        <span className="run-icon">{run.icon}</span>
        <div className="run-title">
          <strong>{run.title}</strong>
          <span className="muted small">
            {run.agent_name} · {ago(run.created_at, now)}
            {run.created_by === "scheduler" ? " · gepland" : run.created_by.startsWith("conversation") ? " · uit gesprek" : ""}
          </span>
        </div>
        <span className={`run-status ${run.status}`}>
          {active && run.status !== "awaiting_approval" && <span className="pulse" />}
          {RUN_NL[run.status] ?? run.status}
        </span>
      </div>
      <div className="run-budget" title={`€${run.spent_eur.toFixed(3)} van €${run.budget_eur.toFixed(2)}`}>
        <span style={{ width: `${pct}%` }} className={pct > 85 ? "warn" : ""} />
      </div>
      <ol className="run-steps" onClick={() => setOpen((o) => !o)} title={open ? "Minder" : "Alle stappen"}>
        {steps.map((s, i) => (
          <li key={i} className={s.kind}>{s.text}</li>
        ))}
        {active && run.live && <li className="live">✎ {run.live.slice(-140)}</li>}
      </ol>
      {run.result && !active && <div className="run-result">{run.result.length > 420 ? run.result.slice(0, 420) + "…" : run.result}</div>}
      {run.notice && !run.result && !active && <div className="run-result muted">{run.notice}</div>}
      <div className="run-actions">
        <span className="muted small">€{run.spent_eur.toFixed(3)} / €{run.budget_eur.toFixed(2)}</span>
        <button className="chip" onClick={onOpen}>Open gesprek →</button>
        {active && <button className="chip danger" onClick={onStop}>■ Stop</button>}
      </div>
    </li>
  );
}

function Monitors() {
  const [items, setItems] = useState<Monitor[]>([]);
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [hours, setHours] = useState(6);
  const [watch, setWatch] = useState("");
  const [error, setError] = useState<string | null>(null);
  const now = useNow(30_000);
  const load = useCallback(() => api.monitors().then(setItems).catch((e) => setError((e as Error).message)), []);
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
  };
  return (
    <>
      <h2>👁 Bewaakte pagina's</h2>
      <p className="muted small">
        AURIX kijkt geregeld naar een webpagina en meldt het als ze verandert, of als een woord verschijnt (bv. “op
        voorraad”). Dit kost geen AI-budget.
      </p>
      {items.length > 0 && (
        <ul className="mon-list">
          {items.map((m) => (
            <li key={m.id} className={m.enabled ? "" : "paused"}>
              <div>
                <strong>{m.title}</strong>
                <a className="muted small" href={m.url} target="_blank" rel="noreferrer noopener">{m.url}</a>
                <span className="muted small">
                  elke {m.every_hours} u{m.watch_for ? ` · zoekt “${m.watch_for}”${m.found ? " (gevonden)" : ""}` : " · meldt wijzigingen"}
                  {m.last_check ? ` · gecontroleerd ${ago(m.last_check, now)}` : " · nog niet gecontroleerd"}
                  {m.changes ? ` · ${m.changes}× gemeld` : ""}
                </span>
                {m.last_status === "error" && <span className="error small">{m.last_error}</span>}
              </div>
              <div className="mon-actions">
                <button className="chip" onClick={() => act(() => api.checkMonitor(m.id))} title="Nu controleren">↻</button>
                <button className="chip" onClick={() => act(() => api.setMonitorEnabled(m.id, !m.enabled))}>{m.enabled ? "⏸" : "▶"}</button>
                <button className="chip danger" onClick={() => act(() => api.deleteMonitor(m.id))} title="Verwijderen">🗑</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      <form
        className="mon-form"
        onSubmit={(e) => {
          e.preventDefault();
          act(async () => {
            await api.createMonitor({ title, url, every_hours: hours, watch_for: watch || null });
            setUrl("");
            setTitle("");
            setWatch("");
          });
        }}
      >
        <input placeholder="https://… (de pagina)" value={url} onChange={(e) => setUrl(e.target.value)} />
        <input placeholder="Naam" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input placeholder="Alleen melden als dit verschijnt (optioneel)" value={watch} onChange={(e) => setWatch(e.target.value)} />
        <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
          {[1, 3, 6, 12, 24, 168].map((h) => (
            <option key={h} value={h}>{h === 168 ? "elke week" : h === 24 ? "elke dag" : `elke ${h} u`}</option>
          ))}
        </select>
        <button className="primary" disabled={!url.startsWith("http")}>Bewaken</button>
      </form>
      {error && <p className="error">{error}</p>}
    </>
  );
}

export function Agents({ onOpenConversation, onChange }: { onOpenConversation: (id: string) => void; onChange: () => void }) {
  const [profiles, setProfiles] = useState<AgentProfile[]>([]);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [pick, setPick] = useState<AgentId>("research");
  const [objective, setObjective] = useState("");
  const [budget, setBudget] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const now = useNow(10_000);
  const load = useCallback(() => api.agentRuns().then(setRuns).catch(() => {}), []);
  const anyActive = runs.some((r) => ACTIVE.has(r.status));

  useEffect(() => {
    api.agents().then(setProfiles).catch((e) => setError((e as Error).message));
  }, []);
  useEffect(() => {
    load();
    const t = setInterval(load, anyActive ? 1500 : 10_000);
    return () => clearInterval(t);
  }, [load, anyActive]);

  const prof = profiles.find((p) => p.id === pick);
  async function start(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.startAgent(pick, objective, budget ? Number(budget.replace(",", ".")) : undefined);
      setObjective("");
      setBudget("");
      load();
      onChange();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="panel agents">
      <div className="agent-picks">
        {profiles.map((p) => (
          <button key={p.id} className={`agent-pick${pick === p.id ? " on" : ""}`} onClick={() => setPick(p.id)} type="button">
            <span className="agent-icon">{p.icon}</span>
            <strong>{p.name}</strong>
            <span className="muted small">{p.description}</span>
          </button>
        ))}
      </div>
      <form className="agent-form" onSubmit={start}>
        <textarea
          rows={2}
          value={objective}
          onChange={(e) => setObjective(e.target.value)}
          placeholder={`Opdracht voor de ${prof?.name ?? "agent"}, bv. “${EXAMPLES[pick]}”`}
        />
        <div className="row">
          <label className="muted small">
            Max. budget €
            <input
              className="budget"
              inputMode="decimal"
              value={budget}
              placeholder={prof ? prof.budget_eur.toFixed(2) : ""}
              onChange={(e) => setBudget(e.target.value)}
            />
          </label>
          <span className="muted small">Werkt zelfstandig; acties die goedkeuring vragen wachten op jou.</span>
          <button className="primary" disabled={objective.trim().length < 3}>
            {prof?.icon} Start
          </button>
        </div>
        {error && <p className="error">{error}</p>}
      </form>

      <h2>Bezig en recent</h2>
      {runs.length === 0 ? (
        <p className="muted">Nog geen agents gestart. Je kan het ook vragen in het gesprek: “Laat de Onderzoeker … uitzoeken”.</p>
      ) : (
        <ul className="runs">
          {runs.map((r) => (
            <RunCard
              key={r.id}
              run={r}
              now={now}
              onOpen={() => onOpenConversation(r.conversation_id)}
              onStop={() => api.stopAgent(r.id).then(load).catch((e) => setError((e as Error).message))}
            />
          ))}
        </ul>
      )}
      <Monitors />
    </div>
  );
}
