// Typed client for the AURIX Core HTTP API.

export type Tier = "fast" | "standard" | "deep";

export interface Step {
  tool: string;
  level: number;
  input: Record<string, unknown>;
  status: "done" | "error" | "awaiting_approval" | "declined" | "cancelled";
  output: string | null;
}

export interface Approval {
  id: string;
  conversation_id: string;
  tool: string;
  input: Record<string, unknown>;
  level: number;
  summary: string;
  status: string;
  created_at: string;
  decided_at: string | null;
  decision_note: string | null;
}

export interface TurnResult {
  conversation_id: string;
  state: "idle" | "awaiting_approval";
  reply: string | null;
  language: string | null;
  route: { tier: Tier; model: string; effort: string; reason: string } | null;
  steps: Step[];
  approvals: Approval[];
  notice: string | null;
}

export interface ToolTrace {
  kind: "call" | "result";
  name?: string;
  input?: Record<string, unknown>;
  error?: boolean;
  output?: string;
  /** Executed by Anthropic (web search / web fetch), not by AURIX. */
  server?: boolean;
}

export interface Source {
  url: string;
  title: string;
  /** True when the answer cites it; false for pages the model only looked at. */
  cited: boolean;
}

export type StreamEvent =
  | { type: "start"; conversation_id: string; language: string | null; route: TurnResult["route"] }
  | { type: "text"; text: string }
  | { type: "server_tool"; name: string; input: Record<string, unknown> }
  | { type: "server_tool_result"; name: string; count: number; error: string | null }
  | { type: "tool"; name: string; status: string; input?: Record<string, unknown> }
  | { type: "paused" }
  | { type: "done"; result: TurnResult }
  | { type: "error"; status: number; detail: string };

export interface UploadedDocument {
  path: string;
  bytes: number;
  chars: number;
  preview: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  text: string;
  tools: ToolTrace[];
  sources?: Source[];
  model: string | null;
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  state: string;
  language: string | null;
  updated_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ChatMessage[];
  approvals: Approval[];
}

export interface MemoryItem {
  id: string;
  kind: string;
  content: string;
  status: string;
  live: boolean;
  source: string;
  confidence: number;
  tags: string[];
  expires_at: string | null;
  supersedes_id: string | null;
  created_at: string;
}

export interface AuditEvent {
  seq: number;
  at: string;
  actor: string;
  action: string;
  target: string | null;
  detail: Record<string, unknown>;
}

export interface ChainStatus {
  ok: boolean;
  events?: number;
  head?: string;
  broken_at?: number;
  reason?: string;
}

export type Repeat = "none" | "hourly" | "daily" | "weekdays" | "weekly" | "monthly";

export interface Job {
  id: string;
  kind: "reminder" | "task";
  title: string;
  text: string;
  language: string;
  schedule: { start: string; repeat: Repeat; every: number };
  when: string;
  next_run: string | null;
  enabled: boolean;
  created_by: string;
  runs: number;
  last_run: string | null;
  last_status: string | null;
  last_conversation_id: string | null;
  last_cost_eur: number | null;
  agent?: AgentId | null;
}

export type AgentId = "research" | "assistant" | "qa" | "opportunities" | "briefing" | "mail";

export interface ProfileField {
  key: string;
  label: string;
  hint: string;
  value: string;
}

export interface Opportunity {
  id: string;
  kind: string;
  title: string;
  summary: string;
  why: string;
  next_step: string;
  source_url: string | null;
  deadline: string | null;
  value: string | null;
  status: "new" | "interested" | "dismissed" | "done";
  found_by: string;
  created_at: string | null;
}

export interface FollowUp {
  id: string;
  title: string;
  detail: string;
  due: string | null;
  owner_action: boolean;
  status: "open" | "done" | "dropped";
  source: string;
  opportunity_id: string | null;
  created_at: string | null;
  done_at: string | null;
}

export interface AgentProfile {
  id: AgentId;
  name: string;
  icon: string;
  description: string;
  budget_eur: number;
  max_steps: number;
}

export type RunStatus = "queued" | "running" | "awaiting_approval" | "done" | "stopped" | "budget" | "failed" | "interrupted";

