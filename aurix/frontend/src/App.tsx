import { useCallback, useEffect, useState } from "react";
import { ApiError, api, auth, type SystemStatus } from "./api";
import { core, pollCore } from "./core";
import { Core } from "./views/Core";
import { watchNotifications } from "./notify";
import { Home } from "./views/Home";
import { deviceName, passkeyProof, passkeysSupported } from "./device";
import { refreshHud } from "./hud";

function Login({ onLogin, error }: { onLogin: () => void; error: string | null }) {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [passkey, setPasskey] = useState(false);
  const [mode, setMode] = useState<"token" | "code">(window.innerWidth < 760 ? "code" : "token");
  const [code, setCode] = useState("");
  useEffect(() => {
    if (passkeysSupported()) api.passkeyAvailable().then((r) => setPasskey(r.available)).catch(() => {});
  }, []);

  async function withToken(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.login(token.trim(), deviceName());
      auth.set(r.session_token); // this device's own session; the owner token itself is not stored
      onLogin();
    } catch (err) {
      setMsg((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function withCode(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.pair(code, deviceName());
      auth.set(r.session_token);
      onLogin();
    } catch (err) {
      setMsg((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function withPasskey() {
    setBusy(true);
    setMsg(null);
    try {
      const proof = await passkeyProof(await api.passkeyLoginOptions());
      const r = await api.passkeyLogin(proof, deviceName());
      auth.set(r.session_token);
      onLogin();
    } catch (err) {
      setMsg((err as Error).name === "NotAllowedError" ? "Geannuleerd." : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <Core size={220} />
      <h1>AURIX</h1>
      {passkey && (
        <button className="primary passkey-btn" disabled={busy} onClick={withPasskey}>
          ◉ Ontgrendelen met passkey
        </button>
      )}
      {mode === "code" ? (
        <>
          <p className="muted">
            {passkey ? "of geef" : "Geef"} de koppelcode in. Die vind je op de laptop: Systeem → Toestellen → 📱 Gsm koppelen.
          </p>
          <form onSubmit={withCode}>
            <input
              className="pair-input"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={7}
              autoFocus={!passkey}
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ""))}
              placeholder="000 000"
            />
            <button className={passkey ? "" : "primary"} disabled={code.replace(/\D/g, "").length !== 6 || busy}>
              Koppelen
            </button>
          </form>
          <button className="link small" onClick={() => setMode("token")}>Inloggen met het eigenaarstoken</button>
        </>
      ) : (
        <>
          <p className="muted">{passkey ? "of geef je eigenaarstoken in." : "Geef je eigenaarstoken in."}</p>
          <form onSubmit={withToken}>
            <input type="password" autoFocus={!passkey} value={token} onChange={(e) => setToken(e.target.value)} placeholder="Eigenaarstoken" />
            <button className={passkey ? "" : "primary"} disabled={!token.trim() || busy}>Ontgrendelen</button>
          </form>
          <button className="link small" onClick={() => setMode("code")}>Inloggen met een koppelcode</button>
        </>
      )}
      {(msg || error) && <p className="error">{msg || error}</p>}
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
          setError(e.status === 503 ? e.message : auth.get() ? "Je bent afgemeld op dit toestel. Meld opnieuw aan." : null);
          if (e.status === 401) auth.clear();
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
        api.logout().catch(() => {}).finally(() => {
          auth.clear();
          setAuthed(false);
          setError(null);
        });
      }}
    />
  );
}
