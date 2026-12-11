import { useState } from "react";
import { api, type Approval, type TurnResult } from "../api";

const LEVEL_LABEL: Record<number, string> = { 2: "Confirmation required", 3: "Explicit authorization" };

export function ApprovalCard({ a, onDone }: { a: Approval; onDone: (r: TurnResult) => void }) {
  const [busy, setBusy] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const required = `AUTHORIZE ${a.tool}`;

  async function decide(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      onDone(await api.decide(a.id, approve, a.level >= 3 ? phrase : undefined, note || undefined));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`approval level-${a.level}`}>
      <div className="approval-head">
        <span className={`level-badge l${a.level}`}>L{a.level}</span>
        <span className="approval-title">{LEVEL_LABEL[a.level] ?? "Approval"}</span>
        <code className="muted">{a.tool}</code>
      </div>
      <p className="approval-summary">{a.summary}</p>
      <details>
        <summary>Exact request</summary>
        <pre>{JSON.stringify(a.input, null, 2)}</pre>
      </details>
      {a.level >= 3 && (
        <label className="field">
          Type <code>{required}</code> to authorize
          <input value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder={required} />
        </label>
      )}
      <input className="note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for AURIX (optional)" />
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={busy || (a.level >= 3 && phrase.trim() !== required)} onClick={() => decide(true)}>
          Approve
        </button>
        <button className="ghost" disabled={busy} onClick={() => decide(false)}>
          Decline
        </button>
      </div>
    </div>
  );
}
