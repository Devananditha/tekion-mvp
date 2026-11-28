import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import {
  Activity, AlertTriangle, ArrowRight, CheckCircle2, Clock3,
  Factory, Gauge, RefreshCw, RotateCcw, ShieldCheck, Wrench,
  Zap, CircleCheck, CircleX, CalendarDays, ClipboardCheck, Workflow,
} from 'lucide-react';
import { api } from '../api';

type Any = Record<string, any>;
type ScheduleRow = { job_id: string; start: number; end: number; promise: number; tech: string; bay: string; on_time: boolean; frozen: boolean };
type Rooftop = { last_disruption?: Any | null; plan_version: number; op_time: number; technicians: number; bays: number; orders: number; scheduled: number; metrics: Any; initial_metrics: Any; outbox: Any; meta: Any; proposals: Any[] };
type Proposal = { proposal_id: string; kind: string; status: string; changes: number; change_set: Any[]; engine: string; engine_log: Any; before: Any; after: Any; verification: Any; read_set: Any; expires_at: number; cpsat_days?: Any[] };

const pct = (n?: number) => Number.isFinite(n) ? `${Number(n).toFixed(1)}%` : '—';
const mins = (n?: number) => Number.isFinite(n) ? `${Math.round(Number(n)).toLocaleString()} min` : '—';
const clock = (n: number) => `${Math.floor(n / 60) % 12 || 12}:${String(Math.floor(n % 60)).padStart(2, '0')} ${Math.floor(n / 60) % 24 >= 12 ? 'PM' : 'AM'}`;
const FAMILY_LABEL: Record<string, string> = { PARTS_DELAY: 'Supplier parts delay', TECH_ABSENCE: 'Technician absence', BAY_OUTAGE: 'Bay / lift outage' };
const technicianId = (index: number) => `T${String(index + 1).padStart(2, '0')}`;
const bayId = (index: number, count: number) => {
  const general = Math.max(1, count - 4);
  const id = `B${String(index + 1).padStart(2, '0')}`;
  if (index < general) return id;
  if (index === general) return `${id}-X`;
  if (index === general + 1) return `${id}-ALN`;
  if (index === general + 2) return `${id}-HV`;
  return `${id}-HVY`;
};

