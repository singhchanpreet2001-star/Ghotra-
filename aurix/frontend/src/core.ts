/** Shared "how is AURIX right now" state for the living core animation.
 *
 * Two sources: the server (hands-free listener: phase + microphone / speech loudness, polled) and the console
 * itself (thinking while a turn runs, listening while 🎤 records, speaking while a reply plays in the browser).
 * The console's own state wins while it is set. Kept outside React so the animation reads it every frame
 * without re-rendering anything.
 */
import { auth } from "./api";

export type CorePhase = "off" | "idle" | "listening" | "awake" | "thinking" | "writing" | "speaking";

interface Snapshot {
  phase: CorePhase;
  level: number;
}

let server: Snapshot = { phase: "off", level: 0 };
let local: Snapshot | null = null;
let voiceReady = false;
let reachable = false; // the console can talk to AURIX Core
const listeners = new Set<() => void>();

export const core = {
  get(): Snapshot {
    if (local) return local;
    // voice switched off does not mean AURIX sleeps: it is ready for typed questions
    if (server.phase === "off" && (voiceReady || reachable)) return { phase: "idle", level: 0 };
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

/* ---------------------------------------------------------------- speaking while writing
 * While a reply streams in, the core "speaks" it: characters are queued and consumed at a speaking pace, with
 * a syllable rhythm (~4-5 per second) and pauses at punctuation, so the core moves like a voice. */

let pending = 0; // characters still to "say"
let pause = 0; // seconds of silence still to hold (after . , ? !)
let syllable = 0; // phase of the syllable oscillator
let typing = 0; // energy from the owner typing (0..1)
let typingTimer: ReturnType<typeof setTimeout> | undefined;
let finishing = false;
const CHARS_PER_SECOND = 32;

export const textVoice = {
  /** A piece of streamed reply text. */
  feed(text: string) {
    if (core.get().phase !== "writing") core.setLocal("writing");
    for (const ch of text) {
      if (".!?".includes(ch)) pause += 0.32;
      else if (",;:".includes(ch)) pause += 0.14;
      else if (ch === "\n") pause += 0.2;
    }
    pause = Math.min(pause, 0.6);
    pending += text.length;
    finishing = false;
  },
  /** The reply is complete: let the core finish "saying" what is queued, then return to rest. */
  finish(after?: () => void) {
    finishing = true;
    const wait = Math.min(6000, (pending / CHARS_PER_SECOND + pause) * 1000);
    setTimeout(() => {
      if (finishing && core.get().phase === "writing") core.setLocal(null);
      finishing = false;
      pending = 0;
      pause = 0;
      after?.();
    }, wait);
  },
  stop() {
    pending = 0;
    pause = 0;
    finishing = false;
  },
  /** The owner pressed a key in the message box: the core leans in and listens. */
  keystroke() {
    typing = Math.min(1, typing + 0.35);
    const ph = core.get().phase;
    if (ph === "idle" || ph === "off" || ph === "listening") core.setLocal("listening", 0);
    if (typingTimer) clearTimeout(typingTimer);
    typingTimer = setTimeout(() => {
      if (core.get().phase === "listening" && local) core.setLocal(null);
    }, 1600);
  },
  /** Loudness (0..1) now. Several cores may ask in the same frame; the state advances once per frame. */
  level(nowMs: number): number {
    if (nowMs - lastSample < 4) return lastLevel;
    const dt = Math.min(0.05, (nowMs - lastSample) / 1000);
    lastSample = nowMs;
    lastLevel = advance(dt);
    return lastLevel;
  },
};

let lastSample = 0;
let lastLevel = 0;

function advance(dt: number): number {
  {
    typing = Math.max(0, typing - dt * 1.8);
    let lvl = typing * 0.45;
    if (pause > 0) {
      pause = Math.max(0, pause - dt);
      return lvl;
    }
    if (pending > 0) {
      pending = Math.max(0, pending - dt * CHARS_PER_SECOND);
      syllable += dt * (4.2 + Math.random() * 1.4) * Math.PI * 2;
      const env = Math.abs(Math.sin(syllable)) ** 1.4; // syllables
      lvl = Math.max(lvl, 0.18 + 0.62 * env * (0.75 + Math.random() * 0.25));
    }
    return lvl;
  }
}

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
          reachable = true;
          server = { phase: (s.phase as CorePhase) || "off", level: s.level || 0 };
          if (core.get().phase !== before) listeners.forEach((f) => f());
        }
      } catch {
        reachable = false; // Core unreachable: the core goes to sleep
        server = { phase: "off", level: 0 };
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