export interface AgentRun {
  id: string;
  agent: AgentId;
  agent_name: string;
  icon: string;
  title: string;
  objective: string;
  status: RunStatus;
  budget_eur: number;
  spent_eur: number;
  max_steps: number;
  steps: { at: string; kind: string; text: string }[];
  result: string | null;
  notice: string | null;
  conversation_id: string;
  created_by: string;
  job_id: string | null;
  created_at: string;
  finished_at: string | null;
  live?: string;
}

export interface Webhook {
  id: string;
  title: string;
  action: "notify" | "task" | "agent";
  instruction: string;
  agent: AgentId | null;
  enabled: boolean;
  path: string;
  calls: number;
  last_call: string | null;
  last_status: string | null;
  last_conversation_id: string | null;
  created_at: string;
  secret?: string;
}

export interface McpStatus {
  config: string | null;
  config_error: string | null;
  servers: {
    name: string;
    kind: "local" | "http";
    status: "starting" | "ready" | "error" | "off";
    error: string | null;
    tools: { name: string; aurix_name: string; level: number; description: string; error?: string }[];
  }[];
}

export interface Monitor {
  id: string;
  title: string;
  url: string;
  every_hours: number;
  watch_for: string | null;
  enabled: boolean;
  next_check: string | null;
  last_check: string | null;
  last_status: string | null;
  last_error: string | null;
  found: boolean;
  changes: number;
  last_change: string | null;
}

export interface AppNotification {
  id: string;
  kind: "reminder" | "task" | "approval" | "system";
  title: string;
  body: string;
  conversation_id: string | null;
  job_id: string | null;
  created_at: string;
  read: boolean;
}

export interface WeatherDay {
  date: string;
  min: number | null;
  max: number | null;
  rain_chance: number | null;
  description: string;
  icon: string;
}

export interface Weather {
  place: string;
  temperature: number | null;
  feels_like: number | null;
  wind_kmh: number | null;
  precipitation_mm: number | null;
  description: string;
  icon: string;
  days: WeatherDay[];
  source: string;
}

export interface MapPlace {
  id?: string;
  name: string;
  lat: number;
  lon: number;
  temperature: number | null;
  wind_kmh?: number | null;
  description?: string;
  icon?: string;
  min?: number | null;
  max?: number | null;
  rain_chance?: number | null;
}

export interface WeatherMap {
  region: { id: string; name: string; lat: number; lon: number } | null;
  places: MapPlace[];
  error: string | null;
  source: string;
}

export interface Hud {
  version: string;
  now: string;
  timezone: string;
  weather: Weather | null;
  weather_error: string | null;
  upcoming: Job[];
  tasks: Job[];
  agent_runs: AgentRun[];
  monitors: number;
  jobs_active: number;
  notifications: AppNotification[];
  notifications_unread: number;
  approvals_pending: number;
  memory_items: number;
  budget: { monthly_eur: number; spent_eur: number };
  voice: { phase: string; listening: boolean; state: string };
  model_configured: boolean;
}

export interface SystemStatus {
  version: string;
  env: string;
  llm: { provider: string; configured: boolean; models: Record<Tier, string> };
  budget: { monthly_eur: number; spent_eur: number };
  approvals_pending: number;
  business?: { opportunities_new: number; followups_due: number; profile_filled: number };
  notifications_unread?: number;
  audit: ChainStatus;
  subsystems: Record<string, string>;
  voice?: VoiceStatus;
  semantic_memory: { state: "off" | "loading" | "ready" | "unavailable"; model: string; detail: string };
  backups: BackupStatus;
}

export interface VoiceListener {
  listening: boolean;
  phase: "off" | "listening" | "awake" | "thinking" | "speaking";
  last_heard: string | null;
  last_command: string | null;
  error: string | null;
  interruptions: number;
  history: { heard: string; reply: string }[];
}

export interface VoiceStatus {
  state: "off" | "loading" | "ready" | "unavailable";
  detail: string;
  speech_recognition: string;
  speech_recognition_punjabi: string;
  last_recognition_seconds?: number | null;
  voices: Record<string, string>;
  listener: VoiceListener;
}

export interface BackupStatus {
  enabled: boolean;
  directory: string;
  last_at: string | null;
  last_error: string | null;
  running: boolean;
  offsite_dir: string | null;
  offsite_at: string | null;
  offsite_file: string | null;
  offsite_error: string | null;
}

