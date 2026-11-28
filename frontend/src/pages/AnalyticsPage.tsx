import { useState } from 'react';
import {
  ArrowUpRight,
  BarChart3,
  Calculator,
  Clock3,
  Database,
  Gauge,
  ShieldCheck,
  Truck,
} from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import StatCard from '../components/StatCard';
import { formatMoney, formatSignedMoney } from '../lib/format';
import {
  BenchmarkPlannerStats,
  BenchmarkReport,
  CurrencyCode,
  DatagenDistributions,
  ImpactCalculation,
  Metrics,
} from '../types';

type W7SubTab = 'benchmark' | 'impact' | 'distributions';

function fmtMetricTriple(stat?: { mean: number | null; median: number | null; p90: number | null; n: number }) {
  if (!stat || !stat.n) return '— (n=0)';
  return `${stat.mean} / ${stat.median} / ${stat.p90}`;
}

function formatLaneName(lane: string): string {
  const map: Record<string, string> = {
    OEM_REGIONAL_DEPOT: 'OEM Regional Depot',
    CENTRAL_DEPOT: 'Central Depot',
    LOCAL_MARKET: 'Local Market',
    HOTSHOT_COURIER: 'Hotshot Courier',
  };
  return map[lane] || lane.replace(/_/g, ' ');
}

function formatLeadDuration(minutes: number): string {
  if (minutes >= 120) {
    const hours = minutes / 60;
    return Number.isInteger(hours) ? `${hours}h` : `${hours.toFixed(1)}h`;
  }
  return `${minutes.toLocaleString('en-IN')}m`;
}

