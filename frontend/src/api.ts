// Typed client for the PRAVEX API. Every dashboard number comes through here.
import type {
  ActivityItem, Arena, Assurance, Binding, BusinessModel, Confidence, Disruptions, Explain, Hotspot, ImportReport, IntakeDraft, LatestRun, Ledger, Manifest, NetworkQuote, Overview, PromiseQuote, Replay, RoDetail, RoRow, Session, WhatIf,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(`${status}: ${detail}`);
  }
}

let token: string | null = null;
export function setToken(t: string | null) {
  token = t;
}

async function call<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const d = data as { detail?: unknown; error?: unknown; message?: unknown } | null;
    const msg = d && typeof d === "object" ? String(d.detail ?? d.message ?? d.error ?? text) : String(text);
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

export const api = {
  health: () => call<{ status: string }>("GET", "/healthz"),
  session: () => call<Session>("POST", "/api/v1/demo/session"),
  loadHub: async (seed?: number) => {
    const r = await call<{ seed: number; state_version: number; disruptions: unknown[] }>("POST", "/api/v1/demo/hub-fixture", seed === undefined ? {} : { seed });
    try { await call("POST", "/api/v1/demo/network"); } catch { /* the group is optional */ }
    return r;
  },
  engineFinding: () => call<{ ro_id: string; op_id: string; state_version: number }>("POST", "/api/v1/demo/engine-finding"),
  state: () => call<{ snapshot: { technicians: { tech_id: string; available_from: number; available_to: number }[]; bays: { bay_id: string; online: boolean }[]; parts: { part_id: string; ready_at_min: number }[] } }>("GET", "/api/v1/state"),
  overview: () => call<Overview>("GET", "/api/v1/workshop/overview"),
  repairOrders: () => call<{ state_version: number; now_min: number; repair_orders: RoRow[] }>("GET", "/api/v1/repair-orders"),
  repairOrder: (id: string) => call<RoDetail>("GET", `/api/v1/repair-orders/${encodeURIComponent(id)}`),
  bindings: (id: string) => call<{ ro_id: string; bindings: Binding[] }>("GET", `/api/v1/repair-orders/${encodeURIComponent(id)}/component-bindings`),
  hotspots: () => call<{ hotspots: Hotspot[]; unplaced: unknown[]; state_version: number }>("GET", "/api/v1/vehicle/hotspots"),
  manifest: (asset = "supra_a80") => call<Manifest>("GET", `/api/v1/vehicle-models/${asset}/asset-manifest`),
  activity: () => call<{ items: ActivityItem[] }>("GET", "/api/v1/activity?limit=40"),
  disruptions: () => call<Disruptions>("GET", "/api/v1/disruptions"),
  runRecovery: () => call<{ run_id: string; proposal: { proposal_id: string } | null; verification: { ok: boolean } | null }>("POST", "/api/v1/recovery/run", {}),
  latestRun: () => call<LatestRun>("GET", "/api/v1/recovery/runs/latest"),
  assurance: (pid: string) => call<Assurance>("GET", `/api/v1/proposals/${pid}/assurance`),
  approve: (pid: string, reason: string) => call<{ status: string; new_state_version?: number; outbox_ids?: string[] }>("POST", `/api/v1/proposals/${pid}/approve`, { reason }),
  replay: (pid: string) => call<Replay>("GET", `/api/v1/replay/${pid}`),
  drain: () => call<{ run: Record<string, number> }>("POST", "/api/v1/demo/outbox/drain"),
  auditVerify: () => call<{ ok: boolean; row_count: number; first_broken_seq: number | null }>("GET", "/api/v1/audit/verify"),
  valueSummary: () => call<{ runs: number; committed_runs: number; saving_vs_advisor_usd: number; saving_vs_wait_usd: number; saving_by_component_vs_advisor_usd: Record<string, number>; evidence_label: string }>("GET", "/api/v1/value/summary"),
  businessCase: () => call<Record<string, unknown>>("GET", "/api/v1/value/business-case"),
  explain: (ro_id?: string) => call<Explain>("POST", "/api/v1/ai/explain", { ro_id: ro_id ?? null }),
  confidence: () => call<Confidence>("GET", "/api/v1/confidence"),
  protect: () => call<{ run_id: string; proposal: { proposal_id: string } | null; verification: { ok: boolean } | null }>("POST", "/api/v1/confidence/protect"),
  ledger: () => call<Ledger>("GET", "/api/v1/ledger"),
  businessModel: () => call<BusinessModel>("GET", "/api/v1/value/business-model"),
  arena: () => call<Arena>("POST", "/api/v1/arena/run"),
  intakeExtract: (text: string) => call<IntakeDraft>("POST", "/api/v1/intake/extract", { text }),
  intakeConfirm: (text: string, part_id: string, revised_eta_min: number) =>
    call<{ applied: boolean; event_id: string; part_id: string; eta_p50_min: number; eta_p90_min: number; state_version: number }>("POST", "/api/v1/intake/confirm", { text, part_id, revised_eta_min }),
  importRos: (filename: string, content_base64: string, mode: "check" | "load") =>
    call<ImportReport>("POST", "/api/v1/import/repair-orders", { filename, content_base64, mode }),
  /** quote across the dealer group when this store has one, otherwise at home only. */
  quote: async (jobs: { duration_min: number; required_skill: string; required_bay_capability: string; required_cert?: string | null }[]): Promise<NetworkQuote> => {
    try {
      return await call<NetworkQuote>("POST", "/api/v1/network/quote", { jobs });
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 404) throw e;
      const home = await call<PromiseQuote>("POST", "/api/v1/promise/quote", { jobs });
      return { state_version: home.state_version, home: { ...home, store: "This store" }, sisters: [], not_offered: [], recommendation: { where: home.recommended ? "home" : "tomorrow", store: "This store", promise_min: home.recommended?.promise_min ?? null } };
    }
  },
  whatif: (kind: string, target_id: string, delay_min: number) => call<WhatIf>("POST", "/api/v1/whatif", { kind, target_id, delay_min, budget_s: 1.2 }),
};
