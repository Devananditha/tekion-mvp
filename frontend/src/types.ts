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
  required_skills?: string[];
  required_certifications?: string[];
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
  state_version: number;
  snapshot_hash: string;
  repair_orders: Order[];
  technicians: any[];
  bays: any[];
  supplier_offers: any[];
  readiness: Readiness[];
  evidence_label: string;
  disruptions: any[];
};

export type Metrics = {
  scenario_id: string;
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
  hotshot_freight_usd: number;
  baseline_gross_usd: number;
  baseline_lateness_usd: number;
  baseline_objective_usd: number;
  recovered_gross_usd: number;
  recovered_lateness_usd: number;
  recovered_objective_usd: number;
  objective_delta_usd: number;
  active_ro_count: number;
  active_bay_count: number;
  on_time_promise_pct_before: number;
  on_time_promise_pct_after: number;
  bay_utilization_pct_before: number;
  bay_utilization_pct_after: number;
  state_version: number;
  annual_rooftop_value_inr: number;
  annual_recovery_only_inr: number;
  evidence: string;
  financial_model_label: string;
  ledger?: any;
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
};

export type Proposal = {
  proposal_id: string;
  status: string;
  engine?: string;
  solver_status?: string;
  termination_reason?: string;
  fallback_reason?: string | null;
  supplier_id: string;
  actions: any[];
  recovery: any;
  verification?: any;
  read_set: any;
  committed_state_version?: number;
};
