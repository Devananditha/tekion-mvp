import { useState } from 'react';
import { CheckCircle2, LockKeyhole, Play, ShieldCheck, XCircle } from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import { CurrencyCode, Proposal, State } from '../types';
import { formatMoney, formatTime } from '../lib/format';

export default function VerificationPage({
  state,
  proposal,
  arena,
  currency,
  busy,
  onRunArena,
  onOpenApprove,
}: {
  state: State | null;
  proposal: Proposal | null;
  arena: any;
  currency: CurrencyCode;
  busy: string;
  onRunArena: (targetTab?: 'Verification' | 'Agent Arena') => void;
  onOpenApprove: () => void;
}) {
  const constraints = proposal?.verification?.constraints || [
    { constraint_id: 'C1', name: 'Skill and certification' },
    { constraint_id: 'C2', name: 'Parts readiness' },
    { constraint_id: 'C3', name: 'Precedence' },
    { constraint_id: 'C4', name: 'Bay capability' },
    { constraint_id: 'C5', name: 'Operating calendar' },
    { constraint_id: 'C6', name: 'Technician exclusivity' },
    { constraint_id: 'C7', name: 'Bay exclusivity and physical state' },
  ];

  const [showAllReadSet, setShowAllReadSet] = useState(false);

  // Build entity read-set comparison rows (proposal read_set vs live state versions), prioritizing changed & hero entities.
  const heroIds = new Set(['RO-BLR-014', 'RO-104', 'B-08', 'B-04', 'T-04', 'T-12', 'PART-BLR-AWD-SOL', 'PART-SOLENOID']);
  const readSetRows: { group: string; id: string; readVer: number; currentVer: number | string; changed: boolean; isHero: boolean }[] = [];
  if (proposal?.read_set && state) {
    const groups: [string, Record<string, number>][] = [
      ['technicians', Object.fromEntries((state.technicians || []).map((x: any) => [x.id, x.version ?? 1]))],
      ['bays', Object.fromEntries((state.bays || []).map((x: any) => [x.id, x.version ?? 1]))],
      [
        'repair_orders',
        Object.fromEntries((state.repair_orders || []).map((x: any) => [x.id, x.version ?? 1])),
      ],
      [
        'parts',
        Object.fromEntries(Object.entries(state.parts || {}).map(([k, v]: [string, any]) => [k, v.version ?? 1])),
      ],
    ];
    for (const [group, curMap] of groups) {
      const pMap = proposal.read_set[group] || {};
      for (const [id, readVer] of Object.entries(pMap)) {
        const curV = curMap[id] ?? '—';
        readSetRows.push({
          group,
          id,
          readVer: Number(readVer),
          currentVer: curV,
          changed: Number(readVer) !== Number(curV),
          isHero: heroIds.has(id),
        });
      }
    }
    readSetRows.sort((a, b) => {
      if (a.changed !== b.changed) return a.changed ? -1 : 1;
      if (a.isHero !== b.isHero) return a.isHero ? -1 : 1;
      return `${a.group}:${a.id}`.localeCompare(`${b.group}:${b.id}`);
    });
  }
  const visibleReadSetRows = showAllReadSet ? readSetRows : readSetRows.slice(0, 6);

  const sup = proposal?.recovery?.selected_supplier;
  const spend = currency === 'INR' ? Number(sup?.freight_inr ?? sup?.freight ?? 0) : Number(sup?.freight ?? 0);
  const spendLimit = currency === 'INR' ? 12000 : 500;

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">PROMISE KERNEL · SAFETY GATE</span>
          <h1>Verification &amp; governance</h1>
          <p>Feasibility, authority and freshness are separate gates. A model cannot commit.</p>
        </div>
        <div className="heading-actions">
          <button className="btn btn-quiet" onClick={() => onRunArena('Verification')} disabled={!!busy}>
            <Play size={15} />
            {busy === 'arena' ? 'Running arena…' : 'Run Agent Arena (Live Conflict)'}
          </button>
          {proposal && proposal.status !== 'COMMITTED' && proposal.verification?.verdict === 'PASS' && (
            <button className="btn btn-primary" onClick={onOpenApprove} disabled={!!busy}>
              <LockKeyhole size={15} /> Approve &amp; commit
            </button>
          )}
        </div>
      </div>

      <section className="panel plan-panel">
        <SectionTitle eyebrow="INDEPENDENT VERIFIER STAMP" title="C1–C7 hard constraints">
          {proposal?.verification && (
            <span className={`status-pill ${proposal.verification.verdict === 'PASS' ? 'success' : 'danger'}`}>
              VERDICT: {proposal.verification.verdict} · {proposal.verification.verifier_version || 'pravex-verifier/1.0.0'}
            </span>
          )}
        </SectionTitle>
        {proposal?.recovery?.planner_strategy && (
          <p className="fine-print">
            Planner: <code>{proposal.recovery.planner_id}</code> v{proposal.recovery.planner_version} (
            <code>{proposal.recovery.planner_strategy}</code>) · Validation hash:{' '}
            <code>{String(proposal.recovery.validation_hash || '').slice(0, 16)}</code>
          </p>
        )}
        {constraints.map((c: any) => (
          <div className="constraint-row" key={c.constraint_id}>
            <span className={`constraint-check ${c.passed === false ? 'fail' : c.passed === true ? 'pass' : ''}`}>
              {c.passed === false ? (
                <XCircle size={16} />
              ) : c.passed === true ? (
                <CheckCircle2 size={16} />
              ) : (
                <ShieldCheck size={16} />
              )}
            </span>
            <div>
              <b>
                {c.constraint_id} · {c.name}
              </b>
              <small>
                {c.violations?.length
                  ? c.violations.join(' · ')
                  : c.passed === true
                    ? 'Independent sweep-line & capability check passed'
                    : 'Run recovery to verify this constraint against a candidate plan'}
              </small>
            </div>
            <span
              className={`status-pill ${
                c.passed === true ? 'success' : c.passed === false ? 'danger' : 'neutral'
              }`}
            >
              {c.passed === true ? 'PASS' : c.passed === false ? 'FAIL' : 'PENDING'}
            </span>
          </div>
        ))}
      </section>

      <div className="recovery-grid">
        <section className="panel">
          <SectionTitle eyebrow="ENTITY-LEVEL OCC READ-SET" title="Version read vs. version now" />
          {proposal ? (
            <>
              <div className="table-wrap table-wrap-bounded">
                <table>
                  <thead>
                    <tr>
                      <th>Entity Group</th>
                      <th>Entity ID</th>
                      <th>Read Version</th>
                      <th>Current Version</th>
                      <th>Match</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr className={proposal.read_set?.state_version !== state?.state_version ? 'readset-changed-row' : ''}>
                      <td>
                        <b>rooftop_state</b>
                      </td>
                      <td>{state?.scenario_id}</td>
                      <td>v{proposal.read_set?.state_version}</td>
                      <td>
                        v{state?.state_version}
                        {proposal.read_set?.state_version !== state?.state_version && (
                          <span className="version-delta-pill">
                            v{proposal.read_set?.state_version} → v{state?.state_version}
                          </span>
                        )}
                      </td>
                      <td>
                        <span
                          className={`status-pill ${
                            proposal.read_set?.state_version === state?.state_version ? 'success' : 'warning'
                          }`}
                        >
                          {proposal.read_set?.state_version === state?.state_version ? 'CURRENT' : 'UPDATED'}
                        </span>
                      </td>
                    </tr>
                    {visibleReadSetRows.map((r) => (
                      <tr key={`${r.group}-${r.id}`} className={r.changed ? 'readset-changed-row' : ''}>
                        <td>{r.group}</td>
                        <td>
                          <b>{r.id}</b>
                        </td>
                        <td>v{r.readVer}</td>
                        <td>
                          v{r.currentVer}
                          {r.changed && (
                            <span className="version-delta-pill">
                              v{r.readVer} → v{r.currentVer}
                            </span>
                          )}
                        </td>
                        <td>
                          <span className={`status-pill ${!r.changed ? 'success' : 'warning'}`}>
                            {!r.changed ? 'MATCH' : 'UPDATED'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {readSetRows.length > 6 && (
                <div className="readset-toggle-row">
                  <button
                    type="button"
                    className="btn btn-quiet btn-compact"
                    onClick={() => setShowAllReadSet((v) => !v)}
                  >
                    {showAllReadSet
                      ? 'Collapse unchanged entities'
                      : `Show all ${readSetRows.length} read-set entities`}
                  </button>
                </div>
              )}
            </>
          ) : (
            <p className="fine-print">Generate a recovery proposal to inspect its versioned entity read-set.</p>
          )}
        </section>

        <section className="panel">
          <SectionTitle eyebrow="AUTHORISATION &amp; IDENTITY" title="Demo policy &amp; spend guard" />
          <div className="ledger-row">
            <span>Identity Adapter</span>
            <b>Local demo header adapter — not production auth</b>
          </div>
          <div className="ledger-row">
            <span>Active Actor / Role</span>
            <b>demo-manager · service_manager</b>
          </div>
          <div className="ledger-row">
            <span>Spend-Limit Policy ({currency})</span>
            <b>
              {formatMoney(spend, currency)} / {formatMoney(spendLimit, currency)} limit
            </b>
          </div>
          <div className="ledger-row">
            <span>External Side Effects</span>
            <b>SIMULATED_PENDING local outbox only</b>
          </div>
          <p className="fine-print">
            Production auth (OIDC/SSO) is explicitly excluded in this local synthetic demo and recorded as a production
            blocker.
          </p>
        </section>
      </div>

      {arena && (
        <section className="panel arena-result">
          <SectionTitle eyebrow="CONCURRENCY PROOF · CHAPTER 5" title="Agent Arena result">
            <span className="status-pill info">
              CONTENTION: {arena.contention?.shared_resources?.join(' & ') || 'B-04 & T-04'} ·{' '}
              {arena.contention?.overlap_min ?? 105} min overlap
            </span>
          </SectionTitle>
          <div className="arena-grid arena-grid-3">
            <div>
              <span className="status-pill success">FIRST WRITER</span>
              <b>
                {arena.winner.proposer_id === 'agent-beta' ? 'Agent B' : 'Agent A'} (
                {arena.winner.proposal_id.slice(0, 8)})
              </b>
              <strong>Committed once ({arena.winner.commit.outbox_count} outbox intents)</strong>
              <small>
                v{arena.initial_state_version} → v{arena.winner.commit.state_version} · C1–C7{' '}
                {arena.winner.verification || arena.agent_a.verification} ·{' '}
                {(arena.winner.ro104_window || arena.agent_a.ro104_window)
                  ? `${formatTime((arena.winner.ro104_window || arena.agent_a.ro104_window)[0])}–${formatTime(
                      (arena.winner.ro104_window || arena.agent_a.ro104_window)[1]
                    )}`
                  : ''}
              </small>
            </div>
            <div>
              <span className="status-pill danger">
                STALE REJECTED (HTTP {arena.loser.commit?.http_status || arena.loser.http_status || 409})
              </span>
              <b>
                {arena.loser.proposer_id === 'agent-alpha' ? 'Agent A' : 'Agent B'} (
                {arena.loser.proposal_id.slice(0, 8)})
              </b>
              <strong>
                {arena.loser.occ_code || arena.loser.code} ({arena.loser.code})
              </strong>
              <small>
                Expected v{arena.loser.expected_version}; current v{arena.loser.current_version} · 0
                outbox events · Status {arena.loser.original_proposal_status || 'STALE'}
              </small>
            </div>
            {arena.agent_b_replanned && (
              <div>
                <span className="status-pill info">RE-PLANNED ON v{arena.agent_b_replanned.read_set_version}</span>
                <b>
                  {arena.loser.proposer_id === 'agent-alpha' ? 'Agent A New' : 'Agent B New'} (
                  {arena.agent_b_replanned.proposal_id.slice(0, 8)})
                </b>
                <strong>
                  {arena.agent_b_replanned.status} (C1–C7 {arena.agent_b_replanned.verification})
                </strong>
                <small>
                  Brand-new proposal from v{arena.agent_b_replanned.read_set_version} · Never silently amended · Not
                  auto-committed
                </small>
              </div>
            )}
          </div>
          <p className="fine-print">
            {arena.expected || 'The stale contender creates no business-state mutation and no outbox event.'}
          </p>
        </section>
      )}

      <div className="guard-note">
        <LockKeyhole size={18} />
        <div>
          <b>Fresh-State Guard</b>
          <p>
            Proposal read-sets are revalidated entity-by-entity immediately inside the SQLite transaction. A stale
            proposal returns HTTP 409 (STALE_READ_SET / OCC_VERSION_MISMATCH) and is rejected without outbox effects.
          </p>
        </div>
      </div>
    </>
  );
}
