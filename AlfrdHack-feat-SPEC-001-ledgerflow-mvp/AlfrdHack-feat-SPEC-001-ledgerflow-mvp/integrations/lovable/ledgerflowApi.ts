// LedgerFlow close engine API client. No dependencies: fetch only.
// Types mirror the real JSON returned by agent/api.py and agent/dashboard.py.
// The API has no authentication and serves synthetic demo data only.

export const API_BASE: string = (
  (import.meta as unknown as { env?: Record<string, string | undefined> }).env?.VITE_LEDGERFLOW_API ??
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

/** q3 = Sep to Nov 2026 as at 30 Nov; q3w = the same plus this week's files; q2 = Jun to Aug (already filed). */
export type RunKey = "q3" | "q3w" | "q2";
export type Severity = "high" | "medium" | "low";
export type DecisionChoice = "approve" | "reject" | "ask";
export type BoxKey = "box1" | "box4" | "box6" | "box7";

// ---------------------------------------------------------------- shared
/** A pointer into a source file. Pass its fields to getSource() to show the evidence. */
export interface SourceRef {
  file: string;
  row?: number;
  row_to?: number;
  page?: number;
  line?: number;
}

export interface Decision {
  choice: DecisionChoice;
  note: string;
  title: string;
  by: string;
  at: string; // ISO date-time
}

export interface Reply {
  when: string; // ISO date-time
  who: string;
  text: string;
  channel: string;
  source: SourceRef;
  attachment: string | null;
  attachment_source?: SourceRef;
  amounts: number[];
}

export interface Flag {
  id: string;
  kind: string;
  severity: Severity;
  title: string;
  why: string;
  rule: string;
  ask: string;
  question: string;
  sources: SourceRef[];
  held: string;
  replies: Reply[];
  decision: Decision | null; // null = not yet decided
}

// ------------------------------------------------------------- dashboard
export interface ClientSummary {
  id: string;
  name: string;
  vat_number: string | null;
  run: RunKey;
  period: string;
  period_label: string;
  due: string | null; // ISO date
  flags: number;
  open_flags: number;
  high_flags: number;
  status: "in_review" | "ready_to_file" | "filed";
}

export interface DashboardSummary {
  run: RunKey;
  client: { id: string; name: string };
  total_transactions: number; // bank lines in the period
  matched: number;
  unmatched: number;
  matched_pct: number; // 0 to 100, one decimal
  needs_attention: number; // flags not yet decided
  discrepancies: number; // all flags
  high_risk: number; // high-severity flags not yet decided
  stripe: {
    payouts: number;
    payouts_matched: number; // payouts found on the bank statement
    gross: number;
    refunds: number; // negative
    fees: number;
    net: number; // gross + refunds - fees
  };
  bank: { opening: number | null; closing: number | null };
  vat: { box1: number; box4: number; box5: number; direction: string };
  period: { key: string; start: string; end: string; label: string; due: string | null };
}

export interface ActivityWeek {
  week_start: string; // ISO date, a Monday
  transactions: number;
  matched: number;
  unmatched: number;
  payouts: number;
  payout_value: number; // Stripe net paid out that week
}

export interface DashboardStatus {
  run: RunKey;
  transactions: { label: "Matched" | "Unmatched"; count: number }[];
  flags: { label: "High" | "Medium" | "Low"; severity: Severity; count: number; open: number }[];
}

export interface QueueItem extends Flag {
  client_id: string;
  client_name: string;
  run: RunKey;
  status: "open" | DecisionChoice;
}

export interface ReviewQueue {
  run: RunKey;
  clients_with_data: string[];
  total: number;
  open: number;
  items: QueueItem[]; // undecided first, then by severity
}

// ------------------------------------------------------------------ runs
export interface RunInfo {
  run: RunKey;
  label: string;
  hint: string;
  period: string;
  start: string;
  end: string;
  ready: boolean;
}

export interface SelftestRow {
  box: string;
  name: string;
  mine: number;
  filed: number;
  same: boolean;
}

export interface VatReturn {
  run: RunKey;
  label: string;
  period: string;
  start: string;
  end: string;
  boxes: Record<"box1" | "box2" | "box3" | "box4" | "box5" | "box6" | "box7" | "box8" | "box9", number>;
  box_names: Record<string, string>;
  exact: { box6: number; box7: number };
  direction: string;
  due: string | null;
  obligation: { due: string | null; status: string | null; received: string | null };
  notes: string[];
  selftest: SelftestRow[]; // empty unless a filed return exists for the period (q2)
  flag_count: number;
  open_count: number;
}

export interface BoxEntry {
  date: string;
  label: string;
  amount: number;
  note: string;
  sources: SourceRef[];
}

export interface BoxDetail {
  run: RunKey;
  box: BoxKey;
  name: string;
  total: number;
  final: number;
  groups: { group: string; amount: number; count: number; entries: BoxEntry[] }[];
}

export interface Transaction {
  transaction_id: string;
  date: string;
  type: string; // e.g. customer_payment, stripe_payout, bill_payment, card_purchase, other
  bank_type: string;
  description: string;
  amount: number; // negative = money out
  balance: number;
  currency: "GBP";
  source_file: string;
  source_row: number;
  status: "matched" | "unmatched";
  matched_to: string | null;
}

export interface HistoryEntry {
  flag_id: string;
  title: string;
  choice: DecisionChoice | "reopen";
  note: string;
  by: string;
  at: string;
  run: RunKey;
}

export interface SourceView {
  file: string;
  name: string;
  kind: "csv" | "pdf" | "eml" | "image" | "text" | "other";
  needle: string;
  raw_url: string; // relative; use rawUrl(file) for an absolute URL
  header?: string[]; // csv
  rows?: { n: number; cells: string[]; hit: boolean }[]; // csv
  lines?: { n: number; text: string; hit: boolean; page?: number }[]; // pdf and text
  body?: string; // eml
  headers?: Record<string, string>; // eml
}

// ----------------------------------------------------------------- agent
export interface AgentStatus {
  mode: string; // "rules" when no model key is set
  model: string | null;
  tracing: { enabled: boolean; project: string };
  cache: { hits: number; misses: number; entries: number };
  memory: Record<string, unknown>;
  runs: string[];
}

export interface AgentRun {
  thread_id: string;
  run_key: string;
  client: string;
  label: string;
  status: "awaiting_review" | "complete";
  mode: string;
  files_total: number;
  new_files: Record<string, unknown>[];
  new_files_by_class: Record<string, number>;
  boxes: Record<string, unknown>;
  notes: string[];
  queue: Record<string, unknown>[];
  open_count: number;
  decisions: Record<string, unknown>;
  learned: unknown[];
  log: unknown[];
  errors: string[];
  vat_due: string;
}

export interface MemoryFact {
  id: string;
  client: string;
  kind: string;
  subject: string;
  statement: string;
  choice: string;
  note: string;
  flag_id: string;
  title: string;
  decided_at: string;
  by: string;
  times_decided: number;
}

export interface ClientMemory {
  client: string;
  facts: MemoryFact[];
  episodes: Record<string, unknown>[];
  counts: Record<string, unknown>;
}

export interface FlagExplanation {
  flag_id: string;
  title: string;
  explanation: { explanation: string; next_action: string; mode: string; cached: boolean; model: string | null };
  suggestion: Record<string, unknown> | null;
}

// ------------------------------------------------------------- transport
export class LedgerflowApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = "LedgerflowApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}) },
    });
  } catch {
    throw new LedgerflowApiError(0, `Cannot reach the LedgerFlow API at ${API_BASE}`);
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // not JSON: keep the status text
    }
    throw new LedgerflowApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

