import { useCallback, useEffect, useState } from "react";
import { ApiError, api, auth, type SystemStatus } from "./api";
import { core, pollCore } from "./core";
import { Conversation } from "./views/Conversation";
import { Core } from "./views/Core";
import { Approvals, Audit, Memory, System } from "./views/Panels";
import { Planning } from "./views/Planning";
import { watchNotifications } from "./notify";

type View = "conversation" | "planning" | "approvals" | "memory" | "audit" | "system";
const NAV: { id: View; label: string; icon: string }[] = [
  { id: "conversation", label: "Conversation", icon: "◉" },
  { id: "planning", label: "Planning", icon: "◷" },
  { id: "approvals", label: "Approvals", icon: "◆" },
  { id: "memory", label: "Memory", icon: "◈" },
  { id: "audit", label: "Audit", icon: "▤" },
  { id: "system", label: "System", icon: "◎" },
];

function Login({ onLogin, error }: { onLogin: () => void; error: string | null }) {
  const [token, setToken] = useState("");
  return (
    <div className="login">
      <div className="orb" aria-hidden />
      <h1>AURIX</h1>
      <p className="muted">Enter your owner token.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          auth.set(token.trim());
          onLogin();
        }}
      >
        <input type="password" autoFocus value={token} onChange={(e) => setToken(e.target.value)} placeholder="Owner token" />
        <button className="primary" disabled={!token.trim()}>Unlock</button>
      </form>
      {error && <p className="error">{error}</p>}
    </div>
  );
}

export default function App() {
  const [view, setView] = useState<View>("conversation");
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openConv, setOpenConv] = useState<{ id: string; n: number } | null>(null);
  const openConversation = (id: string) => {
    setOpenConv((o) => ({ id, n: (o?.n ?? 0) + 1 }));
    setView("conversation");
  };

  const refresh = useCallback(() => {
    api
      .status()
      .then((s) => {
        setStatus(s);
        setAuthed(true);
      })
      .catch((e) => {
        if (e instanceof ApiError && (e.status === 401 || e.status === 503)) {
          setAuthed(false);
          setError(e.status === 503 ? e.message : auth.get() ? "That token was not accepted." : null);
        } else setError("AURIX Core is not reachable.");
      });
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 30_000);
    return () => clearInterval(t);
  }, [refresh]);

  useEffect(() => {
    core.setVoiceReady(status?.voice?.state === "ready");
  }, [status]);
  useEffect(() => (authed ? pollCore() : undefined), [authed]);
  useEffect(() => (authed ? watchNotifications(refresh) : undefined), [authed, refresh]);

  if (authed === false) return <Login onLogin={refresh} error={error} />;
  if (authed === null) return <div className="login"><div className="orb" aria-hidden />{error && <p className="error">{error}</p>}</div>;

  return (
    <div className="shell">
      <nav className="rail">
        <div className="brand"><Core size={34} /> AURIX</div>
        {NAV.map((n) => (
          <button key={n.id} className={view === n.id ? "active" : ""} onClick={() => setView(n.id)}>
            <span className="icon">{n.icon}</span>
            {n.label}
            {n.id === "approvals" && !!status?.approvals_pending && <span className="badge">{status.approvals_pending}</span>}
            {n.id === "planning" && !!status?.notifications_unread && <span className="badge info">{status.notifications_unread}</span>}
          </button>
        ))}
        <div className="rail-foot">
          <div className="statusline">
            <span className={`dot ${status?.llm.configured ? "on" : "off"}`} /> Model {status?.llm.configured ? "ready" : "not configured"}
          </div>
          <div className="statusline">
            <span className={`dot ${status?.audit.ok ? "on" : "bad"}`} /> Audit {status?.audit.ok ? "intact" : "broken"}
          </div>
          <div className="statusline">
            <span className={`dot ${status?.voice?.listener.listening ? "on" : status?.voice?.state === "ready" ? "on" : "off"}`} />{" "}
            Voice: {status?.voice?.listener.listening
              ? "listening for “AURIX”"
              : status?.voice?.state === "ready" ? "push-to-talk" : status?.voice?.state ?? "…"}
          </div>
          <div className="statusline muted">€{status?.budget.spent_eur.toFixed(2)} / €{status?.budget.monthly_eur.toFixed(0)} this month</div>
          <button className="link" onClick={() => { auth.clear(); setAuthed(false); setError(null); }}>Lock</button>
        </div>
      </nav>
      <main>
        {view === "conversation" && (
          <Conversation onChange={refresh} voiceReady={status?.voice?.state === "ready"} openRequest={openConv} />
        )}
        {view === "planning" && <Planning onChange={refresh} onOpenConversation={openConversation} />}
        {view === "approvals" && <Approvals onChange={refresh} />}
        {view === "memory" && <Memory />}
        {view === "audit" && <Audit />}
        {view === "system" && <System status={status} />}
      </main>
    </div>
  );
}
