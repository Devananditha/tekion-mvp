export type Tab =
  | 'Overview'
  | 'Workshop'
  | 'Disruptions'
  | 'Recovery'
  | 'Promise tracker'
  | 'Verification'
  | 'Agent Arena'
  | 'History & audit'
  | 'Analytics';

export type CurrencyCode = 'USD' | 'INR';

export type ScenarioOption = {
  scenario_id: string;
  label: string;
  currency: CurrencyCode;
  description: string;
  is_synthetic: boolean;
};

export type ScenariosPayload = {
  active_scenario_id: string;
  scenarios: ScenarioOption[];
};

export type Order = {
  id: string;
  concern: string;
  priority: string;
  promise_min: number;
  status: string;
  start_min: number;
  end_min: number;
  technician_id: string;
  bay_id: string;
  physical_state: string;
  vehicle_token?: string;
  vehicle_nameplate?: string;
  required_skills?: string[];
  required_certifications?: string[];
  required_parts?: string[];
  bay_occupied_since_min?: number | null;
};

export type Operation = {
  operation_id: string;
  repair_order_id: string;
  sequence: number;
  name: string;
  start_min: number;
  end_min: number;
  duration_min: number;
  technician_id: string;
  bay_id: string;
  status: string;
  required_skills?: string[];
  required_certifications?: string[];
  required_parts?: string[];
  dependencies?: string[];
};

export type Readiness = {
  repair_order_id: string;
  readiness: string;
  reasons: string[];
  slack_min?: number | null;
  freshness?: string;
  confidence?: string;
};

export type Technician = {
  id: string;
  name: string;
  skills: string[];
  certifications: string[];
  available_from: number;
  available_to: number;
  [key: string]: unknown;
};

export type Bay = {
  id: string;
  name: string;
  bay_type?: string;
  online: boolean;
  capabilities: string[];
  lift_capacity_kg?: number;
  equipment?: string[];
  [key: string]: unknown;
};

export type PartRecord = {
  fitment?: string;
  fitment_verified?: boolean;
  quantity?: number;
  ready_at?: number;
  status?: string;
  [key: string]: unknown;
};

export type SupplierOffer = {
  supplier_id: string;
  supplier_name?: string;
  part_id?: string;
  fitment?: string;
  quantity?: number;
  stock_status?: string;
  eta_p10: number;
  eta_p50: number;
  eta_p90: number;
  eta_samples?: number[];
  freight?: number;
  freight_inr?: number;
  freight_usd?: number;
  quote_valid?: boolean;
  fresh?: boolean;
  geographically_feasible?: boolean;
  receiving_feasible?: boolean;
  [key: string]: unknown;
};

export type DisruptionEvent = {
  event_id?: string;
  id?: string;
  type?: string;
  event_type?: string;
  target?: string;
  message?: string;
  severity?: string;
  observed_at_min?: number;
  original_eta_min?: number;
  revised_eta_min?: number;
  absent_from_min?: number;
  absent_to_min?: number;
  affected_part_id?: string;
  payload?: Record<string, unknown>;
  [key: string]: unknown;
};

export type ScheduledAction = {
  ro_id?: string;
  operation_id?: string;
  bay_id?: string;
  technician_id?: string;
  start_min?: number;
  end_min?: number;
  supplier_id?: string;
  [key: string]: unknown;
};

export type LedgerSummary = Record<string, any>;

export type State = {
  scenario_id: string;
  currency?: CurrencyCode;
  state_version: number;
  snapshot_hash: string;
  identity_adapter?: string;
  repair_orders: Order[];
  operations?: Operation[];
  technicians: Technician[];
  bays: Bay[];
  parts?: Record<string, PartRecord>;
  operating_calendar?: { open_min: number; close_min: number; overtime_close_min?: number; tick_minutes?: number };
  supplier_offers: SupplierOffer[];
  readiness: Readiness[];
  evidence_label: string;
  disruptions: DisruptionEvent[];
};

export type RecommendedPlanSummary = {
  status: string;
  engine: string;
  solver_status: string;
  termination_reason?: string | null;
  fallback_reason?: string | null;
  solver_runtime_ms?: number | null;
  supplier_id?: string | null;
  supplier_name?: string | null;
  eta_p10?: number | null;
  eta_p50?: number | null;
  eta_p90?: number | null;
  freight_cost?: number;
  currency?: CurrencyCode;
  actions?: ScheduledAction[];
};

