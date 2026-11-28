import { AlertTriangle, RefreshCw, Zap } from 'lucide-react';
import AiIntakePanel from '../components/AiIntakePanel';
import BlastRadiusGraphView from '../components/BlastRadiusGraph';
import SectionTitle from '../components/SectionTitle';
import {
  BlastRadiusGraph,
  IntakeExtractionResult,
  IntakeSamplesResponse,
  Metrics,
  State,
} from '../types';
import { formatTime } from '../lib/format';

export default function DisruptionsPage({
  state,
  metrics,
  blastRadius,
  aiIntakeEnabled,
  intakeSamples,
  intakeExtraction,
  intakeConfirmResult,
  busy,
  onSimulateEvent,
  onRefreshBlastRadius,
  onExtractIntake,
  onConfirmIntake,
  onClearIntake,
}: {
  state: State | null;
  metrics: Metrics | null;
  blastRadius: BlastRadiusGraph | null;
  aiIntakeEnabled: boolean;
  intakeSamples: IntakeSamplesResponse | null;
  intakeExtraction: IntakeExtractionResult | null;
  intakeConfirmResult: any;
  busy: string;
  onSimulateEvent: () => void;
  onRefreshBlastRadius: () => void;
  onExtractIntake: (rawText: string) => void;
  onConfirmIntake: (rawText: string, extraction: IntakeExtractionResult) => void;
  onClearIntake: () => void;
}) {
  const disruptions = state?.disruptions || [];
  const primary = disruptions[0];
  const isInr = state?.currency === 'INR' || (state?.scenario_id || '').includes('BLR');
  const orders = state?.repair_orders || [];
  const affectedRo =
    orders.find((o) => o.id === primary?.target) ||
    orders.find((o) => o.priority === 'CRITICAL') ||
    orders[0];
  const affectedTarget = affectedRo
    ? `${affectedRo.id} · Heavy Bay ${affectedRo.bay_id}`
    : isInr
      ? 'RO-BLR-014 · Heavy Bay B-08'
      : 'RO-104 · Heavy Bay B-04';
  const secondaryTechAbsence = disruptions.find((d: any) => d.type === 'TECH_ABSENCE');
  const contendingRo = orders.find(
    (o) =>
      o.id !== affectedRo?.id &&
      (o.technician_id === affectedRo?.technician_id || o.bay_id === affectedRo?.bay_id)
  );
  const downstreamContention = secondaryTechAbsence
    ? `${secondaryTechAbsence.target} absence (${formatTime(secondaryTechAbsence.absent_from_min || 675)}+) · Tech ${affectedRo?.technician_id || 'T-04'}`
    : contendingRo
      ? `${contendingRo.id} · Tech ${contendingRo.technician_id}`
      : isInr
        ? 'T-12 absence (11:15 AM+) · Tech T-04'
        : 'RO-106 · Tech T-04';
  const threatenedPromise = affectedRo
    ? formatTime(affectedRo.promise_min)
    : metrics
      ? formatTime(metrics.original_promise_min)
      : '4:00 PM';

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">EVENT INTAKE &amp; BLAST RADIUS</span>
          <h1>Disruption centre</h1>
          <p>Source events are versioned, idempotent and scoped to this synthetic rooftop.</p>
        </div>
        <div className="heading-actions">
          <button className="btn btn-quiet" onClick={onRefreshBlastRadius} disabled={!!busy}>
            <RefreshCw size={15} /> Refresh graph
          </button>
          <button className="btn btn-quiet" onClick={onSimulateEvent} disabled={!!busy}>
            <Zap size={16} /> Ingest test event
          </button>
        </div>
      </div>

      <section className="panel plan-panel">
        {disruptions.map((d: any) => (
          <div className="event-card" key={d.event_id}>
            <div className="event-icon">
              <AlertTriangle size={21} />
            </div>
            <div className="event-main">
              <div className="event-head">
                <b>
                  {d.type === 'PARTS_DELAY' ? 'Parts delay' : d.type} · {d.target}
                </b>
                <span className="status-pill warning">ACTIVE</span>
              </div>
              <p>
                {d.type === 'PARTS_DELAY'
                  ? `Part ${d.part_id || 'solenoid'} ETA shifted from ${formatTime(d.original_eta_min)} to ${formatTime(d.revised_eta_min)} (+${d.delay_min || 180} min), threatening the ${metrics ? formatTime(metrics.original_promise_min) : '4:00 PM'} promise and blocking ${affectedTarget}.`
                  : `Technician/Bay outage on ${d.target} starting ${formatTime(d.absent_from_min || d.observed_at_min || 675)}, requiring cross-bay/cross-tech whole-shop re-optimization.`}
              </p>
              <div className="event-meta">
                <span>{d.event_id}</span>
                <span>Source: synthetic adapter</span>
                <span>{d.observed_at || 'Synthetic shift clock'}</span>
              </div>
            </div>
          </div>
        ))}

        <div className="impact-strip">
          <div>
            <small>DIRECTLY AFFECTED</small>
            <b>{affectedTarget}</b>
          </div>
          <div>
            <small>DOWNSTREAM CONTENTION</small>
            <b>{downstreamContention}</b>
          </div>
          <div>
            <small>THREATENED PROMISE</small>
            <b>{threatenedPromise}</b>
          </div>
          <div>
            <small>BLAST RADIUS</small>
            <b>
              {blastRadius
                ? `${blastRadius.summary.disrupted_ro_count} ROs · ${blastRadius.summary.affected_bay_count} bays`
                : 'Shop-wide re-plan'}
            </b>
          </div>
        </div>
      </section>

      <section className="panel">
        <SectionTitle
          eyebrow="CASCADE DEPENDENCY GRAPH"
          title="Blast-radius view (Disruption → RO → Operation → Part → Bay → Technician → Promise)"
        />
        {blastRadius ? (
          <BlastRadiusGraphView graph={blastRadius} />
        ) : (
          <p className="fine-print">Loading live dependency graph from authoritative rooftop state…</p>
        )}
      </section>

      <AiIntakePanel
        enabled={aiIntakeEnabled}
        scenarioId={state?.scenario_id || 'S-MATH-01'}
        samplesPayload={intakeSamples}
        extraction={intakeExtraction}
        confirmResult={intakeConfirmResult}
        busy={busy}
        onExtract={onExtractIntake}
        onConfirm={onConfirmIntake}
        onClearExtraction={onClearIntake}
      />
    </>
  );
}
