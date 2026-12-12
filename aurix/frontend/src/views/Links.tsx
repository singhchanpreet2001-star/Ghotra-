/** Koppelingen: webhooks (other systems trigger AURIX) and MCP servers (extra tools). */
import { useCallback, useEffect, useState } from "react";
import { api, type AgentId, type McpStatus, type Webhook } from "../api";
import { ago, useNow } from "../hud";

const ACTION_NL: Record<Webhook["action"], string> = {
  notify: "🔔 alleen melden (gratis)",
  task: "◎ AURIX handelt het af",
  agent: "◇ een agent handelt het af",
};
const LEVEL_NL: Record<number, string> = { 0: "uit", 1: "N1 zelfstandig", 2: "N2 goedkeuring", 3: "N3 AUTHORIZE" };
const STATUS_NL: Record<string, string> = {
  received: "ontvangen",
  notified: "gemeld",
  handled: "afgehandeld",
  error: "mislukt",
};

function NewSecret({ hook, onDone }: { hook: Webhook; onDone: () => void }) {
  const url = `${window.location.origin}${hook.path}`;
  const [copied, setCopied] = useState(false);
  const ps = `Invoke-RestMethod -Method Post -Uri "${url}" -Headers @{ "X-AURIX-Secret" = "<geheim>" } -ContentType "application/json" -Body '{"bericht":"test"}'`;
  return (
    <div className="hook-secret">
      <strong>Webhook “{hook.title}” is klaar.</strong>
      <p className="muted small">
        Bewaar het geheim nu (bv. in je wachtwoordbeheerder of in het andere systeem): AURIX toont het maar één keer en
        bewaart alleen een vingerafdruk ervan. Deel het niet in een chat.
      </p>
      <label className="muted small">Adres</label>
      <code className="hook-code">{url}</code>
      <label className="muted small">Geheim (header X-AURIX-Secret)</label>
      <div className="row">
        <code className="hook-code">{hook.secret}</code>
        <button
          className="chip"
          onClick={() => navigator.clipboard?.writeText(hook.secret ?? "").then(() => setCopied(true))}
        >
          {copied ? "✓ gekopieerd" : "Kopieer"}
        </button>
      </div>
      <label className="muted small">Testen in PowerShell (vervang &lt;geheim&gt;)</label>
      <code className="hook-code small">{ps}</code>
      <button className="primary" onClick={onDone}>Ik heb het geheim bewaard</button>
    </div>
  );
}