export type Metrics = {
  scenario_id: string;
  currency: string;
  currency_code?: CurrencyCode;
  original_promise_min: number;
  original_promise_tick: number;
  baseline_completion_min: number;
  baseline_completion_tick: number;
  recovered_completion_min: number;
  recovered_completion_tick: number;
  completion_earlier_min: number;
  completion_earlier_ticks: number;
  minutes_early_vs_promise: number;
  heavy_bay_blocked_before_min: number;
  heavy_bay_blocked_after_min: number;
  heavy_bay_blocked_avoided_min: number;
  hotshot_freight_usd?: number;
  baseline_gross_usd?: number;
  baseline_lateness_usd?: number;
  baseline_objective_usd?: number;
  recovered_gross_usd?: number;
  recovered_lateness_usd?: number;
  recovered_objective_usd?: number;
  objective_delta_usd?: number;
  hotshot_freight_inr?: number;
  baseline_gross_inr?: number;
  baseline_lateness_inr?: number;
  baseline_objective_inr?: number;
  recovered_gross_inr?: number;
  recovered_lateness_inr?: number;
  recovered_objective_inr?: number;
  objective_delta_inr?: number;
  active_ro_count: number;
  active_bay_count: number;
  on_time_promise_pct_before: number;
  on_time_promise_pct_after: number;
  bay_utilization_pct_before: number;
  bay_utilization_pct_after: number;
  state_version: number;
  annual_rooftop_value_inr?: number;
  annual_recovery_only_inr?: number;
  evidence: string;
  financial_model_label?: string;
  objective_components?: Record<string, unknown>[];
  ledger?: LedgerSummary;
  recommended_plan?: RecommendedPlanSummary | null;
};

export type CommitResult = {
  status: string;
  proposal_id: string;
  committed: boolean;
  state_version: number;
  outbox_status: string;
  outbox_count: number;
  outbox_action_types: string[];
  duplicate?: boolean;
  identity_adapter?: string;
  commit_audit_id?: string;
};

export type Proposal = {
  proposal_id: string;
  status: string;
  created_at?: string;
  engine?: string;
  solver_status?: string;
  termination_reason?: string;
  fallback_reason?: string | null;
  supplier_id: string | null;
  supplier_ids?: Record<string, string> | null;
  actions: ScheduledAction[];
  recovery: Record<string, any>;
  verification?: Record<string, any> | null;
  read_set: Record<string, any>;
  committed_state_version?: number;
};

export type InfeasibleDetail = {
  code?: string;
  no_recovery_reason?: string;
  engine?: string;
  solver_status?: string;
  termination_reason?: string;
  fallback_reason?: string | null;
  message?: string;
  rejected_offers?: Record<string, any>[];
  [key: string]: unknown;
};

export type ReplayTrace = {
  scenario_id?: string;
  state: State;
  events: Record<string, any>[];
  proposals: Proposal[];
  audit: Record<string, any>[];
  outbox: Record<string, any>[];
  ledger?: LedgerSummary;
  [key: string]: unknown;
};

export type ArenaResult = {
  scenario_id: string;
  barrier_used: boolean;
  initial_state_version: number;
  committed_state_version: number;
  expected?: string;
  contention?: { shared_resources?: string[]; [key: string]: unknown };
  winner?: Record<string, any>;
  loser?: Record<string, any>;
  replan?: Record<string, any>;
  steps?: Record<string, any>[];
  replay_steps?: Record<string, any>[];
  agent_a?: Record<string, any>;
  agent_b?: Record<string, any>;
  agent_b_replanned?: Record<string, any>;
  [key: string]: unknown;
};

export type IntakeConfirmResult = {
  duplicate: boolean;
  event: Record<string, any>;
  state_version?: number | null;
  extractor_mode: string;
  model_version: string;
  content_hash: string;
  [key: string]: unknown;
};

export type BlastRadiusGraph = {
  scenario_id: string;
  state_version: number;
  nodes: { id: string; kind: string; label: string; status: string; meta: Record<string, unknown> }[];
  edges: { id: string; source: string; target: string; relation: string; impact: string }[];
  summary: {
    disrupted_ro_count: number;
    blocked_operation_count: number;
    at_risk_promise_count: number;
    affected_part_count: number;
    affected_bay_count: number;
    affected_technician_count: number;
  };
};

export type BaselinePlannerResult = {
  planner_id?: string;
  label?: string;
  status?: string;
  engine?: string;
  weighted_lateness_min?: number;
  on_time_promise_pct?: number;
  heavy_bay_blocked_min?: number;
  freight_cost?: number;
  net_objective?: number;
  [key: string]: unknown;
};

export type BaselineComparison = {
  scenario_id: string;
  currency: CurrencyCode;
  snapshot_hash: string;
  planners: Record<string, BaselinePlannerResult>;
  comparison: Record<string, number | null>;
};

export type ChainVerification = {
  valid: boolean;
  checked_records: number;
  broken_at_id: number | null;
  broken_audit_id?: string | null;
  head_hash: string;
  scope: string;
  seal_mode?: string;
};