export interface PasskeyProof {
  challenge_id: string;
  credential: unknown;
}
export interface PasskeyOptions {
  challenge_id: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  options: any;
}
export interface DeviceInfo {
  id: string;
  name: string;
  method: "token" | "passkey" | "pairing";
  user_agent: string;
  created_at: string;
  last_seen: string | null;
  current: boolean;
}
export interface PasskeyInfo {
  id: string;
  name: string;
  rp_id: string;
  created_at: string;
  last_used: string | null;
}
export interface DevicesView {
  current: string | null;
  rp_id: string;
  devices: DeviceInfo[];
  passkeys: PasskeyInfo[];
  push: {
    ready: boolean;
    public_key: string | null;
    error: string | null;
    subscriptions: { id: string; name: string; device_id: string | null; last_ok: string | null; endpoint_host: string }[];
  };
}

export interface HealthDetails {
  version: string;
  started_at: string;
  uptime_hours: number;
  host: string;
  os: string;
  python: string;
  data_dir: string;
  disk_free_gb: number;
  disk_total_gb: number;
  database_mb: number | null;
  checks: { id: string; state: "ok" | "warn" | "bad"; text: string }[];
}

export interface BackupList extends BackupStatus {
  interval_hours: number;
  keep: number;
  backups: { name: string; bytes: number; created_at: string }[];
  offsite_configured: boolean;
  key_configured: boolean;
  offsite_keep: number;
  offsite: { name: string; bytes: number; created_at: string }[];
}

