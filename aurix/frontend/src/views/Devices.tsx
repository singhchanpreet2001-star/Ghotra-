/** Toestellen & meldingen (M5): signed-in devices, passkeys, push notifications on this device. */
import { useCallback, useEffect, useState } from "react";
import { api, type DevicesView } from "../api";
import { currentPushEndpoint, deviceName, disablePush, enablePush, installed, passkeysSupported, pushSupported, registerPasskey } from "../device";
import { ago, useNow } from "../hud";

export function Devices() {
  const [v, setV] = useState<DevicesView | null>(null);
  const [pushOn, setPushOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pair, setPair] = useState<{ code: string; until: number } | null>(null);
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!pair) return;
    const t = setInterval(() => {
      const s = Math.max(0, Math.round((pair.until - Date.now()) / 1000));
      setLeft(s);
      if (s === 0) setPair(null);
    }, 500);
    return () => clearInterval(t);
  }, [pair]);
  const now = useNow(60_000);
  const load = useCallback(async () => {
    try {
      setV(await api.devices());
      setPushOn(!!(await currentPushEndpoint()));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  const act = async (f: () => Promise<unknown>, ok?: string) => {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      await f();
      if (ok) setMsg(ok);
    } catch (e) {
      const err = e as Error;
      setError(err.name === "NotAllowedError" ? "Geannuleerd." : err.message);
    } finally {
      setBusy(false);
      load();
    }
  };
  if (!v) return null;
  const secure = window.isSecureContext;
  const here = v.passkeys.filter((p) => p.rp_id === v.rp_id);

  return (
    <>
      <h2>Toestellen & meldingen</h2>
      <div className="cards">
        <div className="card">
          <h3>Aangemelde toestellen</h3>
          <ul className="plain dev-list">
            {v.devices.map((d) => (
              <li key={d.id}>
                <span>
                  {d.method === "passkey" ? "◉" : d.method === "pairing" ? "📱" : "▣"} <strong>{d.name}</strong>
                  {d.current && <span className="badge info">dit toestel</span>}
                  <br />
                  <span className="muted small">
                    aangemeld {ago(d.created_at, now)}
                    {d.last_seen && ` · laatst actief ${ago(d.last_seen, now)}`}
                  </span>
                </span>
                {!d.current && (
                  <button className="chip danger" disabled={busy} onClick={() => act(() => api.revokeDevice(d.id), `${d.name} is afgemeld.`)}>
                    Afmelden
                  </button>
                )}
              </li>
            ))}
            {v.devices.length === 0 && <li className="muted small">Nog geen toestellen (aangemeld met het eigenaarstoken zelf).</li>}
          </ul>
          {pair ? (
            <div className="pair-box">
              <span className="muted small">Typ deze code op je gsm (bij “Inloggen met een koppelcode”):</span>
              <strong className="pair-code">{pair.code.slice(0, 3)} {pair.code.slice(3)}</strong>
              <span className="muted small">
                Nog {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")} geldig · werkt één keer
              </span>
              <button className="chip" onClick={() => { setPair(null); load(); }}>Klaar</button>
            </div>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  const r = await api.pairingCode();
                  setPair({ code: r.code, until: Date.now() + r.valid_seconds * 1000 });
                  setLeft(r.valid_seconds);
                })
              }
            >
              📱 Gsm koppelen
            </button>
          )}
          <p className="muted small">Gsm kwijt? Meld hem hier af: hij kan dan niets meer, zonder dat je token verandert.</p>
        </div>

        <div className="card">
          <h3>Passkeys</h3>
          <p className="muted small">
            Ontgrendel met vingerafdruk, gezicht of pincode in plaats van het token. Een passkey hoort bij het adres{" "}
            <code>{v.rp_id}</code>: maak er een op elk adres dat je gebruikt (laptop en Tailscale). Met een passkey vragen
            niveau-3-acties hem ook als tweede bevestiging.
          </p>
          <ul className="plain dev-list">
            {v.passkeys.map((p) => (
              <li key={p.id}>
                <span>
                  ◉ <strong>{p.name}</strong> <span className="muted small">· {p.rp_id}{p.last_used && ` · gebruikt ${ago(p.last_used, now)}`}</span>
                </span>
                <button className="chip danger" disabled={busy} onClick={() => act(() => api.deletePasskey(p.id))}>🗑</button>
              </li>
            ))}
          </ul>
          {passkeysSupported() ? (
            <button className={here.length ? "" : "primary"} disabled={busy} onClick={() => act(() => registerPasskey(deviceName()), "Passkey toegevoegd.")}>
              ＋ Passkey toevoegen op dit toestel
            </button>
          ) : (
            <p className="warn small">Passkeys werken alleen via https:// of op localhost (dit adres: {window.location.host}).</p>
          )}
        </div>

        <div className="card">
          <h3>Meldingen op dit toestel</h3>
          {!v.push.ready ? (
            <p className="warn small">Pushmeldingen zijn niet beschikbaar: {v.push.error ?? "uitgeschakeld"}.</p>
          ) : !secure || !pushSupported() ? (
            <p className="warn small">
              {/iPhone|iPad/.test(navigator.userAgent) && !installed()
                ? "Op iPhone: open AURIX via https (Tailscale), tik op Delen → Zet op beginscherm, en open AURIX vanaf het beginscherm."
                : "Deze browser of dit adres ondersteunt geen pushmeldingen (https nodig)."}
            </p>
          ) : pushOn ? (
            <>
              <p className="ok small">Aan: goedkeuringen, herinneringen en resultaten komen ook als AURIX dicht is.</p>
              <div className="row">
                <button disabled={busy} onClick={() => act(async () => { const r = await api.pushTest(); if (!r.sent) throw new Error("Testmelding niet afgeleverd."); }, "Testmelding verstuurd.")}>
                  Testmelding
                </button>
                <button className="chip" disabled={busy} onClick={() => act(disablePush)}>Uitzetten</button>
              </div>
            </>
          ) : (
            <button className="primary" disabled={busy} onClick={() => act(() => enablePush(v.push.public_key!), "Meldingen staan aan.")}>
              🔔 Meldingen aanzetten
            </button>
          )}
          <p className="muted small">{v.push.subscriptions.length} toestel(len) ontvangen meldingen.</p>
        </div>
      </div>
      {msg && <p className="ok small">{msg}</p>}
      {error && <p className="error">{error}</p>}
    </>
  );
}
