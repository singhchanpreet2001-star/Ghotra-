/** Watches for new notifications (reminders, finished tasks, approvals) while the console is open: shows a
 * desktop notification when the owner allowed it, plays a soft chime, and refreshes the badge. */
import { api, auth } from "./api";

let chimeCtx: AudioContext | null = null;

function chime() {
  try {
    chimeCtx ??= new AudioContext();
    const ctx = chimeCtx;
    [660, 880].forEach((f, i) => {
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.frequency.value = f;
      const t = ctx.currentTime + i * 0.16;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.12, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
      o.connect(g).connect(ctx.destination);
      o.start(t);
      o.stop(t + 0.4);
    });
  } catch {
    /* audio not allowed yet (no click on the page so far): the badge still shows it */
  }
}

export function watchNotifications(onNew: () => void, intervalMs = 15_000): () => void {
  const seen = new Set<string>();
  let first = true;
  let stopped = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    if (stopped) return;
    if (auth.get()) {
      try {
        const { items } = await api.notifications(true);
        const fresh = items.filter((n) => !seen.has(n.id));
        fresh.forEach((n) => seen.add(n.id));
        if (!first && fresh.length) {
          chime();
          if (typeof Notification !== "undefined" && Notification.permission === "granted") {
            for (const n of fresh.slice(0, 3)) {
              const icon = { reminder: "⏰ ", task: "✓ ", approval: "◆ ", system: "" }[n.kind] ?? "";
              new Notification(`AURIX — ${icon}${n.title}`, { body: n.body.slice(0, 200), tag: n.id });
            }
          }
          onNew();
        }
        first = false;
      } catch {
        /* Core unreachable or locked: try again later */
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
