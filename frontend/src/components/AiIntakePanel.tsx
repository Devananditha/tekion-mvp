import { type ReactNode, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, FileText, ShieldCheck, Sparkles, XCircle } from 'lucide-react';
import SectionTitle from './SectionTitle';
import { formatTime } from '../lib/format';
import { IntakeEvidenceSpan, IntakeExtractionResult, IntakeSamplesResponse } from '../types';

function renderHighlightedText(rawText: string, spans: IntakeEvidenceSpan[]) {
  if (!spans.length) return <span>{rawText}</span>;
  const sorted = [...spans]
    .filter((s) => s.end > s.start && s.start >= 0 && s.end <= rawText.length)
    .sort((a, b) => a.start - b.start || a.end - b.end);

  const nodes: ReactNode[] = [];
  let cursor = 0;
  sorted.forEach((sp, idx) => {
    if (sp.start < cursor) return;
    if (sp.start > cursor) {
      nodes.push(<span key={`t-${idx}`}>{rawText.slice(cursor, sp.start)}</span>);
    }
    nodes.push(
      <mark key={`m-${idx}`} className="intake-mark" title={`${sp.field}: ${String(sp.value)}`}>
        {rawText.slice(sp.start, sp.end)}
        <small>{sp.field}</small>
      </mark>
    );
    cursor = sp.end;
  });
  if (cursor < rawText.length) {
    nodes.push(<span key="t-end">{rawText.slice(cursor)}</span>);
  }
  return <>{nodes}</>;
}

