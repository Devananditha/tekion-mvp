import { CalendarClock, FileWarning, RefreshCw, RotateCcw, Smartphone, Sparkles } from 'lucide-react';
import { CurrencyCode, Tab } from '../types';

export default function Topbar({
  tab,
  scenarioId,
  currency,
  stateVersion,
  busy,
  onReset,
  onRefresh,
  persona = 'manager',
  onSwitchPersona,
  aiIntakeEnabled = true,
  onToggleAiIntake,
  onOpenBoundary,
}: {
  tab: Tab;
  scenarioId: string;
  currency: CurrencyCode;
  stateVersion?: number;
  busy: string;
  onReset: () => void;
  onRefresh: () => void;
  persona?: 'manager' | 'customer';
  onSwitchPersona?: (persona: 'manager' | 'customer') => void;
  aiIntakeEnabled?: boolean;
  onToggleAiIntake?: () => void;
  onOpenBoundary?: () => void;
}) {
  const simClock =
    scenarioId === 'BLR-HERO-01' ? 'Nov 25 · 11:15 IST' : 'Nov 18 · 1:15 PM';
  const rooftopTitle =
    scenarioId === 'BLR-HERO-01' ? 'Whitefield #01' : 'Operations';

  return (
    <header className="topbar">
      <div className="breadcrumb" title={`${rooftopTitle} / ${tab}`}>
        <span>{rooftopTitle}</span>
        <span className="breadcrumb-sep">/</span>
        <b>{tab}</b>
      </div>
      <div className="top-actions">
        <span className="sim-clock" title="Synthetic simulation clock">
          <CalendarClock size={12} />
          {simClock}
        </span>
        <span className="sim-active-chip">
          <i /> Simulation Active
        </span>
        <span className={`currency-chip ${currency.toLowerCase()}`}>
          {currency === 'INR' ? 'INR ₹' : 'USD $'}
        </span>
        {onToggleAiIntake && (
          <button
            className="btn btn-quiet btn-compact"
            aria-label="Toggle AI Intake"
            aria-pressed={aiIntakeEnabled}
            title="Toggle optional W6 AI Intake Assistant ON/OFF"
            onClick={onToggleAiIntake}
          >
            <Sparkles size={12} />
            AI Intake: {aiIntakeEnabled ? 'ON' : 'OFF'}
          </button>
        )}
        {onOpenBoundary && (
          <button
            className="btn btn-quiet btn-compact"
            aria-label="Open Claim Boundary and Provenance"
            title="Inspect prototype claim boundary, data provenance, and non-goals"
            onClick={onOpenBoundary}
          >
            <FileWarning size={12} />
            Boundary
          </button>
        )}
        {onSwitchPersona && (
          <button
            className="btn btn-quiet btn-compact"
            aria-label="Switch to Customer View"
            title="Open thin read-only mobile Customer Promise Tracker"
            onClick={() => onSwitchPersona(persona === 'manager' ? 'customer' : 'manager')}
          >
            <Smartphone size={12} />
            Customer View
          </button>
        )}
        <button
          className="btn btn-quiet btn-compact"
          title="Reset active scenario back to clean v42 baseline"
          onClick={onReset}
          disabled={!!busy}
        >
          <RotateCcw size={12} />
          {busy === 'reset' ? 'Resetting…' : 'Reset demo'}
        </button>
        <button className="icon-button" aria-label="Refresh data" title="Refresh data" onClick={onRefresh}>
          <RefreshCw size={15} />
        </button>
        <div className="user-chip" title={`Service Manager · Demo rooftop · v${stateVersion ?? '—'}`}>
          <div className="avatar">SM</div>
          <div>
            <b>Service Manager</b>
            <small>Demo rooftop · v{stateVersion ?? '—'}</small>
          </div>
        </div>
      </div>
    </header>
  );
}
