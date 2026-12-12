/** Live data for the HUD around the AURIX core and the command center: one shared poll of /api/hud. */
import { useEffect, useState } from "react";
import { api, type Hud } from "./api";

let data: Hud | null = null;
const subs = new Set<() => void>();
let timer: number | undefined;
let users = 0;

export async function refreshHud(): Promise<void> {
  try {
    data = await api.hud();
    subs.forEach((f) => f());
  } catch {
    /* keep the last data; the status line already says when Core is unreachable */
  }
}

export function useHud(): Hud | null {
  const [, setN] = useState(0);
  useEffect(() => {
    const f = () => setN((n) => n + 1);
    subs.add(f);
    if (users++ === 0) {
      refreshHud();
      timer = window.setInterval(refreshHud, 30_000);
    }
    return () => {
      subs.delete(f);
      if (--users === 0) window.clearInterval(timer);
    };
  }, []);
  return data;
}

/** Wall clock that re-renders every second (or every `ms`). */
export function useNow(ms = 1000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = window.setInterval(() => setNow(new Date()), ms);
    return () => window.clearInterval(t);
  }, [ms]);
  return now;
}

export const STATUS_NL: Record<string, string> = {
  spoken: "uitgesproken",
  notified: "gemeld",
  done: "klaar",
  awaiting_approval: "wacht op goedkeuring",
  error: "mislukt",
  budget: "budget op",
  missed: "gemist",
};

/** "over 25 min", "over 3 u", "morgen 07:00", "za 09:00". */
export function relative(iso: string | null, now: Date): string {
  if (!iso) return "—";
  const t = new Date(iso);
  const min = Math.round((t.getTime() - now.getTime()) / 60_000);
  const hm = t.toLocaleTimeString("nl-BE", { hour: "2-digit", minute: "2-digit" });
  if (min < 1) return "nu";
  if (min < 60) return `over ${min} min`;
  const days = Math.round((startOfDay(t) - startOfDay(now)) / 86_400_000);
  if (days === 0) return min < 180 ? `over ${Math.round(min / 60)} u` : `vandaag ${hm}`;
  if (days === 1) return `morgen ${hm}`;
  if (days < 7) return `${t.toLocaleDateString("nl-BE", { weekday: "short" })} ${hm}`;
  return t.toLocaleDateString("nl-BE", { day: "numeric", month: "short" }) + ` ${hm}`;
}

/** "5 min geleden", "gisteren", ... */
export function ago(iso: string, now: Date): string {
  const min = Math.round((now.getTime() - new Date(iso).getTime()) / 60_000);
  if (min < 1) return "zojuist";
  if (min < 60) return `${min} min geleden`;
  if (min < 24 * 60) return `${Math.round(min / 60)} u geleden`;
  if (min < 48 * 60) return "gisteren";
  return new Date(iso).toLocaleDateString("nl-BE", { day: "numeric", month: "short" });
}

function startOfDay(d: Date): number {
  const c = new Date(d);
  c.setHours(0, 0, 0, 0);
  return c.getTime();
}

export const RUN_STATUS_NL: Record<string, string> = {
  queued: "in de wachtrij",
  running: "bezig",
  awaiting_approval: "wacht op jou",
  done: "klaar",
  stopped: "gestopt",
  budget: "budget op",
  failed: "mislukt",
  interrupted: "onderbroken",
};
export const ACTIVE_RUN = new Set(["queued", "running", "awaiting_approval"]);