function query(params: Record<string, string | number | undefined>): string {
  const pairs = Object.entries(params).filter(([, value]) => value !== undefined && value !== "");
  return pairs.map(([key, value]) => `${key}=${encodeURIComponent(String(value))}`).join("&");
}

// ------------------------------------------------------------- endpoints
export const getHealth = () => request<{ status: string }>("/api/health");
export const getRuns = () => request<RunInfo[]>("/api/runs");

export const getClients = () => request<ClientSummary[]>("/api/dashboard/clients");
export const getSummary = (run: RunKey) => request<DashboardSummary>(`/api/dashboard/${run}/summary`);
export const getActivity = (run: RunKey) => request<ActivityWeek[]>(`/api/dashboard/${run}/activity`);
export const getStatus = (run: RunKey) => request<DashboardStatus>(`/api/dashboard/${run}/status`);
export const getQueue = () => request<ReviewQueue>("/api/dashboard/queue");

export const getReturn = (run: RunKey) => request<VatReturn>(`/api/run/${run}/return`);
export const getBox = (run: RunKey, box: BoxKey) => request<BoxDetail>(`/api/run/${run}/box/${box}`);
export const getTransactions = (run: RunKey) => request<Transaction[]>(`/api/run/${run}/transactions`);
export const getFlags = (run: RunKey) => request<Flag[]>(`/api/run/${run}/flags`);
export const getHistory = (run: RunKey) => request<HistoryEntry[]>(`/api/run/${run}/history`);
export const getMessage = (run: RunKey) => request<{ message: string }>(`/api/run/${run}/message`);

/** Record a decision on a flag. "reopen" clears it. Returns the updated flag. */
export const decideFlag = (
  run: RunKey,
  flagId: string,
  choice: DecisionChoice | "reopen",
  note = "",
  by = "Fiona Keane",
) =>
  request<Flag>(`/api/run/${run}/flags/${encodeURIComponent(flagId)}/decision`, {
    method: "POST",
    body: JSON.stringify({ choice, note, by }),
  });

/** A source file as viewable JSON, with the referenced row or line marked `hit`. */
export const getSource = (ref: SourceRef & { filter?: string }) =>
  request<SourceView>(`/api/source?${query({ ...ref })}`);

/** Absolute URL of the original file (for <img src>, <a href> or a PDF iframe). */
export const rawUrl = (file: string) => `${API_BASE}/api/raw?${query({ file })}`;

export const getAgentStatus = () => request<AgentStatus>("/api/agent/status");
export const runAgent = (run: RunKey) => request<AgentRun>(`/api/agent/run/${run}`, { method: "POST" });
export const resumeAgent = (threadId: string, decisions: { flag_id: string; choice: DecisionChoice; note?: string }[]) =>
  request<AgentRun>(`/api/agent/resume/${encodeURIComponent(threadId)}`, {
    method: "POST",
    body: JSON.stringify({ decisions }),
  });
export const getMemory = (client = "larkhall") => request<ClientMemory>(`/api/agent/memory/${client}`);
export const explainFlag = (run: RunKey, flagId: string) =>
  request<FlagExplanation>(`/api/agent/explain/${run}/${encodeURIComponent(flagId)}`, { method: "POST" });
