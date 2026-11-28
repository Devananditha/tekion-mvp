import { CheckCircle2, Clock3, CircleDot, ShieldCheck } from 'lucide-react';
import { CustomerTrackerProjection } from '../../types';

export default function VehicleStatusScreen({
  tracker,
}: {
  tracker: CustomerTrackerProjection;
}) {
  const currentStage =
    tracker.stage_timeline.find((s) => s.state === 'CURRENT') ||
    tracker.stage_timeline[tracker.stage_timeline.length - 1];

  return (
    <section className="cust-card" aria-label="My vehicle status">
      <div className="cust-card-head">
        <div>
          <span className="cust-kicker">Screen 1 of 3 · Live Ledger Status</span>
          <h2>My vehicle status</h2>
        </div>
        <span className="cust-pill cust-pill-neutral">State v{tracker.state_version}</span>
      </div>

      <div className="cust-vehicle-summary">
        <div>
          <strong className="cust-vehicle-title">{tracker.archetype}</strong>
          <div className="cust-meta-row">
            <span className="mono">{tracker.vehicle_token}</span>
            <span>·</span>
            <span className="mono">{tracker.ro_id}</span>
            <span>·</span>
            <span>{tracker.scenario_id}</span>
          </div>
          {tracker.concern && <p className="cust-concern">{tracker.concern}</p>}
        </div>
        {currentStage && (
          <div className="cust-current-badge">
            <CircleDot size={14} />
            <span>{currentStage.label}</span>
          </div>
        )}
      </div>

      <ol className="cust-timeline" aria-label="6-stage vehicle progress">
        {tracker.stage_timeline.map((stage, idx) => (
          <li key={stage.stage_id} className={`cust-stage cust-stage-${stage.state.toLowerCase()}`}>
            <div className="cust-stage-marker" aria-hidden="true">
              {stage.state === 'DONE' ? (
                <CheckCircle2 size={16} />
              ) : stage.state === 'CURRENT' ? (
                <Clock3 size={16} />
              ) : (
                <span>{idx + 1}</span>
              )}
            </div>
            <div className="cust-stage-body">
              <div className="cust-stage-top">
                <strong>{stage.label}</strong>
                <span className="cust-stage-state">{stage.state}</span>
              </div>
              <p>{stage.detail}</p>
            </div>
          </li>
        ))}
      </ol>

      <div className="cust-footnote">
        <ShieldCheck size={14} />
        <span>
          Projected live from authoritative workshop schedule ({tracker.ro_id}, state v{tracker.state_version}).
          Zero real PII stored or displayed.
        </span>
      </div>
    </section>
  );
}
