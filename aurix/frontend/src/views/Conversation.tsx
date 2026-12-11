import { useCallback, useEffect, useRef, useState } from "react";
import { api, type ConversationDetail, type ConversationSummary, type Tier, type TurnResult } from "../api";
import { ApprovalCard } from "./ApprovalCard";

const LANG: Record<string, string> = { nl: "Nederlands", en: "English", pa: "ਪੰਜਾਬੀ" };

export function Conversation({ onChange }: { onChange: () => void }) {
  const [list, setList] = useState<ConversationSummary[]>([]);
  const [current, setCurrent] = useState<ConversationDetail | null>(null);
  const [input, setInput] = useState("");
  const [tier, setTier] = useState<Tier | "auto">("auto");
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<TurnResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const refreshList = useCallback(() => api.conversations().then(setList).catch(() => {}), []);
  const open = useCallback(async (id: string) => {
    setCurrent(await api.conversation(id));
    setLast(null);
  }, []);

  useEffect(() => {
    refreshList();
  }, [refreshList]);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [current, busy]);

  async function afterTurn(r: TurnResult) {
    setLast(r);
    await open(r.conversation_id);
    setLast(r);
    refreshList();
    onChange();
  }

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    setBusy(true);
    setError(null);
    setInput("");
    setCurrent((c) =>
      c
        ? { ...c, messages: [...c.messages, { id: "pending", role: "user", text, tools: [], model: null, created_at: "" }] }
        : { id: "", title: text, state: "running", language: null, updated_at: "", approvals: [],
            messages: [{ id: "pending", role: "user", text, tools: [], model: null, created_at: "" }] },
    );
    try {
      await afterTurn(await api.chat(text, current?.id || undefined, tier === "auto" ? undefined : tier));
    } catch (e) {
      setError((e as Error).message);
      setInput(text);
      if (current?.id) open(current.id);
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    if (!current) return;
    await afterTurn(await api.cancel(current.id));
  }

  return (
    <div className="conversation">
      <aside className="threads">
        <button className="primary wide" onClick={() => { setCurrent(null); setLast(null); }}>
          New conversation
        </button>
        <ul>
          {list.map((c) => (
            <li key={c.id} className={current?.id === c.id ? "active" : ""} onClick={() => open(c.id)}>
              <span className="thread-title">{c.title}</span>
              <span className="thread-meta">
                {c.state === "awaiting_approval" && <span className="dot warn" title="Waiting for approval" />}
                {c.language ? LANG[c.language] : ""}
              </span>
            </li>
          ))}
        </ul>
      </aside>

      <section className="chat">
        <div className="messages">
          {!current && (
            <div className="empty">
              <div className="orb" aria-hidden />
              <h2>AURIX</h2>
              <p>Ask in Dutch, English or Punjabi. Consequential actions always wait for your approval.</p>
            </div>
          )}
          {current?.messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              {m.tools.length > 0 && (
                <div className="traces">
                  {m.tools.map((t, i) =>
                    t.kind === "call" ? (
                      <span key={i} className="trace call" title={JSON.stringify(t.input)}>⚙ {t.name}</span>
                    ) : (
                      <span key={i} className={`trace result ${t.error ? "err" : ""}`} title={t.output}>
                        {t.error ? "✕" : "✓"} {(t.output ?? "").slice(0, 60)}
                      </span>
                    ),
                  )}
                </div>
              )}
              {m.text && <div className="bubble">{m.text}</div>}
              {m.role === "assistant" && m.model && <div className="msg-meta">{m.model}</div>}
            </div>
          ))}
          {busy && <div className="msg assistant"><div className="bubble thinking"><span /><span /><span /></div></div>}
          {current?.approvals.map((a) => (
            <ApprovalCard key={a.id} a={a} onDone={afterTurn} />
          ))}
          {current?.state === "awaiting_approval" && (
            <button className="ghost small" onClick={cancel}>Cancel this task</button>
          )}
          {last?.notice && <p className="notice">{last.notice}</p>}
          {error && <p className="error">{error}</p>}
          <div ref={endRef} />
        </div>

        <div className="composer">
          {last?.route && (
            <div className="route">
              {last.route.tier} · {last.route.model} · {last.route.reason}
              {last.language && <> · {LANG[last.language]}</>}
            </div>
          )}
          <div className="composer-row">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              placeholder="Message AURIX…  (Enter to send, Shift+Enter for a new line)"
              rows={2}
              disabled={busy || current?.state === "awaiting_approval"}
            />
            <select value={tier} onChange={(e) => setTier(e.target.value as Tier | "auto")} title="Model tier">
              <option value="auto">Auto</option>
              <option value="fast">Fast</option>
              <option value="standard">Standard</option>
              <option value="deep">Deep</option>
            </select>
            <button className="primary" onClick={send} disabled={busy || !input.trim()}>Send</button>
          </div>
        </div>
      </section>
    </div>
  );
}