function Webhooks({ onOpenConversation }: { onOpenConversation: (id: string) => void }) {
  const [hooks, setHooks] = useState<Webhook[]>([]);
  const [title, setTitle] = useState("");
  const [action, setAction] = useState<Webhook["action"]>("notify");
  const [instruction, setInstruction] = useState("");
  const [agent, setAgent] = useState<AgentId>("research");
  const [fresh, setFresh] = useState<Webhook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow(30_000);
  const load = useCallback(() => api.webhooks().then(setHooks).catch((e) => setError((e as Error).message)), []);
  useEffect(() => {
    load();
  }, [load]);
  const act = async (f: () => Promise<unknown>) => {
    setError(null);
    try {
      await f();
    } catch (e) {
      setError((e as Error).message);
    }
    load();
  };

  return (
    <>
      <h2>🔗 Webhooks</h2>
      <p className="muted small">
        Een webhook is een adres dat een ander systeem (Home Assistant, je TMS, een formulier, een script) kan oproepen
        om AURIX iets te laten weten. De inhoud van zo'n bericht is gewoon informatie: AURIX volgt alleen jouw opdracht
        hieronder, en acties die goedkeuring vragen wachten nog altijd op jou.
      </p>
      {fresh ? (
        <NewSecret hook={fresh} onDone={() => setFresh(null)} />
      ) : (
        <form
          className="hook-form"
          onSubmit={(e) => {
            e.preventDefault();
            act(async () => {
              const h = await api.createWebhook({ title, action, instruction, agent: action === "agent" ? agent : null });
              setFresh(h);
              setTitle("");
              setInstruction("");
            });
          }}
        >
          <input placeholder="Naam, bv. Nieuwe order uit TMS" value={title} onChange={(e) => setTitle(e.target.value)} />
          <select value={action} onChange={(e) => setAction(e.target.value as Webhook["action"])}>
            {Object.entries(ACTION_NL).map(([k, v]) => (
              <option key={k} value={k}>{v}</option>
            ))}
          </select>
          {action === "agent" && (
            <select value={agent} onChange={(e) => setAgent(e.target.value as AgentId)}>
              <option value="research">🔎 Onderzoeker</option>
              <option value="assistant">🗂 Assistent</option>
              <option value="qa">✅ Controleur</option>
            </select>
          )}
          {action !== "notify" && (
            <textarea
              rows={2}
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder="Wat moet er gebeuren met het bericht? Bv. “Vat de order samen en zet een herinnering voor de laaddatum.”"
            />
          )}
          <button className="primary" disabled={!title.trim() || (action !== "notify" && instruction.trim().length < 3)}>
            Webhook maken
          </button>
        </form>
      )}
      {hooks.length > 0 && (
        <ul className="mon-list">
          {hooks.map((h) => (
            <li key={h.id} className={h.enabled ? "" : "paused"}>
              <div>
                <strong>{h.title}</strong>
                <span className="muted small">
                  {ACTION_NL[h.action]}
                  {h.instruction && ` · “${h.instruction.slice(0, 80)}”`}
                </span>
                <span className="muted small">
                  <code>{h.path}</code> · {h.calls}× opgeroepen
                  {h.last_call && ` · laatst ${ago(h.last_call, now)} (${STATUS_NL[h.last_status ?? ""] ?? h.last_status})`}
                </span>
              </div>
              <div className="mon-actions">
                {h.last_conversation_id && (
                  <button className="chip" onClick={() => onOpenConversation(h.last_conversation_id!)} title="Laatste gesprek">→</button>
                )}
                <button className="chip" onClick={() => act(() => api.setWebhookEnabled(h.id, !h.enabled))}>{h.enabled ? "⏸" : "▶"}</button>
                <button className="chip danger" onClick={() => act(() => api.deleteWebhook(h.id))} title="Verwijderen">🗑</button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="error">{error}</p>}
    </>
  );
}

function McpServers() {
  const [st, setSt] = useState<McpStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.mcp().then(setSt).catch((e) => setError((e as Error).message));
  }, []);
  return (
    <>
      <h2>🧩 MCP-servers (extra tools)</h2>
      <p className="muted small">
        Via MCP kan AURIX tools van andere programma's gebruiken (bestanden, notities, agenda...). Je zet ze zelf in{" "}
        <code>{st?.config ?? "mcp_servers.json"}</code> en start AURIX opnieuw; elke tool krijgt een niveau (standaard N2:
        eerst jouw goedkeuring). Uitleg: docs/INSTALLATIE-WINDOWS.md.
      </p>
      {st?.config_error && <p className="error">Fout in het bestand: {st.config_error}</p>}
      {st && !st.servers.length && !st.config_error && <p className="muted">Nog geen MCP-servers ingesteld.</p>}
      <ul className="mon-list">
        {st?.servers.map((s) => (
          <li key={s.name} className={s.status === "ready" ? "" : "paused"}>
            <div>
              <strong>
                <span className={`dot ${s.status === "ready" ? "on" : s.status === "error" ? "bad" : "off"}`} /> {s.name}
              </strong>
              <span className="muted small">
                {s.kind === "http" ? "via netwerk" : "programma op deze laptop"} ·{" "}
                {s.status === "ready" ? "verbonden" : s.status === "error" ? "niet verbonden" : s.status === "off" ? "uit" : "start…"}
              </span>
              {s.error && <span className="error small">{s.error}</span>}
              {s.tools.length > 0 && (
                <div className="mcp-tools">
                  {s.tools.map((t) => (
                    <span key={t.name} className={`chip lvl${t.level}`} title={t.description}>
                      {t.name} · {LEVEL_NL[t.level] ?? t.level}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
    </>
  );
}

export function Links({ onOpenConversation }: { onOpenConversation: (id: string) => void }) {
  return (
    <div className="panel agents links">
      <Webhooks onOpenConversation={onOpenConversation} />
      <McpServers />
    </div>
  );
}
