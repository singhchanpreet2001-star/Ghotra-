import { useCallback, useEffect, useState } from "react";
import { Core } from "./Core";
import { api, type Approval, type AuditEvent, type BackupList, type HealthDetails, type VoiceStatus, type ChainStatus, type MemoryItem, type SystemStatus, type ToolInfo } from "../api";
import { ApprovalCard } from "./ApprovalCard";
import { Devices } from "./Devices";

const fmt = (s: string | null) => (s ? new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z").toLocaleString() : "");

export function Approvals({ onChange }: { onChange: () => void }) {
  const [items, setItems] = useState<Approval[]>([]);
  const [history, setHistory] = useState<Approval[]>([]);
  const load = useCallback(() => {
    api.approvals().then(setItems);
    api.approvals("all").then((a) => setHistory(a.filter((x) => x.status !== "pending").slice(0, 30)));
    onChange();
  }, [onChange]);
  useEffect(load, [load]);
  return (
    <div className="panel">
      <h1>Goedkeuringen</h1>
      <p className="lead">Level 2 actions need your confirmation; level 3 actions need an explicit authorization phrase.</p>
      {items.length === 0 && <p className="muted">Nothing is waiting for you.</p>}
      {items.map((a) => <ApprovalCard key={a.id} a={a} onDone={load} />)}
      {history.length > 0 && (
        <>
          <h2>Recente beslissingen</h2>
          <table>
            <thead><tr><th>When</th><th>Level</th><th>Action</th><th>Decision</th></tr></thead>
            <tbody>
              {history.map((a) => (
                <tr key={a.id}>
                  <td>{fmt(a.decided_at)}</td>
                  <td><span className={`level-badge l${a.level}`}>L{a.level}</span></td>
                  <td>{a.summary}</td>
                  <td className={a.status === "approved" ? "ok" : "warn"}>{a.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}

const KINDS = ["fact", "preference", "decision", "project", "assumption", "temporary"];

export function Memory() {
  const [items, setItems] = useState<MemoryItem[]>([]);
  const [q, setQ] = useState("");
  const [outdated, setOutdated] = useState(false);
  const [kind, setKind] = useState("fact");
  const [content, setContent] = useState("");
  const [hours, setHours] = useState(24);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const load = useCallback(() => {
    api.memory({ q: q || undefined, include_outdated: outdated }).then(setItems);
  }, [q, outdated]);
  useEffect(load, [load]);

  async function act(p: Promise<unknown>) {
    setError(null);
    try {
      await p;
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="panel">
      <h1>Geheugen</h1>
      <p className="lead">What AURIX remembers. Facts are confirmed, assumptions are not. Corrections keep the old version as outdated until you delete it.</p>
      <div className="row form">
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map((k) => <option key={k}>{k}</option>)}
        </select>
        <input className="grow" value={content} onChange={(e) => setContent(e.target.value)} placeholder="Something AURIX should remember" />
        {kind === "temporary" && (
          <input type="number" min={1} value={hours} onChange={(e) => setHours(+e.target.value)} title="Valid for hours" style={{ width: 80 }} />
        )}
        <button className="primary" disabled={!content.trim()} onClick={() => act(api.addMemory(kind, content, kind === "temporary" ? hours : undefined).then(() => setContent("")))}>
          Remember
        </button>
      </div>
      <div className="row form">
        <input className="grow" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search memory" />
        <label className="check"><input type="checkbox" checked={outdated} onChange={(e) => setOutdated(e.target.checked)} /> include outdated</label>
      </div>
      {error && <p className="error">{error}</p>}
      <ul className="memory-list">
        {items.map((m) => (
          <li key={m.id} className={m.live ? "" : "dim"}>
            <div className="memory-head">
              <span className={`kind k-${m.kind}`}>{m.kind}</span>
              {m.kind === "assumption" && <span className="muted">confidence {Math.round(m.confidence * 100)}%</span>}
              {!m.live && <span className="muted">{m.status === "outdated" ? "outdated" : "expired"}</span>}
              {m.expires_at && <span className="muted">until {fmt(m.expires_at)}</span>}
              <span className="muted grow-right">{m.source} · {fmt(m.created_at)}</span>
            </div>
            {editing?.id === m.id ? (
              <div className="row">
                <input className="grow" value={editing.text} onChange={(e) => setEditing({ id: m.id, text: e.target.value })} />
                <button className="primary small" onClick={() => act(api.correctMemory(m.id, editing.text).then(() => setEditing(null)))}>Save correction</button>
                <button className="ghost small" onClick={() => setEditing(null)}>Cancel</button>
              </div>
            ) : (
              <p>{m.content}</p>
            )}
            <div className="row actions">
              {m.status === "active" && <button className="link" onClick={() => setEditing({ id: m.id, text: m.content })}>Correct</button>}
              {m.status === "active" && <button className="link" onClick={() => act(api.outdateMemory(m.id))}>Mark outdated</button>}
              <button className="link danger" onClick={() => confirm("Delete this memory permanently?") && act(api.deleteMemory(m.id))}>Delete</button>
            </div>
          </li>
        ))}
      </ul>
      {items.length === 0 && <p className="muted">No memories{q ? " match" : " yet"}.</p>}
    </div>
  );
}

export function Audit() {
  const [data, setData] = useState<{ chain: ChainStatus; events: AuditEvent[] } | null>(null);
  useEffect(() => { api.audit().then(setData); }, []);
  if (!data) return <div className="panel"><p className="muted">Laden…</p></div>;
  return (
    <div className="panel">
      <h1>Auditlogboek</h1>
      <p className={`chain ${data.chain.ok ? "ok" : "bad"}`}>
        {data.chain.ok
          ? `Hash chain intact · ${data.chain.events} events · head ${data.chain.head?.slice(0, 12)}…`
          : `Hash chain BROKEN at event ${data.chain.broken_at}: ${data.chain.reason}`}
      </p>
      <table>
        <thead><tr><th>#</th><th>When</th><th>Actor</th><th>Action</th><th>Target</th><th>Detail</th></tr></thead>
        <tbody>
          {data.events.map((e) => (
            <tr key={e.seq}>
              <td className="muted">{e.seq}</td>
              <td>{fmt(e.at)}</td>
              <td>{e.actor}</td>
              <td><code>{e.action}</code></td>
              <td className="muted">{e.target}</td>
              <td className="detail">{JSON.stringify(e.detail)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function System({ status }: { status: SystemStatus | null }) {
  const [tools, setTools] = useState<ToolInfo[]>([]);
  useEffect(() => { api.tools().then(setTools); }, []);
  if (!status) return <div className="panel"><p className="muted">Laden…</p></div>;
  const pct = Math.min(100, (status.budget.spent_eur / status.budget.monthly_eur) * 100);
  return (
    <div className="panel">
      <h1>Systeem</h1>
      <div className="cards">
        <div className="card">
          <h3>AI-modellen</h3>
          <p className={status.llm.configured ? "ok" : "warn"}>
            {status.llm.provider}: {status.llm.configured ? "configured" : "no API key configured"}
          </p>
          {Object.entries(status.llm.models).map(([t, m]) => <p key={t} className="muted">{t}: {m}</p>)}
        </div>
        <div className="card">
          <h3>AI-budget deze maand</h3>
          <p className="big">€{status.budget.spent_eur.toFixed(2)} <span className="muted">/ €{status.budget.monthly_eur.toFixed(0)}</span></p>
          <div className="meter"><div style={{ width: `${pct}%` }} className={pct > 80 ? "hot" : ""} /></div>
        </div>
        <div className="card">
          <h3>Onderdelen</h3>
          {Object.entries(status.subsystems).map(([k, v]) => (
            <p key={k}><span className={`dot ${v.startsWith("active") ? "on" : "off"}`} /> {k.replace("_", " ")} <span className="muted">— {v}</span></p>
          ))}
        </div>
      </div>
      <Health />
      <Devices />
      <Voice />
      <Backups />
      <h2>Hulpmiddelen van AURIX</h2>
      <table>
        <thead><tr><th>Tool</th><th>Level</th><th>Description</th></tr></thead>
        <tbody>
          {tools.map((t) => (
            <tr key={t.name}>
              <td><code>{t.name}</code></td>
              <td><span className={`level-badge l${t.level}`}>L{t.level}</span></td>
              <td>{t.description}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">AURIX Core {status.version} · {status.env}</p>
    </div>
  );
}

const CHECK_NL: Record<string, string> = { disk: "Schijfruimte", backup: "Back-up", offsite: "Buitenshuis" };

function Health() {
  const [h, setH] = useState<HealthDetails | null>(null);
  useEffect(() => {
    const load = () => api.health().then(setH).catch(() => {});
    load();
    const t = setInterval(load, 30_000);
    return () => clearInterval(t);
  }, []);
  if (!h) return null;
  const up = h.uptime_hours < 48 ? `${h.uptime_hours.toFixed(1)} u` : `${(h.uptime_hours / 24).toFixed(1)} dagen`;
  return (
    <>
      <h2>Gezondheid</h2>
      <div className="cards">
        <div className="card">
          {h.checks.map((c) => (
            <p key={c.id}>
              <span className={`dot ${c.state === "ok" ? "on" : c.state === "warn" ? "warn" : "bad"}`} /> {CHECK_NL[c.id] ?? c.id}{" "}
              <span className="muted">— {c.text}</span>
            </p>
          ))}
        </div>
        <div className="card">
          <p>Draait al {up} op <strong>{h.host}</strong></p>
          <p className="muted small">{h.os} · Python {h.python}</p>
          <p className="muted small">
            Database {h.database_mb ?? "?"} MB · schijf {h.disk_free_gb} / {h.disk_total_gb} GB vrij
          </p>
        </div>
      </div>
    </>
  );
}

function Backups() {
  const [data, setData] = useState<BackupList | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.backups().then(setData).catch((e) => setError((e as Error).message));
  useEffect(() => { load(); }, []);

  async function now() {
    setBusy(true);
    setError(null);
    try {
      await api.backupNow();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      load();
    }
  }

  if (!data) return null;
  return (
    <>
      <h2>Back-ups</h2>
      <div className="card">
        <p className={data.enabled ? "ok" : "warn"}>
          {data.enabled
            ? `Automatic: every ${data.interval_hours} h, newest ${data.keep} kept`
            : "Automatic backups are switched off (AURIX_BACKUP_ENABLED)"}
        </p>
        <p className="muted small">Folder: {data.directory}</p>
        {data.last_error && <p className="error">Last backup failed: {data.last_error}</p>}
        <ul className="plain">
          {data.backups.map((b) => (
            <li key={b.name}>
              <code>{b.name}</code> <span className="muted">{b.bytes < 1e6 ? `${Math.ceil(b.bytes / 1e3)} KB` : `${(b.bytes / 1e6).toFixed(1)} MB`}</span>
            </li>
          ))}
          {data.backups.length === 0 && <li className="muted">No backups yet.</li>}
        </ul>
        <h3>Buitenshuis (versleuteld)</h3>
        {!data.offsite_configured ? (
          <p className="warn small">
            Nog niet ingesteld. Zet <code>AURIX_OFFSITE_DIR</code> (bv. een map in OneDrive) en <code>AURIX_BACKUP_KEY</code>{" "}
            in .env — zie de installatiegids, “Back-ups buitenshuis”.
          </p>
        ) : !data.key_configured ? (
          <p className="error small">AURIX_BACKUP_KEY ontbreekt: zonder sleutel wordt er niets buitenshuis gezet.</p>
        ) : (
          <>
            <p className={data.offsite_error ? "error small" : "ok small"}>
              {data.offsite_error
                ? `Laatste kopie mislukt: ${data.offsite_error}`
                : data.offsite_at
                  ? `Laatste kopie versleuteld en gecontroleerd (proefherstel): ${new Date(data.offsite_at).toLocaleString("nl-BE")}`
                  : "Nog geen kopie: komt bij de volgende back-up."}
            </p>
            <p className="muted small">Map: {data.offsite_dir} · {data.offsite.length} kopieën (max. {data.offsite_keep})</p>
          </>
        )}
        <button className="primary" disabled={busy} onClick={now}>{busy ? "Bezig met back-up…" : "Nu een back-up maken"}</button>
        {error && <p className="error">{error}</p>}
        <p className="muted small">
          Restore: stop AURIX, then run <code>python -m aurix.backup restore &lt;file&gt; --yes</code> in the backend folder.
        </p>
      </div>
    </>
  );
}

function Voice() {
  const [v, setV] = useState<VoiceStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.voice().then(setV).catch((e) => setError((e as Error).message));
  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  if (!v) return null;

  async function toggle() {
    if (!v) return;
    setBusy(true);
    setError(null);
    try {
      await api.listen(!v.listener.listening);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      load();
    }
  }

  const PHASE: Record<string, string> = {
    off: "off", listening: "listening for “AURIX”", awake: "heard “AURIX”, waiting for your question",
    thinking: "thinking", speaking: "speaking",
  };
  return (
    <>
      <h2>Spraak</h2>
      <div className="card">
        {v.state === "ready" ? (
          <p className="ok">
            Ready · speech recognition {v.speech_recognition} (Punjabi: {v.speech_recognition_punjabi})
            {v.last_recognition_seconds != null && <> · laatste zin herkend in {v.last_recognition_seconds} s</>}
          </p>
        ) : (
          <p className="warn">Voice is {v.state}{v.detail ? `: ${v.detail}` : ""}</p>
        )}
        <p className="muted small">
          Voices: {Object.entries(v.voices).map(([l, n]) => `${l} ${n}`).join(" · ") || "none"}
          {!v.voices.pa && " · Punjabi replies are shown as text (no local Punjabi voice yet)"}
        </p>
        <div className="voice-core"><Core size={150} label /></div>
        <p>Hands-free: <strong>{PHASE[v.listener.phase] ?? v.listener.phase}</strong>
          {v.listener.interruptions > 0 && <span className="muted small"> · onderbroken: {v.listener.interruptions}×</span>}
        </p>
        <button className="primary" disabled={busy || v.state !== "ready"} onClick={toggle}>
          {v.listener.listening ? "Stop met luisteren" : "Luister naar “AURIX”"}
        </button>
        {v.listener.error && <p className="error">{v.listener.error}</p>}
        {error && <p className="error">{error}</p>}
        {v.listener.last_heard && <p className="muted small">Last heard: “{v.listener.last_heard}”</p>}
        {v.listener.history.length > 0 && (
          <ul className="plain">
            {v.listener.history.slice().reverse().map((h, i) => (
              <li key={i}><strong>🎙 {h.heard}</strong> <span className="muted">→ {h.reply}</span></li>
            ))}
          </ul>
        )}
        <p className="muted small">
          Zeg “AURIX” en dan je vraag, bv. “AURIX, wat staat er vandaag op de planning?”. Na een antwoord kun je 8 seconden
          een vervolgvraag stellen zonder “AURIX”. Onderbreken: zeg “AURIX” of “stop” terwijl hij praat, of klik op ■ Stop;
          hij zwijgt meteen en luistert naar je nieuwe vraag. Goedkeuren kan nooit met je stem: dat blijft in de console.
          Audio is processed on this computer and not stored.
        </p>
      </div>
    </>
  );
}
