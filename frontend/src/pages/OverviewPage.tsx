import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Clock3,
  FileClock,
  Gauge,
  LockKeyhole,
  Package,
  RefreshCw,
  ShieldCheck,
  Users,
  Workflow,
  Wrench,
  Zap,
} from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import StatCard from '../components/StatCard';
import WorkshopGantt from '../components/WorkshopGantt';
import PromiseDonut from '../components/PromiseDonut';
import DisruptionTrendChart from '../components/DisruptionTrendChart';
import { CurrencyCode, DisruptionTrend, Metrics, Order, Proposal, State, Tab } from '../types';
import { formatMoney, formatSignedMoney, formatTime } from '../lib/format';

export default function OverviewPage({
  state,
  metrics,
  proposal,
  trend,
  currency,
  busy,
  onSimulateEvent,
  onRunRecovery,
  onSelectTab,
  onSelectOrder,
}: {
  state: State | null;
  metrics: Metrics | null;
  proposal: Proposal | null;
  trend: DisruptionTrend | null;
  currency: CurrencyCode;
  busy: string;
  onSimulateEvent: () => void;
  onRunRecovery: (navigateToRecovery?: boolean) => void;
  onSelectTab: (tab: Tab) => void;
  onSelectOrder: (order: Order) => void;
}) {
  const orderCount = state?.repair_orders.length ?? 0;
  const bayCount = state?.bays.length ?? 4;
  const techCount = state?.technicians.length ?? 6;
  const disruption = state?.disruptions?.[0];
  const techMap = new Map((state?.technicians || []).map((t: any) => [t.id, t]));
  const recPlan = metrics?.recommended_plan;
  const isInr = currency === 'INR';
  const critId = metrics?.ledger?.recovered?.critical_ro_id || (isInr ? 'RO-BLR-014' : 'RO-104');
  const critBay = isInr ? 'Heavy Bay B-08' : 'Heavy Bay B-04';
  const deltaAmount = isInr ? metrics?.objective_delta_inr ?? 0 : metrics?.objective_delta_usd ?? 0;
  const freightAmount = isInr ? metrics?.hotshot_freight_inr ?? 0 : metrics?.hotshot_freight_usd ?? 0;
  const previewOrders = (state?.repair_orders || []).slice(0, 6);
  const readinessRows = state?.readiness || [];
  const preBlockedCount = readinessRows.filter(
    (r) => r.readiness === 'BLOCKED' || r.readiness === 'UNKNOWN'
  ).length;
  const preAtRiskCount = readinessRows.filter((r) => r.readiness === 'AT_RISK').length;
  const preReadyCount = Math.max(0, readinessRows.length - preBlockedCount - preAtRiskCount);

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">
            {isInr ? 'METRO AUTO GROUP · ROOFTOP #01 · WHITEFIELD' : 'SYNTHETIC DEMO ROOFTOP'} · STATE v
            {state?.state_version ?? 42}
          </span>
          <h1>Operations Hub</h1>
          <p>
            Service recovery, independent C1–C7 verification &amp; promise assurance across {orderCount} repair orders.
          </p>
        </div>
        <div className="heading-actions">
          <button className="btn btn-quiet" onClick={onSimulateEvent} disabled={!!busy}>
            <Zap size={16} /> Simulate event
          </button>
          <button className="btn btn-primary" onClick={() => onRunRecovery(true)} disabled={!!busy}>
            <Workflow size={16} />
            {busy === 'recovery' ? 'Planning…' : 'Run recovery plan'}
          </button>
        </div>
      </div>

      <div className="stats-grid">
        <StatCard
          label="Active ROs"
          value={String(metrics?.active_ro_count ?? (orderCount || '—'))}
          sub={`Across ${metrics?.active_bay_count ?? bayCount} active service bays`}
          icon={<Wrench size={18} />}
          tone="blue"
        />
        <StatCard
          label={isInr ? 'On-Time Promises Protected' : 'On-Time Promise %'}
          value={metrics ? `${metrics.on_time_promise_pct_after}%` : '—'}
          sub={
            metrics
              ? isInr
                ? `Baseline ${metrics.on_time_promise_pct_before}% · Weighted late ${metrics.ledger?.baseline?.weighted_lateness_min ?? 1200} → ${metrics.ledger?.recovered?.weighted_lateness_min ?? 0} min`
                : `Baseline ${metrics.on_time_promise_pct_before}% · ${critId} ${metrics.minutes_early_vs_promise} min early`
              : 'Loading promise ledger'
          }
          icon={<Clock3 size={18} />}
          tone="amber"
        />
        <StatCard
          label={isInr ? 'Heavy-Bay Blocked Avoided' : 'Bay Utilization'}
          value={
            metrics
              ? isInr
                ? `${metrics.heavy_bay_blocked_avoided_min} min`
                : `${metrics.bay_utilization_pct_after}%`
              : '—'
          }
          sub={
            metrics
              ? isInr
                ? `${metrics.heavy_bay_blocked_before_min} → ${metrics.heavy_bay_blocked_after_min} min blocked · Util ${metrics.bay_utilization_pct_after}%`
                : `Baseline ${metrics.bay_utilization_pct_before}% · ${metrics.heavy_bay_blocked_avoided_min} min avoided`
              : 'Loading bay ledger'
          }
          icon={<Gauge size={18} />}
          tone="green"
        />
        <StatCard
          label={isInr ? 'Expedite Spend & Delta' : 'Net Objective Δ'}
          value={metrics ? (isInr ? formatMoney(freightAmount, 'INR') : formatSignedMoney(deltaAmount, 'USD')) : '—'}
          sub={
            metrics
              ? isInr
                ? `Objective Δ ${formatSignedMoney(deltaAmount, 'INR')} · ${critId} ${metrics.minutes_early_vs_promise} min early`
                : `USD ledger · ${formatMoney(freightAmount, 'USD')} freight incl.`
              : `${currency} synthetic objective`
          }
          icon={<ArrowUpRight size={18} />}
          tone="violet"
        />
      </div>

      <div className="overview-grid">
        <section className="panel schedule-panel">
          <SectionTitle eyebrow="LIVE WORKSHOP VIEW" title="Workshop schedule">
            <button className="text-button" onClick={() => onSelectTab('Workshop')}>
              Full schedule <ArrowRight size={14} />
            </button>
          </SectionTitle>
          {state && (
            <WorkshopGantt
              state={state}
              proposal={proposal}
              recommendedActions={recPlan?.actions}
              onSelectOrder={onSelectOrder}
              compact={true}
            />
          )}
          <div className="schedule-head">
            <span>REPAIR ORDER</span>
            <span>TECHNICIAN &amp; SKILLS</span>
            <span>TIME &amp; PROMISE</span>
            <span>STATUS</span>
          </div>
          {previewOrders.map((o) => {
            const tech: any = techMap.get(o.technician_id);
            return (
              <div className="schedule-row" key={o.id}>
                <div className="ro-cell">
                  <span className={`priority-dot ${o.priority.toLowerCase()}`} />
                  <div>
                    <b>{o.id}</b>
                    <small>{o.concern}</small>
                  </div>
                </div>
                <div className="assignee">
                  <span className="mini-avatar">{o.technician_id.slice(-2)}</span>
                  <div>
                    <b>{tech ? tech.name : o.technician_id}</b>
                    <small className="table-sub">
                      {(tech?.skills || o.required_skills || []).join(' · ')}
                    </small>
                  </div>
                </div>
                <div className="time-cell">
                  <div>
                    {formatTime(o.start_min)} – {formatTime(o.end_min)}
                  </div>
                  <small className="table-sub">Promise {formatTime(o.promise_min)}</small>
                </div>
                <div>
                  <span
                    className={`status-pill ${
                      o.status === 'WAITING_PARTS'
                        ? 'warning'
                        : o.status === 'IN_PROGRESS'
                          ? 'info'
                          : 'neutral'
                    }`}
                  >
                    {o.status.replace('_', ' ')}
                  </span>
                </div>
              </div>
            );
          })}
          <div className="panel-foot">
            <span>
              Showing {previewOrders.length} of {orderCount} synthetic repair orders across {bayCount} bays and{' '}
              {techCount} technicians
            </span>
            <button className="text-button" onClick={() => onSelectTab('Workshop')}>
              View workshop <ArrowRight size={14} />
            </button>
          </div>
        </section>

        <section className="panel disruption-panel">
          <SectionTitle eyebrow="NEEDS ATTENTION" title="Active disruption">
            <button className="text-button" onClick={() => onSelectTab('Disruptions')}>
              Blast radius <ArrowRight size={14} />
            </button>
          </SectionTitle>
          <div className="disruption-card">
            <div className="disruption-top">
              <span className="critical-label">
                <span /> CRITICAL
              </span>
              <span className="event-id">{disruption?.event_id || 'EVT-SOLENOID-DELAY'}</span>
            </div>
            <div className="disruption-title">
              <div className="part-icon">
                <Package size={21} />
              </div>
              <div>
                <h3>Solenoid delivery delayed</h3>
                <p>
                  {disruption?.target || critId} · {critBay}
                </p>
              </div>
            </div>
            <div className="delay-track">
              <div>
                <small>ORIGINAL ETA</small>
                <b>{disruption?.original_eta_min != null ? formatTime(disruption.original_eta_min) : '1:30 PM'}</b>
              </div>
              <ArrowRight size={15} />
              <div>
                <small>REVISED ETA</small>
                <b className="text-danger">
                  {disruption?.revised_eta_min != null ? formatTime(disruption.revised_eta_min) : '4:30 PM'}
                </b>
              </div>
            </div>
            <div className="impact-list">
              <div>
                <span>Customer promise</span>
                <b>{metrics ? formatTime(metrics.original_promise_min) : '4:00 PM'}</b>
              </div>
              <div>
                <span>Unmitigated completion</span>
                <b className="text-danger">
                  {metrics
                    ? `${formatTime(metrics.baseline_completion_min)} (Tick ${metrics.baseline_completion_tick})`
                    : '6:30 PM'}
                </b>
              </div>
              <div>
                <span>Heavy bay blocked</span>
                <b>
                  {metrics
                    ? `${metrics.heavy_bay_blocked_before_min} min → ${metrics.heavy_bay_blocked_after_min} min`
                    : '195 min'}
                </b>
              </div>
            </div>

            {recPlan && (
              <div className="recommended-box">
                <div className="recommended-head">
                  <b>Recommended Recovery Plan</b>
                  <span className="status-pill success">
                    {recPlan.engine} · {recPlan.solver_status}
                  </span>
                </div>
                <div className="recommended-rows">
                  <div>
                    <span>Supplier Option</span>
                    <b>{recPlan.supplier_name || 'Schedule Re-allocation'}</b>
                  </div>
                  <div>
                    <span>Freight Spend</span>
                    <b>{formatMoney(recPlan.freight_cost || 0, currency)}</b>
                  </div>
                  <div>
                    <span>Parts Ready (P50)</span>
                    <b>{recPlan.eta_p50 ? formatTime(recPlan.eta_p50) : 'In stock'}</b>
                  </div>
                  <div>
                    <span>Expected Completion</span>
                    <b className="text-green">
                      {metrics ? formatTime(metrics.recovered_completion_min) : '—'}
                    </b>
                  </div>
                </div>
              </div>
            )}

            <div className="disruption-actions">
              <button className="btn btn-primary" onClick={() => onRunRecovery(true)} disabled={!!busy}>
                <Zap size={15} /> Apply Plan &amp; Verify
              </button>
              <button className="btn btn-quiet" onClick={() => onSelectTab('Recovery')} disabled={!!busy}>
                View Alternatives
              </button>
            </div>
          </div>
          <div className="disruption-note">
            <ShieldCheck size={15} />
            <span>PRAVEX verifies C1–C7 across the full shop before recommending a schedule change.</span>
          </div>
        </section>
      </div>

      <div className="bottom-grid-3">
        <section className="panel">
          <SectionTitle eyebrow="PROMISE PERFORMANCE" title="Promise protection" />
          <p className="donut-context-sub">
            Pre-recovery readiness: {preReadyCount} ready · {preAtRiskCount} at-risk · {preBlockedCount} blocked
          </p>
          <PromiseDonut readiness={state?.readiness || []} />
        </section>

        <section className="panel">
          <SectionTitle eyebrow="LAST 7 DAYS (DATAGEN)" title="Disruption trend" />
          <DisruptionTrendChart trend={trend} />
        </section>

        <section className="panel kernel-panel">
          <SectionTitle eyebrow="RECENT EVENTS & KERNEL" title="Recent events">
            <button className="text-button" onClick={() => onSelectTab('Verification')}>
              View assurance controls <ArrowRight size={14} />
            </button>
          </SectionTitle>
          <div className="recent-events">
            {(state?.disruptions || []).map((d: any) => (
              <div className="recent-event-row" key={d.event_id}>
                <div>
                  <b>{d.event_id}</b>
                  <small>
                    {d.type} · {d.target}
                  </small>
                </div>
                <span className="status-pill warning">ACTIVE</span>
              </div>
            ))}
          </div>
          <div className="kernel-flow">
            {['ADMIT', 'VERIFY', 'AUTHORISE', 'REVALIDATE', 'COMMIT', 'REPLAY'].map((s, i) => (
              <div className="kernel-step" key={s}>
                <span className={i < 2 ? 'done' : ''}>
                  {i < 2 ? (
                    <Check size={12} />
                  ) : i === 2 ? (
                    <Users size={12} />
                  ) : i === 3 ? (
                    <RefreshCw size={12} />
                  ) : i === 4 ? (
                    <LockKeyhole size={12} />
                  ) : (
                    <FileClock size={12} />
                  )}
                </span>
                <small>{s}</small>
                {i < 5 && <i />}
              </div>
            ))}
          </div>
        </section>
      </div>
    </>
  );
}
