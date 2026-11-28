import { Car, CheckCircle2, Clock3, FileCheck2 } from 'lucide-react';
import { formatTime } from '../../lib/format';
import { CustomerTrackerProjection } from '../../types';

export default function HandoverScreen({
  tracker,
}: {
  tracker: CustomerTrackerProjection;
}) {
  const { handover } = tracker;
  const target = handover.handover_target;
  const classificationText =
    target.classification === 'design_target_not_measured_result'
      ? 'Design target (not a measured dealer result)'
      : target.classification.replace(/_/g, ' ');

  return (
    <section className="cust-card" aria-label="Handover">
      <div className="cust-card-head">
        <div>
          <span className="cust-kicker">Screen 3 of 3 · Pickup Readiness & Target</span>
          <h2>Handover</h2>
        </div>
        <span className="cust-pill cust-pill-neutral">{target.target_handover_min} min target</span>
      </div>

      <div className="cust-handover-hero">
        <div className="cust-handover-icon">
          <Car size={22} />
        </div>
        <div>
          <small>Estimated 20-minute pickup window</small>
          <strong data-testid="customer-pickup-window">
            {formatTime(handover.pickup_window_start_min)} – {formatTime(handover.pickup_window_end_min)}
          </strong>
          <div className="cust-handover-meta">
            <span>
              Assigned bay: <b>{handover.bay_id || 'Pending assignment'}</b>
            </span>
            <span
              className={`cust-pill ${
                handover.readiness_summary === 'ON SCHEDULE (EXPEDITED)' || handover.readiness_summary === 'READY'
                  ? 'cust-pill-ok'
                  : 'cust-pill-neutral'
              } cust-readiness-nowrap`}
            >
              {handover.readiness_summary}
            </span>
          </div>
        </div>
      </div>

      <ul className="cust-checklist">
        <li>
          <CheckCircle2 size={15} />
          <span>Bay completion verified against non-overlap, certification, and parts constraints</span>
        </li>
        <li>
          <Clock3 size={15} />
          <span>Target handover window: under {target.target_handover_min} minutes at bay desk</span>
        </li>
        <li>
          <FileCheck2 size={15} />
          <span>Final customer notification remains simulated-only until human send approval</span>
        </li>
      </ul>

      <div className="cust-citation-box" data-testid="customer-csi-disclosure">
        <span className="cust-citation-tag">Design Target · Not a Measured Dealer Result</span>
        <strong>{target.source_title}</strong>
        <p>{target.csi_inflection_note}.</p>
        <small>
          Source: <code>{target.source_id}</code> · Classification: {classificationText}
        </small>
      </div>
    </section>
  );
}
