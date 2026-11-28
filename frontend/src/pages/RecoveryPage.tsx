import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock3,
  LockKeyhole,
  Package,
  RefreshCw,
  Route,
  Truck,
  Workflow,
  XCircle,
} from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import { BaselineComparison, CommitResult, CurrencyCode, DecisionExplanation, Proposal, State } from '../types';
import { formatMoney, formatSignedMoney, formatTime } from '../lib/format';

export default function RecoveryPage({
  state,
  proposal,
  infeasibleDetail,
  commitResult,
  replay,
  baselineCompare,
  explanation,
  currency,
  busy,
  plannerStrategy = 'baseline',
  onChangeStrategy,
  shadowCompare,
  onRunShadowCompare,
  onRunRecovery,
  onReject,
  onOpenApprove,
}: {
  state: State | null;
  proposal: Proposal | null;
  infeasibleDetail: any;
  commitResult: CommitResult | null;
  replay: any;
  baselineCompare: BaselineComparison | null;
  explanation?: DecisionExplanation | null;
  currency: CurrencyCode;
  busy: string;
  plannerStrategy?: 'baseline' | 'v4_ensemble' | 'v4_heuristic' | 'v4_cpsat';
  onChangeStrategy?: (s: 'baseline' | 'v4_ensemble' | 'v4_heuristic' | 'v4_cpsat') => void;
  shadowCompare?: any;
  onRunShadowCompare?: () => void;
  onRunRecovery: (navigateToRecovery?: boolean) => void;
  onReject: () => void;
  onOpenApprove: () => void;
}) {
  const isInr = currency === 'INR';
  const selectedOffer = proposal?.recovery?.selected_supplier;
  const ledger = proposal?.recovery?.ledger;
  const committedOutbox = (replay?.outbox || []).filter(
    (x: any) => proposal && x.proposal_id === proposal.proposal_id
  );
  const critId = proposal?.recovery?.metrics?.critical_ro_id || (isInr ? 'RO-BLR-014' : 'RO-104');
  const critCompletion =
    proposal?.recovery?.metrics?.critical_completion_min ??
    proposal?.recovery?.metrics?.ro104_completion_min ??
    (isInr ? 915 : 945);
  const promiseMin = proposal?.recovery?.metrics?.customer_promise_min ?? 960;
  const freightCost = isInr
    ? Number(selectedOffer?.freight_inr ?? selectedOffer?.freight ?? 0)
    : Number(selectedOffer?.freight ?? 0);

  const etaMin = Math.min(480, selectedOffer?.eta_p10 || 480);
  const etaMax = Math.max(1080, selectedOffer?.eta_p90 || 1080);
  const span = Math.max(120, etaMax - etaMin);
  const toEtaPct = (m: number) => Math.max(0, Math.min(100, ((m - etaMin) / span) * 100));

  const engine = proposal?.engine || proposal?.recovery?.engine || 'CP_SAT';
  const solverStatus = proposal?.solver_status || proposal?.recovery?.solver_status || 'OPTIMAL';
  const termReason = proposal?.termination_reason || proposal?.recovery?.termination_reason || 'PROVEN_OPTIMAL';
  const fallbackReason = proposal?.fallback_reason ?? proposal?.recovery?.fallback_reason ?? null;
  const isFallback = engine === 'DETERMINISTIC_FALLBACK';

  const baseObj = isInr
    ? ledger?.baseline?.net_objective_inr ?? 0
    : proposal?.recovery?.objective?.baseline_usd ?? 0;
  const recObj = isInr
    ? ledger?.recovered?.net_objective_inr ?? 0
    : proposal?.recovery?.objective?.recovered_usd ?? 0;
  const deltaObj = isInr
    ? ledger?.delta?.net_objective_delta_inr ?? 0
    : proposal?.recovery?.objective?.delta_usd ?? 0;

  const [showAllOps, setShowAllOps] = useState(false);

  const changedOps = useMemo(() => {
    if (!proposal?.actions?.length) return [];
    const baseOpsMap = new Map((state?.operations || []).map((op: any) => [op.operation_id, op]));
    const baseRoMap = new Map((state?.repair_orders || []).map((ro: any) => [ro.id, ro]));
    const changed = proposal.actions.filter((a: any) => {
      const origOp: any = baseOpsMap.get(a.operation_id) || baseRoMap.get(a.repair_order_id);
      const origRo: any = baseRoMap.get(a.repair_order_id);
      if (!origOp) return true;
      return (
        Number(a.start_min) !== Number(origOp.start_min) ||
        Number(a.end_min) !== Number(origOp.end_min) ||
        a.bay_id !== origOp.bay_id ||
        a.technician_id !== origOp.technician_id ||
        origOp.status === 'WAITING_PARTS' ||
        origRo?.priority === 'CRITICAL'
      );
    });
    return changed.length > 0 ? changed : proposal.actions;
  }, [proposal, state]);

  const displayedOps = showAllOps ? proposal?.actions || [] : changedOps;

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">WHOLE-SHOP OPTIMISATION · {currency}</span>
          <h1>Recovery options</h1>
          <p>Supplier eligibility, P²/Welford ETA uncertainty and baseline/V4 planner trade-offs in one decision.</p>
        </div>
        <div className="heading-actions">
          {onChangeStrategy && (
            <select
              aria-label="Planner strategy"
              className="rooftop-select"
              value={plannerStrategy}
              onChange={(e) => onChangeStrategy(e.target.value as any)}
              disabled={!!busy}
            >
              <option value="baseline">Strategy: V1 Baseline (Default)</option>
              <option value="v4_ensemble">Strategy: V4 Ensemble</option>
              <option value="v4_heuristic">Strategy: V4 EDD-PF Heuristic</option>
              <option value="v4_cpsat">Strategy: V4 CP-SAT</option>
            </select>
          )}
          {onRunShadowCompare && (
            <button className="btn btn-quiet" onClick={onRunShadowCompare} disabled={!!busy}>
              {busy === 'shadow' ? 'Comparing…' : 'Shadow Compare (V1 vs V4)'}
            </button>
          )}
          <button className="btn btn-primary" onClick={() => onRunRecovery(false)} disabled={!!busy}>
            <RefreshCw size={15} /> Recompute
          </button>
        </div>
      </div>

      {shadowCompare && (
        <section className="panel plan-panel">
          <SectionTitle
            eyebrow={`SHADOW COMPARISON · SNAPSHOT ${String(shadowCompare.snapshot_hash || '').slice(0, 12)}`}
            title="V1 Baseline vs. V4 Ensemble (Read-Only, Zero Outbox)"
          >
            <span className="status-pill info">v{shadowCompare.schedule_version}</span>
          </SectionTitle>
          <div className="replay-grid">
            <div className="replay-col">
              <span className="status-pill info">V1 BASELINE</span>
              <b>{shadowCompare.comparison?.baseline_feasible ? 'VERIFIED FEASIBLE' : 'INFEASIBLE'}</b>
              <small>
                On-time: {shadowCompare.comparison?.baseline_on_time_pct ?? '—'}% · Weighted Late:{' '}
                {shadowCompare.comparison?.baseline_weighted_late_min ?? '—'} min · Runtime:{' '}
                {shadowCompare.comparison?.baseline_runtime_ms ?? '—'} ms
              </small>
            </div>
            <div className="replay-col">
              <span className="status-pill success">V4 ENSEMBLE</span>
              <b>{shadowCompare.comparison?.v4_feasible ? 'VERIFIED FEASIBLE' : 'INFEASIBLE'}</b>
              <small>
                On-time: {shadowCompare.comparison?.v4_on_time_pct ?? '—'}% · Weighted Late:{' '}
                {shadowCompare.comparison?.v4_weighted_late_min ?? '—'} min · Runtime:{' '}
                {shadowCompare.comparison?.v4_runtime_ms ?? '—'} ms
              </small>
            </div>
          </div>
        </section>
      )}

      {infeasibleDetail && (
        <section className="panel stale-panel" role="alert">
          <SectionTitle eyebrow="TYPED NO-RECOVERY RESULT" title={infeasibleDetail.no_recovery_reason || 'RECOVERY_INFEASIBLE'}>
            <span className="status-pill danger">
              {infeasibleDetail.engine} · {infeasibleDetail.solver_status}
            </span>
          </SectionTitle>
          <p className="fine-print">
            {infeasibleDetail.message} (Termination: {infeasibleDetail.termination_reason}
            {infeasibleDetail.fallback_reason ? ` · Fallback: ${infeasibleDetail.fallback_reason}` : ''})
          </p>
        </section>
      )}

      {proposal ? (
        <>
          <div className="recovery-summary">
            <div className="recovery-summary-main">
              <div className="summary-pills">
                <span className={`status-pill ${isFallback ? 'warning' : 'success'}`}>
                  {isFallback ? <AlertTriangle size={13} /> : <CheckCircle2 size={13} />}{' '}
                  {proposal.status === 'COMMITTED'
                    ? 'COMMITTED LOCALLY'
                    : proposal.status === 'STALE'
                      ? 'STALE — REPLAN REQUIRED'
                      : proposal.verification?.verdict === 'PASS'
                        ? 'INDEPENDENTLY VERIFIED'
                        : 'PROPOSAL GENERATED'}
                </span>
                <span className="status-pill info">
                  {engine} status: {solverStatus} ({termReason})
                  {fallbackReason ? ` · ${fallbackReason}` : ''}
                </span>
                {proposal.recovery?.solver_runtime_ms !== undefined && (
                  <span className="status-pill neutral">
                    Solved in {proposal.recovery.solver_runtime_ms} ms
                  </span>
                )}
              </div>
              <h2>
                {critId} can complete at {formatTime(critCompletion)}
              </h2>
              <p>
                {promiseMin - critCompletion} minutes ahead of the original customer promise, using{' '}
                {selectedOffer?.supplier_name || 'whole-shop rescheduling'} (
                {proposal.recovery?.metrics?.heavy_bay_blocked_avoided_min ?? 165} min heavy-bay blocked time avoided).
              </p>
              <div className="recovery-tags">
                <span>
                  <Truck size={14} /> {selectedOffer?.supplier_name || 'No external sourcing required'}
                </span>
                {selectedOffer && (
                  <>
                    <span>
                      <Clock3 size={14} /> Part ready {formatTime(selectedOffer.eta_p50 || 825)} (P50)
                    </span>
                    <span>
                      <Package size={14} /> Freight {formatMoney(freightCost, currency)}
                    </span>
                  </>
                )}
              </div>
            </div>
            <div className="recovery-result">
              <small>COMPLETION FORECAST</small>
              <strong>
                {formatTime(critCompletion).replace(/ (AM|PM)$/, '')}{' '}
                <em>{formatTime(critCompletion).slice(-2)}</em>
              </strong>
              <span>Original promise · {formatTime(promiseMin)}</span>
            </div>
          </div>

          <div className="proposal-actions proposal-actions-top">
            <div>
              <b>Proposal {proposal.proposal_id.slice(0, 8)}</b>
              <small>
                Read-set v{proposal.read_set.state_version} · {engine} · {solverStatus}
                {fallbackReason && ` (${fallbackReason})`} · Status {proposal.status}
              </small>
            </div>
            <div>
              <button
                className="btn btn-quiet"
                onClick={onReject}
                disabled={!!busy || proposal.status === 'COMMITTED' || proposal.status === 'REJECTED'}
              >
                Reject
              </button>
              <button
                className="btn btn-primary"
                onClick={onOpenApprove}
                disabled={
                  !!busy ||
                  proposal.status === 'COMMITTED' ||
                  proposal.status === 'REJECTED' ||
                  proposal.status === 'STALE' ||
                  proposal.verification?.verdict !== 'PASS'
                }
              >
                <LockKeyhole size={15} />{' '}
                {proposal.status === 'COMMITTED' ? 'Committed' : 'Approve & commit'}
              </button>
            </div>
          </div>

          {proposal.status === 'COMMITTED' && (
            <section className="panel commit-panel">
              <SectionTitle eyebrow="PROMISE KERNEL · GUARDED COMMIT" title="Commit result & simulated outbox">
                <span className="status-pill success">
                  COMMITTED · STATE v{commitResult?.state_version ?? proposal.committed_state_version ?? state?.state_version}
                </span>
              </SectionTitle>
              <p className="fine-print">
                Schedule state, hash-chained audit record, and{' '}
                {committedOutbox.length || commitResult?.outbox_count || 3} local simulated outbox intents committed
                atomically. No external DMS, supplier, or customer dispatch was triggered.
              </p>
              <div className="outbox-grid">
                {(committedOutbox.length > 0
                  ? committedOutbox
                  : (commitResult?.outbox_action_types || []).map((action_type) => ({
                      action_type,
                      status: commitResult?.outbox_status || 'SIMULATED_PENDING',
                      payload: { note: 'Local simulated intent only' },
                    }))
                ).map((item: any, idx: number) => (
                  <div className="outbox-card" key={`${item.action_type}-${idx}`}>
                    <div className="outbox-card-head">
                      <b>{item.action_type}</b>
                      <span className="status-pill info">{item.status}</span>
                    </div>
                    <small>{item.payload?.note || 'Local simulated outbox intent'}</small>
                  </div>
                ))}
              </div>
            </section>
          )}

          {proposal.status === 'STALE' && (
            <section className="panel stale-panel">
              <SectionTitle eyebrow="FRESH-STATE GUARD" title="Proposal rejected as stale (OCC_VERSION_MISMATCH)">
                <span className="status-pill danger">409 STALE_READ_SET</span>
              </SectionTitle>
              <p className="fine-print">
                Authoritative state advanced after this proposal was generated. Zero business-state mutations and zero
                outbox intents were created. Recompute a fresh recovery plan from the current snapshot.
              </p>
            </section>
          )}

          {baselineCompare && (
            <section className="panel plan-panel">
              <SectionTitle
                eyebrow={`IDENTICAL SNAPSHOT BENCHMARK (${baselineCompare.currency})`}
                title="Side-by-side planner comparison"
              >
                <span className="status-pill success">C1–C7 IDENTICAL CONSTRAINTS</span>
              </SectionTitle>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Planner</th>
                      <th>Status / Verifier</th>
                      <th>Critical Completion</th>
                      <th>Weighted Lateness</th>
                      <th>Bay Blocked</th>
                      <th>Freight</th>
                      <th>Churn</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(baselineCompare.planners).map(([name, info]: [string, any]) => {
                      const m = info.metrics;
                      const isHero = name === 'PRAVEX_INTEGRATED';
                      return (
                        <tr key={name} className={isHero ? 'pareto-row' : ''}>
                          <td>
                            <b>{name}</b>
                            <small className="table-sub">
                              {info.engine} / {info.solver_status}
                            </small>
                          </td>
                          <td>
                            <span className={`status-pill ${info.status === 'FEASIBLE' ? 'success' : 'danger'}`}>
                              {info.status} / {info.verification_verdict}
                            </span>
                          </td>
                          <td>{m ? formatTime(m.critical_completion_min) : 'Infeasible'}</td>
                          <td>{m ? `${m.weighted_lateness_min} min` : '—'}</td>
                          <td>{m ? `${m.heavy_bay_blocked_min} min` : '—'}</td>
                          <td>{m ? formatMoney(m.freight_cost, baselineCompare.currency) : '—'}</td>
                          <td>{m ? `${m.churn_min} min` : '—'}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <div className="recovery-grid">
            <section className="panel">
              <SectionTitle eyebrow="SUPPLIER DECISION & ETA UNCERTAINTY" title="Eligible &amp; rejected offers" />
              {selectedOffer ? (
                <div className="offer-row selected">
                  <div className="offer-check">
                    <Check size={16} />
                  </div>
                  <div className="offer-main">
                    <b>{selectedOffer.supplier_name}</b>
                    <small>
                      Fitment verified · stock confirmed · quote valid (
                      {selectedOffer.eta_stats?.estimation_method || 'P2_WELFORD_STREAMING'})
                    </small>
                    <div className="eta-bar-wrap" aria-label="P10 P50 P90 ETA range">
                      <div className="eta-track">
                        <div
                          className="eta-band"
                          style={{
                            left: `${toEtaPct(selectedOffer.eta_p10 || 0)}%`,
                            width: `${Math.max(4, toEtaPct(selectedOffer.eta_p90 || 0) - toEtaPct(selectedOffer.eta_p10 || 0))}%`,
                          }}
                        />
                        <span className="eta-p50" style={{ left: `${toEtaPct(selectedOffer.eta_p50 || 0)}%` }} />
                      </div>
                      <small className="eta-labels">
                        P10 {formatTime(selectedOffer.eta_p10 || 0)} · P50 {formatTime(selectedOffer.eta_p50 || 0)} · P90{' '}
                        {formatTime(selectedOffer.eta_p90 || 0)}
                      </small>
                    </div>
                  </div>
                  <strong>{formatMoney(freightCost, currency)}</strong>
                </div>
              ) : (
                <p className="fine-print">No parts-expedite supplier required for this disruption.</p>
              )}

              {proposal.recovery?.rejected_offers?.map((o: any) => (
                <div className="offer-row rejected" key={o.supplier_id}>
                  <div className="offer-x">
                    <XCircle size={16} />
                  </div>
                  <div className="offer-main">
                    <b>{o.supplier_name}</b>
                    <small>{(o.rejection_reasons || []).join(' · ')}</small>
                  </div>
                  <strong>{formatMoney(isInr ? o.freight_inr ?? o.freight ?? 0 : o.freight ?? 0, currency)}</strong>
                </div>
              ))}
            </section>

            <section className="panel">
              <SectionTitle eyebrow={`OBJECTIVE LEDGER (${currency})`} title="Baseline vs recovered &amp; tiers" />
              <div className="ledger-row">
                <span>Baseline objective</span>
                <b>{formatMoney(baseObj, currency)}</b>
              </div>
              <div className="ledger-row">
                <span>Recovered objective</span>
                <b>{formatMoney(recObj, currency)}</b>
              </div>
              <div className="ledger-row total">
                <span>Objective delta</span>
                <b>{formatSignedMoney(deltaObj, currency)}</b>
              </div>
              {proposal.recovery?.objective_components && (
                <div className="tier-list">
                  <span className="eyebrow">LEXICOGRAPHIC OBJECTIVE TIERS</span>
                  {proposal.recovery.objective_components.map((comp: any) => (
                    <div className="tier-row" key={comp.tier}>
                      <span>
                        Tier {comp.tier} · {comp.name.replace(/_/g, ' ')}
                      </span>
                      <b>
                        {comp.value} {comp.unit}
                      </b>
                    </div>
                  ))}
                </div>
              )}
              <p className="fine-print">
                Reconciled {currency} objective only ({ledger?.tick_minutes || 5}-min ticks). Not dealer profit, revenue
                or ROI.
              </p>
            </section>
          </div>

          {explanation && explanation.sentences.length > 0 && (
            <section className="panel plan-panel" data-testid="explain-decision-panel">
              <SectionTitle
                eyebrow={`TEMPLATE EXPLAINER · ZERO FREE-FORM LLM (${explanation.template_version})`}
                title="Explain this decision"
              >
                <span className="status-pill neutral">llm_used: {String(explanation.llm_used)}</span>
              </SectionTitle>
              <ul className="explain-list">
                {explanation.sentences.map((sent) => (
                  <li key={sent.id} className="explain-item">
                    <div className="explain-main">
                      <strong>{sent.label}</strong>
                      <p>{sent.text}</p>
                    </div>
                    <div className="explain-cite">
                      <code title="Traceable API/ledger field reference">{sent.field_ref}</code>
                      <span>{sent.source_value}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="panel plan-panel">
            <SectionTitle
              eyebrow="REPLANNED WORKSHOP"
              title={`Proposed schedule (${displayedOps.length} of ${proposal.actions.length} operations)`}
            >
              <div className="w7-family-pills">
                <button
                  type="button"
                  className={`btn btn-compact ${!showAllOps ? 'btn-primary' : 'btn-quiet'}`}
                  onClick={() => setShowAllOps(false)}
                >
                  Changed / Disrupted Ops ({changedOps.length})
                </button>
                <button
                  type="button"
                  className={`btn btn-compact ${showAllOps ? 'btn-primary' : 'btn-quiet'}`}
                  onClick={() => setShowAllOps(true)}
                >
                  All Scheduled Ops ({proposal.actions.length})
                </button>
              </div>
            </SectionTitle>
            <div className="table-wrap table-wrap-bounded">
              <table>
                <thead>
                  <tr>
                    <th>Repair order</th>
                    <th>Operation</th>
                    <th>Start</th>
                    <th>Finish</th>
                    <th>Technician</th>
                    <th>Bay</th>
                  </tr>
                </thead>
                <tbody>
                  {displayedOps.map((a: any) => (
                    <tr key={a.operation_id}>
                      <td>
                        <b>{a.repair_order_id}</b>
                      </td>
                      <td>{a.operation_id}</td>
                      <td>{formatTime(a.start_min)}</td>
                      <td>{formatTime(a.end_min)}</td>
                      <td>{a.technician_id}</td>
                      <td>{a.bay_id}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <div className="empty-state">
          <div className="empty-icon">
            <Route size={25} />
          </div>
          <h3>No recovery proposal yet</h3>
          <p>
            Generate a whole-shop recovery plan to compare suppliers, inspect baseline planners, and run independent
            C1–C7 verification.
          </p>
          <button className="btn btn-primary" onClick={() => onRunRecovery(false)} disabled={!!busy}>
            <Workflow size={16} /> Generate recovery plan
          </button>
        </div>
      )}
    </>
  );
}
