// Cabin client: the driver's customer-scoped token for every read and booking; a dev-only manager
// token is used for one thing, the simulated "technician closes the job" DMS sync.
import { ApiError } from "../api";
import type { Manifest } from "../types";

export interface Step { key: string; title: string; state: "done" | "now" | "todo" | "waiting"; time_min: number | null; finding?: string | null }
export interface CabinRo {
  ro_id: string; concern: string | null; vehicle_label: string | null; status: string; status_text: string; message: string;
  promise_min: number; expected_finish_min: number | null; steps: Step[];
  parts: { name: string; ready_at_min: number | null; ready: boolean }[];
  focus: { assembly_id: string | null; component_ids: string[]; mapping_state: string }; now_min: number;
}
export interface Vehicle { vehicle_label: string; now_min: number; repair_orders: { ro_id: string; concern: string | null; status: string; status_text: string }[]; examples: string[] }
export interface Slot { start_min: number; end_min: number; label: "today" | "tomorrow" }
export interface Analysis {
  text: string; system: string | null; system_label: string | null; corner: string | null; focus_assembly: string | null;
  heard: string | null; mapping_state: string; needs: string | null; note: string; slots: Slot[];
}
export interface Handover {
  ro_id: string; ready: boolean; message?: string; concern?: string | null;
  work?: { description: string | null; finding: string | null; components: string[] }[];
  replaced_component_ids?: string[]; assembly_id?: string | null; finished_min?: number; promise_min?: number; on_time?: boolean;
  verification?: { replanned: boolean; checks: string; proposal_hash?: string }; audit_head?: string | null;
}

let driver: string | null = null;
let staff: string | null = null;

async function call<T>(method: "GET" | "POST", path: string, body?: unknown, tok: string | null = driver): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (tok) headers.Authorization = `Bearer ${tok}`;
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await res.text();
  let data: unknown = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const d = data as { detail?: unknown; message?: unknown } | null;
    throw new ApiError(res.status, d && typeof d === "object" ? String(d.detail ?? d.message ?? text) : String(text));
  }
  return data as T;
}

export const cabinApi = {
  async connect(ro = "RO-207") {
    const s = await call<{ token: string }>("POST", "/api/v1/demo/session", undefined, null);
    staff = s.token;
    try {
      await call("GET", "/api/v1/repair-orders/RO-207", undefined, staff);
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === 409)) await call("POST", "/api/v1/demo/hub-fixture", {}, staff);
      else throw e;
    }
    driver = (await call<{ token: string }>("POST", "/api/v1/demo/cabin-session", { ro_id: ro }, null)).token;
  },
  vehicle: () => call<Vehicle>("GET", "/api/v1/cabin/vehicle"),
  manifest: () => call<Manifest>("GET", "/api/v1/cabin/asset-manifest"),
  analyse: (text: string) => call<Analysis>("POST", "/api/v1/cabin/report/analyse", { text }),
  book: (text: string, slot_start_min: number) => call<{ ro_id: string; start_min: number; promise_min: number }>("POST", "/api/v1/cabin/appointments", { text, slot_start_min }),
  ro: (id: string) => call<CabinRo>("GET", `/api/v1/cabin/ro/${encodeURIComponent(id)}`),
  handover: (id: string) => call<Handover>("GET", `/api/v1/cabin/ro/${encodeURIComponent(id)}/handover`),
  simulateJobClose: (ro_id: string) => call("POST", "/api/v1/demo/complete-ro", { ro_id }, staff),
  resetDemo: () => call("POST", "/api/v1/demo/hub-fixture", {}, staff),
};
