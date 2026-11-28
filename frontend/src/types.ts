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

export type State = {
  scenario_id: string;
  currency?: CurrencyCode;
  state_version: number;
  snapshot_hash: string;
  identity_adapter?: string;
  repair_orders: Order[];
  operations?: Operation[];
  technicians: any[];
  bays: any[];
  parts?: Record<string, any>;
  operating_calendar?: { open_min: number; close_min: number; overtime_close_min?: number; tick_minutes?: number };
  supplier_offers: any[];
  readiness: Readiness[];
  evidence_label: string;
  disruptions: any[];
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
  actions?: any[];
};

export type Metrics = {
  scenario_id: string;
  currency: string;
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
  objective_components?: any[];
  ledger?: any;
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
  engine?: string;
  solver_status?: string;
  termination_reason?: string;
  fallback_reason?: string | null;
  supplier_id: string | null;
  actions: any[];
  recovery: any;
  verification?: any;
  read_set: any;
  committed_state_version?: number;
};

export type BlastRadiusGraph = {
  scenario_id: string;
  state_version: number;
  nodes: { id: string; kind: string; label: string; status: string; meta: Record<string, any> }[];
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

export type BaselineComparison = {
  scenario_id: string;
  currency: CurrencyCode;
  snapshot_hash: string;
  planners: Record<string, any>;
  comparison: Record<string, number | null>;
};

export type ChainVerification = {
  valid: boolean;
  checked_records: number;
  broken_at_id: number | null;
  broken_audit_id?: string | null;
  head_hash: string;
  scope: string;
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
