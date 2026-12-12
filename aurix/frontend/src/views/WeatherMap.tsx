/** Weather map: Europe ⇄ Belgium ⇄ the towns around one city (Gent → Zelzate, Eeklo...). Also the small
 * Belgium map in the weather panel on the home screen. Borders ship with AURIX; only weather is fetched. */
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type MapPlace, type WeatherMap as MapData } from "../api";
import { BELGIUM_BOX, PROVINCES, project } from "../belgium";
import { COUNTRIES } from "../europe";
import { Core } from "./Core";

type Box = [number, number, number, number];
const ASPECT = 1.55; // width / height of the large map

const deg = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}°`);

/* ------------------------------------------------------------------ shared weather data (cached 10 min) */

const cache: Record<string, { at: number; data: MapData }> = {};
const pending: Record<string, Promise<MapData>> = {};

function loadMap(key: string): Promise<MapData> {
  const hit = cache[key];
  if (hit && Date.now() - hit.at < 10 * 60_000) return Promise.resolve(hit.data);
  pending[key] ??= api
    .weatherMap(key || undefined)
    .then((data) => {
      if (data.places.length) cache[key] = { at: Date.now(), data };
      return data;
    })
    .finally(() => delete pending[key]);
  return pending[key];
}

function useMapData(key: string): MapData | undefined {
  const [data, setData] = useState<MapData | undefined>(cache[key]?.data);
  useEffect(() => {
    let live = true;
    setData(cache[key]?.data);
    loadMap(key).then((d) => live && setData(d)).catch(() => {});
    const t = window.setInterval(() => loadMap(key).then((d) => live && setData(d)).catch(() => {}), 10 * 60_000);
    return () => {
      live = false;
      window.clearInterval(t);
    };
  }, [key]);
  return data;
}

/* ------------------------------------------------------------------ geometry */

function fit([x, y, w, h]: Box, aspect = ASPECT): Box {
  if (w / h > aspect) {
    const nh = w / aspect;
    return [x, y - (nh - h) / 2, w, nh];
  }
  const nw = h * aspect;
  return [x - (nw - w) / 2, y, nw, h];
}

function boxAround(places: { lat: number; lon: number }[], padFrac = 0.12): Box {
  const pts = places.map((p) => project(p.lat, p.lon));
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const w = Math.max(...xs) - Math.min(...xs);
  const h = Math.max(...ys) - Math.min(...ys);
  const pad = Math.max(9, Math.max(w, h) * padFrac);
  return fit([Math.min(...xs) - pad, Math.min(...ys) - pad, w + 2 * pad, h + 2 * pad]);
}

const HOME = fit(BELGIUM_BOX);

function useAnimatedBox(target: Box): Box {
  const [box, setBox] = useState<Box>(target);
  const from = useRef<Box>(target);
  useEffect(() => {
    const start = performance.now();
    const a = from.current;
    // zoom in log space so a Europe <-> Belgium jump feels even
    const la = Math.log(a[2]);
    const lt = Math.log(target[2]);
    let raf = 0;
    const step = (t: number) => {
      const k = Math.min(1, (t - start) / 900);
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      const w = Math.exp(la + (lt - la) * e);
      const cxA = a[0] + a[2] / 2, cyA = a[1] + a[3] / 2;
      const cxT = target[0] + target[2] / 2, cyT = target[1] + target[3] / 2;
      const cx = cxA + (cxT - cxA) * e, cy = cyA + (cyT - cyA) * e;
      const h = w / (target[2] / target[3]);
      const b: Box = [cx - w / 2, cy - h / 2, w, h];
      from.current = b;
      setBox(b);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target]);
  return box;
}

function Pin({
  p,
  s,
  cls,
  onClick,
  small = false,
}: {
  p: MapPlace;
  s: number;
  cls: string;
  onClick?: () => void;
  small?: boolean;
}) {
  const [x, y] = project(p.lat, p.lon);
  return (
    <g className={`wm-pin ${cls}`} transform={`translate(${x} ${y}) scale(${s})`} onClick={onClick}>
      <circle r={9} fill="url(#wm-glow)" className="wm-halo" />
      <circle r={1.6} className="wm-dot" />
      <text y={-5} className="wm-temp">
        <tspan className="wx">{p.icon ?? ""}</tspan> {deg(p.temperature)}
      </text>
      {!small && <text y={6.5} className="wm-name">{p.name}</text>}
    </g>
  );
}

function Glow() {
  return (
    <defs>
      <radialGradient id="wm-glow" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stopColor="rgba(79,209,197,0.55)" />
        <stop offset="100%" stopColor="rgba(79,209,197,0)" />
      </radialGradient>
    </defs>
  );
}

/* ------------------------------------------------------------------ small map in the weather panel */

export function MiniBelgium({ home }: { home?: string }) {
  const data = useMapData("");
  const box = fit(BELGIUM_BOX, 1.45);
  return (
    <svg className="wm-mini" viewBox={box.join(" ")} preserveAspectRatio="xMidYMid meet" aria-label="Weer in België">
      <Glow />
      {PROVINCES.map((p) => (
        <path key={p.name} d={p.d} className="wm-prov" style={{ strokeWidth: 0.6 }} />
      ))}
      {data?.places.map((p) => (
        <Pin key={p.name} p={p} s={1.25} cls={p.name === home ? "home" : ""} />
      ))}
    </svg>
  );
}

/* ------------------------------------------------------------------ the large map */

export function WeatherMap({ onClose, home }: { onClose: () => void; home?: string }) {
  // "" = Belgium, "europe", or a city region id ("gent")
  const [level, setLevel] = useState<string>("");
  const [selected, setSelected] = useState<string | null>(null);
  const current = useMapData(level);
  const belgium = useMapData("");

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      if (level) {
        setLevel("");
        setSelected(null);
      } else onClose();
    };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [level, onClose]);

  const isEurope = level === "europe";
  const isRegion = !!level && !isEurope;
  const places: MapPlace[] = current?.places.length
    ? current.places
    : isRegion
      ? (belgium?.places ?? []).filter((p) => p.id === level)
      : [];
  const target = useMemo<Box>(
    () => (level && current?.places.length ? boxAround(current.places, isEurope ? 0.06 : 0.12) : HOME),
    [level, current, isEurope],
  );
  const box = useAnimatedBox(target);
  const s = box[2] / HOME[2]; // pins keep the same size on screen at every zoom
  const name = isEurope ? "Europa" : isRegion ? `${current?.region?.name ?? places[0]?.name ?? ""} en omgeving` : "België";
  const sel = places.find((p) => p.name === selected) ?? (level ? places[0] : undefined);

  const go = (to: string, pick: string | null = null) => {
    setLevel(to);
    setSelected(pick);
  };
  const click = (p: MapPlace) => {
    if (!level && p.id) go(p.id, p.name);
    else if (isEurope && p.name === "Brussel") go("");
    else setSelected(p.name);
  };

  return (
    <div className="wm" role="dialog" aria-label="Weerkaart">
      <div className="wm-panel">
        <header className="wm-head">
          <Core size={46} />
          <div>
            <div className="wm-title">Weerkaart · {name}</div>
            <div className="wm-sub">
              {isEurope ? "Klik op Brussel of België om terug in te zoomen" : isRegion ? "Klik op een plaats voor details" : "Klik op een stad om in te zoomen"}
            </div>
          </div>
          <div className="wm-zoombar">
            <button className={isEurope ? "on" : ""} onClick={() => go("europe")}>Europa</button>
            <button className={!level ? "on" : ""} onClick={() => go("")}>België</button>
            {isRegion && <button className="on">{current?.region?.name ?? "Stad"}</button>}
          </div>
          <button className="cc-close" onClick={onClose} title="Sluiten (Esc)">✕</button>
        </header>
        <div className="wm-body">
          <svg className="wm-map" viewBox={box.join(" ")} preserveAspectRatio="xMidYMid meet">
            <Glow />
            {COUNTRIES.map((c) => (
              <path key={c.name} d={c.d} className="wm-country" style={{ strokeWidth: 0.5 * s }}>
                <title>{c.name}</title>
              </path>
            ))}
            <g onClick={() => isEurope && go("")} className={isEurope ? "wm-be-link" : ""}>
              {PROVINCES.map((p) => (
                <path key={p.name} d={p.d} className="wm-prov" style={{ strokeWidth: (isEurope ? 0.25 : 0.45) * s }}>
                  <title>{p.name}</title>
                </path>
              ))}
            </g>
            {places.map((p) => (
              <Pin
                key={p.name}
                p={p}
                s={s}
                cls={[
                  isRegion && p.id === level ? "city" : "",
                  sel?.name === p.name && level ? "sel" : "",
                  home && p.name === home ? "home" : "",
                ].join(" ")}
                onClick={() => click(p)}
              />
            ))}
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
                {sel && (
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
                    <li key={p.name} className={level && sel?.name === p.name ? "active" : ""} onClick={() => click(p)}>
                      <span className="wx">{p.icon}</span>
                      <span className="wm-list-name">{p.name}</span>
                      <span className="muted">{deg(p.min)}/{deg(p.max)}</span>
                      <strong>{deg(p.temperature)}</strong>
                      {!level && <span className="wm-zoom">›</span>}
                    </li>
                  ))}
                </ul>
              </>
            )}
            <div className="cc-source">Weer: Open-Meteo · Grenzen: Belgische overheid (open data), Natural Earth</div>
          </aside>
        </div>
      </div>
    </div>
  );
}
