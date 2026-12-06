export const NS = "Not supplied";

export function hhmm(min: number | null | undefined): string {
  if (min === null || min === undefined || !Number.isFinite(min)) return NS;
  const day = Math.floor(min / 1440);
  const m = ((Math.round(min) % 1440) + 1440) % 1440;
  const s = `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  return day > 0 ? `${s} +${day}d` : s;
}

export function dur(min: number | null | undefined): string {
  if (min === null || min === undefined) return NS;
  const sign = min < 0 ? "−" : "";
  const a = Math.abs(Math.round(min));
  return a >= 60 ? `${sign}${Math.floor(a / 60)}h ${String(a % 60).padStart(2, "0")}m` : `${sign}${a}m`;
}

export function usd(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return NS;
  return v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function pct(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return NS;
  return `${v.toFixed(digits)}%`;
}

export const STATUS_LABEL: Record<string, string> = {
  BLOCKED: "Blocked",
  DISRUPTED: "Disrupted",
  AT_RISK: "At risk",
  UNKNOWN: "Unknown",
  ON_TRACK: "On track",
  COMPLETED: "Completed",
};

export const MAPPING_LABEL: Record<string, string> = {
  EXACT_PART: "Exact part",
  EXACT_ASSEMBLY: "Assembly only",
  SUBSYSTEM_ONLY: "System level",
  UNRESOLVED: "Location not confirmed",
};

export function relTime(iso: string): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "";
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  return `${Math.round(s / 3600)}h ago`;
}

export function inr(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return NS;
  return "₹" + Math.round(v).toLocaleString("en-IN");
}

/** Indian short form: ₹12.4 lakh, ₹3.1 crore. */
export function inrShort(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return NS;
  if (Math.abs(v) >= 1e7) return `₹${(v / 1e7).toFixed(1)} crore`;
  if (Math.abs(v) >= 1e5) return `₹${(v / 1e5).toFixed(1)} lakh`;
  return inr(v);
}

/** Plain names for the planner method that produced the winning plan. */
export const PLANNER_LABEL: Record<string, string> = {
  cpsat_lns: "CP-SAT with large-neighbourhood search",
  cpsat_joint: "CP-SAT, whole day",
  cpsat_integrated: "CP-SAT, whole day",
  cpsat_min_lateness: "CP-SAT, lateness first",
  local_search: "Local search",
  promise_repair: "Promise repair",
};
export function plannerLabel(m: string | null | undefined): string {
  if (!m) return NS;
  if (m.startsWith("B3_")) return `Best rule (${m.slice(3).replace(/_/g, " ")})`;
  return PLANNER_LABEL[m] ?? m.replace(/_/g, " ");
}
