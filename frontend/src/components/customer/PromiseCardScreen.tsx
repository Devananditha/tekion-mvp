import { AlertCircle, CheckCircle2, Clock, Info } from 'lucide-react';
import { formatTime } from '../../lib/format';
import { CustomerTrackerProjection } from '../../types';

export default function PromiseCardScreen({
  tracker,
}: {
  tracker: CustomerTrackerProjection;
}) {
  const { promise_card: pc } = tracker;
  const { eta_window: ew } = pc;
  const protectedPromise = pc.current_forecast_min <= pc.original_promise_min;

  const statusTone =
    pc.revised_promise_status === 'APPROVED_SIMULATED' || pc.revised_promise_status === 'ON_ORIGINAL_PROMISE'
      ? 'ok'
      : pc.revised_promise_status === 'PENDING_ADVISOR_APPROVAL'
        ? 'warn'
        : 'risk';

  const sourceSubtitle =
    ew.source === 'P2_WELFORD_STREAMING'
      ? 'Streaming confidence bounds · synthetic'
      : 'Schedule projection · synthetic';

  return (
    <section className="cust-card" aria-label="Promise card">
      <div className="cust-card-head cust-card-head-stack">
        <div>
          <span className="cust-kicker">Screen 2 of 3 · Immutable Baseline vs Forecast</span>
          <h2>Promise card</h2>
        </div>
        <span className={`cust-pill cust-pill-full cust-pill-${statusTone}`} data-testid="customer-promise-status">
          {statusTone === 'ok' ? <CheckCircle2 size={13} /> : <AlertCircle size={13} />}
          {pc.status_label}
        </span>
      </div>

      <div className="cust-promise-grid">
        <div className="cust-metric-box cust-metric-immutable" data-testid="customer-original-promise">
          <small>Original promise (immutable)</small>
          <strong>{formatTime(pc.original_promise_min)}</strong>
          <span>Locked at check-in · never overwritten</span>
        </div>

        <div className="cust-metric-box cust-metric-forecast" data-testid="customer-current-forecast">
          <small>Current forecast</small>
          <strong>{formatTime(pc.current_forecast_min)}</strong>
          <span>
            {protectedPromise
              ? 'Within original customer promise'
              : `Unmitigated baseline was ${formatTime(pc.unmitigated_forecast_min)}`}
          </span>
        </div>
      </div>

      <div className="cust-eta-box">
        <div className="cust-eta-head">
          <span>
            <Clock size={14} /> Delivery confidence window (P10 / P50 / P90)
          </span>
          <small className="cust-eta-subtitle">{sourceSubtitle}</small>
        </div>
        <div className="cust-eta-values">
          <div>
            <small>P10 (optimistic)</small>
            <b>{formatTime(ew.p10)}</b>
          </div>
          <div>
            <small>P50 (expected)</small>
            <b>{formatTime(ew.p50)}</b>
          </div>
          <div>
            <small>P90 (conservative)</small>
            <b>{formatTime(ew.p90)}</b>
          </div>
        </div>
      </div>

      <div className="cust-reason-box">
        <div className="cust-reason-label">
          <Info size={14} /> Why your forecast stands here
        </div>
        <p>{pc.movement_reason}</p>
      </div>

      {pc.revised_promise_status === 'APPROVED_SIMULATED' && (
        <div className="cust-sim-note">
          Simulated outbox log recorded in local demo only — no live SMS or WhatsApp message is dispatched.
        </div>
      )}
    </section>
  );
}
