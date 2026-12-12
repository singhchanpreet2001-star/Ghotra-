import { useCallback, useEffect, useState } from "react";
import { ApiError, api, auth, type SystemStatus } from "./api";
import { core, pollCore } from "./core";
import { Core } from "./views/Core";
import { watchNotifications } from "./notify";
import { Home } from "./views/Home";
import { refreshHud } from "./hud";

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
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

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
  useEffect(() => (authed ? watchNotifications(() => { refresh(); refreshHud(); }) : undefined), [authed, refresh]);

  if (authed === false) return <Login onLogin={refresh} error={error} />;
  if (authed === null) return <div className="login"><Core size={220} />{error && <p className="error">{error}</p>}</div>;

  return (
    <Home
      status={status}
      onRefresh={refresh}
      onLock={() => {
        auth.clear();
        setAuthed(false);
        setError(null);
      }}
    />
  );
}
