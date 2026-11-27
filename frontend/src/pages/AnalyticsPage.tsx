import { ArrowUpRight, Clock3, Gauge, Truck } from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import StatCard from '../components/StatCard';
import { CurrencyCode, Metrics } from '../types';
import { formatMoney, formatSignedMoney } from '../lib/format';

export default function AnalyticsPage({
  metrics,
  currency,
  analyticsMode,
  onChangeMode,
}: {
  metrics: Metrics | null;
  currency: CurrencyCode;
  analyticsMode: CurrencyCode;
  onChangeMode: (mode: CurrencyCode) => void;
}) {
  const isActiveInr = currency === 'INR';

  if (isActiveInr) {
    return (
      <>
        <div className="page-heading">
          <div>
            <span className="eyebrow">DECISION LEDGER · SYNTHETIC (INR VIEW)</span>
            <h1>Operational analytics</h1>
            <p>All metrics below reconcile strictly to the synthetic {metrics?.scenario_id || 'BLR-HERO-01'} INR ledger.</p>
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

        <section className="panel">
          <SectionTitle eyebrow="RECONCILED SCENARIO ARITHMETIC (INR)" title="Single-currency decision ledger" />
          <div className="ledger-row">
            <span>
              Unmitigated baseline ({formatMoney(metrics?.baseline_gross_inr ?? 0, 'INR')} gross −{' '}
              {formatMoney(metrics?.baseline_lateness_inr ?? 0, 'INR')} lateness)
            </span>
            <b>{formatMoney(metrics?.baseline_objective_inr ?? 0, 'INR')}</b>
          </div>
          <div className="ledger-row">
            <span>
              Recovered schedule ({formatMoney(metrics?.recovered_gross_inr ?? 0, 'INR')} gross −{' '}
              {formatMoney(metrics?.recovered_lateness_inr ?? 0, 'INR')} lateness −{' '}
              {formatMoney(metrics?.hotshot_freight_inr ?? 0, 'INR')} freight)
            </span>
            <b>{formatMoney(metrics?.recovered_objective_inr ?? 0, 'INR')}</b>
          </div>
          <div className="ledger-row total">
            <span>Net synthetic objective delta</span>
            <b>{formatSignedMoney(metrics?.objective_delta_inr ?? 0, 'INR')}</b>
          </div>
          <p className="fine-print">
            {metrics?.evidence || 'SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE'}. Single scenario currency: INR.
            Weighted lateness reduced 1200 → 0 min; on-time promises 96.8% → 100%.
          </p>
        </section>
      </>
    );
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">DECISION LEDGER · SYNTHETIC ({analyticsMode} VIEW)</span>
          <h1>Operational analytics</h1>
          <p>
            {analyticsMode === 'USD'
              ? 'All metrics below reconcile directly to the synthetic S-MATH-01 USD decision ledger.'
              : 'Separate unvalidated illustrative India planning assumptions (never combined with USD scenario metrics).'}
          </p>
        </div>
        <div className="heading-actions">
          <button
            className={`btn ${analyticsMode === 'USD' ? 'btn-primary' : 'btn-quiet'}`}
            onClick={() => onChangeMode('USD')}
          >
            USD Scenario Ledger
          </button>
          <button
            className={`btn ${analyticsMode === 'INR' ? 'btn-primary' : 'btn-quiet'}`}
            onClick={() => onChangeMode('INR')}
          >
            INR Planning Model (Separate)
          </button>
        </div>
      </div>

      {analyticsMode === 'USD' ? (
        <>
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
      ) : (
        <section className="panel">
          <SectionTitle
            eyebrow="ILLUSTRATIVE INDIA MODEL · INR ONLY"
            title="Per-rooftop annual value assumptions"
          />
          <div className="inr-value">
            <strong>₹{(metrics?.annual_rooftop_value_inr ?? 624000).toLocaleString('en-IN')}</strong>
            <span>All modelled levers · annual · assumption-based</span>
          </div>
          <div className="ledger-row">
            <span>Recovery only</span>
            <b>₹{(metrics?.annual_recovery_only_inr ?? 296000).toLocaleString('en-IN')}</b>
          </div>
          <div className="ledger-row">
            <span>All modelled levers</span>
            <b>₹{(metrics?.annual_rooftop_value_inr ?? 624000).toLocaleString('en-IN')}</b>
          </div>
          <p className="fine-print">
            {metrics?.financial_model_label}. Planning basis: 15,000 ROs/year, 5% stalls, ₹800 per sellable bay-hour,
            ₹1,500 per stall, 10 technicians and 300 working days. No field validation is claimed, and these INR figures
            are never combined with the USD S-MATH-01 ledger.
          </p>
        </section>
      )}
    </>
  );
}
