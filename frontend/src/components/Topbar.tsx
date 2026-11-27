import { CalendarClock, ChevronDown, RefreshCw, RotateCcw } from 'lucide-react';
import { CurrencyCode, Tab } from '../types';

export default function Topbar({
  tab,
  scenarioId,
  currency,
  stateVersion,
  busy,
  onReset,
  onRefresh,
}: {
  tab: Tab;
  scenarioId: string;
  currency: CurrencyCode;
  stateVersion?: number;
  busy: string;
  onReset: () => void;
  onRefresh: () => void;
}) {
  const simClock =
    scenarioId === 'BLR-HERO-01' ? 'Wed, Nov 25, 2026 · 11:15 AM IST' : 'Wed, Nov 18, 2026 · 1:15 PM';
  const rooftopTitle =
    scenarioId === 'BLR-HERO-01' ? 'Metro Auto #01 · Whitefield' : 'Operations';

  return (
    <header className="topbar">
      <div className="breadcrumb">
        {rooftopTitle} <span>/</span> <b>{tab}</b>
      </div>
      <div className="top-actions">
        <span className="sim-clock" title="Synthetic simulation clock">
          <CalendarClock size={13} />
          {simClock}
        </span>
        <span className="sim-active-chip">
          <i /> Simulation Active
        </span>
        <span className={`currency-chip ${currency.toLowerCase()}`}>
          {currency === 'INR' ? 'INR ₹' : 'USD $'}
        </span>
        <button
          className="btn btn-quiet btn-compact"
          title="Reset active scenario back to clean v42 baseline"
          onClick={onReset}
          disabled={!!busy}
        >
          <RotateCcw size={13} />
          {busy === 'reset' ? 'Resetting…' : 'Reset demo'}
        </button>
        <button className="icon-button" aria-label="Refresh data" title="Refresh data" onClick={onRefresh}>
          <RefreshCw size={16} />
        </button>
        <div className="user-chip">
          <div className="avatar">SM</div>
          <div>
            <b>Service Manager</b>
            <small>Demo rooftop · v{stateVersion ?? '—'}</small>
          </div>
          <ChevronDown size={14} />
        </div>
      </div>
    </header>
  );
}
