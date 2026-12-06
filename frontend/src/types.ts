export type Vec3 = [number, number, number];
export type MappingState = "EXACT_PART" | "EXACT_ASSEMBLY" | "SUBSYSTEM_ONLY" | "UNRESOLVED";
export type RoStatus = "BLOCKED" | "DISRUPTED" | "AT_RISK" | "UNKNOWN" | "ON_TRACK" | "COMPLETED";

export interface Component {
  component_id: string;
  gltf_node_name: string;
  assembly_id: string;
  system: string;
  label: string;
  layer: string;
  anchor: Vec3;
  explode_vector: Vec3;
  operation_codes: string[];
  geometry_source: string;
}
export interface Assembly {
  assembly_id: string;
  system: string;
  components: string[];
  anchor: Vec3;
  label: string;
  camera_offset: Vec3;
}
export interface Manifest {
  asset_id: string;
  asset_version: string;
  mapping_version: string;
  vehicle: Record<string, unknown>;
  license: { name?: string; author?: string; author_url?: string; source_url?: string; modifications?: string; [k: string]: unknown };
  assemblies: Assembly[];
  components: Component[];
}

export interface Overview {
  state_version: number;
  now_min: number;
  calendar: { open_min: number; close_min: number };
  open_ros: number;
  status_counts: Partial<Record<RoStatus, number>>;
  on_track_pct: number | null;
  bay_utilization_pct: number | null;
  bays: { online: number; total: number; offline_ids: string[] };
  technicians: { available: number; total: number };
  parts_ready_pct: number | null;
  part_lines: number;
  completed_ros: number;
  on_time_promise_pct: number | null;
  tools: null;
  definitions: Record<string, string>;
  tenant_id: string;
  rooftop_id: string;
  data_provenance: string;
  partner_integration: string;
}

export interface RoRow {
  ro_id: string;
  status: RoStatus;
  reasons: string[];
  concern: string | null;
  vehicle_label: string | null;
  promise_min: number;
  scheduled_finish_min: number | null;
  slack_min: number;
  priority: number;
  waiter: boolean;
  vehicle_state: string;
  jobs: number;
  open_jobs: number;
  headline_job: string | null;
  mapping_state: MappingState;
}

export interface OpView {
  op_id: string;
  state: string;
  operation_code: string | null;
  description: string | null;
  finding: string | null;
  duration_min: number;
  start_min: number | null;
  end_min: number | null;
  bay_id: string | null;
  tech_id: string | null;
  required_skill: string;
  mapping_state: MappingState;
  mapping_system: string | null;
  mapping_evidence: string | null;
  components: { component_id: string; label: string | null; assembly_id: string | null }[];
  parts: { part_id: string; qty: number; eta_p50_min: number | null; eta_p90_min: number | null; ready_at_min: number | null }[];
}

export interface Offer {
  offer_id: string;
  supplier_id: string;
  part_id: string;
  qty_available: number;
  fitment_verified: boolean;
  quote_fresh: boolean;
  freight_usd: number;
  eta_p50_min: number;
  eta_p90_min: number;
}

export interface RoDetail {
  ro_id: string;
  status: RoStatus;
  reasons: string[];
  slack_min: number;
  concern: string | null;
  vehicle_label: string | null;
  vehicle_state: string;
  immobilised_bay_id: string | null;
  promise_min: number;
  priority: number;
  telemetry_fresh: boolean;
  scheduled_finish_min: number | null;
  operations: OpView[];
  supplier_offers: Offer[];
  procedure: null;
  now_min: number;
  state_version: number;
}

export interface Binding {
  op_id: string;
  operation_code: string | null;
  description: string | null;
  mapping_state: MappingState;
  mapping_system: string | null;
  evidence: string | null;
  component_ids: string[];
  assembly_id: string | null;
  explodable: boolean;
}

export interface HotspotItem {
  ro_id: string;
  op_id: string;
  status: RoStatus;
  mapping_state: MappingState;
  description: string | null;
  component_ids: string[];
}
export interface Hotspot {
  hotspot_id: string;
  assembly_id: string;
  assembly_label: string;
  kind: "part" | "assembly" | "subsystem";
  anchor: Vec3;
  items: HotspotItem[];
  severity: RoStatus;
  count: number;
  critical: boolean;
  explodable: boolean;
}

export interface Cost {
  lateness_usd: number;
  spill_usd: number;
  freight_usd: number;
  overtime_usd: number;
  churn_usd: number;
  late_ro_count: number;
  carried_ro_count: number;
  spilled_labour_min: number;
  late_min_total: number;
  total_usd: number;
  cash_usd: number;
}
export interface CurvePt {
  t_min: number;
  pct: number;
}

