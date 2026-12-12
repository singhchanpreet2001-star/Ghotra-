/** The AURIX home screen: the living core in the middle with the chat bar under it, widgets around it,
 * and every other page (planning, approvals, memory, audit, system, weather map) as a pop-up. */
import { useEffect, useState, type ReactNode } from "react";
import type { SystemStatus } from "../api";
import { refreshHud, useHud, useNow } from "../hud";
import { Conversation } from "./Conversation";
import { Core } from "./Core";
import {
  AgentsWidget,
  ClockWidget,
  PlanningWidget,
  SystemWidget,
  UpdatesWidget,
  VOICE_NL,
  WeatherWidget,
  type HudView,
} from "./Hud";
import { Agents } from "./Agents";
import { Business } from "./Business";
import { Links } from "./Links";
import { Approvals, Audit, Memory, System } from "./Panels";
import { Planning } from "./Planning";
import { WeatherMap } from "./WeatherMap";

type Popup = HudView | "weather" | null;

const TITLES: Record<HudView, string> = {
  business: "Mijn bedrijf",
  planning: "Planning",
  agents: "Agents & bewaken",
  links: "Koppelingen",
  approvals: "Goedkeuringen",
  memory: "Geheugen",
  audit: "Audit",
  system: "Systeem",
};

const NAV: { id: HudView; label: string; icon: string }[] = [
  { id: "business", label: "Mijn bedrijf", icon: "▲" },
  { id: "planning", label: "Planning", icon: "◷" },
  { id: "agents", label: "Agents", icon: "◇" },
  { id: "links", label: "Koppelingen", icon: "⌁" },
  { id: "approvals", label: "Goedkeuringen", icon: "◆" },
  { id: "memory", label: "Geheugen", icon: "◈" },
  { id: "audit", label: "Audit", icon: "▤" },
  { id: "system", label: "Systeem", icon: "◎" },
];

function Modal({ title, wide, onClose, children }: { title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal" role="dialog" aria-label={title} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal-panel${wide ? " wide" : ""}`}>
        <header className="modal-head">
          <Core size={34} />
          <span className="modal-title">{title}</span>
          <button className="cc-close" onClick={onClose} title="Sluiten (Esc)">✕</button>
        </header>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Home({
  status,
  onRefresh,
  onLock,
}: {
  status: SystemStatus | null;
  onRefresh: () => void;
  onLock: () => void;
}) {
  const hud = useHud();
  const now = useNow();
  const [popup, setPopup] = useState<Popup>(null);
  const [openConv, setOpenConv] = useState<{ id: string; n: number } | null>(null);
  const refresh = () => {
    onRefresh();
    refreshHud();
  };
  const openConversation = (id: string) => {
    setOpenConv((o) => ({ id, n: (o?.n ?? 0) + 1 }));
    setPopup(null);
  };
  const close = () => {
    setPopup(null);
    refresh();
  };
  const activeRuns = hud?.agent_runs?.filter((r) => ["queued", "running", "awaiting_approval"].includes(r.status)).length ?? 0;
  // opened from a push notification: /?open=approvals or /?conversation=<id>
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const open = q.get("open");
    const conv = q.get("conversation");
    if (conv) openConversation(conv);
    else if (open && open in TITLES) setPopup(open as HudView);
    if (open || conv) window.history.replaceState(null, "", "/");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const voiceReady = status?.voice?.state === "ready";
  const bizCount = (status?.business?.opportunities_new ?? 0) + (status?.business?.followups_due ?? 0);

  return (
    <div className="home">
      <header className="home-top">
        <div className="home-brand">AURIX</div>
        <nav className="home-nav">
          {NAV.map((n) => (
            <button key={n.id} className={popup === n.id ? "on" : ""} onClick={() => setPopup(n.id)}>
              <span className="icon">{n.icon}</span>
              {n.label}
              {n.id === "business" && !!bizCount && <span className="badge info">{bizCount}</span>}
              {n.id === "approvals" && !!status?.approvals_pending && <span className="badge">{status.approvals_pending}</span>}
              {n.id === "agents" && !!activeRuns && <span className="badge info pulse-badge">{activeRuns}</span>}
              {n.id === "planning" && !!status?.notifications_unread && <span className="badge info">{status.notifications_unread}</span>}
            </button>
          ))}
        </nav>
        <div className="home-status">
          <span className={`dot ${status?.llm.configured ? "on" : "off"}`} title="AI-model" />
          <span className={`dot ${status?.audit.ok ? "on" : "bad"}`} title={status?.audit.ok ? "Audit intact" : "Audit beschadigd"} />
          <span>{VOICE_NL[hud?.voice.phase ?? "off"] ?? hud?.voice.phase}</span>
          <button className="link" onClick={onLock} title="Vergrendelen">🔒</button>
        </div>
      </header>

      <div className="home-grid">
        <div className="cc-col">
          <ClockWidget now={now} hud={hud} />
          <WeatherWidget hud={hud} onMap={() => setPopup("weather")} />
          <SystemWidget hud={hud} go={setPopup} />
        </div>
        <div className="home-center">
          <Conversation onChange={refresh} voiceReady={voiceReady} openRequest={openConv} />
        </div>
        <div className="cc-col">
          <PlanningWidget hud={hud} now={now} go={setPopup} />
          <AgentsWidget hud={hud} go={setPopup} />
          <UpdatesWidget hud={hud} now={now} go={setPopup} openConversation={openConversation} />
        </div>
      </div>

      {popup === "weather" && <WeatherMap home={hud?.weather?.place} onClose={() => setPopup(null)} />}
      {popup && popup !== "weather" && (
        <Modal title={TITLES[popup]} wide={popup === "business" || popup === "audit" || popup === "system" || popup === "agents" || popup === "links"} onClose={close}>
          {popup === "business" && <Business onChange={refresh} filled={status?.business?.profile_filled ?? 0} mail={!!status?.subsystems?.mail?.startsWith("connected")} />}
          {popup === "planning" && <Planning onChange={refresh} onOpenConversation={openConversation} />}
          {popup === "agents" && <Agents onChange={refresh} onOpenConversation={openConversation} />}
          {popup === "links" && <Links onOpenConversation={openConversation} />}
          {popup === "approvals" && <Approvals onChange={refresh} />}
          {popup === "memory" && <Memory />}
          {popup === "audit" && <Audit />}
          {popup === "system" && <System status={status} />}
        </Modal>
      )}
    </div>
  );
}
