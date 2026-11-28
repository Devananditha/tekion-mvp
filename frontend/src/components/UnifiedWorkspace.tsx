import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, Clock3, Factory, RefreshCw, Workflow, RotateCcw, Activity } from 'lucide-react';
import { api } from '../api';

type Any = Record<string, any>;
type View = 'Overview' | 'Workshop' | 'Disruptions' | 'Recovery' | 'Promise tracker' | 'Verification' | 'History & audit' | 'Analytics';
type Row = { job_id: string; start: number; end: number; promise: number; tech: string; bay: string; on_time: boolean; frozen?: boolean };
type Room = { last_disruption?: Any | null; last_arena?: Any | null; plan_version: number; op_time: number; technicians: number; bays: number; orders: number; scheduled: number; metrics: Any; initial_metrics: Any; outbox: Any; meta: Any; proposals: Any[] };
type Proposal = { proposal_id: string; status: string; kind: string; summary: Any; change_set: Any[]; before: Any; after: Any; verification: Any; read_set: Any; expires_at: number };

const pct = (n: any) => Number.isFinite(Number(n)) ? `${Number(n).toFixed(1)}%` : '—';
const clock = (n: number) => { const h = Math.floor((n % 1440) / 60); return `${h % 12 || 12}:${String(Math.floor(n % 60)).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}`; };
const familyName: Record<string, string> = { PARTS_DELAY: 'Parts delay', TECH_ABSENCE: 'Technician absence', BAY_OUTAGE: 'Bay outage' };

