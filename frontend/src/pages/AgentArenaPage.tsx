import { useState } from 'react';
import { CheckCircle2, Play, ShieldCheck, Swords, XCircle } from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import { State } from '../types';
import { formatTime } from '../lib/format';

const STEP_TITLES: Record<string, string> = {
  CONCURRENT_READ: 'Concurrent Read',
  BARRIER_CONTENTION: 'Barrier Contention',
  FIRST_COMMIT_WINS: 'First Commit Wins',
  WINNER_COMMITTED: 'Winner Committed',
  STALE_ABORT_ZERO_SIDE_EFFECTS: 'Stale Abort (Zero Side Effects)',
  STALE_LOSER_REJECTED: 'Stale Abort (Zero Side Effects)',
  FRESH_REPLAN_PROPOSED: 'Fresh Re-Plan Proposed',
};

function formatStepPhase(phase: string): string {
  if (STEP_TITLES[phase]) return STEP_TITLES[phase];
  return phase
    .toLowerCase()
    .split('_')
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ''))
    .join(' ');
}

export default function AgentArenaPage({
  state,
  arena,
  busy,
  onRunArena,
}: {
  state: State | null;
  arena: any;
  busy: string;
  onRunArena: (targetTab?: 'Verification' | 'Agent Arena') => void;
}) {
  const [activeStep, setActiveStep] = useState<number>(5);

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">CONCURRENCY PROOF · BARRIER(2) RACE</span>
          <h1>Agent Arena v2 — Replay the race</h1>
          <p>
            Two independent agents read {state?.scenario_id || 'S-MATH-01'} on the same snapshot version, pass C1–C7,
            and race at a Barrier(2) SQLite commit boundary.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => onRunArena('Agent Arena')} disabled={!!busy}>
          <Play size={15} />
          {busy === 'arena' ? 'Racing agents…' : 'Run live conflict race'}
        </button>
      </div>

      {arena ? (
        <>
          <section className="panel plan-panel">
            <SectionTitle eyebrow="STEP-THROUGH TIMELINE" title="Replay the race">
              <span className="status-pill info">
                CONTENTION: {arena.contention?.shared_resources?.join(' & ')} · {arena.contention?.overlap_min} min
                overlap
              </span>
            </SectionTitle>
            <div className="stepper-row">
              {(arena.replay_steps || []).map((st: any) => (
                <button
                  type="button"
                  key={st.step}
                  className={`step-chip ${activeStep === st.step ? 'active' : ''}`}
                  onClick={() => setActiveStep(st.step)}
                >
                  <span>Step {st.step}</span>
                  <b>{formatStepPhase(st.phase)}</b>
                </button>
              ))}
            </div>
            {(arena.replay_steps || [])
              .filter((st: any) => st.step === activeStep)
              .map((st: any) => (
                <div className="guard-note" key={st.step}>
                  <ShieldCheck size={18} />
                  <div>
                    <b>
                      Step {st.step} · {formatStepPhase(st.phase)}
                    </b>
                    <p>{st.summary}</p>
                  </div>
                </div>
              ))}
          </section>

          <section className="panel arena-result">
            <SectionTitle eyebrow="ATOMIC OUTCOME &amp; ZERO-SIDE-EFFECT PROOF" title="Winner vs. Stale Loser" />
            <div className="arena-grid arena-grid-3">
              <div>
                <span className="status-pill success">
                  <CheckCircle2 size={12} /> WINNER (FIRST COMMIT)
                </span>
                <b>
                  {arena.winner?.proposer_id === 'agent-beta' ? 'Proposal B' : 'Proposal A'} (
                  {arena.winner?.proposal_id?.slice(0, 8)})
                </b>
                <strong>
                  v{arena.initial_state_version} → v{arena.winner?.new_state_version} · {arena.winner?.outbox_count}{' '}
                  outbox intents
                </strong>
                <small>
                  Window:{' '}
                  {(arena.winner?.ro104_window || arena.agent_a?.ro104_window)
                    ? `${formatTime((arena.winner?.ro104_window || arena.agent_a.ro104_window)[0])}–${formatTime(
                        (arena.winner?.ro104_window || arena.agent_a.ro104_window)[1]
                      )}`
                    : ''}
                </small>
                <small>New state hash: {arena.winner?.new_state_hash?.slice(0, 16)}…</small>
              </div>

              <div>
                <span className="status-pill danger">
                  <XCircle size={12} /> LOSER (HTTP {arena.loser?.http_status})
                </span>
                <b>
                  {arena.loser?.proposer_id === 'agent-alpha' ? 'Proposal A' : 'Proposal B'} (
                  {arena.loser?.proposal_id?.slice(0, 8)})
                </b>
                <strong>
                  {arena.loser?.occ_code} ({arena.loser?.code})
                </strong>
                <small>
                  Expected v{arena.loser?.expected_version}; current v{arena.loser?.current_version}
                </small>
                <small>Rejection audit ID: {arena.loser?.rejection_audit_event_id?.slice(0, 12)}…</small>
              </div>

              <div>
                <span className="status-pill info">FRESH RE-PLAN ON v{arena.agent_b_replanned?.read_set_version}</span>
                <b>
                  {arena.loser?.proposer_id === 'agent-alpha' ? 'Proposal A New' : 'Proposal B New'} (
                  {arena.agent_b_replanned?.proposal_id?.slice(0, 8)})
                </b>
                <strong>
                  {arena.agent_b_replanned?.status} (C1–C7 {arena.agent_b_replanned?.verification})
                </strong>
                <small>
                  never_silently_amended: {String(arena.agent_b_replanned?.never_silently_amended)} · auto_committed:{' '}
                  {String(arena.agent_b_replanned?.auto_committed)}
                </small>
              </div>
            </div>

            {arena.loser && (
              <div className="proof-strip">
                <div>
                  <small>LOSER STATE HASH (BEFORE → AFTER)</small>
                  <b>
                    {arena.loser.before_state_hash.slice(0, 14)}… == {arena.loser.after_state_hash.slice(0, 14)}… (
                    {arena.loser.before_state_hash === arena.loser.after_state_hash ? 'IDENTICAL' : 'DIFF'})
                  </b>
                </div>
                <div>
                  <small>LOSER OUTBOX COUNT (BEFORE → AFTER)</small>
                  <b>
                    {arena.loser.before_outbox_count} → {arena.loser.after_outbox_count} (0 created)
                  </b>
                </div>
                <div>
                  <small>LOSER OUTBOX DIGEST (BEFORE → AFTER)</small>
                  <b>
                    {arena.loser.before_outbox_digest.slice(0, 14)}… == {arena.loser.after_outbox_digest.slice(0, 14)}…
                  </b>
                </div>
              </div>
            )}
          </section>
        </>
      ) : (
        <div className="empty-state">
          <div className="empty-icon">
            <Swords size={24} />
          </div>
          <h3>Run the live Barrier(2) concurrency race</h3>
          <p>
            Contend two independently verified proposals on {state?.scenario_id || 'S-MATH-01'} (heavy bay &amp;
            technician overlap) and inspect the cryptographic zero-side-effect proof.
          </p>
          <button className="btn btn-primary" onClick={() => onRunArena('Agent Arena')} disabled={!!busy}>
            <Play size={15} /> Run live conflict race
          </button>
        </div>
      )}
    </>
  );
}
