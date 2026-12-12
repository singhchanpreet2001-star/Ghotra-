/** Shared "how is AURIX right now" state for the living core animation.
 *
 * Two sources: the server (hands-free listener: phase + microphone / speech loudness, polled) and the console
 * itself (thinking while a turn runs, listening while 🎤 records, speaking while a reply plays in the browser).
 * The console's own state wins while it is set. Kept outside React so the animation reads it every frame
 * without re-rendering anything.
 */
import { auth } from "./api";

export type CorePhase = "off" | "idle" | "listening" | "awake" | "thinking" | "speaking";

interface Snapshot {
  phase: CorePhase;
  level: number;
}

let server: Snapshot = { phase: "off", level: 0 };
let local: Snapshot | null = null;
let voiceReady = false;
const listeners = new Set<() => void>();

export const core = {
  get(): Snapshot {
    if (local) return local;
    if (server.phase === "off" && voiceReady) return { phase: "idle", level: 0 };
    return server;
  },
  /** Console-side state; `null` hands control back to the server's state. */
  setLocal(phase: CorePhase | null, level = 0) {
    const changed = (local?.phase ?? null) !== phase;
    local = phase ? { phase, level } : null;
    if (changed) listeners.forEach((f) => f());
  },
  setVoiceReady(ready: boolean) {
    voiceReady = ready;
  },
  /** Called when the phase changes (not on every level change). */
  subscribe(f: () => void): () => void {
    listeners.add(f);
    return () => listeners.delete(f);
  },
};

/** Poll the server's listener state while the page is visible. Returns a stop function. */
export function pollCore(intervalMs = 180): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    if (stopped) return;
    if (document.visibilityState === "visible" && auth.get()) {
      try {
        const res = await fetch("/api/voice/state", { headers: { Authorization: `Bearer ${auth.get()}` } });
        if (res.ok) {
          const s = (await res.json()) as { phase: string; level: number };
          const before = core.get().phase;
          server = { phase: (s.phase as CorePhase) || "off", level: s.level || 0 };
          if (core.get().phase !== before) listeners.forEach((f) => f());
        }
      } catch {
        /* Core unreachable: keep the last state */
      }
    }
    timer = setTimeout(tick, intervalMs);
  };
  tick();
  return () => {
    stopped = true;
    if (timer) clearTimeout(timer);
  };
}

/** Loudness (0..1) of an audio source, read every animation frame into the core's local state. */
export function trackLevel(ctx: AudioContext, node: AudioNode, phase: CorePhase): () => void {
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 512;
  node.connect(analyser);
  const buf = new Float32Array(analyser.fftSize);
  let raf = 0;
  const loop = () => {
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) sum += v * v;
    core.setLocal(phase, Math.min(1, Math.sqrt(sum / buf.length) * 6));
    raf = requestAnimationFrame(loop);
  };
  loop();
  return () => {
    cancelAnimationFrame(raf);
    analyser.disconnect();
  };
}