export default function AiIntakePanel({
  enabled,
  scenarioId,
  samplesPayload,
  extraction,
  confirmResult,
  busy,
  onExtract,
  onConfirm,
  onClearExtraction,
}: {
  enabled: boolean;
  scenarioId: string;
  samplesPayload: IntakeSamplesResponse | null;
  extraction: IntakeExtractionResult | null;
  confirmResult: any;
  busy: string;
  onExtract: (rawText: string) => void;
  onConfirm: (rawText: string, extraction: IntakeExtractionResult) => void;
  onClearExtraction: () => void;
}) {
  const allSamples = samplesPayload?.samples || [];
  const matchingSamples = allSamples.filter((s) => s.scenario_id === scenarioId);
  const sampleOptions = matchingSamples.length ? matchingSamples : allSamples;
  const [selectedId, setSelectedId] = useState('');
  const [rawText, setRawText] = useState(
    'Whitefield Rush Courier: PART-BLR-AWD-SOL qty 1 confirmed arriving today at 1:15 PM IST for RO-BLR-014. Ref: WH-8812.'
  );

  useEffect(() => {
    if (sampleOptions.length && !sampleOptions.some((s) => s.id === selectedId)) {
      const first = sampleOptions[0];
      setSelectedId(first.id);
      setRawText(first.raw_text);
      onClearExtraction();
    }
  }, [scenarioId, sampleOptions.length]);

  const handleSampleChange = (id: string) => {
    setSelectedId(id);
    const found = sampleOptions.find((s) => s.id === id);
    if (found) {
      setRawText(found.raw_text);
      onClearExtraction();
    }
  };

  const evalStats = samplesPayload?.held_out_evaluation;

  return (
    <section className="panel plan-panel" data-testid="ai-intake-panel">
      <SectionTitle
        eyebrow="MODE 1 DETERMINISTIC RULES · SYNTHETIC INTAKE GUARDRAIL"
        title="AI Intake Assistant (Zero commit authority)"
      >
        <span className={`status-pill ${enabled ? 'info' : 'neutral'}`}>
          <Sparkles size={12} /> {enabled ? 'AI Intake: ON (Rules Mode)' : 'AI Intake: OFF'}
        </span>
      </SectionTitle>

      {!enabled ? (
        <div className="intake-disabled-box" data-testid="ai-intake-disabled-banner">
          <ShieldCheck size={17} />
          <div>
            <b>AI Intake disabled — deterministic core unaffected</b>
            <p>
              Turning AI off disables optional message parsing only. Whole-shop CP-SAT recovery, C1–C7 verification,
              guarded approval, and Agent Arena remain 100% operational.
            </p>
          </div>
        </div>
      ) : (
        <div className="intake-body">
          <div className="intake-meta-bar">
            <span>
              <b>SYNTHETIC SAMPLES</b> · Candidate events require human confirmation and route through{' '}
              <code>/api/v1/events</code>
            </span>
            {evalStats && (
              <span className="intake-eval-chip" data-testid="intake-eval-summary">
                Held-out ({evalStats.held_out_total} synthetic): {(evalStats.held_out_accuracy * 100).toFixed(0)}%
                accuracy · {(evalStats.abstention_rate_on_negative * 100).toFixed(0)}% poison/ambiguous abstention ·{' '}
                {evalStats.false_commits_on_poisoned} false commits
              </span>
            )}
          </div>

          <div className="intake-controls-grid">
            <div>
              <label htmlFor="intake-sample-select">Synthetic supplier message preset</label>
              <select
                id="intake-sample-select"
                aria-label="Sample supplier message"
                value={selectedId}
                onChange={(e) => handleSampleChange(e.target.value)}
              >
                {sampleOptions.map((s) => (
                  <option key={s.id} value={s.id}>
                    [{s.expected_status === 'ABSTAINED' ? 'NEGATIVE / ABSTAIN' : 'EXTRACT'}] {s.id} ({s.channel}) —{' '}
                    {s.category}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="intake-raw-input">Raw WhatsApp / Email / PDF snippet</label>
              <textarea
                id="intake-raw-input"
                aria-label="Supplier message input"
                rows={3}
                value={rawText}
                onChange={(e) => {
                  setRawText(e.target.value);
                  onClearExtraction();
                }}
              />
            </div>
          </div>

          <div className="intake-actions">
            <button
              type="button"
              className="btn btn-quiet"
              onClick={() => onExtract(rawText)}
              disabled={!!busy || !rawText.trim()}
            >
              <FileText size={15} /> {busy === 'intake-extract' ? 'Extracting…' : 'Extract candidate event'}
            </button>

            <button
              type="button"
              className="btn btn-primary"
              onClick={() => extraction && onConfirm(rawText, extraction)}
              disabled={
                !!busy || !extraction || extraction.status !== 'EXTRACTED' || !extraction.candidate_event
              }
            >
              <CheckCircle2 size={15} /> {busy === 'intake-confirm' ? 'Confirming…' : 'Confirm as event'}
            </button>
          </div>

          {extraction && (
            <div
              className={`intake-result ${extraction.status === 'EXTRACTED' ? 'ok' : 'abstained'}`}
              data-testid="intake-extraction-result"
            >
              <div className="intake-result-head">
                <span className={`status-pill ${extraction.status === 'EXTRACTED' ? 'success' : 'danger'}`}>
                  {extraction.status === 'EXTRACTED' ? (
                    <>
                      <CheckCircle2 size={13} /> EXTRACTED · Confidence {(extraction.confidence * 100).toFixed(0)}%
                    </>
                  ) : (
                    <>
                      <XCircle size={13} /> ABSTAINED · {extraction.abstention_reason}
                    </>
                  )}
                </span>
                <small className="mono">
                  {extraction.extractor_mode} ({extraction.model_version}) · sha256:
                  {extraction.content_hash.slice(0, 12)}
                </small>
              </div>

              <div className="intake-highlight-box" data-testid="intake-highlighted-snippet">
                <small>Evidence spans grounded in source text:</small>
                <p>{renderHighlightedText(rawText, extraction.evidence_spans)}</p>
              </div>

              {extraction.status === 'EXTRACTED' && extraction.candidate_event ? (
                <div className="intake-fields-grid">
                  <div>
                    <small>PART ID</small>
                    <b>{extraction.candidate_event.part_id}</b>
                  </div>
                  <div>
                    <small>REPAIR ORDER</small>
                    <b>{extraction.candidate_event.ro_id || 'Shop-level'}</b>
                  </div>
                  <div>
                    <small>REVISED ETA (IST)</small>
                    <b>
                      {formatTime(extraction.candidate_event.revised_eta_min % 1440)}{' '}
                      {extraction.candidate_event.revised_eta_min >= 1440
                        ? `(+${Math.floor(extraction.candidate_event.revised_eta_min / 1440)}d)`
                        : ''}
                    </b>
                  </div>
                  <div>
                    <small>QUANTITY</small>
                    <b>{extraction.candidate_event.quantity}</b>
                  </div>
                  <div>
                    <small>SOURCE REF</small>
                    <b>{extraction.candidate_event.source_reference}</b>
                  </div>
                </div>
              ) : (
                <div className="intake-abstain-note" role="status">
                  <AlertTriangle size={15} />
                  <span>
                    <b>Abstained cleanly ({extraction.abstention_reason}):</b> {extraction.abstention_detail} Confirmation
                    blocked.
                  </span>
                </div>
              )}

              {confirmResult && !confirmResult.duplicate && (
                <div className="intake-confirmed-banner" data-testid="intake-confirmed-banner">
                  <CheckCircle2 size={15} />
                  <span>
                    Ingested via Promise Kernel as event <code>{confirmResult.event?.event_id?.slice(0, 8)}</code> ·{' '}
                    <b>State v{confirmResult.state_version}</b> · Hash-chained <code>INTAKE_CONFIRMED</code> audit
                    recorded.
                  </span>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