export default function UnifiedWorkspace({ view }: { view: View }) {
  const [room, setRoom] = useState<Room | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [audit, setAudit] = useState<Any>({ audit: [], history: [], outbox: [], chain: { valid: false } });
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [disruption, setDisruption] = useState<Any | null>(null);
  const [arena, setArena] = useState<Any | null>(null);
  const [family, setFamily] = useState('PARTS_DELAY');
  const [severity, setSeverity] = useState('standard');
  const [day, setDay] = useState(0);
  const [reason, setReason] = useState('Reviewed the recovered schedule and independent verification.');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const refresh = useCallback(async () => {
    setError('');
    try {
      let current: Room;
      try { current = await api<Room>('/api/v2/rooftop'); }
      catch (e) {
        if (!(e instanceof Error) || !e.message.includes('NO_ROOFTOP')) throw e;
        await api('/api/v2/rooftop', { method: 'POST', body: JSON.stringify({ seed: 7, days: 3, rho: 0.8, profile: 'typical' }) });
        current = await api<Room>('/api/v2/rooftop');
      }
      const [schedule, evidence] = await Promise.all([
        api<{ rows: Row[] }>('/api/v2/rooftop/schedule?limit=1000'),
        api<Any>('/api/v2/rooftop/audit'),
      ]);
      setRoom(current); setRows(schedule.rows || []); setAudit(evidence);
      setDisruption(current.last_disruption || null); setArena(current.last_arena || null);
      const latest = current.proposals?.[current.proposals.length - 1];
      if (latest?.proposal_id) {
        try { setProposal(await api<Proposal>(`/api/v2/rooftop/proposals/${latest.proposal_id}`)); }
        catch { setProposal(null); }
      } else setProposal(null);
    } catch (e) { setError((e as Error).message || 'Could not load rooftop state.'); }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const run = async (label: string, action: () => Promise<void>) => {
    setBusy(label); setError(''); setNotice('');
    try { await action(); }
    catch (e) { setError((e as Error).message || String(e)); }
    finally { setBusy(''); }
  };
  const post = (path: string, body: Any = {}) => api<Any>(path, { method: 'POST', body: JSON.stringify(body) });

  const createProposal = (kind: 'PLAN' | 'RECOVERY') => run(kind.toLowerCase(), async () => {
    const p = await post(kind === 'PLAN' ? '/api/v2/rooftop/plan' : '/api/v2/rooftop/recover', { use_cpsat: true, time_per_day: 2 });
    setProposal(await api<Proposal>(`/api/v2/rooftop/proposals/${p.proposal_id}`));
    setNotice(`${kind === 'PLAN' ? 'Plan' : 'Recovery'} proposal created. Independent verifier ${p.verification?.valid ? 'passed' : 'failed'}.`);
    await refresh();
  });

  const inject = () => run('disrupt', async () => {
    const result = await post('/api/v2/rooftop/disrupt', { family, severity, seed: 42 });
    setDisruption(result); setProposal(null);
    setNotice(`${familyName[family]} recorded. ${result.blast_radius?.invalid_assignments ?? 0} assignments affected; committed plan unchanged until approved recovery.`);
    await refresh();
  });

  const approve = () => {
    if (!proposal) return;
    void run('approve', async () => {
      try {
        const result = await post(`/api/v2/rooftop/proposals/${proposal.proposal_id}/approve`, { decision: 'APPROVE', reason });
        setNotice(`Kernel ${result.code}. Plan v${result.plan_version}; ${result.outbox_events} simulated outbox intents.`);
      } catch (e) {
        await refresh();
        throw e;
      }
      await refresh();
    });
  };

  const reset = () => run('reset', async () => {
    await post('/api/v2/rooftop', { seed: 7, days: 3, rho: 0.8, profile: 'typical' });
    setProposal(null); setDisruption(null); setArena(null);
    setNotice('Synthetic rooftop reset to baseline.');
    await refresh();
  });

  const runArena = () => run('arena', async () => {
    const result = await post('/api/v2/rooftop/arena/run');
    setArena(result);
    setNotice(`Arena: first proposal ${result.first.code}; stale contender ${result.second.code}; no business-state or outbox change on rejection.`);
    await refresh();
  });

  const currentRows = useMemo(() => rows.filter(r => Math.floor(r.start / 1440) === day), [rows, day]);
  const dayCount = Math.max(1, Number(room?.meta?.days || 3));
  const metrics = room?.metrics || {};
  const baseline = room?.initial_metrics || {};
  const late = rows.filter(r => !r.on_time).length;

  return <div className="unified-workspace">
    <div className="page-heading">
      <div><div className="eyebrow">PRAVEX · V2 CANONICAL WORKFLOW</div><h1>{view}</h1><p>One rooftop state across planning, recovery, approval and audit</p></div>
      <div className="heading-actions"><span className="status-pill info">Plan v{room?.plan_version ?? '—'}</span><button className="btn btn-quiet btn-compact" onClick={() => void refresh()} disabled={!!busy}><RefreshCw size={13}/>Refresh</button><button className="btn btn-quiet btn-compact" onClick={reset} disabled={!!busy}><RotateCcw size={13}/>Reset</button></div>
    </div>
    <div className="synthetic-banner"><div className="banner-icon"><Activity size={15}/></div><div><b>SYNTHETIC DATA — DEMONSTRATION ONLY</b><span>Local simulation. Host DMS remains authoritative; no external dispatch.</span></div><span className="scenario-tag">DEMO</span></div>
    {error && <div className="alert error" role="alert"><AlertTriangle size={15}/>{error}</div>}
    {notice && <div className="alert success" role="status"><CheckCircle2 size={15}/>{notice}</div>}
    {busy && <div className="alert info" role="status">{busy === 'arena' ? 'Running deterministic concurrency proof…' : `Running ${busy}…`}</div>}

    {view === 'Overview' && <>
      <div className="stats-grid"><Metric label="Repair orders" value={room?.orders ?? '—'} sub={`${room?.scheduled ?? '—'} assigned`} icon={<Factory size={17}/>} tone="blue"/><Metric label="On-time promises" value={pct(metrics.on_time_all_pct)} sub={`Baseline ${pct(baseline.on_time_all_pct)}`} icon={<Clock3 size={17}/>} tone="green"/><Metric label="Bay utilization" value={pct(metrics.bay_util_pct)} sub={`${room?.bays ?? '—'} bays`} icon={<Workflow size={17}/>} tone="blue"/><Metric label="At-risk / late" value={late} sub={`${metrics.weighted_late_min ?? 0} weighted late minutes`} icon={<AlertTriangle size={17}/>} tone="amber"/></div>
      <div className="workspace-grid"><section className="panel"><SectionTitle title="Current workshop" eyebrow="ROOFTOP SNAPSHOT"/><ScheduleTable rows={rows.slice(0, 10)}/><div className="panel-foot">{rows.length} scheduled assignments <span>All rows from v2 API</span></div></section><section className="panel"><SectionTitle title="Operational actions" eyebrow="SINGLE WORKFLOW"/><div className="workspace-actions"><button className="btn btn-primary" onClick={() => createProposal('PLAN')} disabled={!!busy}>Generate plan</button><button className="btn btn-quiet" onClick={() => createProposal('RECOVERY')} disabled={!!busy}>Recover promises</button><button className="btn btn-quiet" onClick={runArena} disabled={!!busy}>Run live conflict</button></div><SectionTitle title="Recent evidence" eyebrow="AUDIT"/><AuditList items={[...(audit.audit || []), ...(audit.history || [])].slice(-6).reverse()}/></section></div>
    </>}

    {view === 'Workshop' && <section className="panel"><SectionTitle title="Rooftop schedule" eyebrow="BAY · TECHNICIAN · PROMISE"/><div className="workspace-toolbar"><label>Workday<select value={day} onChange={e => setDay(Number(e.target.value))}>{Array.from({length: dayCount}, (_, i) => <option key={i} value={i}>Day {i + 1}</option>)}</select></label><span>{currentRows.length} assignments</span></div><ScheduleTable rows={currentRows}/></section>}

    {view === 'Disruptions' && <div className="workspace-grid"><section className="panel"><SectionTitle title="Inject operational disruption" eyebrow="SYNTHETIC EVENT"/><div className="workspace-form"><label>Disruption family<select value={family} onChange={e => setFamily(e.target.value)}><option value="PARTS_DELAY">Parts delay</option><option value="TECH_ABSENCE">Technician absence</option><option value="BAY_OUTAGE">Bay outage</option></select></label><label>Severity<select value={severity} onChange={e => setSeverity(e.target.value)}><option value="standard">Standard</option><option value="severe">Severe</option></select></label><button className="btn btn-primary" onClick={inject} disabled={!!busy}>Inject disruption</button></div><p className="fine-print">The event changes resource or job facts and invalidates affected read sets. It does not commit a new schedule.</p></section><section className="panel"><SectionTitle title="Disruption impact" eyebrow="BLAST RADIUS"/>{disruption ? <><Metric label="Invalidated assignments" value={disruption.blast_radius?.invalid_assignments ?? 0} sub={disruption.family} icon={<AlertTriangle size={17}/>} tone="amber"/><p className="fine-print">Examples: {(disruption.blast_radius?.example_jobs || []).join(', ') || 'No example assignment returned.'}</p><pre className="workspace-json">{JSON.stringify(disruption.detail || {}, null, 2)}</pre></> : <EmptyState text="No disruption injected in this browser session. Existing persisted audit remains available."/>}</section></div>}

    {view === 'Recovery' && <div className="workspace-grid"><section className="panel"><SectionTitle title="Recovery proposal" eyebrow="PROPOSE · VERIFY · APPROVE"/><div className="workspace-actions"><button className="btn btn-primary" onClick={() => createProposal('RECOVERY')} disabled={!!busy}>Generate recovery</button><button className="btn btn-quiet" onClick={() => createProposal('PLAN')} disabled={!!busy}>Optimise current plan</button></div><div className="comparison"><Metric label="Before" value={pct(proposal?.before?.on_time_all_pct ?? metrics.on_time_all_pct)} sub="On-time promises" icon={<Clock3 size={16}/>} tone="blue"/><Metric label="Proposed" value={pct(proposal?.after?.on_time_all_pct)} sub={proposal?.summary?.engine || 'No proposal yet'} icon={<CheckCircle2 size={16}/>} tone="green"/></div>{proposal && <><div className="panel-foot">{proposal.change_set.length} proposed schedule changes <span>{proposal.status}</span></div><ScheduleTable rows={previewRows(rows, proposal, room?.bays || 12)}/></>}</section><section className="panel"><SectionTitle title="Verifier & approval" eyebrow="KERNEL GATE"/>{proposal ? <><p className={`status-pill ${proposal.verification?.valid ? 'success' : 'danger'}`}>{proposal.verification?.valid ? 'Independent verifier passed' : 'Verifier failed'}</p><p className="fine-print">Checked {proposal.verification?.checked ?? 0} assignments · {proposal.verification?.violation_count ?? 0} violations. The v2 verifier covers readiness/blocked state, technician qualification, bay capability, shift/outage calendars and resource overlap.</p><label className="workspace-label">Approval reason<textarea value={reason} maxLength={500} onChange={e => setReason(e.target.value)} rows={3}/></label><button className="btn btn-primary" onClick={approve} disabled={!!busy || !proposal.verification?.valid || proposal.status !== 'PROPOSED'}>Approve & commit</button></> : <EmptyState text="Generate a recovery proposal to inspect its independent verification and approval gate."/>}</section></div>}

    {view === 'Promise tracker' && <section className="panel"><SectionTitle title="Customer promise tracker" eyebrow="READ-ONLY PROJECTION · SYNTHETIC IDs"/><p className="fine-print">No customer personal data. This view cannot alter the schedule or approve proposals.</p><ScheduleTable rows={rows} customerView/></section>}

    {view === 'Verification' && <div className="workspace-grid"><section className="panel"><SectionTitle title="Independent verification" eyebrow="PLAN EVIDENCE"/>{proposal ? <><p className={`status-pill ${proposal.verification?.valid ? 'success' : 'danger'}`}>{proposal.verification?.valid ? 'PASS' : 'FAIL'} · {proposal.verification?.violation_count ?? 0} violations</p><dl className="workspace-dl"><dt>Proposal</dt><dd>{proposal.proposal_id}</dd><dt>Read-set plan version</dt><dd>{proposal.read_set?.plan_version ?? '—'}</dd><dt>Current plan version</dt><dd>{room?.plan_version ?? '—'}</dd><dt>Proposed changes</dt><dd>{proposal.change_set.length}</dd></dl><p className="fine-print">This build's v2 verifier reports independent schedule constraints, not a fabricated seven-check C1–C7 checklist.</p></> : <EmptyState text="No proposal is available yet."/>}</section><section className="panel"><SectionTitle title="Agent Arena" eyebrow="OPTIMISTIC CONCURRENCY"/><p className="fine-print">Two proposals are created from the same read-set. The first commits; the second must be rejected as stale with no business-state or outbox side effects.</p><button className="btn btn-primary" onClick={runArena} disabled={!!busy}>Run live conflict</button>{arena && <div className="arena-result"><p><b>First:</b> {arena.first.code} · v{arena.first.plan_version}</p><p><b>Second:</b> {arena.second.code}</p><p><b>State hash unchanged:</b> {arena.zero_side_effects ? 'Yes' : 'No'}</p><p><b>Outbox:</b> {arena.before_outbox} → {arena.after_outbox}</p><p><b>Rejection audit events:</b> {arena.rejection_audit_events}</p></div>}</section></div>}

    {view === 'History & audit' && <div className="workspace-grid"><section className="panel"><SectionTitle title="Audit timeline" eyebrow="PERSISTED EVENTS"/><AuditList items={[...(audit.audit || []), ...(audit.history || [])].slice().reverse()}/></section><section className="panel"><SectionTitle title="Hash-chain integrity" eyebrow="REPLAY EVIDENCE"/><p className={`status-pill ${audit.chain?.valid ? 'success' : 'danger'}`}>{audit.chain?.valid ? 'Audit chain valid' : 'Audit chain unavailable / invalid'}</p><dl className="workspace-dl"><dt>Entries checked</dt><dd>{audit.chain?.checked ?? 0}</dd><dt>Chain head</dt><dd className="hash-text">{audit.chain?.head || audit.chain?.reason || '—'}</dd><dt>Outbox intents</dt><dd>{audit.outbox?.length ?? 0} recent</dd></dl><AuditList items={(audit.outbox || []).slice().reverse().slice(0, 8)}/></section></div>}

    {view === 'Analytics' && <><div className="stats-grid"><Metric label="On-time promises" value={pct(metrics.on_time_all_pct)} sub="All generated orders" icon={<Clock3 size={17}/>} tone="green"/><Metric label="Weighted late minutes" value={Number(metrics.weighted_late_min || 0).toLocaleString()} sub="Priority-weighted" icon={<AlertTriangle size={17}/>} tone="amber"/><Metric label="Attainment of ceiling" value={pct(metrics.attainment_of_ceiling_pct)} sub={`Hard ceiling ${pct(metrics.hard_ceiling_all_pct)}`} icon={<Activity size={17}/>} tone="blue"/><Metric label="Assigned" value={pct(metrics.assigned_pct)} sub={`${room?.scheduled ?? 0} / ${room?.orders ?? 0}`} icon={<Factory size={17}/>} tone="violet"/></div><div className="workspace-grid"><section className="panel"><SectionTitle title="Promise performance by priority" eyebrow="CURRENT SCHEDULE"/><table className="workspace-table"><thead><tr><th>Priority</th><th>On time</th></tr></thead><tbody>{Object.entries(metrics.on_time_by_priority_pct || {}).map(([k, v]) => <tr key={k}><td>{k}</td><td>{pct(v)}</td></tr>)}</tbody></table></section><section className="panel"><SectionTitle title="Baseline comparison" eyebrow="SAME ROOFTOP"/><table className="workspace-table"><thead><tr><th>Metric</th><th>Baseline</th><th>Current</th></tr></thead><tbody><tr><td>On-time</td><td>{pct(baseline.on_time_all_pct)}</td><td>{pct(metrics.on_time_all_pct)}</td></tr><tr><td>Weighted late min</td><td>{baseline.weighted_late_min ?? '—'}</td><td>{metrics.weighted_late_min ?? '—'}</td></tr><tr><td>Bay utilization</td><td>{pct(baseline.bay_util_pct)}</td><td>{pct(metrics.bay_util_pct)}</td></tr></tbody></table></section></div></>}
  </div>;
}

function Metric({ label, value, sub, icon, tone }: { label: string; value: any; sub: string; icon: any; tone: string }) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}>{icon}</div><div className="stat-copy"><span>{label}</span><strong>{value}</strong><small>{sub}</small></div></div>;
}
function SectionTitle({ title, eyebrow }: { title: string; eyebrow: string }) { return <div className="section-title"><div><span className="eyebrow">{eyebrow}</span><h2>{title}</h2></div></div>; }
function EmptyState({ text }: { text: string }) { return <div className="workspace-empty">{text}</div>; }
function ScheduleTable({ rows, customerView = false }: { rows: Row[]; customerView?: boolean }) {
  return <div className="workspace-table-wrap"><table className="workspace-table"><thead><tr>{customerView && <th>Customer ref</th>}<th>Repair order</th><th>Technician</th><th>Bay</th><th>Scheduled</th><th>Promise</th><th>Status</th></tr></thead><tbody>{rows.map(r => <tr key={r.job_id}>{customerView && <td>C-{r.job_id.slice(-5)}</td>}<td>{r.job_id}</td><td>{r.tech}</td><td>{r.bay}</td><td>{clock(r.start)} – {clock(r.end)}</td><td>{clock(r.promise)}</td><td><span className={`status-pill ${r.on_time ? 'success' : 'warning'}`}>{r.on_time ? 'On promise' : 'At risk'}</span></td></tr>)}</tbody></table>{!rows.length && <EmptyState text="No scheduled repair orders in this view."/>}</div>;
}
function AuditList({ items }: { items: Any[] }) {
  if (!items.length) return <EmptyState text="No events recorded yet."/>;
  return <div className="workspace-audit">{items.map((item, i) => <div key={`${item.entry_hash || item.proposal_id || item.event || item.code || i}-${i}`}><span className="audit-dot"/><div><b>{item.event || item.code || item.status || 'Event'}</b><small>{[item.actor, item.actor_role, item.reason, item.proposal_id || item.job_id || item.family].filter(Boolean).join(' · ') || 'PRAVEX'}</small></div><time>{item.version ? `v${item.version}` : item.t ? new Date(item.t * 1000).toLocaleTimeString() : ''}</time></div>)}</div>;
}
function previewRows(rows: Row[], proposal: Proposal, bayCount: number): Row[] {
  const changes = new Map(proposal.change_set.map(c => [c.job_id, c]));
  return rows.map(row => {
    const change: any = changes.get(row.job_id);
    if (!change) return row;
    const duration = row.end - row.start;
    const start = Number(change.start);
    return { ...row, start, end: start + duration, tech: `T${String(change.tech + 1).padStart(2, '0')}`, bay: bayLabel(Number(change.bay), bayCount), on_time: start + duration <= row.promise };
  });
}
function bayLabel(index: number, count: number): string {
  const general = Math.max(1, count - 4);
  const id = `B${String(index + 1).padStart(2, '0')}`;
  if (index < general) return id;
  if (index === general) return `${id}-X`;
  if (index === general + 1) return `${id}-ALN`;
  if (index === general + 2) return `${id}-HV`;
  return `${id}-HVY`;
}
