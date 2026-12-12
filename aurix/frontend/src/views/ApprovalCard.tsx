import { useState } from "react";
import { api, type Approval, type PasskeyProof, type StreamEvent, type TurnResult } from "../api";
import { passkeyProof } from "../device";

const LEVEL_LABEL: Record<number, string> = { 2: "Confirmation required", 3: "Explicit authorization" };

export function ApprovalCard({
  a,
  onDone,
  onStart,
  onEvent,
  onFail,
}: {
  a: Approval;
  onDone: (r: TurnResult) => void;
  /** With onEvent, the resumed turn is streamed live (used inside a conversation). */
  onStart?: () => void;
  onEvent?: (e: StreamEvent) => void;
  onFail?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const required = `AUTHORIZE ${a.tool}`;

  async function decide(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      const confirmation = a.level >= 3 ? phrase : undefined;
      // Level 3 + a passkey on this address: confirm with fingerprint/face/PIN as well (second factor)
      let passkey: PasskeyProof | undefined;
      if (approve && a.level >= 3 && (await api.passkeyAvailable()).available) {
        passkey = await passkeyProof(await api.approvalPasskeyOptions(a.id));
      }
      if (onEvent) {
        onStart?.();
        onDone(await api.decideStream(a.id, approve, onEvent, confirmation, note || undefined, passkey));
      } else {
        onDone(await api.decide(a.id, approve, confirmation, note || undefined, passkey));
      }
    } catch (e) {
      setError((e as Error).message);
      onFail?.();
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
