import { useEffect, useState } from 'react';
import { api } from '../api';
import StatCard from './StatCard';
import SectionTitle from './SectionTitle';

/* eslint-disable @typescript-eslint/no-explicit-any */
type Any = any;
const pct = (n?: number | null) => (n === undefined || n === null ? '—' : `${n.toFixed(1)}%`);

export default function EnginePanel() {
  const [plan, setPlan] = useState<Any>(null);
  const [rec, setRec] = useState<Any>(null);
  const [quote, setQuote] = useState<Any>(null);
  const [assure, setAssure] = useState<Any>(null);
  const [room, setRoom] = useState<Any>(null);
  const [prop, setProp] = useState<Any>(null);
  const [log, setLog] = useState<string[]>([]);
  const [busy, setBusy] = useState<string>('');
  const [err, setErr] = useState<string>('');
  const [family, setFamily] = useState('BAY_OUTAGE');
  const [severity, setSeverity] = useState('severe');

  const note = (s: string) => setLog((l) => [s, ...l].slice(0, 12));
  const load = async (m: string, set: (x: Any) => void) => { try { set(await api(`/api/v2/benchmarks/${m}`)); } catch { set(null); } };
  useEffect(() => { void load('plan', setPlan); void load('recover', setRec); void load('quote', setQuote); void load('assure', setAssure); }, []);

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label); setErr('');
    try { await fn(); } catch (e: Any) { setErr(String(e.message || e)); note(`✗ ${label}: ${e.message}`); } finally { setBusy(''); }
  };
  const post = (path: string, body: Any = {}) => api<Any>(path, { method: 'POST', body: JSON.stringify(body) });

  const head = plan?.cells?.[0];
  const pe = head?.summary?.['PRAVEX-E'];
  const sev = rec?.cells ?? {};
  const recKeys = Object.keys(sev).filter((k) => k.startsWith('standard'));
  const recMin = recKeys.length ? Math.min(...recKeys.map((k) => sev[k].policies['PRAVEX-E'].preservation_pct_pooled)) : undefined;
  const q = quote?.summary?.['QUOTER-v2'];
  const a = assure?.summary;

  return (
    <>
      <section className="panel">
        <SectionTitle eyebrow="ENGINE ENSEMBLE · SYNTHETIC" title="Three modules, measured from this build" />
        <div className="stats-grid">
          <StatCard label="PLAN · on-time (requested promises)" value={pct(pe?.mean)} sub={head ? `FIFO-v1 ${pct(head.summary['FIFO-v1'].mean)} · ceiling ${pct(head.summary.ceiling.mean)} · ${head.seeds.length} seeds` : 'run make engine-bench'} icon="⏱" tone="green" />
          <StatCard label="RECOVER · promises preserved" value={pct(recMin)} sub="worst of 3 disruption families, standard severity" icon="⚡" tone="blue" />
          <StatCard label="ASSURE · quote adherence" value={pct(q?.quote_adherence_pct)} sub={q ? `${pct(q.quote_within_request_pct)} of quotes ≤ customer ask` : '—'} icon="✔" tone="violet" />
          <StatCard label="ASSURE · kernel fault detection" value={pct(a?.detection_rate_pct)} sub={a ? `${a.fault_trials} injected faults · ${a.side_effect_leaks} side-effect leaks · ${a.false_rejection_rate_pct}% false rejects` : '—'} icon="🛡" tone="amber" />
        </div>
        <p className="fine-print">Synthetic workload, assumed distributions — not dealer data. “On-time” is the share of ALL generated orders finishing by the customer-requested promise; the empty-shop ceiling is an upper bound, not a target. Full tables: docs/BENCHMARK_V4.md.</p>
      </section>

      {head && (
        <section className="panel">
          <SectionTitle eyebrow="MODULE 1 · PLAN" title="On-time promises by engine (typical promises, load 0.8)" />
          <div className="table-wrap"><table><thead><tr><th>POLICY</th><th>MEAN</th><th>MEDIAN</th><th>P10–P90</th><th>CRITICAL ORDERS</th><th>VERIFIED</th><th>SECONDS/1,500 ORDERS</th></tr></thead><tbody>
            {['FIFO-v1', 'EDD-v1', 'EDD-PF', 'PF+repair', 'PRAVEX-E'].map((k) => (
              <tr key={k}><td><b>{k}</b></td><td>{pct(head.summary[k].mean)}</td><td>{pct(head.summary[k].median)}</td><td>{head.summary[k].p10}–{head.summary[k].p90}</td>
                <td>{head.critical_on_time_mean[k] !== undefined ? pct(head.critical_on_time_mean[k]) : '—'}</td><td>{head.verified_runs[k]}</td><td>{head.runtime_s_mean[k]}</td></tr>))}
          </tbody></table></div>
          <p className="fine-print">Paired gain vs FIFO-v1: +{head.paired_gain_vs_FIFO_v1.mean} pts (±{head.paired_gain_vs_FIFO_v1.ci95_half}), wins {head.paired_gain_vs_FIFO_v1.wins}/{head.paired_gain_vs_FIFO_v1.n}. Gain over greedy promise-first alone: +{head.paired_gain_vs_EDD_PF.mean} pts (±{head.paired_gain_vs_EDD_PF.ci95_half}), wins {head.paired_gain_vs_EDD_PF.wins}/{head.paired_gain_vs_EDD_PF.n}. Seeds ≥ 90%: {head.share_of_seeds_ge_90}%.</p>
        </section>
      )}

      {recKeys.length > 0 && (
        <section className="panel">
          <SectionTitle eyebrow="MODULE 2 · RECOVER" title="Disruption recovery by family" />
          <div className="table-wrap"><table><thead><tr><th>FAMILY · SEVERITY</th><th>TRIALS</th><th>PATCH</th><th>FIFO REPLAN</th><th>PRAVEX-E</th><th>THREATENED SAVED</th><th>GAIN VS PATCH</th></tr></thead><tbody>
            {Object.values(sev).map((c: Any) => (
              <tr key={c.severity + c.family}><td><b>{c.family}</b><small className="table-sub">{c.severity}</small></td><td>{c.trials}</td>
                <td>{pct(c.policies.PATCH.preservation_pct_pooled)}</td><td>{pct(c.policies.FIFO.preservation_pct_pooled)}</td><td><b>{pct(c.policies['PRAVEX-E'].preservation_pct_pooled)}</b></td>
                <td>{pct(c.policies['PRAVEX-E'].saved_of_threatened_pct_pooled)} <small className="table-sub">of {c.policies.PATCH.threatened_pooled}</small></td>
                <td>{c.paired_gain_vs_PATCH_pts.mean >= 0 ? '+' : ''}{c.paired_gain_vs_PATCH_pts.mean} pts</td></tr>))}
          </tbody></table></div>
          <p className="fine-print">Preservation = on-time orders after disruption ÷ on-time orders in the pre-disruption plan (window = work not yet started). A manual PATCH already preserves most promises under mild disruption; the engine’s edge shows in severe cases and in weighted lateness.</p>
        </section>
      )}

      {a && (
        <section className="panel">
          <SectionTitle eyebrow="MODULE 3 · ASSURE" title="Promise Kernel fault injection" />
          <div className="table-wrap"><table><thead><tr><th>FAULT</th><th>TRIALS</th><th>REJECTED</th><th>LEAKS</th><th>CODE</th></tr></thead><tbody>
            {Object.entries(assure.faults).map(([k, v]: [string, Any]) => (<tr key={k}><td><b>{k}</b></td><td>{v.trials}</td><td>{v.rejected}</td><td>{v.side_effect_leaks}</td><td>{v.expected_code}</td></tr>))}
          </tbody></table></div>
          <p className="fine-print">Contention: {assure.contention.rounds_with_exactly_one_commit}/{assure.contention.rounds} rounds with exactly one commit. Mutation check (checks disabled one at a time): {assure.mutation_check ? Object.entries(assure.mutation_check).map(([k, v]: [string, Any]) => `${k}→${pct(v.detection_rate_pct)}`).join(', ') : 'n/a'} — the suite notices a weakened kernel.</p>
        </section>
      )}

      <section className="panel">
        <SectionTitle eyebrow="LIVE · END TO END" title="Plan → verify → approve → disrupt → recover, through the kernel" />
        <div className="heading-actions" style={{ flexWrap: 'wrap', marginBottom: 14 }}>
          <button className="btn btn-primary" disabled={!!busy} onClick={() => run('create', async () => { const r = await post('/api/v2/rooftop', { seed: 7, days: 3 }); setRoom(r); setProp(null); note(`Rooftop created: ${r.orders} orders, as-is on-time ${pct(r.metrics.on_time_all_pct)}`); })}>1 · Load rooftop</button>
          <button className="btn btn-quiet" disabled={!!busy || !room} onClick={() => run('plan', async () => { const r = await post('/api/v2/rooftop/plan', { time_per_day: 2 }); setProp(r); note(`Engine proposal: ${r.changes} changes, ${pct(r.before.on_time_all_pct)} → ${pct(r.after.on_time_all_pct)} (${r.engine}), verifier ${r.verification.valid ? 'PASS' : 'FAIL'}`); })}>2 · Plan (A+B+C)</button>
          <button className="btn btn-quiet" disabled={!!busy || !prop} onClick={() => run('approve', async () => { const r = await post(`/api/v2/rooftop/proposals/${prop.proposal_id}/approve`, { reason: 'UI approval' }); setRoom(await api('/api/v2/rooftop')); setProp(null); note(`Kernel: ${r.code}, plan v${r.plan_version}, ${r.outbox_events} outbox intents`); })}>3 · Approve & commit</button>
          <select value={family} onChange={(e) => setFamily(e.target.value)} className="btn btn-quiet"><option>PARTS_DELAY</option><option>TECH_ABSENCE</option><option>BAY_OUTAGE</option></select>
          <select value={severity} onChange={(e) => setSeverity(e.target.value)} className="btn btn-quiet"><option>standard</option><option>severe</option></select>
          <button className="btn btn-quiet" disabled={!!busy || !room} onClick={() => run('disrupt', async () => { const r = await post('/api/v2/rooftop/disrupt', { family, severity }); setRoom(await api('/api/v2/rooftop')); note(`${family}: ${r.blast_radius.invalid_assignments} invalid bookings; manual patch → ${pct(r.unmitigated_metrics.on_time_all_pct)}`); })}>4 · Inject disruption</button>
          <button className="btn btn-quiet" disabled={!!busy || !room} onClick={() => run('recover', async () => { const r = await post('/api/v2/rooftop/recover', { time_per_day: 2 }); setProp(r); note(`Recovery proposal: ${r.changes} changes → ${pct(r.after.on_time_all_pct)} (${r.engine}), verifier ${r.verification.valid ? 'PASS' : 'FAIL'}`); })}>5 · Recover</button>
          <button className="btn btn-quiet" disabled={!!busy} onClick={() => run('assure', async () => { const r = await post('/api/v2/assure/run?trials=10'); setAssure(r); note(`Live fault run: ${r.summary.faults_rejected}/${r.summary.fault_trials} rejected, ${r.summary.side_effect_leaks} leaks`); })}>Run fault injection</button>
        </div>
        {busy && <div className="alert success">Running {busy}… (CP-SAT, deterministic budget)</div>}
        {err && <div className="alert error">{err}</div>}
        {room && (
          <div className="stats-grid">
            <StatCard label="Committed on-time" value={pct(room.metrics.on_time_all_pct)} sub={`as-is was ${pct(room.initial_metrics.on_time_all_pct)}`} icon="⏱" tone="green" />
            <StatCard label="Plan version" value={`v${room.plan_version}`} sub={room.metrics.valid ? 'schedule verified' : 'INVALID — recover'} icon="#" tone="blue" />
            <StatCard label="Outbox intents" value={String(room.outbox.events)} sub="simulated, idempotent" icon="✉" tone="violet" />
            <StatCard label="CRITICAL on-time" value={pct(room.metrics.on_time_by_priority_pct?.CRITICAL)} sub={`${room.orders} orders · ${room.technicians} techs · ${room.bays} bays`} icon="!" tone="amber" />
          </div>
        )}
        <div className="trace-list">{log.map((l, i) => (<div className="trace-item" key={i}><span className="trace-dot" /><div><b>{l}</b></div></div>))}</div>
      </section>
    </>
  );
}