export interface DisruptionCard {
  kind: "BAY_OUTAGE" | "TECH_ABSENCE" | "PARTS_DELAY";
  target_id: string;
  title: string;
  affected_ros: string[];
  cascade_ros: string[];
  ready_at_min?: number;
  events: { event_id: string; source: string; observed_at: string }[];
}
export interface Disruptions {
  state_version: number;
  now_min: number;
  cards: DisruptionCard[];
  blast_radius: { broken_jobs: number; ros_at_risk: number; pending_jobs: number };
  broken_jobs: { op_id: string; ro_id: string; reasons: string[] }[];
  promises_at_risk: { ro_id: string; promise_min: number; priority: number }[];
  bays_impacted: string[];
  impact_series: { planned: CurvePt[]; after_disruption_no_action: CurvePt[]; recovered: CurvePt[] | null; definition: string };
  modelled_exposure: { no_action_cost: Cost; late_ros: number; carried_ros: number; late_minutes: number; label: string };
}

export interface Variant {
  variant_id: string;
  label: string;
  cost: Cost;
  late_ros: number;
  carried_ros: number;
  late_minutes: number;
}
export interface Evidence {
  run_id: string;
  planner: string;
  cpsat_status: string;
  pravex_cost: Cost;
  baseline_costs: Record<string, Cost>;
  saving_vs_advisor_usd: number | null;
  saving_vs_wait_usd: number;
  lower_bound_usd: number | null;
  optimality_gap: number | null;
  sourcing: Record<string, { offer_id: string; eta_p90_min: number; freight_usd: number }>;
  timings_ms: Record<string, number>;
  elapsed_ms: number;
  variants: Variant[];
  impact: {
    late_ros: { no_action: number; pravex: number };
    carried_ros: { no_action: number; pravex: number };
    late_minutes_today: { no_action: number; pravex: number };
    bay_hours_recovered: number;
    cost_reduction_vs_advisor_pct: number | null;
    cost_reduction_vs_wait_pct: number | null;
    label: string;
  };
  curves: { planned: CurvePt[]; after_disruption_no_action: CurvePt[]; recovered: CurvePt[] };
  ro_changes: { ro_id: string; promise_min: number; finish_no_action_min: number; finish_pravex_min: number; delta_min: number }[];
  mode?: "recover" | "protect";
  billing_basis?: BillingBasis;
  /** flat-rate pay follows completed hours, so a re-plan that moves work moves pay. */
  technician_pay?: {
    changed: { tech_id: string; hours_before: number; hours_after: number; delta_h: number }[];
    flagged: { tech_id: string; hours_before: number; hours_after: number; delta_h: number }[];
    max_loss_h: number;
    note: string;
  };
  confidence?: {
    before_label?: string;
    before: ConfidenceSummary;
    after: ConfidenceSummary;
    protect_moves?: string[];
    promises_after: PromiseRow[];
  };
}

export interface BillingBasis {
  run_id: string;
  mode: string;
  counterfactual: string;
  broken_promises_counterfactual: number;
  broken_promises_pravex: number;
  promises_protected: number;
  bay_hours_recovered: number;
  modelled_saving_usd: number;
  expected_kept_before: number | null;
  expected_kept_after: number | null;
}

export interface ConfidenceSummary {
  open_promises: number;
  planned_on_time: number;
  at_risk: number;
  already_broken: number;
  expected_kept: number;
  expected_broken: number;
}

export interface PromiseRow {
  ro_id: string;
  promise_min: number;
  planned_finish_min: number | null;
  p_on_time: number;
  p50_finish_min: number | null;
  p90_finish_min: number | null;
  planned_on_time: boolean;
  band: "LIKELY" | "AT_RISK" | "BROKEN";
  driver: string;
  priority: number;
}

export interface Confidence {
  state_version: number;
  now_min: number;
  samples: number;
  watch_threshold: number;
  promises: PromiseRow[];
  summary: ConfidenceSummary;
  model: { part_arrival: string; duration: string; label: string };
}

export interface LedgerEntry {
  seq: number;
  run_id: string;
  proposal_id: string;
  mode: string;
  counterfactual: string;
  committed_at: string | null;
  commit_audit_hash: string | null;
  basis_sha256: string;
  promises_protected: number;
  bay_hours_recovered: number;
  dealer_value: number;
  fee: number;
  verified: boolean;
  entry_hash: string;
}

export interface Ledger {
  currency: string;
  entries: LedgerEntry[];
  head_hash: string;
  totals: { entries: number; verified_entries: number; promises_protected: number; bay_hours_recovered: number; dealer_value: number; outcome_fees: number; dealer_keeps: number; dealer_keeps_share: number | null };
  verification: { audit_chain_ok: boolean; all_entries_verified: boolean; problems: string[]; checks: string[] };
  price_book: { platform_fee_per_rooftop_month: number; fee_per_promise: number; fee_per_bay_hour: number; dealer_share_min: number };
  invoice_preview: { currency: string; lines: { item: string; qty: number; unit: string; rate: number; amount: number }[]; total: number; verified: boolean; label: string };
  label: string;
}

export interface BusinessModel {
  currency: string;
  per_rooftop_year: {
    events_per_year: number;
    promises_protected_per_year: number;
    bay_hours_recovered_per_year: number;
    dealer_value: number;
    pravex_revenue: number;
    dealer_net_gain: number;
    dealer_roi_multiple: number | null;
    cost_to_serve: number;
    gross_margin_pct: number | null;
    payback_months_onboarding: number;
  };
  scale: { rooftops: number; dealer_value: number; pravex_arr: number; gross_profit: number }[];
  tiers: { tier: string; price: string; what: string }[];
  channel: string;
  label: string;
}