export type DisruptionTrend = {
  scenario_id: string;
  days: {
    date: string;
    label: string;
    parts_delay: number;
    tech_absence: number;
    bay_outage: number;
    blocked_ro_count: number;
    source: string;
  }[];
};

export type CustomerVehicleSummary = {
  vehicle_token: string;
  ro_id: string;
  archetype: string;
  priority: string;
  status: string;
  readiness: string;
  is_hero: boolean;
};

export type CustomerVehiclesResponse = {
  scenario_id: string;
  currency: CurrencyCode;
  state_version: number;
  read_only: boolean;
  commit_authority: boolean;
  synthetic: boolean;
  pii_present: boolean;
  vehicles: CustomerVehicleSummary[];
};

export type CustomerStage = {
  stage_id: 'checked_in' | 'in_bay' | 'parts_awaited' | 'in_progress' | 'quality_check' | 'ready';
  label: string;
  state: 'DONE' | 'CURRENT' | 'PENDING';
  detail: string;
};

export type CustomerTrackerProjection = {
  scenario_id: string;
  currency: CurrencyCode;
  state_version: number;
  read_only: boolean;
  commit_authority: boolean;
  synthetic: boolean;
  pii_present: boolean;
  vehicle_token: string;
  ro_id: string;
  archetype: string;
  concern?: string;
  stage_timeline: CustomerStage[];
  promise_card: {
    original_promise_min: number;
    unmitigated_forecast_min: number;
    current_forecast_min: number;
    eta_window: {
      p10: number;
      p50: number;
      p90: number;
      source: string;
      supplier_id: string | null;
    };
    revised_promise_status: 'ON_ORIGINAL_PROMISE' | 'PENDING_ADVISOR_APPROVAL' | 'APPROVED_SIMULATED' | 'DELAY_ALERT';
    status_label: string;
    movement_reason: string;
    simulated_only: boolean;
  };
  handover: {
    pickup_window_start_min: number;
    pickup_window_end_min: number;
    bay_id: string | null;
    readiness_summary: string;
    handover_target: {
      target_handover_min: number;
      csi_inflection_note: string;
      source_id: string;
      source_title: string;
      classification: string;
    };
  };
};

export type IntakeEvidenceSpan = {
  field: string;
  start: number;
  end: number;
  text: string;
  value: unknown;
};

export type IntakeExtractionResult = {
  status: 'EXTRACTED' | 'ABSTAINED';
  abstention_reason: string | null;
  abstention_detail: string | null;
  extractor_mode: string;
  model_version: string;
  confidence: number;
  content_hash: string;
  scenario_id: string;
  candidate_event: {
    event_type: string;
    part_id: string;
    ro_id: string | null;
    revised_eta_min: number;
    delay_minutes: number;
    quantity: number;
    source_reference: string;
    timezone: string;
    fitment_verified?: boolean;
  } | null;
  evidence_spans: IntakeEvidenceSpan[];
  validation_checks: { check: string; passed: boolean; detail: string }[];
  requires_human_confirmation: boolean;
  commit_authority: boolean;
  synthetic: boolean;
};

export type IntakeSampleMessage = {
  id: string;
  split: string;
  scenario_id: string;
  channel: string;
  raw_text: string;
  expected_status: string;
  category: string;
};

export type IntakeSamplesResponse = {
  dataset_id: string;
  synthetic: boolean;
  evidence_label: string;
  samples: IntakeSampleMessage[];
  held_out_evaluation: {
    dataset_total: number;
    held_out_total: number;
    positive_total: number;
    negative_total: number;
    extract_accuracy: number;
    abstention_rate_on_negative: number;
    held_out_accuracy: number;
    false_commits_on_poisoned: number;
  };
};

export type DecisionExplanationSentence = {
  id: string;
  label: string;
  text: string;
  field_ref: string;
  source_value: string;
};

export type DecisionExplanation = {
  scenario_id: string;
  currency: CurrencyCode;
  state_version: number;
  proposal_id: string | null;
  proposal_status: string | null;
  template_version: string;
  llm_used: boolean;
  summary: string;
  sentences: DecisionExplanationSentence[];
};

export type BenchmarkStatSummary = {
  mean: number | null;
  median: number | null;
  p90: number | null;
  min: number | null;
  max: number | null;
  n: number;
};

export type BenchmarkPlannerStats = {
  denominator_scenarios: number;
  feasible_count: number;
  infeasible_count: number;
  fallback_count: number;
  error_count: number;
  feasibility_rate_pct: number;
  infeasible_seeds: number[];
  weighted_lateness_min: BenchmarkStatSummary;
  on_time_promise_pct: BenchmarkStatSummary;
  heavy_bay_blocked_min: BenchmarkStatSummary;
  overtime_cost: BenchmarkStatSummary;
  freight_cost: BenchmarkStatSummary;
  churn_min: BenchmarkStatSummary;
  solve_time_ms: BenchmarkStatSummary;
};

