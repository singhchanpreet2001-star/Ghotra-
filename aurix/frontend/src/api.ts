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
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  text: string;
  tools: ToolTrace[];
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

export interface SystemStatus {
  version: string;
  env: string;
  llm: { provider: string; configured: boolean; models: Record<Tier, string> };
  budget: { monthly_eur: number; spent_eur: number };
  approvals_pending: number;
  audit: ChainStatus;
  subsystems: Record<string, string>;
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
  decide: (id: string, approve: boolean, confirmation?: string, note?: string) =>
    call<TurnResult>("POST", `/api/approvals/${id}/decision`, { approve, confirmation, note }),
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
  audit: () => call<{ chain: ChainStatus; events: AuditEvent[] }>("GET", "/api/audit"),
};
