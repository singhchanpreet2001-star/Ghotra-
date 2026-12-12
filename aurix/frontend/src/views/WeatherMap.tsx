/** Weather map of Belgium: the large cities; click one to zoom in on the towns around it (Gent -> Zelzate, Eeklo...). */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type MapPlace, type WeatherMap as MapData } from "../api";
import { BELGIUM_BOX, PROVINCES, project } from "../belgium";
import { Core } from "./Core";

type Box = [number, number, number, number];
const ASPECT = 1.55; // width / height of the map area

const deg = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}°`);

/** Grow a box to the map's aspect ratio, around its centre. */
function fit([x, y, w, h]: Box): Box {
  if (w / h > ASPECT) {
    const nh = w / ASPECT;
    return [x, y - (nh - h) / 2, w, nh];
  }
  const nw = h * ASPECT;
  return [x - (nw - w) / 2, y, nw, h];
}

function boxAround(places: { lat: number; lon: number }[]): Box {
  const pts = places.map((p) => project(p.lat, p.lon));
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const pad = 9;
  return fit([Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) - Math.min(...xs) + 2 * pad, Math.max(...ys) - Math.min(...ys) + 2 * pad]);
}

const HOME = fit(BELGIUM_BOX);

/** Smoothly animated viewBox. */
function useAnimatedBox(target: Box): Box {
  const [box, setBox] = useState<Box>(target);
  const from = useRef<Box>(target);
  useEffect(() => {
    const start = performance.now();
    const a = from.current;
    let raf = 0;
    const step = (t: number) => {
      const k = Math.min(1, (t - start) / 750);
      const e = 1 - Math.pow(1 - k, 3);
      const b = a.map((v, i) => v + (target[i] - v) * e) as Box;
      from.current = b;
      setBox(b);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target]);
  return box;
}

export function WeatherMap({ onClose, home }: { onClose: () => void; home?: string }) {
  const [region, setRegion] = useState<string | null>(null);
  const [data, setData] = useState<Record<string, MapData>>({});
  const [selected, setSelected] = useState<string | null>(null);
  const key = region ?? "";
  const current = data[key];

  useEffect(() => {
    if (data[key]) return;
    api.weatherMap(region ?? undefined).then((d) => setData((o) => ({ ...o, [key]: d }))).catch(() => {});
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      if (region) setRegion(null);
      else onClose();
    };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [region, onClose]);

  const overview = data[""]?.places ?? [];
  const places: MapPlace[] = region ? current?.places ?? overview.filter((p) => p.id === region) : overview;
  const target = useMemo<Box>(() => (region && current?.places.length ? boxAround(current.places) : HOME), [region, current]);
  const box = useAnimatedBox(target);
  const s = box[2] / HOME[2]; // marker scale: same size on screen at every zoom
  const regionName = region ? current?.region?.name ?? overview.find((p) => p.id === region)?.name : null;
  const sel = places.find((p) => p.name === selected) ?? places[0];

  const open = (p: MapPlace) => {
    if (!region && p.id) {
      setRegion(p.id);
      setSelected(p.name);
    } else setSelected(p.name);
  };

  return (
    <div className="wm" role="dialog" aria-label="Weerkaart van België">
      <div className="wm-panel">
        <header className="wm-head">
          <Core size={46} />
          <div>
            <div className="wm-title">Weerkaart · {regionName ? `${regionName} en omgeving` : "België"}</div>
            <div className="wm-sub">{region ? "Klik op een plaats voor details" : "Klik op een stad om in te zoomen"}</div>
          </div>
          {region && <button className="wm-back" onClick={() => setRegion(null)}>← België</button>}
          <button className="cc-close" onClick={onClose} title="Sluiten (Esc)">✕</button>
        </header>
        <div className="wm-body">
          <svg className="wm-map" viewBox={box.join(" ")} preserveAspectRatio="xMidYMid meet">
            <defs>
              <radialGradient id="wm-glow" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="rgba(79,209,197,0.55)" />
                <stop offset="100%" stopColor="rgba(79,209,197,0)" />
              </radialGradient>
            </defs>
            {PROVINCES.map((p) => (
              <path key={p.name} d={p.d} className="wm-prov" style={{ strokeWidth: 0.45 * s }}>
                <title>{p.name}</title>
              </path>
            ))}
            {places.map((p) => {
              const [x, y] = project(p.lat, p.lon);
              const isRegion = !!region && p.id === region;
              const isSel = sel?.name === p.name && !!region;
              const isHome = !!home && p.name === home;
              return (
                <g
                  key={p.name}
                  className={`wm-pin${isRegion ? " city" : ""}${isSel ? " sel" : ""}${isHome ? " home" : ""}`}
                  transform={`translate(${x} ${y}) scale(${s})`}
                  onClick={() => open(p)}
                >
                  <circle r={9} fill="url(#wm-glow)" className="wm-halo" />
                  <circle r={1.6} className="wm-dot" />
                  <text y={-5} className="wm-temp">
                    <tspan className="wx">{p.icon ?? ""}</tspan> {deg(p.temperature)}
                  </text>
                  <text y={6.5} className="wm-name">{p.name}</text>
                </g>
              );
            })}
          </svg>
          <aside className="wm-side">
            {current?.error && !places.length ? (
              <p className="cc-sub">
                {current.error === "off" ? "Weer staat uit (AURIX_WEATHER_ENABLED=false)." : "Het weer is nu niet bereikbaar. Probeer straks opnieuw."}
              </p>
            ) : !current ? (
              <p className="cc-sub">Weer ophalen…</p>
            ) : (
              <>
                {region && sel && (
                  <div className="wm-detail">
                    <div className="wm-detail-name">{sel.name}</div>
                    <div className="cc-weather-now">
                      <span className="wx big">{sel.icon}</span>
                      <div>
                        <div className="cc-temp">{deg(sel.temperature)}</div>
                        <div className="cc-sub cap">{sel.description}</div>
                      </div>
                    </div>
                    <div className="cc-sub">
                      Vandaag {deg(sel.min)} / {deg(sel.max)} · ☂ {sel.rain_chance ?? "–"}% · wind {sel.wind_kmh == null ? "–" : Math.round(sel.wind_kmh)} km/u
                    </div>
                  </div>
                )}
                <ul className="wm-list">
                  {places.map((p) => (
                    <li key={p.name} className={region && sel?.name === p.name ? "active" : ""} onClick={() => open(p)}>
                      <span className="wx">{p.icon}</span>
                      <span className="wm-list-name">{p.name}</span>
                      <span className="muted">{deg(p.min)}/{deg(p.max)}</span>
                      <strong>{deg(p.temperature)}</strong>
                      {!region && <span className="wm-zoom">›</span>}
                    </li>
                  ))}
                </ul>
              </>
            )}
            <div className="cc-source">Weer: Open-Meteo · Grenzen: Belgische overheid (open data)</div>
          </aside>
        </div>
      </div>
    </div>
  );
}