export interface ToolInfo {
  name: string;
  description: string;
  level: number;
  category: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const TOKEN_KEY = "aurix.token";
export const auth = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: {
      Authorization: `Bearer ${auth.get() ?? ""}`,
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return parse<T>(res);
}

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* keep statusText */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

/** POST that answers with server-sent events; resolves with the final turn result. */
async function stream(path: string, body: unknown, onEvent: (e: StreamEvent) => void): Promise<TurnResult> {
  const res = await fetch(path, {
    method: "POST",
    headers: { Authorization: `Bearer ${auth.get() ?? ""}`, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok || !res.body) return parse<TurnResult>(res);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const data = chunk
        .split("\n")
        .filter((l) => l.startsWith("data: "))
        .map((l) => l.slice(6))
        .join("\n");
      if (!data) continue;
      const event = JSON.parse(data) as StreamEvent;
      if (event.type === "done") return event.result;
      if (event.type === "error") throw new ApiError(event.status, event.detail);
      onEvent(event);
    }
  }
  throw new ApiError(0, "The connection to AURIX closed before the answer was complete. Reload the conversation.");
}

export const api = {
  status: () => call<SystemStatus>("GET", "/api/status"),
  tools: () => call<ToolInfo[]>("GET", "/api/tools"),
  chat: (message: string, conversation_id?: string, tier?: Tier) =>
    call<TurnResult>("POST", "/api/chat", { message, conversation_id, tier }),
  conversations: () => call<ConversationSummary[]>("GET", "/api/conversations"),
  conversation: (id: string) => call<ConversationDetail>("GET", `/api/conversations/${id}`),
  cancel: (id: string) => call<TurnResult>("POST", `/api/conversations/${id}/cancel`),
  deleteConversation: (id: string) => call<unknown>("DELETE", `/api/conversations/${id}`),
  approvals: (status = "pending") => call<Approval[]>("GET", `/api/approvals?status=${status}`),
  chatStream: (
    message: string,
    onEvent: (e: StreamEvent) => void,
    conversation_id?: string,
    tier?: Tier,
    spoken_language?: string,
  ) => stream("/api/chat/stream", { message, conversation_id, tier, spoken_language }, onEvent),
  decide: (id: string, approve: boolean, confirmation?: string, note?: string, passkey?: PasskeyProof) =>
    call<TurnResult>("POST", `/api/approvals/${id}/decision`, { approve, confirmation, note, passkey }),
  decideStream: (
    id: string,
    approve: boolean,
    onEvent: (e: StreamEvent) => void,
    confirmation?: string,
    note?: string,
    passkey?: PasskeyProof,
  ) => stream(`/api/approvals/${id}/decision/stream`, { approve, confirmation, note, passkey }, onEvent),
  // M5: sign-in per device, passkeys, push
  login: (token: string, device_name: string) =>
    call<{ session_token: string; device: DeviceInfo }>("POST", "/api/auth/login", { token, device_name }),
  pair: (code: string, device_name: string) =>
    call<{ session_token: string; device: DeviceInfo }>("POST", "/api/auth/pair", { code, device_name }),
  pairingCode: () => call<{ code: string; valid_seconds: number }>("POST", "/api/devices/pair"),
  logout: () => call<{ ok: boolean }>("POST", "/api/auth/logout"),
  passkeyAvailable: () => call<{ available: boolean; rp_id: string }>("GET", "/api/auth/passkey/available"),
  passkeyLoginOptions: () => call<PasskeyOptions>("POST", "/api/auth/passkey/login/options"),
  passkeyLogin: (proof: PasskeyProof, device_name: string) =>
    call<{ session_token: string; device: DeviceInfo }>("POST", "/api/auth/passkey/login", { ...proof, device_name }),
  devices: () => call<DevicesView>("GET", "/api/devices"),
  revokeDevice: (id: string) => call<unknown>("DELETE", `/api/devices/${id}`),
  passkeyOptions: () => call<PasskeyOptions>("POST", "/api/passkeys/options"),
  addPasskey: (proof: PasskeyProof, name: string) => call<PasskeyInfo>("POST", "/api/passkeys", { ...proof, name }),
  deletePasskey: (id: string) => call<unknown>("DELETE", `/api/passkeys/${id}`),
  approvalPasskeyOptions: (id: string) => call<PasskeyOptions>("POST", `/api/approvals/${id}/passkey-options`),
  pushSubscribe: (subscription: PushSubscriptionJSON, name: string) =>
    call<{ id: string }>("POST", "/api/push/subscribe", { subscription, name }),
  pushUnsubscribe: (endpoint: string) => call<{ removed: boolean }>("POST", "/api/push/unsubscribe", { endpoint }),
  pushTest: () => call<{ sent: number; failed: number; removed: number }>("POST", "/api/push/test"),
  uploadDocument: async (file: File) => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/documents", {
      method: "POST",
      headers: { Authorization: `Bearer ${auth.get() ?? ""}` },
      body: form,
    });
    return parse<UploadedDocument>(res);
  },
  memory: (opts: { q?: string; include_outdated?: boolean } = {}) => {
    const p = new URLSearchParams();
    if (opts.q) p.set("q", opts.q);
    if (opts.include_outdated) p.set("include_outdated", "true");
    return call<MemoryItem[]>("GET", `/api/memory?${p}`);
  },
  addMemory: (kind: string, content: string, valid_hours?: number) =>
    call<MemoryItem>("POST", "/api/memory", { kind, content, valid_hours }),
  correctMemory: (id: string, content: string) => call<MemoryItem>("POST", `/api/memory/${id}/correct`, { content }),
  outdateMemory: (id: string) => call<MemoryItem>("POST", `/api/memory/${id}/outdated`),
  deleteMemory: (id: string) => call<unknown>("DELETE", `/api/memory/${id}`),
  voice: () => call<VoiceStatus>("GET", "/api/voice"),
  listen: (on: boolean) => call<VoiceListener>("POST", "/api/voice/listen", { on }),
  stopSpeaking: () => call<{ stopped: boolean }>("POST", "/api/voice/stop"),
  transcribe: async (audio: Blob) => {
    const form = new FormData();
    form.append("file", audio, "recording.webm");
    const res = await fetch("/api/voice/transcribe", {
      method: "POST",
      headers: { Authorization: `Bearer ${auth.get() ?? ""}` },
      body: form,
    });
    return parse<{ text: string; language: string; probability: number; seconds: number }>(res);
  },
  speak: async (text: string, language: string) => {
    const res = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { Authorization: `Bearer ${auth.get() ?? ""}`, "Content-Type": "application/json" },
      body: JSON.stringify({ text, language }),
    });
    if (!res.ok) return parse<never>(res);
    return res.blob();
  },
  backups: () => call<BackupList>("GET", "/api/backups"),
  hud: () => call<Hud>("GET", "/api/hud"),
  weatherMap: (region?: string) =>
    call<WeatherMap>("GET", `/api/weather/map${region ? `?region=${encodeURIComponent(region)}` : ""}`),
  jobs: (all = false) => call<Job[]>("GET", `/api/jobs${all ? "?all=true" : ""}`),
  agents: () => call<AgentProfile[]>("GET", "/api/agents"),
  agentRuns: () => call<AgentRun[]>("GET", "/api/agents/runs"),
  businessProfile: () => call<{ fields: ProfileField[]; filled: number }>("GET", "/api/business/profile"),
  saveBusinessProfile: (fields: Record<string, string>) =>
    call<{ fields: ProfileField[]; filled: number }>("PUT", "/api/business/profile", { fields }),
  opportunities: (status?: string) =>
    call<Opportunity[]>("GET", `/api/business/opportunities${status ? `?status=${status}` : ""}`),
  setOpportunity: (id: string, status: Opportunity["status"]) =>
    call<Opportunity>("PATCH", `/api/business/opportunities/${id}`, { status }),
  opportunityFollowup: (id: string) => call<FollowUp>("POST", `/api/business/opportunities/${id}/followup`),
  followups: (all = false) => call<FollowUp[]>("GET", `/api/business/followups${all ? "?all=true" : ""}`),
  addFollowup: (f: { title: string; detail?: string; due?: string | null; owner_action?: boolean }) =>
    call<FollowUp>("POST", "/api/business/followups", f),
  setFollowup: (id: string, status: FollowUp["status"]) =>
    call<FollowUp>("PATCH", `/api/business/followups/${id}`, { status }),
  agentRun: (id: string) => call<AgentRun>("GET", `/api/agents/runs/${id}`),
  startAgent: (agent: AgentId, objective: string, budget_eur?: number) =>
    call<AgentRun>("POST", "/api/agents/runs", { agent, objective, budget_eur }),
  stopAgent: (id: string) => call<AgentRun>("POST", `/api/agents/runs/${id}/stop`),
  monitors: () => call<Monitor[]>("GET", "/api/monitors"),
  createMonitor: (m: { title: string; url: string; every_hours: number; watch_for?: string | null }) =>
    call<Monitor>("POST", "/api/monitors", m),
  checkMonitor: (id: string) => call<{ status: string }>("POST", `/api/monitors/${id}/check`),
  setMonitorEnabled: (id: string, enabled: boolean) => call<Monitor>("PATCH", `/api/monitors/${id}`, { enabled }),
  deleteMonitor: (id: string) => call<unknown>("DELETE", `/api/monitors/${id}`),
  webhooks: () => call<Webhook[]>("GET", "/api/webhooks"),
  createWebhook: (w: { title: string; action: Webhook["action"]; instruction?: string; agent?: AgentId | null }) =>
    call<Webhook>("POST", "/api/webhooks", w),
  setWebhookEnabled: (id: string, enabled: boolean) => call<Webhook>("PATCH", `/api/webhooks/${id}`, { enabled }),
  deleteWebhook: (id: string) => call<unknown>("DELETE", `/api/webhooks/${id}`),
  mcp: () => call<McpStatus>("GET", "/api/mcp"),
  summarize: (conversationId: string) => call<{ status: string }>("POST", `/api/conversations/${conversationId}/summarize`),
  createJob: (j: { kind: Job["kind"]; title?: string; text: string; start: string; repeat: Repeat; every?: number; language?: string; agent?: AgentId | null }) =>
    call<Job>("POST", "/api/jobs", j),
  setJobEnabled: (id: string, enabled: boolean) => call<Job>("PATCH", `/api/jobs/${id}`, { enabled }),
  deleteJob: (id: string) => call<unknown>("DELETE", `/api/jobs/${id}`),
  runJob: (id: string) => call<{ status: string }>("POST", `/api/jobs/${id}/run`),
  notifications: (unread = false) =>
    call<{ unread: number; items: AppNotification[] }>("GET", `/api/notifications${unread ? "?unread=true" : ""}`),
  readNotifications: (ids?: string[]) => call<{ marked: number }>("POST", "/api/notifications/read", { ids: ids ?? null }),
  health: () => call<HealthDetails>("GET", "/api/health/details"),
  backupNow: () => call<{ name: string; bytes: number }>("POST", "/api/backups"),
  audit: () => call<{ chain: ChainStatus; events: AuditEvent[] }>("GET", "/api/audit"),
};
