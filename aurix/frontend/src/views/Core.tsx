import { useEffect, useRef, useState } from "react";
import { core, textVoice, type CorePhase } from "../core";

/** The living AURIX core: a slowly turning sphere of neurons around a beating heart of light.
 *
 * It breathes while idle, brightens and ripples with your voice while listening, turns gold when it heard
 * "AURIX", fires sparks through its network while thinking, and swells with its own voice while speaking.
 * While a reply is being written it "speaks" the text: the wave ring and heart move with the rhythm of the
 * words. Larger cores add orbits and HUD arcs. Everything is drawn on a canvas from the shared core state.
 */

interface Look {
  hue: number; // main colour
  hue2: number; // accent colour for sparks
  glow: number; // core brightness 0..1
  spin: number; // rotation speed (rad/s)
  beat: number; // heartbeat period (s)
  sparks: number; // sparks per second
  size: number; // sphere radius factor
}

const LOOKS: Record<CorePhase, Look> = {
  off: { hue: 205, hue2: 205, glow: 0.25, spin: 0.06, beat: 2.0, sparks: 0, size: 0.94 },
  idle: { hue: 192, hue2: 170, glow: 0.5, spin: 0.12, beat: 1.4, sparks: 0.6, size: 1 },
  listening: { hue: 186, hue2: 160, glow: 0.7, spin: 0.16, beat: 1.15, sparks: 1.5, size: 1.02 },
  awake: { hue: 42, hue2: 28, glow: 0.95, spin: 0.22, beat: 0.85, sparks: 4, size: 1.06 },
  thinking: { hue: 268, hue2: 195, glow: 0.8, spin: 0.55, beat: 0.7, sparks: 14, size: 1 },
  writing: { hue: 197, hue2: 215, glow: 0.85, spin: 0.24, beat: 0.95, sparks: 5, size: 1.02 },
  speaking: { hue: 190, hue2: 205, glow: 0.85, spin: 0.2, beat: 1.0, sparks: 3, size: 1.03 },
};

const LABEL: Record<CorePhase, string> = {
  off: "Slaapt",
  idle: "Klaar",
  listening: "Luistert…",
  awake: "Ik luister…",
  thinking: "Denkt na…",
  writing: "Antwoordt…",
  speaking: "Spreekt",
};

const N = 150;

function sphere() {
  const pts: [number, number, number][] = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < N; i++) {
    const y = 1 - (i / (N - 1)) * 2;
    const r = Math.sqrt(1 - y * y);
    const th = golden * i;
    const jitter = 0.86 + Math.random() * 0.2;
    pts.push([Math.cos(th) * r * jitter, y * jitter, Math.sin(th) * r * jitter]);
  }
  const edges: [number, number][] = [];
  for (let i = 0; i < N; i++)
    for (let j = i + 1; j < N; j++) {
      const d = Math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1], pts[i][2] - pts[j][2]);
      if (d < 0.36) edges.push([i, j]);
    }
  return { pts, edges };
}

/** Lub-dub: two bumps per period. */
function heartbeat(t: number, period: number): number {
  const p = (t % period) / period;
  return Math.exp(-(((p - 0.05) / 0.045) ** 2)) + 0.55 * Math.exp(-(((p - 0.22) / 0.055) ** 2));
}

const lerp = (a: number, b: number, k: number) => a + (b - a) * k;
function lerpHue(a: number, b: number, k: number) {
  const d = ((b - a + 540) % 360) - 180;
  return (a + d * k + 360) % 360;
}