export interface ArenaRound {
  round: number;
  title: string;
  agent: string;
  attempt: string;
  outcome: string;
  checks_failed?: string[];
  detail: string;
  state_changed: boolean;
  http?: Record<string, number>;
}

export interface Arena {
  sandbox: string;
  source_state_version: number;
  rounds: ArenaRound[];
  audit: { ok: boolean; rows: number; first_broken_seq: number | null; by_kind: Record<string, number> };
  elapsed_ms: number;
}

export interface ImportRow {
  row: number;
  outcome: "accepted" | "quarantined" | "skipped" | "duplicate";
  ro_id: string | null;
  reason: string;
  warnings: string[];
}

export interface ImportReport {
  file_format: string;
  columns: Record<string, string>;
  counts: { accepted: number; quarantined: number; skipped: number; duplicate: number; repair_orders: number; jobs: number };
  problems: string[];
  rows: ImportRow[];
  mode: "check" | "load";
  loaded: boolean;
  state_version?: number;
}

export interface IntakeDraft {
  status: string;
  reason: string;
  part_id: string | null;
  ro_id: string | null;
  quantity: number | null;
  revised_eta_min: number | null;
  evidence: Record<string, string>;
  method: string;
  confidence: number;
  flags: string[];
  accepted: boolean;
}

export interface Action {
  action_type: string;
  ro_id: string | null;
  op_id: string | null;
  bay_id: string | null;
  tech_id: string | null;
  start_min: number | null;
  end_min: number | null;
  part_id: string | null;
  offer_id: string | null;
  incremental_cost_usd: number;
}

export interface LatestRun {
  run: { run_id: string; state_version: number; planner: string; created_at: string; evidence: Evidence } | null;
  is_current?: boolean;
  proposal?: { proposal_id: string; status: string; proposal_hash: string; actions: Action[]; expires_at: string } | null;
}

export interface Check {
  constraint_id: string;
  label: string;
  result: "PASS" | "FAIL" | "UNKNOWN" | "N/A";
  violations: { constraint_id: string; entity_ids: string[]; message: string }[];
}
export interface Assurance {
  proposal_id: string;
  status: string;
  proposal_hash: string;
  verifier_version: string | null;
  checked_snapshot_hash: string | null;
  verify_ms: number | null;
  checks: Check[];
  freshness: { read_set_entities: number; stale_entities: string[]; fresh: boolean; current_state_version: number };
  expires_at: string;
  commit_result: { status: string; new_state_version?: number; outbox_ids?: string[] } | null;
}

export interface ActivityItem {
  seq: number;
  kind: string;
  text: string;
  detail: string;
  at: string;
  row_hash: string;
}

export interface Replay {
  proposal: { proposal_id: string; status: string; proposal_hash: string };
  approvals: { actor_id: string; actor_role: string; reason: string; approved_at: string }[];
  audit: { seq: number; kind: string; at: string; row_hash: string }[];
  outbox: { outbox_id: string; action_type: string; status: string; attempts: number }[];
}

export interface ValueSummary {
  [k: string]: unknown;
}

export interface Explain {
  source: string;
  grounding?: string;
  lines: string[];
}

export interface WhatIf {
  sandbox: boolean;
  accepted: boolean;
  reason?: string;
  scenario?: { kind: string; target_id: string; delay_min: number };
  blast_radius?: { broken_jobs: number; ros_at_risk: number; pending_jobs: number };
  current_no_action?: Outcome;
  scenario_no_action?: Outcome;
  scenario_advisor_rule?: Outcome;
  scenario_pravex?: Outcome & { planner: string };
  note?: string;
}

export interface Session {
  token: string;
  tenant_id: string;
  rooftop_id: string;
  sub: string;
  role: string;
}

export interface Outcome {
  cost_usd: number;
  late_ros: number;
  carried_ros: number;
  late_minutes: number;
}

export interface QuoteOption { confidence: number; promise_min: number | null; same_day: boolean; p_on_time?: number }
export interface PromiseQuote {
  state_version: number;
  now_min: number;
  same_day: boolean;
  based_on: string;
  planned_finish_min?: number;
  p_finish_today?: number;
  options: QuoteOption[];
  recommended?: QuoteOption | null;
  existing_promises_affected?: { ro_id: string; p_before: number; p_after: number }[];
  reason?: string;
  /** true when the store's own history re-mapped the confidence levels (split-conformal calibration). */
  calibrated?: boolean;
}

export interface SisterOption { rooftop_id: string; store: string; drive_min: number; promise_min: number; back_at_home_min: number; p_on_time?: number }
export interface NetworkQuote {
  state_version: number;
  home: Partial<PromiseQuote> & { store: string };
  sisters: SisterOption[];
  not_offered: { store: string; why: string }[];
  recommendation: { where: "home" | "sister" | "tomorrow"; store: string; promise_min: number | null; back_at_home_min?: number; drive_min?: number };
}