export default function AnalyticsPage({
  metrics,
  currency,
  analyticsMode,
  onChangeMode,
  benchmarkReport,
  benchmarkError,
  onRetryBenchmark,
  distributions,
  impactData,
  impactReference,
  onRecalculateImpact,
}: {
  metrics: Metrics | null;
  currency: CurrencyCode;
  analyticsMode: CurrencyCode;
  onChangeMode: (mode: CurrencyCode) => void;
  benchmarkReport: BenchmarkReport | null;
  benchmarkError?: string;
  onRetryBenchmark?: () => void;
  distributions: DatagenDistributions | null;
  impactData: ImpactCalculation | null;
  impactReference: ImpactCalculation | null;
  onRecalculateImpact: (payload: Record<string, unknown>) => void;
}) {
  const isActiveInr = currency === 'INR';
  const [subTab, setSubTab] = useState<W7SubTab>('benchmark');
  const [selectedFamily, setSelectedFamily] = useState<'PARTS_DELAY' | 'TECH_ABSENCE' | 'BAY_OUTAGE'>('PARTS_DELAY');

  // Interactive calculator controls (always India / INR)
  const [preset, setPreset] = useState<'w1_base' | 'w1_low' | 'w1_high' | 'stage2_reference'>('w1_base');
  const [roPerYear, setRoPerYear] = useState(12000);
  const [stallPct, setStallPct] = useState(3.5);
  const [backfillPct, setBackfillPct] = useState(50);
  const [recurringCost, setRecurringCost] = useState(0);
  const [setupCost, setSetupCost] = useState(0);

  const applyPreset = (p: 'w1_base' | 'w1_low' | 'w1_high' | 'stage2_reference') => {
    setPreset(p);
    if (p === 'w1_base') {
      setRoPerYear(12000);
      setStallPct(3.5);
      setBackfillPct(50);
    } else if (p === 'w1_low') {
      setRoPerYear(8000);
      setStallPct(2.0);
      setBackfillPct(25);
    } else if (p === 'w1_high') {
      setRoPerYear(15000);
      setStallPct(6.0);
      setBackfillPct(85);
    } else {
      setRoPerYear(15000);
      setStallPct(5.0);
      setBackfillPct(100);
    }
    setRecurringCost(0);
    setSetupCost(0);
    onRecalculateImpact({ preset: p });
  };

  const triggerCustomCalc = (overrides: Partial<{
    ro_per_year: number;
    stall_rate: number;
    paid_work_backfill_pct: number;
    recurring_software_cost_inr: number;
    one_time_setup_cost_inr: number;
  }> = {}) => {
    onRecalculateImpact({
      preset,
      ro_per_year: overrides.ro_per_year ?? roPerYear,
      stall_rate: overrides.stall_rate ?? stallPct / 100.0,
      paid_work_backfill_pct: overrides.paid_work_backfill_pct ?? backfillPct,
      recurring_software_cost_inr: overrides.recurring_software_cost_inr ?? recurringCost,
      one_time_setup_cost_inr: overrides.one_time_setup_cost_inr ?? setupCost,
    });
  };

  // Preserve strict USD single-currency isolation when viewing S-MATH-01 USD Scenario Ledger
  if (!isActiveInr && analyticsMode === 'USD') {
    return (
      <>
        <div className="page-heading">
          <div>
            <span className="eyebrow">DECISION LEDGER · SYNTHETIC (USD VIEW)</span>
            <h1>Operational analytics</h1>
            <p>All metrics below reconcile strictly to the synthetic S-MATH-01 USD decision ledger.</p>
          </div>
          <div className="heading-actions">
            <button className="btn btn-primary" onClick={() => onChangeMode('USD')}>
              USD Scenario Ledger
            </button>
            <button className="btn btn-quiet" onClick={() => onChangeMode('INR')}>
              INR Benchmark &amp; Impact (Separate)
            </button>
          </div>
        </div>

        <div className="stats-grid">
          <StatCard
            label="Recovered bay time"
            value={metrics ? `${metrics.heavy_bay_blocked_avoided_min} min` : '—'}
            sub={
              metrics
                ? `${metrics.heavy_bay_blocked_before_min} → ${metrics.heavy_bay_blocked_after_min} min blocked`
                : 'Heavy-bay blocked time avoided'
            }
            icon={<Gauge size={18} />}
            tone="green"
          />
          <StatCard
            label="Completion vs promise"
            value={metrics ? `${metrics.minutes_early_vs_promise} min early` : '—'}
            sub={
              metrics
                ? `Tick ${metrics.baseline_completion_tick} → Tick ${metrics.recovered_completion_tick}`
                : 'RO-104 recovered completion'
            }
            icon={<Clock3 size={18} />}
            tone="blue"
          />
          <StatCard
            label="Supplier freight"
            value={metrics ? formatMoney(metrics.hotshot_freight_usd ?? 0, 'USD') : '—'}
            sub="Regional hotshot option"
            icon={<Truck size={18} />}
            tone="amber"
          />
          <StatCard
            label="Net objective delta"
            value={metrics ? formatSignedMoney(metrics.objective_delta_usd ?? 0, 'USD') : '—'}
            sub="USD synthetic objective only"
            icon={<ArrowUpRight size={18} />}
            tone="violet"
          />
        </div>

        <section className="panel">
          <SectionTitle eyebrow="RECONCILED SCENARIO ARITHMETIC (USD)" title="Single-currency decision ledger" />
          <div className="ledger-row">
            <span>
              Unmitigated baseline ({formatMoney(metrics?.baseline_gross_usd ?? 0, 'USD')} gross −{' '}
              {formatMoney(metrics?.baseline_lateness_usd ?? 0, 'USD')} lateness)
            </span>
            <b>{formatMoney(metrics?.baseline_objective_usd ?? 0, 'USD')}</b>
          </div>
          <div className="ledger-row">
            <span>
              Recovered schedule ({formatMoney(metrics?.recovered_gross_usd ?? 0, 'USD')} gross −{' '}
              {formatMoney(metrics?.recovered_lateness_usd ?? 0, 'USD')} lateness −{' '}
              {formatMoney(metrics?.hotshot_freight_usd ?? 0, 'USD')} freight)
            </span>
            <b>{formatMoney(metrics?.recovered_objective_usd ?? 0, 'USD')}</b>
          </div>
          <div className="ledger-row total">
            <span>Net synthetic objective delta</span>
            <b>{formatSignedMoney(metrics?.objective_delta_usd ?? 0, 'USD')}</b>
          </div>
          <p className="fine-print">
            {metrics?.evidence || 'SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE'}. Single scenario currency: USD. Not
            dealer profit, revenue or ROI.
          </p>
        </section>
      </>
    );
  }

  const activeFamilyData = benchmarkReport?.families?.[selectedFamily];
  const ops = impactData?.operational_outcomes;
  const fm = impactData?.financial_model;
  const s2Ref = impactReference?.financial_model || {
    recovery_only_net_inr: 296000,
    plus_tech_absence_net_inr: 391000,
    all_levers_gross_inr: 624000,
  };

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">W7 BENCHMARK, IMPACT &amp; DISTRIBUTIONS · INR VIEW</span>
          <h1>Operational analytics &amp; 90-seed benchmark</h1>
          <p>
            {isActiveInr
              ? `Scenario ${metrics?.scenario_id || 'BLR-HERO-01'} INR ledger paired with the 90-seed synthetic benchmark and reconciled impact calculator.`
              : 'Separate INR synthetic benchmark & planning calculator (isolated cleanly from S-MATH-01 USD ledger).'}
          </p>
        </div>
        <div className="heading-actions">
          {!isActiveInr && (
            <button className="btn btn-quiet" onClick={() => onChangeMode('USD')}>
              Back to USD Scenario Ledger
            </button>
          )}
        </div>
      </div>

      {isActiveInr && (
        <div className="stats-grid">
          <StatCard
            label="Recovered bay time"
            value={metrics ? `${metrics.heavy_bay_blocked_avoided_min} min` : '—'}
            sub={
              metrics
                ? `${metrics.heavy_bay_blocked_before_min} → ${metrics.heavy_bay_blocked_after_min} min blocked`
                : 'Heavy-bay blocked time avoided'
            }
            icon={<Gauge size={18} />}
            tone="green"
          />
          <StatCard
            label="Completion vs promise"
            value={metrics ? `${metrics.minutes_early_vs_promise} min early` : '—'}
            sub={
              metrics
                ? `Tick ${metrics.baseline_completion_tick} → Tick ${metrics.recovered_completion_tick}`
                : 'RO-BLR-014 recovered completion'
            }
            icon={<Clock3 size={18} />}
            tone="blue"
          />
          <StatCard
            label="Supplier expedite spend"
            value={metrics ? formatMoney(metrics.hotshot_freight_inr ?? 0, 'INR') : '—'}
            sub="Whitefield local hotshot option"
            icon={<Truck size={18} />}
            tone="amber"
          />
          <StatCard
            label="Net objective delta"
            value={metrics ? formatSignedMoney(metrics.objective_delta_inr ?? 0, 'INR') : '—'}
            sub="INR synthetic objective only"
            icon={<ArrowUpRight size={18} />}
            tone="violet"
          />
        </div>
      )}

      <div className="w7-subtabs" role="tablist" aria-label="Analytics W7 views">
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'benchmark'}
          className={`btn ${subTab === 'benchmark' ? 'btn-primary' : 'btn-quiet'}`}
          onClick={() => setSubTab('benchmark')}
        >
          <BarChart3 size={15} /> Benchmark (90 Paired Seeds)
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'impact'}
          className={`btn ${subTab === 'impact' ? 'btn-primary' : 'btn-quiet'}`}
          onClick={() => setSubTab('impact')}
        >
          <Calculator size={15} /> Impact &amp; Reconciliation
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === 'distributions'}
          className={`btn ${subTab === 'distributions' ? 'btn-primary' : 'btn-quiet'}`}
          onClick={() => setSubTab('distributions')}
        >
          <Database size={15} /> Data Distributions &amp; Provenance
        </button>
      </div>

      {subTab === 'benchmark' && (
        <section className="panel" data-testid="w7-benchmark-view">
          <SectionTitle
            eyebrow={`PAIRED 4-PLANNER SUITE · ${benchmarkReport?.total_scenarios ?? 90} SCENARIOS (${benchmarkReport?.seeds_per_family ?? 30} SEEDS/FAMILY)`}
            title="Synthetic benchmark across disruption families"
          >
            <span className="status-pill info">INR · C1–C7 IDENTICAL CONSTRAINTS</span>
          </SectionTitle>

          {benchmarkReport ? (
            <>
              <div className="w7-provenance-grid">
                <div>
                  <small>CONFIG HASH</small>
                  <code className="mono">{benchmarkReport.config_hash.slice(0, 14)}</code>
                </div>
                <div>
                  <small>OR-TOOLS / PYTHON</small>
                  <b>
                    {benchmarkReport.ortools_version} / Py {benchmarkReport.python_version}
                  </b>
                </div>
                <div>
                  <small>SOLVER TIME LIMIT</small>
                  <b>
                    {benchmarkReport.solver_time_limit_sec}s (run in {benchmarkReport.runtime_sec}s)
                  </b>
                </div>
                <div>
                  <small>EXACT RERUN COMMAND</small>
                  <code>{benchmarkReport.rerun_command}</code>
                </div>
              </div>

              <div className="w7-family-pills">
                {(['PARTS_DELAY', 'TECH_ABSENCE', 'BAY_OUTAGE'] as const).map((fam) => (
                  <button
                    key={fam}
                    type="button"
                    className={`btn btn-compact ${selectedFamily === fam ? 'btn-primary' : 'btn-quiet'}`}
                    onClick={() => setSelectedFamily(fam)}
                  >
                    {fam} (n={benchmarkReport.families[fam]?.denominator_scenarios ?? 30})
                  </button>
                ))}
              </div>

              {activeFamilyData && (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Planner</th>
                        <th>Feasible / Denom</th>
                        <th>Infeasible</th>
                        <th>Fallback</th>
                        <th>Errors</th>
                        <th>Weighted Late Min (Mean / Med / P90)</th>
                        <th>On-Time % (Mean / Med / P90)</th>
                        <th>Blocked Bay Min (Mean / Med / P90)</th>
                        <th>Freight INR (Mean / Med / P90)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(['FIFO', 'EDD', 'CP_SAT_NO_SOURCING', 'PRAVEX_INTEGRATED'] as const).map((pname) => {
                        const st: BenchmarkPlannerStats | undefined = activeFamilyData.planners[pname];
                        if (!st) return null;
                        return (
                          <tr key={pname} className={pname === 'PRAVEX_INTEGRATED' ? 'highlight-row' : ''}>
                            <td>
                              <b>{pname}</b>
                            </td>
                            <td>
                              {st.feasible_count}/{st.denominator_scenarios} ({st.feasibility_rate_pct}%)
                            </td>
                            <td>{st.infeasible_count}</td>
                            <td>{st.fallback_count}</td>
                            <td>{st.error_count}</td>
                            <td>{fmtMetricTriple(st.weighted_lateness_min)}</td>
                            <td>{fmtMetricTriple(st.on_time_promise_pct)}</td>
                            <td>{fmtMetricTriple(st.heavy_bay_blocked_min)}</td>
                            <td>{fmtMetricTriple(st.freight_cost)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              <p className="fine-print">
                <strong>Denominator note:</strong> Weighted Late Min and On-Time % statistics are computed over each
                planner&apos;s feasible denominator. On <code>PARTS_DELAY</code>, <code>PRAVEX_INTEGRATED</code> rescues
                11 additional tight-ETA days (<code>25/30</code>) where baselines fail as infeasible (
                <code>14/30</code>).
              </p>
              <p className="fine-print">
                <b>Seeds ({selectedFamily}):</b> {activeFamilyData?.seeds[0]}..
                {activeFamilyData?.seeds[activeFamilyData.seeds.length - 1]}. {benchmarkReport.statistical_disclaimer}
              </p>
            </>
          ) : benchmarkError ? (
            <div className="empty-state">
              <p>{benchmarkError}</p>
              {onRetryBenchmark && (
                <button type="button" className="btn btn-quiet" onClick={onRetryBenchmark}>
                  Retry benchmark load
                </button>
              )}
            </div>
          ) : (
            <p className="fine-print">Loading persisted 90-seed benchmark report…</p>
          )}
        </section>
      )}

      {subTab === 'impact' && (
        <div className="w7-impact-stack" data-testid="w7-impact-view">
          <div className="stats-grid">
            <StatCard
              label="Broken promises prevented / day"
              value={ops ? `${ops.broken_promises_prevented_per_day}` : '—'}
              sub={ops ? `${ops.broken_promises_prevented_per_year} protected / yr (primary outcome)` : ''}
              icon={<ShieldCheck size={18} />}
              tone="green"
            />
            <StatCard
              label="Weighted late min avoided / day"
              value={ops ? `${ops.weighted_late_minutes_avoided_per_day} min` : '—'}
              sub={ops ? `${ops.weighted_late_minutes_avoided_per_year.toLocaleString('en-IN')} min / yr` : ''}
              icon={<Clock3 size={18} />}
              tone="blue"
            />
            <StatCard
              label="Blocked bay time avoided / yr"
              value={ops ? `${ops.blocked_bay_hours_avoided_per_year} hrs` : '—'}
              sub={ops ? `${ops.blocked_bay_min_avoided_per_day} min / working day` : ''}
              icon={<Gauge size={18} />}
              tone="amber"
            />
            <StatCard
              label="Net modelled opportunity (INR)"
              value={fm ? `₹${fm.net_modelled_opportunity_value_inr.toLocaleString('en-IN')}` : '—'}
              sub={impactData?.label || 'Modelled opportunity value (unvalidated)'}
              icon={<Calculator size={18} />}
              tone="violet"
            />
          </div>

          <section className="panel">
            <SectionTitle
              eyebrow="MODELLED OPPORTUNITY VALUE (UNVALIDATED) · ZERO DOUBLE-COUNTING"
              title="Interactive rooftop impact & paid-backfill calculator"
            >
              <span className="status-pill neutral">{fm?.double_counting_check || 'ONE_LEVER_PER_RECOVERED_HOUR'}</span>
            </SectionTitle>

            <div className="w7-family-pills">
              {(
                [
                  ['w1_base', 'W1 Base (12k ROs · 3.5% US prior)'],
                  ['w1_low', 'W1 Low (8k ROs · 2%)'],
                  ['w1_high', 'W1 High (15k ROs · 6%)'],
                  ['stage2_reference', 'Stage 2 Reference (15k ROs · 5%)'],
                ] as const
              ).map(([pid, plabel]) => (
                <button
                  key={pid}
                  type="button"
                  className={`btn btn-compact ${preset === pid ? 'btn-primary' : 'btn-quiet'}`}
                  onClick={() => applyPreset(pid)}
                >
                  {plabel}
                </button>
              ))}
            </div>

            <div className="w7-sliders-grid">
              <label>
                <span>ROs / year ({roPerYear.toLocaleString('en-IN')})</span>
                <input
                  type="range"
                  aria-label="Annual repair orders"
                  min={6000}
                  max={18000}
                  step={500}
                  value={roPerYear}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setRoPerYear(v);
                    triggerCustomCalc({ ro_per_year: v });
                  }}
                />
              </label>
              <label>
                <span>Stall rate prior ({stallPct.toFixed(1)}%)</span>
                <input
                  type="range"
                  aria-label="Parts stall rate percent"
                  min={1.0}
                  max={8.0}
                  step={0.5}
                  value={stallPct}
                  onChange={(e) => {
                    const v = Number(e.target.value);
                    setStallPct(v);
                    triggerCustomCalc({ stall_rate: v / 100.0 });
                  }}
                />
              </label>
              <label>
                <span>Paid-work backfill ({backfillPct}%)</span>
                <input
                  type="number"
                  aria-label="Paid-work backfill percentage"
                  min={0}
                  max={100}
                  step={5}
                  value={backfillPct}
                  onChange={(e) => {
                    const v = Math.max(0, Math.min(100, Number(e.target.value || 0)));
                    setBackfillPct(v);
                    triggerCustomCalc({ paid_work_backfill_pct: v });
                  }}
                />
              </label>
              <label>
                <span>Recurring software cost (INR/yr)</span>
                <input
                  type="number"
                  aria-label="Recurring software cost INR"
                  min={0}
                  step={10000}
                  value={recurringCost}
                  onChange={(e) => {
                    const v = Math.max(0, Number(e.target.value || 0));
                    setRecurringCost(v);
                    triggerCustomCalc({ recurring_software_cost_inr: v });
                  }}
                />
              </label>
              <label>
                <span>One-time setup cost (INR, separate)</span>
                <input
                  type="number"
                  aria-label="One-time setup cost INR"
                  min={0}
                  step={10000}
                  value={setupCost}
                  onChange={(e) => {
                    const v = Math.max(0, Number(e.target.value || 0));
                    setSetupCost(v);
                    triggerCustomCalc({ one_time_setup_cost_inr: v });
                  }}
                />
              </label>
            </div>

            {fm && (
              <div className="w7-ledger-grid">
                <div>
                  <div className="ledger-row">
                    <span>Gross bay capacity opportunity (0 if backfill = 0%)</span>
                    <b data-testid="impact-capacity-value">
                      ₹{fm.capacity_opportunity_value_inr.toLocaleString('en-IN')}
                    </b>
                  </div>
                  <div className="ledger-row">
                    <span>Recovery-only net (after handling cost)</span>
                    <b>₹{fm.recovery_only_net_inr.toLocaleString('en-IN')}</b>
                  </div>
                  <div className="ledger-row">
                    <span>Plus technician absence recovery (non-overlapping)</span>
                    <b>₹{fm.plus_tech_absence_net_inr.toLocaleString('en-IN')}</b>
                  </div>
                  <div className="ledger-row">
                    <span>All modelled levers (gross)</span>
                    <b>₹{fm.all_levers_gross_inr.toLocaleString('en-IN')}</b>
                  </div>
                  <div className="ledger-row">
                    <span>Minus recurring software/operating cost</span>
                    <b>−₹{fm.recurring_software_cost_inr.toLocaleString('en-IN')}</b>
                  </div>
                  <div className="ledger-row total">
                    <span>Net modelled opportunity value (unvalidated)</span>
                    <b data-testid="impact-net-value">
                      ₹{fm.net_modelled_opportunity_value_inr.toLocaleString('en-IN')}
                    </b>
                  </div>
                  <div className="ledger-row">
                    <span>One-time setup cost (reported separately, never blended)</span>
                    <b>₹{fm.one_time_setup_cost_inr.toLocaleString('en-IN')}</b>
                  </div>
                </div>

                <div className="w7-reconcile-card">
                  <h4>What changed since Stage 2 &amp; why</h4>
                  <p>{impactData?.reconciliation.what_changed_since_stage2}</p>
                  <div className="w7-reconcile-compare">
                    <div>
                      <small>Stage 2 Reference (15k ROs · 5% · 100% backfill)</small>
                      <b>
                        ₹{s2Ref.recovery_only_net_inr.toLocaleString('en-IN')} / ₹
                        {s2Ref.plus_tech_absence_net_inr.toLocaleString('en-IN')} / ₹
                        {s2Ref.all_levers_gross_inr.toLocaleString('en-IN')}
                      </b>
                    </div>
                    <div>
                      <small>Reusable Promise Kernel guard</small>
                      <span>{impactData?.reusable_guard_upside}</span>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {subTab === 'distributions' && (
        <section className="panel" data-testid="w7-distributions-view">
          <SectionTitle
            eyebrow={`GENERATOR CALIBRATION · ${distributions?.sample_days ?? 10} SYNTHETIC DAYS (${distributions?.total_sample_ros ?? 0} ROs)`}
            title="Bengaluru rooftop distributions & evidence tags"
          >
            <span className="status-pill neutral">
              {distributions?.disruption_priors.parts_stall_evidence_tag || 'DERIVED'} ·{' '}
              {distributions?.disruption_priors.parts_stall_prior_pct ?? 3.5}% US Stall Prior
            </span>
          </SectionTitle>

          {distributions ? (
            <div className="w7-dist-grid">
              <div className="w7-dist-card">
                <h4>RO Mix (Target vs Empirical Sample %)</h4>
                {distributions.ro_mix.map((row) => (
                  <div className="w7-bar-row" key={row.category}>
                    <div className="w7-bar-labels">
                      <span className="w7-bar-title">{row.category.replace(/_/g, ' ')}</span>
                      <b>{row.observed_share_pct}%</b>
                    </div>
                    <div className="w7-bar-meta">
                      <small>Target {row.target_share_pct}%</small>
                      <span className="status-pill neutral">{row.evidence_tag}</span>
                    </div>
                    <div className="w7-bar-track">
                      <div className="w7-bar-fill" style={{ width: `${Math.min(100, row.observed_share_pct)}%` }} />
                    </div>
                  </div>
                ))}
              </div>

              <div className="w7-dist-card">
                <h4>RO Duration Distribution &amp; Supply Lanes (INR)</h4>
                {distributions.duration_buckets.map((b) => (
                  <div className="w7-bar-row" key={b.bucket}>
                    <div className="w7-bar-labels">
                      <span className="w7-bar-title">{b.bucket}</span>
                      <b>
                        {b.count} ROs ({b.share_pct}%)
                      </b>
                    </div>
                    <div className="w7-bar-track">
                      <div className="w7-bar-fill alt" style={{ width: `${Math.min(100, b.share_pct)}%` }} />
                    </div>
                  </div>
                ))}

                <h4 className="w7-lane-heading">Supply Lane Lead Times &amp; Freight (ASSUMPTION)</h4>
                <div className="table-wrap table-compact">
                  <table>
                    <thead>
                      <tr>
                        <th>Lane</th>
                        <th>P50 Lead</th>
                        <th>P90 Lead</th>
                        <th>Freight (INR)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {distributions.supply_lanes.map((lane) => (
                        <tr key={lane.lane}>
                          <td>
                            <b>{formatLaneName(lane.lane)}</b>
                            <small className="table-sub">{lane.lane}</small>
                          </td>
                          <td title={`${lane.p50_lead_min.toLocaleString('en-IN')} min`}>
                            {formatLeadDuration(lane.p50_lead_min)}
                          </td>
                          <td title={`${lane.p90_lead_min.toLocaleString('en-IN')} min`}>
                            {formatLeadDuration(lane.p90_lead_min)}
                          </td>
                          <td>₹{lane.freight_inr.toLocaleString('en-IN')}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          ) : (
            <p className="fine-print">Loading generator distribution telemetry…</p>
          )}
        </section>
      )}
    </>
  );
}