export function Core({ size = 220, label = false }: { size?: number; label?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [phase, setPhase] = useState<CorePhase>(core.get().phase);

  useEffect(() => core.subscribe(() => setPhase(core.get().phase)), []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    ctx.scale(dpr, dpr);
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    const { pts, edges } = sphere();
    const look: Look = { ...LOOKS[core.get().phase] };
    let level = 0;
    let angle = Math.random() * 6;
    const sparks: { e: number; t: number; dir: number }[] = [];
    const ripples: { r: number; a: number }[] = [];
    let sparkDebt = 0;
    let lastPeak = 0;
    let last = performance.now();
    let raf = 0;
    const hud = size >= 120; // orbits and HUD arcs only where there is room
    const orbits = [
      { r: 0.4, squash: 0.32, tilt: 0.5, speed: 0.55, spin: 0.05, phase: Math.random() * 6 },
      { r: 0.44, squash: 0.22, tilt: -0.9, speed: -0.38, spin: -0.035, phase: Math.random() * 6 },
    ];

    const draw = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const t = now / 1000;
      const state = core.get();
      const target = LOOKS[state.phase];
      const k = 1 - Math.exp(-dt * 3);
      look.hue = lerpHue(look.hue, target.hue, k);
      look.hue2 = lerpHue(look.hue2, target.hue2, k);
      look.glow = lerp(look.glow, target.glow, k);
      look.spin = lerp(look.spin, target.spin, k);
      look.beat = lerp(look.beat, target.beat, k);
      look.sparks = lerp(look.sparks, target.sparks, k);
      look.size = lerp(look.size, target.size, k);
      const wanted = Math.max(state.level, textVoice.level(now));
      level = lerp(level, wanted, 1 - Math.exp(-dt * (wanted > level ? 25 : 6)));

      if (!reduced) angle += look.spin * dt;
      const c = size / 2;
      const beat = reduced ? 0.3 : heartbeat(t, look.beat);
      const R = size * (hud ? 0.255 : 0.3) * look.size * (1 + 0.035 * beat + 0.16 * level);

      ctx.clearRect(0, 0, size, size);

      // outer halo
      const halo = ctx.createRadialGradient(c, c, R * 0.2, c, c, size * 0.5);
      halo.addColorStop(0, `hsla(${look.hue}, 90%, 60%, ${0.16 * look.glow + 0.12 * level})`);
      halo.addColorStop(1, `hsla(${look.hue}, 90%, 50%, 0)`);
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, size, size);

      if (hud) {
        // HUD: slowly turning arc segments and a ring of ticks
        const hr = size * 0.475;
        ctx.lineWidth = 1.4;
        for (let i = 0; i < 3; i++) {
          const a0 = t * 0.12 + (i * Math.PI * 2) / 3;
          ctx.strokeStyle = `hsla(${look.hue}, 80%, 65%, ${0.18 + 0.25 * look.glow})`;
          ctx.beginPath();
          ctx.arc(c, c, hr, a0, a0 + 0.9 + 0.25 * Math.sin(t * 0.7 + i));
          ctx.stroke();
        }
        ctx.lineWidth = 1;
        for (let i = 0; i < 72; i++) {
          const a = -t * 0.05 + (i * Math.PI * 2) / 72;
          const long = i % 6 === 0;
          const r0 = hr - (long ? 7 : 4);
          ctx.strokeStyle = `hsla(${look.hue}, 70%, 70%, ${long ? 0.22 : 0.1})`;
          ctx.beginPath();
          ctx.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0);
          ctx.lineTo(c + Math.cos(a) * (hr - 1), c + Math.sin(a) * (hr - 1));
          ctx.stroke();
        }
        // orbits with a travelling light, tilted ellipses that slowly precess
        for (const o of orbits) {
          const tilt = o.tilt + t * o.spin;
          const rx = size * o.r, ry = rx * o.squash;
          ctx.save();
          ctx.translate(c, c);
          ctx.rotate(tilt);
          ctx.strokeStyle = `hsla(${look.hue2}, 80%, 65%, ${0.1 + 0.12 * look.glow})`;
          ctx.lineWidth = 0.8;
          ctx.beginPath();
          ctx.ellipse(0, 0, rx, ry, 0, 0, Math.PI * 2);
          ctx.stroke();
          const th = o.phase + t * o.speed * (1 + look.spin);
          const x = Math.cos(th) * rx, y = Math.sin(th) * ry;
          const g = ctx.createRadialGradient(x, y, 0, x, y, 7);
          g.addColorStop(0, `hsla(${look.hue2}, 100%, 88%, 0.95)`);
          g.addColorStop(1, `hsla(${look.hue2}, 100%, 60%, 0)`);
          ctx.fillStyle = g;
          ctx.beginPath();
          ctx.arc(x, y, 7, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }

      // the voice ring: a living waveform around the sphere, moving with the voice (or the words being written)
      if (level > 0.02 || state.phase === "listening" || state.phase === "awake") {
        const base = R * 1.16;
        const amp = size * 0.05 * level;
        for (let ring = 0; ring < 2; ring++) {
          ctx.strokeStyle = `hsla(${look.hue}, 95%, ${70 + ring * 10}%, ${(0.18 + 0.55 * level) * (ring ? 0.5 : 1)})`;
          ctx.lineWidth = ring ? 0.8 : 1.4;
          ctx.beginPath();
          for (let i = 0; i <= 160; i++) {
            const a = (i / 160) * Math.PI * 2;
            const w =
              0.5 * Math.sin(a * 6 + t * 5.3 + ring) +
              0.3 * Math.sin(a * 11 - t * 7.1) +
              0.2 * Math.sin(a * 3 + t * 2.2 + ring * 2);
            const r = base + ring * 4 + amp * w + 1.5 * Math.sin(a * 2 + t);
            const x = c + Math.cos(a) * r, y = c + Math.sin(a) * r;
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }
      }

      // ripples on voice peaks (listening / speaking)
      if (level > 0.35 && t - lastPeak > 0.25 && (state.phase === "listening" || state.phase === "awake" || state.phase === "speaking" || state.phase === "writing")) {
        ripples.push({ r: R * 0.9, a: 0.5 });
        lastPeak = t;
      }
      for (let i = ripples.length - 1; i >= 0; i--) {
        const rp = ripples[i];
        rp.r += dt * size * 0.25;
        rp.a -= dt * 0.7;
        if (rp.a <= 0 || rp.r > size * 0.5) {
          ripples.splice(i, 1);
          continue;
        }
        ctx.strokeStyle = `hsla(${look.hue}, 90%, 70%, ${rp.a})`;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(c, c, rp.r, 0, Math.PI * 2);
        ctx.stroke();
      }

      // project the rotating sphere
      const cosA = Math.cos(angle), sinA = Math.sin(angle);
      const tilt = 0.38, cosT = Math.cos(tilt), sinT = Math.sin(tilt);
      const proj = pts.map(([x, y, z], i) => {
        // gentle breathing per neuron, faster when thinking
        const wob = 1 + 0.025 * Math.sin(t * (1.3 + look.spin * 3) + i * 1.7);
        const x1 = x * cosA + z * sinA;
        const z1 = -x * sinA + z * cosA;
        const y1 = y * cosT - z1 * sinT;
        const z2 = y * sinT + z1 * cosT;
        const p = 2.6 / (2.6 + z2);
        return { x: c + x1 * R * p * wob, y: c + y1 * R * p * wob, z: z2 };
      });

      // connections
      ctx.lineWidth = 0.7;
      for (const [i, j] of edges) {
        const a = proj[i], b = proj[j];
        const depth = (2 - (a.z + b.z) / 2) / 3; // nearer = brighter
        ctx.strokeStyle = `hsla(${look.hue}, 85%, 65%, ${(0.05 + 0.22 * look.glow) * depth})`;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }

      // sparks travelling along connections (thoughts)
      if (!reduced) {
        sparkDebt += look.sparks * dt * (1 + level * 2);
        while (sparkDebt >= 1 && edges.length) {
          sparkDebt -= 1;
          sparks.push({ e: Math.floor(Math.random() * edges.length), t: 0, dir: Math.random() < 0.5 ? 1 : -1 });
        }
      }
      for (let s = sparks.length - 1; s >= 0; s--) {
        const sp = sparks[s];
        sp.t += dt * 1.6;
        if (sp.t >= 1) {
          sparks.splice(s, 1);
          continue;
        }
        const [i, j] = edges[sp.e];
        const a = sp.dir > 0 ? proj[i] : proj[j], b = sp.dir > 0 ? proj[j] : proj[i];
        const x = lerp(a.x, b.x, sp.t), y = lerp(a.y, b.y, sp.t);
        const g = ctx.createRadialGradient(x, y, 0, x, y, 5);
        g.addColorStop(0, `hsla(${look.hue2}, 100%, 85%, ${1 - sp.t})`);
        g.addColorStop(1, `hsla(${look.hue2}, 100%, 60%, 0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, 5, 0, Math.PI * 2);
        ctx.fill();
      }

      // neurons
      for (const p of proj) {
        const depth = (2 - p.z) / 3;
        ctx.fillStyle = `hsla(${look.hue}, 90%, ${60 + 25 * depth}%, ${0.25 + 0.65 * depth * (0.5 + look.glow / 2)})`;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 0.6 + 1.5 * depth, 0, Math.PI * 2);
        ctx.fill();
      }

      // the heart: a core of light that beats
      const hr = R * (0.28 + 0.1 * beat * look.glow + 0.25 * level);
      const heart = ctx.createRadialGradient(c, c, 0, c, c, hr * 2.2);
      heart.addColorStop(0, `hsla(${look.hue}, 100%, 96%, ${0.55 + 0.45 * look.glow})`);
      heart.addColorStop(0.25, `hsla(${look.hue}, 100%, 70%, ${0.35 + 0.4 * look.glow})`);
      heart.addColorStop(1, `hsla(${look.hue}, 100%, 50%, 0)`);
      ctx.fillStyle = heart;
      ctx.beginPath();
      ctx.arc(c, c, hr * 2.2, 0, Math.PI * 2);
      ctx.fill();

      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [size]);

  return (
    <div className="core" style={{ width: size }}>
      <canvas ref={ref} style={{ width: size, height: size }} role="img" aria-label={`AURIX: ${LABEL[phase]}`} />
      {label && <div className={`core-label ${phase}`}>{LABEL[phase]}</div>}
    </div>
  );
}

/** Stop button: shown only while AURIX speaks (hands-free on the laptop, or a reply playing in the console). */
export function useCorePhase(): CorePhase {
  const [phase, setPhase] = useState<CorePhase>(core.get().phase);
  useEffect(() => core.subscribe(() => setPhase(core.get().phase)), []);
  return phase;
}
