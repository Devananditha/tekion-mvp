import { CheckCircle2, History, RefreshCw, ShieldCheck, XCircle } from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import { ChainVerification, CurrencyCode, Metrics } from '../types';
import { formatMoney, formatSignedMoney, formatTime } from '../lib/format';

function formatAuditTime(iso?: string | null, isInr = true): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return String(iso);
  return `${dt.toLocaleString('en-IN', {
    timeZone: isInr ? 'Asia/Kolkata' : undefined,
    day: '2-digit',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
    hour12: true,
  })}${isInr ? ' IST' : ''}`;
}

export default function HistoryAuditPage({
  replay,
  metrics,
  chainVerification,
  currency,
  busy,
  onRefreshReplay,
  onVerifyChain,
  onReconcileOutbox,
}: {
  replay: any;
  metrics: Metrics | null;
  chainVerification: ChainVerification | null;
  currency: CurrencyCode;
  busy: string;
  onRefreshReplay: () => void;
  onVerifyChain: () => void;
  onReconcileOutbox: () => void;
}) {
  const isInr = currency === 'INR';
  const replayLedger = replay?.ledger || metrics?.ledger;
  const uncertainCount = replay?.outbox_summary?.UNCERTAIN ?? 0;

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">TRACEABLE DECISIONS · HASH-CHAINED AUDIT</span>
          <h1>History &amp; audit</h1>
          <p>Baseline vs recovered arithmetic, hash-chained audit verification, and simulated outbox intents.</p>
        </div>
        <div className="heading-actions">
          <button className="btn btn-quiet" onClick={onVerifyChain} disabled={!!busy}>
            <ShieldCheck size={15} /> {busy === 'chain' ? 'Verifying…' : 'Verify hash chain'}
          </button>
          <button className="btn btn-quiet" onClick={onRefreshReplay} disabled={!!busy}>
            <RefreshCw size={15} /> Refresh trace
          </button>
        </div>
      </div>

      {chainVerification && (
        <section className={`panel plan-panel ${chainVerification.valid ? 'commit-panel' : 'stale-panel'}`}>
          <SectionTitle eyebrow={`HASH CHAIN VERIFIER (${chainVerification.scope})`} title="Audit chain integrity">
            <span className={`status-pill ${chainVerification.valid ? 'success' : 'danger'}`}>
              {chainVerification.valid ? (
                <>
                  <CheckCircle2 size={12} /> VALID ({chainVerification.checked_records} records)
                </>
              ) : (
                <>
                  <XCircle size={12} /> TAMPERED AT ROW #{chainVerification.broken_at_id}
                </>
              )}
            </span>
          </SectionTitle>
          <p className="fine-print">
            Head SHA-256 hash: <code>{chainVerification.head_hash}</code> · Scope: {chainVerification.scope}
          </p>
        </section>
      )}

      {replay ? (
        <>
          {replayLedger && (
            <section className="panel replay-compare">
              <SectionTitle eyebrow={`PAIRED LEDGER COMPARISON (${currency})`} title="Baseline vs. recovered replay" />
              <div className="replay-grid">
                <div className="replay-col">
                  <span className="status-pill warning">UNMITIGATED BASELINE</span>
                  <b>
                    {formatTime(replayLedger.baseline.critical_completion_min)} (Tick{' '}
                    {replayLedger.baseline.critical_completion_tick})
                  </b>
                  <small>
                    Heavy-bay blocked: {replayLedger.baseline.heavy_bay_blocked_min} min · Promise{' '}
                    {formatTime(replayLedger.baseline.critical_promise_min)}{' '}
                    {replayLedger.baseline.critical_promise_met ? 'met' : 'missed'}
                  </small>
                  <div className="replay-math">
                    {formatMoney(isInr ? replayLedger.baseline.gross_inr : replayLedger.baseline.gross_usd, currency)} gross −{' '}
                    {formatMoney(isInr ? replayLedger.baseline.lateness_inr : replayLedger.baseline.lateness_usd, currency)}{' '}
                    lateness ={' '}
                    <b>
                      {formatMoney(
                        isInr ? replayLedger.baseline.net_objective_inr : replayLedger.baseline.net_objective_usd,
                        currency
                      )}
                    </b>
                  </div>
                </div>
                <div className="replay-col">
                  <span className="status-pill success">RECOVERED PLAN</span>
                  <b>
                    {formatTime(replayLedger.recovered.critical_completion_min)} (Tick{' '}
                    {replayLedger.recovered.critical_completion_tick})
                  </b>
                  <small>
                    Heavy-bay blocked: {replayLedger.recovered.heavy_bay_blocked_min} min (
                    {replayLedger.delta.heavy_bay_blocked_avoided_min} min avoided) · Promise{' '}
                    {replayLedger.recovered.critical_promise_met ? 'met' : 'missed'}
                  </small>
                  <div className="replay-math">
                    {formatMoney(isInr ? replayLedger.recovered.gross_inr : replayLedger.recovered.gross_usd, currency)} gross −{' '}
                    {formatMoney(
                      isInr ? replayLedger.recovered.lateness_inr : replayLedger.recovered.lateness_usd,
                      currency
                    )}{' '}
                    lateness −{' '}
                    {formatMoney(
                      isInr ? replayLedger.recovered.freight_inr : replayLedger.recovered.freight_usd,
                      currency
                    )}{' '}
                    freight ={' '}
                    <b className="text-green">
                      {formatMoney(
                        isInr ? replayLedger.recovered.net_objective_inr : replayLedger.recovered.net_objective_usd,
                        currency
                      )}{' '}
                      (
                      {formatSignedMoney(
                        isInr
                          ? replayLedger.delta.net_objective_delta_inr
                          : replayLedger.delta.net_objective_delta_usd,
                        currency
                      )}{' '}
                      Δ)
                    </b>
                  </div>
                </div>
              </div>
            </section>
          )}

          <section className="panel outbox-section">
            <SectionTitle eyebrow="LOCAL SIMULATED DISPATCH" title={`Outbox intents (${replay.outbox.length})`}>
              {uncertainCount > 0 && (
                <button className="btn btn-quiet btn-compact" onClick={onReconcileOutbox} disabled={!!busy}>
                  Reconcile {uncertainCount} uncertain
                </button>
              )}
            </SectionTitle>
            {replay.outbox.length > 0 ? (
              <div className="outbox-grid">
                {replay.outbox.map((o: any, i: number) => (
                  <div className="outbox-card" key={`${o.proposal_id}-${o.action_type}-${i}`}>
                    <div className="outbox-card-head">
                      <b>{o.action_type}</b>
                      <span className="status-pill info">{o.status}</span>
                    </div>
                    <small>
                      Proposal {o.proposal_id.slice(0, 8)} · {o.payload?.note || 'Local simulated intent'}
                    </small>
                  </div>
                ))}
              </div>
            ) : (
              <p className="fine-print">
                Zero outbox intents recorded. Approve a verified, fresh proposal to record local simulated intents.
              </p>
            )}
          </section>

          <section className="panel plan-panel">
            <SectionTitle eyebrow="DECISION TRACE" title="Replay ledger" />
            <div className="trace-list">
              {[
                ...(replay.events || []).map((x: any) => ({
                  label: 'EVENT INGESTED',
                  detail: `${x.event_type} · ${x.target}`,
                  time: x.observed_at || x.created_at,
                })),
                ...(replay.proposals || []).map((x: any) => {
                  const ts = x.created_at || x.verification?.checked_at || x.expires_at;
                  const prefix = !x.created_at && !x.verification?.checked_at && x.expires_at ? 'Expires ' : '';
                  return {
                    label: `PROPOSAL ${x.status}`,
                    detail: `${x.proposer_id} · ${x.proposal_id.slice(0, 8)}`,
                    time: ts,
                    prefix,
                  };
                }),
                ...(replay.audit || []).map((x: any) => ({
                  label: `${x.seq ? `#${x.seq} · ` : ''}${x.event_type}`,
                  detail: `${x.payload?.reason || x.payload?.message || x.actor?.actor_id || ''}${
                    x.record_hash ? ` · sha256:${x.record_hash.slice(0, 12)}` : ''
                  }`,
                  time: x.created_at,
                })),
                ...(replay.outbox || []).map((x: any) => ({
                  label: `OUTBOX ${x.status}`,
                  detail: x.action_type,
                  time: x.created_at,
                })),
              ].map((x: any, i) => (
                <div className="trace-item" key={i}>
                  <span className="trace-dot" />
                  <div>
                    <b>{x.label}</b>
                    <small>{String(x.detail || '')}</small>
                  </div>
                  <time>{x.time ? `${x.prefix || ''}${formatAuditTime(x.time, isInr)}` : ''}</time>
                </div>
              ))}
            </div>
          </section>

          <section className="panel">
            <SectionTitle eyebrow="CURRENT SNAPSHOT" title={`State version ${replay.state.state_version}`} />
            <p className="fine-print">
              Snapshot hash · {replay.state.snapshot_hash} · Identity: {replay.identity_adapter}
            </p>
            <div className="impact-strip">
              <div>
                <small>PROPOSALS</small>
                <b>{replay.proposals.length}</b>
              </div>
              <div>
                <small>AUDIT RECORDS</small>
                <b>{replay.audit.length}</b>
              </div>
              <div>
                <small>OUTBOX INTENTS</small>
                <b>{replay.outbox.length}</b>
              </div>
              <div>
                <small>INGESTED EVENTS</small>
                <b>{replay.events.length}</b>
              </div>
            </div>
          </section>
        </>
      ) : (
        <div className="empty-state">
          <History size={24} />
          <p>Load the replay ledger to inspect decisions and hash-chained audit records.</p>
          <button className="btn btn-primary" onClick={onRefreshReplay}>
            Load replay
          </button>
        </div>
      )}
    </>
  );
}