export default function OperationsHub() {
  const [room, setRoom] = useState<Rooftop | null>(null);
  const [rows, setRows] = useState<ScheduleRow[]>([]);
  const [audit, setAudit] = useState<Any[]>([]);
  const [auditChain, setAuditChain] = useState<Any>({ valid: false, checked: 0 });
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [disruption, setDisruption] = useState<Any | null>(null);
  const [family, setFamily] = useState('PARTS_DELAY');
  const [severity, setSeverity] = useState('standard');
  const [day, setDay] = useState(0);
  const [scheduleView, setScheduleView] = useState<'current' | 'recovered'>('current');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [approvalOpen, setApprovalOpen] = useState(false);
  const [reason, setReason] = useState('Reviewed the recovered plan and independent verification.');

  const refresh = useCallback(async () => {
    setError('');
    try {
      let current: Rooftop;
      try {
        current = await api<Rooftop>('/api/v2/rooftop');
      } catch (e) {
        if (!(e instanceof Error) || !e.message.includes('NO_ROOFTOP')) throw e;
        await api('/api/v2/rooftop', { method: 'POST', body: JSON.stringify({ seed: 7, days: 3, rho: 0.8, profile: 'typical' }) });
        current = await api<Rooftop>('/api/v2/rooftop');
      }
      const [schedule, evidence] = await Promise.all([
        api<{ rows: ScheduleRow[] }>('/api/v2/rooftop/schedule?limit=600'),
        api<Any>('/api/v2/rooftop/audit'),
      ]);
      setRoom(current);
      setDisruption(current.last_disruption || null);
      setRows(schedule.rows || []);
      setAuditChain(evidence.chain || { valid: false, checked: 0 });
      setAudit([...(evidence.audit || []).map((x: Any) => ({ ...x, kind: 'audit' })), ...(evidence.history || []).map((x: Any) => ({ ...x, kind: 'history' }))].sort((a, b) => (b.t || 0) - (a.t || 0)).slice(0, 8));
    } catch (e) {
      setError((e as Error).message || 'Could not connect to the rooftop API.');
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const execute = async (label: string, task: () => Promise<void>) => {
    setBusy(label); setError(''); setNotice('');
    try { await task(); }
    catch (e) { setError((e as Error).message || String(e)); }
    finally { setBusy(''); }
  };

  const post = (path: string, body: Any = {}) => api<Any>(path, { method: 'POST', body: JSON.stringify(body) });

  const createPlan = (kind: 'PLAN' | 'RECOVERY') => execute(kind.toLowerCase(), async () => {
    const result = await post(kind === 'PLAN' ? '/api/v2/rooftop/plan' : '/api/v2/rooftop/recover', { use_cpsat: true, time_per_day: 2 });
    setProposal(result as Proposal);
    setScheduleView('recovered');
    setApprovalOpen(false);
    setNotice(`${kind === 'PLAN' ? 'Optimisation' : 'Recovery'} proposal created. Independent verifier ${result.verification?.valid ? 'passed' : 'rejected'} ${result.verification?.violation_count ?? 0} violations.`);
    await refresh();
  });

  const injectDisruption = () => execute('disrupt', async () => {
    const result = await post('/api/v2/rooftop/disrupt', { family, severity, seed: 42 });
    setDisruption(result);
    setProposal(null);
    setScheduleView('current');
    setNotice(`${FAMILY_LABEL[family]} ingested. ${result.blast_radius?.invalid_assignments ?? 0} current assignments invalidated; committed plan is unchanged until a recovery is approved.`);
    await refresh();
  });

  const approve = () => {
    if (!proposal) return;
    void execute('approve', async () => {
      let result: Any;
      try {
        result = await post(`/api/v2/rooftop/proposals/${proposal.proposal_id}/approve`, { decision: 'APPROVE', reason });
      } catch (e) {
        const message = (e as Error).message || String(e);
        if (message.includes('STALE')) {
          setProposal({ ...proposal, status: 'STALE' });
          setApprovalOpen(false);
          setNotice('This proposal was based on an older rooftop version. No changes were committed; generate a fresh recovery proposal.');
          await refresh();
          return;
        }
        throw e;
      }
      setProposal({ ...proposal, status: 'COMMITTED' });
      setApprovalOpen(false);
      setNotice(`Kernel ${result.code}. Plan version ${result.plan_version}; ${result.outbox_events} simulated outbox intents recorded. No external dispatch occurred.`);
      await refresh();
    });
  };

  const reset = () => execute('reset', async () => {
    await post('/api/v2/rooftop', { seed: 7, days: 3, rho: 0.8, profile: 'typical' });
    setProposal(null); setDisruption(null); setApprovalOpen(false); setScheduleView('current');
    setNotice('Demo rooftop reset to the seeded synthetic baseline.');
    await refresh();
  });

  const metrics = room?.metrics || {};
  const initial = room?.initial_metrics || {};
  const recoveredRows = useMemo(() => {
    if (!proposal || proposal.status === 'COMMITTED' || !proposal.change_set?.length) return rows;
    const changes = new Map<string, Any>(proposal.change_set.map((c: Any) => [c.job_id, c] as [string, Any]));
    return rows.map((r) => {
      const c = changes.get(r.job_id);
      if (!c) return r;
      const duration = r.end - r.start;
      return { ...r, start: c.start, end: c.start + duration, tech: technicianId(c.tech), bay: bayId(c.bay, room?.bays || 12), on_time: c.start + duration <= r.promise };
    });
  }, [rows, proposal, room?.bays]);
  const scheduleRows = scheduleView === 'recovered' && proposal && proposal.status !== 'COMMITTED' ? recoveredRows : rows;
  const currentDayRows = useMemo(() => scheduleRows.filter((r) => Math.floor(r.start / 1440) === day), [scheduleRows, day]);
  const dayCount = Math.max(1, Number(room?.meta?.days || 3));
  const viewRows = scheduleView === 'recovered' && proposal && proposal.status !== 'COMMITTED' ? recoveredRows : rows;
  const onTimeCount = viewRows.filter((r) => r.on_time).length;
  const lateCount = viewRows.filter((r) => !r.on_time).length;
  const viewMetrics = scheduleView === 'recovered' && proposal && proposal.status !== 'COMMITTED' ? proposal.after : metrics;
  const comparisonBefore = proposal?.before || initial;
  const onTimeBefore = Number(comparisonBefore.on_time_all_pct || 0);
  const onTimeNow = Number(viewMetrics.on_time_all_pct || 0);
  const onTimeDelta = proposal ? Number(proposal.after?.on_time_all_pct || 0) - Number(proposal.before?.on_time_all_pct || 0) : onTimeNow - onTimeBefore;
  const eventCounts = useMemo(() => {
    const counts = [0, 0, 0];
    audit.slice(0, 7).forEach((e) => {
      const event = String(e.event || e.code || '');
      if (event.includes('PARTS')) counts[0] += 1;
      else if (event.includes('TECH')) counts[1] += 1;
      else if (event.includes('BAY')) counts[2] += 1;
    });
    return counts;
  }, [audit]);


  return (
    <section className="ops-hub" aria-label="PRAVEX Operations Hub">
      <div className="ops-pagehead">
        <div>
          <div className="ops-overline">ROOFTOP 01 <span>·</span> SERVICE OPERATIONS</div>
          <h1>Operations Hub</h1>
          <p>Service recovery, verification &amp; promise assurance</p>
        </div>
        <div className="ops-head-actions">
          <div className="ops-date"><CalendarDays size={15} /><span>Demo rooftop <small>· Synthetic session</small></span></div>
          <span className="ops-live"><i /> Simulation active</span>
          <button className="ops-iconbtn" title="Refresh rooftop data" onClick={() => void refresh()} disabled={!!busy}><RefreshCw size={16} /></button>
          <button className="btn btn-quiet btn-compact" onClick={reset} disabled={!!busy}><RotateCcw size={13} />{busy === 'reset' ? 'Resetting…' : 'Reset demo'}</button>
        </div>
      </div>

      <div className="ops-demo-strip"><Activity size={15} /><div><b>SYNTHETIC DATA — DEMONSTRATION ONLY</b><span>Generated repair orders, resources and disruptions. Host DMS remains authoritative; no live Tekion / ARC connection.</span></div><span className="ops-version">PLAN v{room?.plan_version ?? '—'}</span></div>

      {error && <div className="ops-alert ops-alert-error" role="alert"><AlertTriangle size={16} /><span>{error}</span><button onClick={() => setError('')} aria-label="Dismiss error"><CircleX size={15} /></button></div>}
      {notice && <div className="ops-alert ops-alert-success" role="status"><CheckCircle2 size={16} /><span>{notice}</span><button onClick={() => setNotice('')} aria-label="Dismiss message"><CircleX size={15} /></button></div>}

      <div className="ops-kpis">
        <Kpi icon={<Wrench size={19} />} label="Active repair orders" value={room ? room.orders.toLocaleString() : '—'} sub={`${room?.scheduled ?? '—'} currently assigned`} tone="blue" />
        <Kpi icon={<Clock3 size={19} />} label="On-time promise" value={pct(viewMetrics.on_time_all_pct)} sub={`${onTimeCount} orders on promise · baseline ${pct(comparisonBefore.on_time_all_pct)}`} tone="green" />
        <Kpi icon={<Factory size={19} />} label="Bay utilization" value={pct(viewMetrics.bay_util_pct)} sub={`${room?.bays ?? '—'} bays · ${room?.technicians ?? '—'} technicians`} tone="blue" />
        <Kpi icon={<Gauge size={19} />} label="Weighted promise score" value={pct(viewMetrics.weighted_on_time_pct)} sub={`${mins(viewMetrics.weighted_late_min)} weighted lateness`} tone="amber" />
      </div>

      <div className="ops-main-grid">
        <section className="ops-panel ops-workshop">
          <div className="ops-panel-head"><div><span className="ops-eyebrow">WORKSHOP SCHEDULE</span><h2>{scheduleView === 'recovered' && proposal && proposal.status !== 'COMMITTED' ? 'Recovered plan preview' : disruption ? 'Disrupted plan' : 'Current plan'}</h2></div><div className="ops-panel-tools"><select aria-label="Select workshop day" value={day} onChange={(e) => setDay(Number(e.target.value))}>{Array.from({ length: dayCount }, (_, i) => <option key={i} value={i}>Day {i + 1}</option>)}</select>{proposal && proposal.status !== 'COMMITTED' && <div className="ops-view-toggle" role="group" aria-label="Schedule view"><button className={scheduleView === 'current' ? 'selected' : ''} onClick={() => setScheduleView('current')}>Current</button><button className={scheduleView === 'recovered' ? 'selected' : ''} onClick={() => setScheduleView('recovered')}>Recovered</button></div>}<button className="ops-textbtn" onClick={() => void refresh()}>Refresh <ArrowRight size={13} /></button></div></div>
          <div className="ops-schedule-legend"><span><i className="legend-green" />On promise</span><span><i className="legend-red" />At risk / late</span><span><i className="legend-blue" />Now</span><span className="ops-schedule-count">{currentDayRows.length} assignments{proposal && proposal.status !== 'COMMITTED' ? ' · preview' : ''}</span></div>
          <WorkshopTimeline rows={currentDayRows} day={day} opTime={room?.op_time || 0} />
          <div className="ops-table-wrap"><table className="ops-table"><thead><tr><th>Repair order</th><th>Technician</th><th>Time window</th><th>Promise</th><th>Status</th></tr></thead><tbody>{currentDayRows.slice(0, 7).map((r) => <tr key={r.job_id}><td><b>{r.job_id}</b><small>Service operation</small></td><td>{r.tech}</td><td>{clock(r.start % 1440)} – {clock(r.end % 1440)}</td><td>{clock(r.promise % 1440)}</td><td><span className={`ops-status ${r.on_time ? 'status-ok' : 'status-risk'}`}>{r.on_time ? 'On promise' : 'At risk'}</span></td></tr>)}</tbody></table></div>
          {currentDayRows.length > 7 && <div className="ops-table-foot">Showing 7 of {currentDayRows.length} scheduled jobs for Day {day + 1}.</div>}
        </section>

        <section className="ops-panel ops-recovery">
          <div className="ops-panel-head"><div><span className="ops-eyebrow">DISRUPTION RESPONSE</span><h2>Recovery workspace</h2></div><span className="ops-state-chip">{disruption ? 'Disruption active' : 'Monitoring'}</span></div>
          {disruption ? <div className="ops-disruption-card"><div className="ops-disruption-top"><AlertTriangle size={18} /><div><b>{FAMILY_LABEL[disruption.family] || disruption.family}</b><small>{disruption.severity} severity · event accepted</small></div><span className="ops-state-chip warning">ACTIVE</span></div><div className="ops-disruption-metrics"><div><small>Invalidated assignments</small><strong>{disruption.blast_radius?.invalid_assignments ?? 0}</strong></div><div><small>Manual patch on-time</small><strong>{pct(disruption.unmitigated_metrics?.on_time_all_pct)}</strong></div></div></div> : <div className="ops-disruption-empty"><div className="ops-empty-icon"><Zap size={18} /></div><div><b>No disruption in this session</b><p>Inject a controlled synthetic event to test the recovery path.</p></div></div>}
          <div className="ops-form-row"><label>Disruption type<select value={family} onChange={(e) => setFamily(e.target.value)}><option value="PARTS_DELAY">Supplier parts delay</option><option value="TECH_ABSENCE">Technician absence</option><option value="BAY_OUTAGE">Bay / lift outage</option></select></label><label>Severity<select value={severity} onChange={(e) => setSeverity(e.target.value)}><option value="standard">Standard</option><option value="severe">Severe</option></select></label></div>
          <button className="ops-btn ops-btn-secondary ops-full" onClick={injectDisruption} disabled={!!busy || !room}><Zap size={15} />{busy === 'disrupt' ? 'Ingesting event…' : 'Inject disruption'}</button>

          <div className="ops-recommendation"><div className="ops-recommendation-head"><span><Workflow size={16} /> Recovery proposal</span><span className={`ops-state-chip ${proposal?.verification?.valid ? 'success' : ''}`}>{proposal ? (proposal.status === 'STALE' ? 'Stale · re-plan' : proposal.verification?.valid ? 'Verified' : 'Review') : 'Awaiting plan'}</span></div>
            {proposal ? <><div className="ops-recovery-result"><div><small>On-time promises</small><strong>{pct(proposal.after?.on_time_all_pct)}</strong><span className={onTimeDelta >= 0 ? 'delta-positive' : 'delta-negative'}>{onTimeDelta >= 0 ? '+' : ''}{onTimeDelta.toFixed(2)} pp vs proposal baseline</span></div><div><small>Assignments changed</small><strong>{proposal.changes}</strong><span>{proposal.engine || 'Engine ensemble'}</span></div></div><div className="ops-recovery-meta"><span>Engine <b>{proposal.engine || 'A'}</b></span><span>Verifier <b>{proposal.verification?.valid ? 'PASS' : 'FAIL'}</b></span><span>Violations <b>{proposal.verification?.violation_count ?? '—'}</b></span></div><button className="ops-btn ops-btn-primary ops-full" disabled={!!busy || !proposal.verification?.valid || proposal.status === 'COMMITTED' || proposal.status === 'STALE'} onClick={() => setApprovalOpen(true)}><ClipboardCheck size={15} />{proposal.status === 'COMMITTED' ? 'Plan committed' : proposal.status === 'STALE' ? 'Proposal stale' : 'Review & approve plan'}</button></> : <><p className="ops-recommendation-copy">Generate a whole-shop plan or recover after an event. The verifier checks the candidate before human approval.</p><button className="ops-btn ops-btn-primary ops-full" onClick={() => void createPlan(disruption ? 'RECOVERY' : 'PLAN')} disabled={!!busy || !room}><Workflow size={15} />{busy === 'plan' || busy === 'recovery' ? 'Planning…' : disruption ? 'Generate recovery plan' : 'Optimize workshop plan'}</button></>}
            {proposal && proposal.status !== 'COMMITTED' && <button className="ops-btn ops-btn-secondary ops-full ops-secondary-action" onClick={() => void createPlan('RECOVERY')} disabled={!!busy || !room}><RefreshCw size={14} />Re-plan recovery</button>}
          </div>
          <div className="ops-assurance-note"><ShieldCheck size={16} /><div><b>Promise Kernel guard</b><span>Verify → human approval → fresh-state revalidation → local commit. External dispatch is not enabled.</span></div></div>
        </section>
      </div>

      <div className="ops-bottom-grid">
        <section className="ops-panel"><div className="ops-panel-head"><div><span className="ops-eyebrow">PROMISE PERFORMANCE</span><h2>Customer commitments</h2></div><span className="ops-small-tag">Synthetic</span></div><div className="ops-promise-visual"><div className="ops-ring" style={{ background: `conic-gradient(#22b88a ${Math.max(0, Math.min(100, Number(viewMetrics.on_time_all_pct || 0)))}%, #e8edf3 0)` }}><div><strong>{pct(viewMetrics.on_time_all_pct)}</strong><small>On time</small></div></div><div className="ops-promise-legend"><div><i className="legend-green" /><span>On-time orders</span><b>{onTimeCount}</b></div><div><i className="legend-red" /><span>Late / not on promise</span><b>{lateCount}</b></div><div><i className="legend-gray" /><span>Unassigned</span><b>{Math.max(0, (room?.orders || 0) - (room?.scheduled || 0))}</b></div></div></div><div className="ops-comparison"><span>Baseline {pct(comparisonBefore.on_time_all_pct)}</span><span>{scheduleView === 'recovered' && proposal ? 'Recovered' : 'Current'} {pct(viewMetrics.on_time_all_pct)}</span><b className={onTimeNow >= onTimeBefore ? 'delta-positive' : 'delta-negative'}>{onTimeNow - onTimeBefore >= 0 ? '+' : ''}{(onTimeNow - onTimeBefore).toFixed(2)} pp</b></div></section>
        <section className="ops-panel"><div className="ops-panel-head"><div><span className="ops-eyebrow">RECENT DISRUPTIONS</span><h2>Event mix</h2></div><span className="ops-small-tag">Last 7 events</span></div><div className="ops-event-bars">{[{label:'Parts delay',n:eventCounts[0],color:'parts'},{label:'Technician absence',n:eventCounts[1],color:'tech'},{label:'Bay outage',n:eventCounts[2],color:'bay'}].map((x) => <div className="ops-event-bar-row" key={x.color}><span>{x.label}</span><div className="ops-bar-track"><i className={x.color} style={{ width: `${eventCounts.reduce((a, b) => a + b, 0) ? x.n / Math.max(...eventCounts, 1) * 100 : 0}%` }} /></div><b>{x.n}</b></div>)}</div><p className="ops-chart-note">Counts are derived from the latest API audit/history events, not a fabricated time series.</p></section>
        <section className="ops-panel ops-events"><div className="ops-panel-head"><div><span className="ops-eyebrow">AUDIT TRAIL</span><h2>Recent events</h2></div><span className="ops-small-tag">{audit.length} records · chain {auditChain.valid ? 'valid' : 'unverified'}</span></div>{audit.length ? <div className="ops-event-list">{audit.slice(0, 4).map((e, i) => <div className="ops-event-item" key={`${e.event || e.code}-${i}`}><span className={`ops-event-icon ${String(e.event || e.code).includes('COMMIT') ? 'event-green' : 'event-blue'}`}>{String(e.event || e.code).includes('COMMIT') ? <CircleCheck size={15} /> : <Activity size={15} />}</span><div><b>{e.event || e.code || 'Audit event'}</b><small>{e.proposal_id ? `Proposal ${String(e.proposal_id).slice(0, 12)}` : e.actor || 'Synthetic rooftop event'}</small></div><span className="ops-event-version">v{e.version ?? room?.plan_version ?? '—'}</span></div>)}</div> : <div className="ops-no-events">No audit activity yet. Planning and disruptions will appear here.</div>}</section>
      </div>

      <div className="ops-footer-note"><span><ShieldCheck size={14} /> Independent verification is a commit gate</span><span>Host DMS remains system of record · simulated local outbox only</span></div>

      {approvalOpen && proposal && <div className="ops-modal-backdrop" role="presentation"><section className="ops-modal" role="dialog" aria-modal="true" aria-labelledby="ops-approval-title"><div className="ops-modal-icon"><ClipboardCheck size={20} /></div><h2 id="ops-approval-title">Approve recovered plan?</h2><p>This commits the verified schedule to the local synthetic rooftop. It does not write to Tekion / ARC or contact a supplier.</p><div className="ops-modal-summary"><span>Proposed on-time <b>{pct(proposal.after?.on_time_all_pct)}</b></span><span>Changed assignments <b>{proposal.changes}</b></span><span>Verifier <b>{proposal.verification?.valid ? 'PASS' : 'FAIL'}</b></span></div><label htmlFor="ops-approval-reason">Approval reason</label><textarea id="ops-approval-reason" rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /><div className="ops-modal-actions"><button className="ops-btn ops-btn-secondary" onClick={() => setApprovalOpen(false)} disabled={!!busy}>Cancel</button><button className="ops-btn ops-btn-primary" onClick={approve} disabled={!!busy || !reason.trim() || !proposal.verification?.valid}><CheckCircle2 size={15} />{busy === 'approve' ? 'Committing…' : 'Approve & commit'}</button></div></section></div>}
    </section>
  );
}

function Kpi({ icon, label, value, sub, tone }: { icon: ReactNode; label: string; value: string; sub: string; tone: string }) {
  return <div className="ops-kpi"><span className={`ops-kpi-icon ${tone}`}>{icon}</span><div><span className="ops-kpi-label">{label}</span><strong>{value}</strong><small>{sub}</small></div></div>;
}

function WorkshopTimeline({ rows, day, opTime }: { rows: ScheduleRow[]; day: number; opTime: number }) {
  const start = 480; const end = 1200; const span = end - start;
  const left = (n: number) => `${Math.max(0, Math.min(100, (n - start) / span * 100))}%`;
  const width = (a: number, b: number) => `${Math.max(1.5, Math.min(100, (Math.min(b, end) - Math.max(a, start)) / span * 100))}%`;
  const bays = Array.from(new Set(rows.map((r) => r.bay))).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  const ticks = [480, 600, 720, 840, 960, 1080, 1200];
  return <div className="ops-timeline" aria-label={`Workshop schedule day ${day + 1}`}><div className="ops-time-axis"><span>Bay / lift</span><div>{ticks.map((t) => <b key={t} style={{ left: left(t) }}>{clock(t)}</b>)}</div></div>{bays.slice(0, 6).map((bay) => <div className="ops-timeline-row" key={bay}><span className="ops-bay-label"><b>{bay}</b><small>Service bay</small></span><div className="ops-timeline-track">{ticks.map((t) => <i key={t} style={{ left: left(t) }} />)}{Math.floor(opTime / 1440) === day && opTime % 1440 >= start && opTime % 1440 <= end && <em className="ops-now-line" style={{ left: left(opTime % 1440) }} />}{rows.filter((r) => r.bay === bay && Math.floor(r.start / 1440) === day).map((r) => <span key={r.job_id} className={`ops-task-bar ${r.on_time ? 'task-on-time' : 'task-late'}`} style={{ left: left(r.start % 1440), width: width(r.start % 1440, r.end % 1440) }} title={`${r.job_id} · ${clock(r.start % 1440)}–${clock(r.end % 1440)} · promise ${clock(r.promise % 1440)}`}><b>{r.job_id}</b></span>)}</div></div>)}{!rows.length && <div className="ops-timeline-empty">No assignments for this day.</div>}</div>;
}
