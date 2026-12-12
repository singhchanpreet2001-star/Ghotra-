import { useCallback, useEffect, useState } from "react";
import { ApiError, api, auth, type SystemStatus } from "./api";
import { core, pollCore } from "./core";
import { Conversation } from "./views/Conversation";
import { Core } from "./views/Core";
import { Approvals, Audit, Memory, System } from "./views/Panels";
import { Planning } from "./views/Planning";
import { CommandCenter } from "./views/Hud";
import { refreshHud } from "./hud";
import { watchNotifications } from "./notify";

type View = "conversation" | "planning" | "approvals" | "memory" | "audit" | "system";
const NAV: { id: View; label: string; icon: string }[] = [
  { id: "conversation", label: "Gesprek", icon: "◉" },
  { id: "planning", label: "Planning", icon: "◷" },
  { id: "approvals", label: "Goedkeuringen", icon: "◆" },
  { id: "memory", label: "Geheugen", icon: "◈" },
  { id: "audit", label: "Audit", icon: "▤" },
  { id: "system", label: "Systeem", icon: "◎" },
];

function Login({ onLogin, error }: { onLogin: () => void; error: string | null }) {
  const [token, setToken] = useState("");
  return (
    <div className="login">
      <Core size={220} />
      <h1>AURIX</h1>
      <p className="muted">Geef je eigenaarstoken in.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          auth.set(token.trim());
          onLogin();
        }}
      >
        <input type="password" autoFocus value={token} onChange={(e) => setToken(e.target.value)} placeholder="Eigenaarstoken" />
        <button className="primary" disabled={!token.trim()}>Ontgrendelen</button>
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
  const [zoom, setZoom] = useState(false);
  const openZoom = () => {
    refreshHud();
    setZoom(true);
  };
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
          setError(e.status === 503 ? e.message : auth.get() ? "Dat token werd niet aanvaard." : null);
        } else setError("AURIX Core is niet bereikbaar. Draait aurix-server?");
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
  if (authed === null) return <div className="login"><Core size={220} />{error && <p className="error">{error}</p>}</div>;

  return (
    <div className="shell">
      <nav className="rail">
        <button className="brand" onClick={openZoom} title="AURIX-commandocentrum"><Core size={34} /> AURIX</button>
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
            <span className={`dot ${status?.llm.configured ? "on" : "off"}`} /> AI-model {status?.llm.configured ? "klaar" : "niet ingesteld"}
          </div>
          <div className="statusline">
            <span className={`dot ${status?.audit.ok ? "on" : "bad"}`} /> Audit {status?.audit.ok ? "intact" : "beschadigd"}
          </div>
          <div className="statusline">
            <span className={`dot ${status?.voice?.listener.listening ? "on" : status?.voice?.state === "ready" ? "on" : "off"}`} />{" "}
            Spraak: {status?.voice?.listener.listening
              ? "luistert naar “AURIX”"
              : status?.voice?.state === "ready" ? "druk-om-te-spreken" : status?.voice?.state === "off" ? "uit" : status?.voice?.state ?? "…"}
          </div>
          <div className="statusline muted">€{status?.budget.spent_eur.toFixed(2)} / €{status?.budget.monthly_eur.toFixed(0)} deze maand</div>
          <button className="link" onClick={() => { auth.clear(); setAuthed(false); setError(null); }}>Vergrendelen</button>
        </div>
      </nav>
      <main>
        {view === "conversation" && (
          <Conversation
            onChange={refresh}
            voiceReady={status?.voice?.state === "ready"}
            openRequest={openConv}
            onZoom={openZoom}
          />
        )}
        {view === "planning" && <Planning onChange={refresh} onOpenConversation={openConversation} />}
        {view === "approvals" && <Approvals onChange={refresh} />}
        {view === "memory" && <Memory />}
        {view === "audit" && <Audit />}
        {view === "system" && <System status={status} />}
      </main>
      {zoom && <CommandCenter onClose={() => setZoom(false)} onNavigate={setView} onOpenConversation={openConversation} />}
    </div>
  );
}