export type BenchmarkReport = {
  benchmark_id: string;
  synthetic: boolean;
  currency: 'INR';
  evidence_label: string;
  generated_at: string;
  runtime_sec: number;
  seeds_per_family: number;
  total_scenarios: number;
  config_hash: string;
  generator_version: string;
  python_version: string;
  platform: string;
  ortools_version: string;
  solver_time_limit_sec: number;
  rerun_command: string;
  statistical_disclaimer: string;
  families: Record<
    string,
    {
      disruption_family: string;
      denominator_scenarios: number;
      seeds: number[];
      planners: Record<string, BenchmarkPlannerStats>;
    }
  >;
};

export type DelayShockQuantiles = {
  min: number | null;
  p10: number | null;
  p50: number | null;
  p90: number | null;
  max: number | null;
  n: number;
};

export type DatagenDistributions = {
  synthetic: boolean;
  currency: 'INR';
  evidence_label: string;
  config_hash: string;
  days_sampled?: number;
  sample_days: number;
  total_ros?: number;
  total_sample_ros: number;
  total_stalls?: number;
  realized_stall_rate_pct?: number;
  delay_shock_quantiles?: DelayShockQuantiles;
  ro_mix: {
    category: string;
    target_share_pct: number;
    observed_count: number;
    observed_share_pct: number;
    evidence_tag: string;
  }[];
  duration_buckets: { bucket: string; count: number; share_pct: number }[];
  supply_lanes: {
    lane: string;
    p50_lead_min: number;
    p90_lead_min: number;
    freight_inr: number;
    evidence_tag: string;
  }[];
  disruption_priors: {
    parts_stall_prior_pct: number;
    parts_stall_source: string;
    parts_stall_evidence_tag: string;
    tech_absence_interval_days: number;
    bay_outage_interval_days: number;
  };
};

export type CarryoverPolicySummary = {
  total_carryover_ros: number;
  peak_daily_carryover_wip: number;
  multi_day_late_promises: number;
  cumulative_blocked_bay_hours: number;
};

export type CarryoverTimelinePoint = {
  day: number;
  date: string;
  seed: number;
  disruption_family: string;
  fresh_ros: number;
  fifo_carryover: number;
  pravex_carryover: number;
  fifo_late_ros: number;
  pravex_late_ros: number;
  fifo_blocked_bay_min: number;
  pravex_blocked_bay_min: number;
};

export type CarryoverReport = {
  simulation_id: string;
  synthetic: boolean;
  currency: 'INR';
  evidence_label: string;
  generated_at: string;
  config_hash: string;
  base_seed: number;
  days_simulated: number;
  total_ros_processed: number;
  rerun_command: string;
  fifo: CarryoverPolicySummary;
  pravex_integrated: CarryoverPolicySummary;
  timeline: CarryoverTimelinePoint[];
};

export type ImpactCalculation = {
  preset_id: string;
  preset_label: string;
  currency: 'INR';
  label: string;
  synthetic: boolean;
  assumptions: {
    ro_per_year: number;
    stall_rate: number;
    stall_events_per_year: number;
    working_days_per_year: number;
    bay_hour_contribution_inr: number;
    handling_cost_per_stall_inr: number;
    recovered_hours_per_stall: number;
    paid_work_backfill_pct: number;
    enable_secondary_levers: boolean;
    bays: number;
    technicians: number;
    stall_prior_basis: string;
    evidence_tag: string;
  };
  operational_outcomes: {
    broken_promises_prevented_per_day: number;
    broken_promises_prevented_per_year: number;
    blocked_bay_hours_avoided_per_year: number;
    blocked_bay_min_avoided_per_day: number;
    weighted_late_minutes_avoided_per_year: number;
    weighted_late_minutes_avoided_per_day: number;
  };
  financial_model: {
    capacity_opportunity_value_inr: number;
    recovery_only_net_inr: number;
    tech_absence_capacity_value_inr: number;
    plus_tech_absence_net_inr: number;
    other_levers_capacity_value_inr: number;
    all_levers_gross_inr: number;
    recurring_software_cost_inr: number;
    net_modelled_opportunity_value_inr: number;
    one_time_setup_cost_inr: number;
    double_counting_check: string;
    backfill_rule: string;
  };
  reconciliation: {
    stage2_reference_summary: {
      ro_per_year: number;
      stall_rate: number;
      stall_events: number;
      recovery_only_inr: number;
      plus_tech_absence_inr: number;
      all_levers_inr: number;
      per_stall_recovery_inr: number;
    };
    what_changed_since_stage2: string;
  };
  reusable_guard_upside: string;
};
