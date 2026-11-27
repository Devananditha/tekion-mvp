import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Check,
  CheckCircle2,
  ChevronDown,
  Clock3,
  Factory,
  FileClock,
  Gauge,
  History,
  LayoutDashboard,
  LockKeyhole,
  Package,
  Play,
  RefreshCw,
  RotateCcw,
  Route,
  ShieldCheck,
  Truck,
  Users,
  Workflow,
  Wrench,
  XCircle,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { CommitResult, Metrics, Proposal, State } from './types';
import StatCard from './components/StatCard';
import SectionTitle from './components/SectionTitle';

type Tab =
  | 'Overview'
  | 'Workshop'
  | 'Disruptions'
  | 'Recovery'
  | 'Promise tracker'
  | 'Verification'
  | 'History & audit'
  | 'Analytics';

const nav: { name: Tab; icon: any; group: string }[] = [
  { name: 'Overview', icon: LayoutDashboard, group: 'WORKSPACE' },
  { name: 'Workshop', icon: Factory, group: 'WORKSPACE' },
  { name: 'Disruptions', icon: AlertTriangle, group: 'WORKSPACE' },
  { name: 'Recovery', icon: Workflow, group: 'WORKSPACE' },
  { name: 'Promise tracker', icon: Clock3, group: 'WORKSPACE' },
  { name: 'Verification', icon: ShieldCheck, group: 'GOVERNANCE' },
  { name: 'History & audit', icon: History, group: 'GOVERNANCE' },
  { name: 'Analytics', icon: BarChart3, group: 'INSIGHTS' },
];

const time = (n: number) => {
  const h = Math.floor(n / 60);
  const m = n % 60;
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}`;
};

const money = (n: number) => (n < 0 ? `-$${Math.abs(n).toFixed(2)}` : `$${n.toFixed(2)}`);
const signedMoney = (n: number) => `${n >= 0 ? '+' : '-'}$${Math.abs(n).toFixed(2)}`;

export default function App() {
  const [tab, setTab] = useState<Tab>('Overview');
  const [state, setState] = useState<State | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [commitResult, setCommitResult] = useState<CommitResult | null>(null);
  const [replay, setReplay] = useState<any>(null);
  const [arena, setArena] = useState<any>(null);
  const [analyticsMode, setAnalyticsMode] = useState<'USD' | 'INR'>('USD');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [approvalReason, setApprovalReason] = useState('Reviewed the recovered schedule and verified constraints.');
  const [showApprove, setShowApprove] = useState(false);

  const load = useCallback(async () => {
    setError('');
    try {
      const [s, m] = await Promise.all([api<State>('/api/v1/state'), api<Metrics>('/api/v1/metrics')]);
      setState(s);
      setMetrics(m);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [tab]);

  const refreshReplay = useCallback(async () => {
    try {
      setReplay(await api('/api/v1/replay/S-MATH-01'));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  const runRecovery = async () => {
    setBusy('recovery');
    setError('');
    setNotice('');
    setCommitResult(null);
    try {
      const p = await api<Proposal>('/api/v1/recovery/proposals', { method: 'POST' });
      setProposal(p);
      const v = await api<any>(`/api/v1/proposals/${p.proposal_id}/verify`, { method: 'POST' });
      setProposal({ ...p, verification: v, status: v.verdict === 'PASS' ? 'VERIFIED' : 'REJECTED' });
      setNotice('Recovery plan generated and independently checked against C1–C7.');
      setTab('Recovery');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const approve = async () => {
    if (!proposal) return;
    setBusy('approve');
    setError('');
    try {
      const res = await api<CommitResult>(`/api/v1/proposals/${proposal.proposal_id}/approve`, {
        method: 'POST',
        body: JSON.stringify({
          decision: 'APPROVE',
          reason: approvalReason,
          idempotency_key: `ui-approve-${proposal.proposal_id}`,
        }),
      });
      setCommitResult(res);
      setProposal((prev) =>
        prev ? { ...prev, status: 'COMMITTED', committed_state_version: res.state_version } : prev
      );
      setNotice(
        `Proposal committed locally (v${res.state_version}). Recorded ${res.outbox_count} simulated outbox intents; no external DMS or supplier action was dispatched.`
      );
      setShowApprove(false);
      await load();
      await refreshReplay();
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      setShowApprove(false);
      if (msg.includes('STALE_READ_SET') || msg.includes('OCC_VERSION_MISMATCH')) {
        setProposal((prev) => (prev ? { ...prev, status: 'STALE' } : prev));
      }
      await load();
      await refreshReplay();
    } finally {
      setBusy('');
    }
  };

  const reject = async () => {
    if (!proposal) return;
    setBusy('reject');
    try {
      await api(`/api/v1/proposals/${proposal.proposal_id}/approve`, {
        method: 'POST',
        body: JSON.stringify({ decision: 'REJECT', reason: approvalReason }),
      });
      setProposal({ ...proposal, status: 'REJECTED' });
      setNotice('Proposal rejected and recorded in the audit trail.');
      await refreshReplay();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const simulateEvent = async () => {
    setBusy('event');
    setError('');
    try {
      await api('/api/v1/events', {
        method: 'POST',
        body: JSON.stringify({
          event_type: 'PARTS_DELAY_RECHECK',
          target: 'RO-104',
          source: 'operations-hub-demo',
          idempotency_key: `demo-${crypto.randomUUID()}`,
          payload: { note: 'Operator initiated synthetic event' },
        }),
      });
      setNotice('Synthetic disruption event ingested. State version advanced; existing proposals will now be stale.');
      await load();
      await refreshReplay();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const runArena = async () => {
    setBusy('arena');
    setError('');
    try {
      setArena(await api('/api/v1/agent-arena/run', { method: 'POST' }));
      setNotice('Agent Arena completed: first writer committed; stale contender rejected.');
      await load();
      await refreshReplay();
      setTab('Verification');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const resetDemo = async () => {
    setBusy('reset');
    setError('');
    setNotice('');
    try {
      await api('/api/v1/demo/reset', { method: 'POST' });
      setProposal(null);
      setCommitResult(null);
      setArena(null);
      setShowApprove(false);
      await load();
      setReplay(null);
      if (tab === 'History & audit' || tab === 'Recovery') {
        await refreshReplay();
      }
      setNotice('Demo reset to clean v42 baseline (S-MATH-01).');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const orderCount = state?.repair_orders.length ?? 0;
  const riskCount =
    state?.readiness?.filter(
      (x) => x.readiness === 'AT_RISK' || x.readiness === 'BLOCKED' || x.readiness === 'UNKNOWN'
    ).length ?? 0;
  const selectedOffer = proposal?.recovery?.selected_supplier;
  const disruption = state?.disruptions?.[0];
  const ledger = proposal?.recovery?.ledger || metrics?.ledger;
  const replayLedger = replay?.ledger || metrics?.ledger;
  const techMap = new Map((state?.technicians || []).map((t: any) => [t.id, t]));
  const committedOutbox = (replay?.outbox || []).filter(
    (x: any) => proposal && x.proposal_id === proposal.proposal_id
  );
  const groupedNav = ['WORKSPACE', 'GOVERNANCE', 'INSIGHTS'];

  const headerActions = (
    <>
      <button
        className="btn btn-quiet btn-compact"
        title="Reset synthetic demo back to clean v42 baseline"
        onClick={() => void resetDemo()}
        disabled={!!busy}
      >
        <RotateCcw size={13} />
        {busy === 'reset' ? 'Resetting…' : 'Reset demo'}
      </button>
      <button className="icon-button" title="Refresh data" onClick={() => void load()}>
        <RefreshCw size={16} />
      </button>
      <div className="user-chip">
        <div className="avatar">SM</div>
        <div>
          <b>Service Manager</b>
          <small>Demo rooftop · v{state?.state_version ?? '—'}</small>
        </div>
        <ChevronDown size={14} />
      </div>
    </>
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <Workflow size={21} />
          </div>
          <div>
            <b>PRAVEX</b>
            <small>OPERATIONS INTELLIGENCE</small>
          </div>
        </div>
        <div className="rooftop-switch">
          <span className="rooftop-dot" />
          <div>
            <small>ACTIVE ROOFTOP</small>
            <b>Demo rooftop · Synthetic</b>
          </div>
          <ChevronDown size={14} />
        </div>
        {groupedNav.map((group) => (
          <div className="nav-group" key={group}>
            <span>{group}</span>
            {nav
              .filter((n) => n.group === group)
              .map((n) => {
                const Icon = n.icon;
                return (
                  <button
                    key={n.name}
                    className={`nav-link ${tab === n.name ? 'active' : ''}`}
                    onClick={() => {
                      setTab(n.name);
                      if (n.name === 'History & audit' || n.name === 'Recovery') void refreshReplay();
                    }}
                  >
                    <Icon size={17} />
                    {n.name}
                    {n.name === 'Disruptions' && riskCount > 0 && <i>{riskCount}</i>}
                  </button>
                );
              })}
          </div>
        ))}
        <div className="sidebar-bottom">
          <div className="kernel-status">
            <span className="pulse-dot" />
            <div>
              <b>Promise Kernel</b>
              <small>Guard active · local mode</small>
            </div>
            <ShieldCheck size={17} />
          </div>
          <div className="sidebar-foot">
            PRAVEX v0.1.0 <span>·</span> Synthetic environment
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumb">
            Operations <span>/</span> <b>{tab}</b>
          </div>
          <div className="top-actions">{headerActions}</div>
        </header>

        <div className="content-wrap">
          <div className="synthetic-banner">
            <div className="banner-icon">
              <Activity size={17} />
            </div>
            <div>
              <b>SYNTHETIC DATA — DEMONSTRATION ONLY</b>
              <span>
                All repair orders, supplier offers, events and USD ledger values are simulated. No live Tekion / ARC
                connection.
              </span>
            </div>
            <span className="scenario-tag">{state?.scenario_id || 'S-MATH-01'}</span>
          </div>

          {error && (
            <div className="alert error" role="alert">
              <AlertTriangle size={17} />
              <span>{error}</span>
              <button aria-label="Dismiss error" onClick={() => setError('')}>
                <XCircle size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div className="alert success" role="status">
              <CheckCircle2 size={17} />
              <span>{notice}</span>
              <button aria-label="Dismiss notice" onClick={() => setNotice('')}>
                <XCircle size={16} />
              </button>
            </div>
          )}

          {tab === 'Overview' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">SYNTHETIC DEMO ROOFTOP · STATE v{state?.state_version ?? 42}</span>
                  <h1>Good morning, Manager.</h1>
                  <p>Here’s what’s happening across your workshop today.</p>
                </div>
                <div className="heading-actions">
                  <button className="btn btn-quiet" onClick={simulateEvent} disabled={!!busy}>
                    <Zap size={16} /> Simulate event
                  </button>
                  <button className="btn btn-primary" onClick={runRecovery} disabled={!!busy}>
                    <Workflow size={16} />
                    {busy === 'recovery' ? 'Planning…' : 'Run recovery plan'}
                  </button>
                </div>
              </div>

              <div className="stats-grid">
                <StatCard
                  label="Active ROs"
                  value={String(metrics?.active_ro_count ?? (orderCount || '—'))}
                  sub={`Across ${metrics?.active_bay_count ?? state?.bays.length ?? 4} active service bays`}
                  icon={<Wrench size={18} />}
                  tone="blue"
                />
                <StatCard
                  label="On-Time Promise %"
                  value={metrics ? `${metrics.on_time_promise_pct_after}%` : '—'}
                  sub={
                    metrics
                      ? `Baseline ${metrics.on_time_promise_pct_before}% · RO-104 ${metrics.minutes_early_vs_promise} min early`
                      : 'Loading promise ledger'
                  }
                  icon={<Clock3 size={18} />}
                  tone="amber"
                />
                <StatCard
                  label="Bay Utilization"
                  value={metrics ? `${metrics.bay_utilization_pct_after}%` : '—'}
                  sub={
                    metrics
                      ? `Baseline ${metrics.bay_utilization_pct_before}% · ${metrics.heavy_bay_blocked_avoided_min} min avoided`
                      : 'Loading bay ledger'
                  }
                  icon={<Gauge size={18} />}
                  tone="green"
                />
                <StatCard
                  label="Net Objective Δ"
                  value={metrics ? signedMoney(metrics.objective_delta_usd) : '—'}
                  sub={
                    metrics
                      ? `USD ledger · ${money(metrics.hotshot_freight_usd)} freight incl.`
                      : 'USD synthetic objective'
                  }
                  icon={<ArrowUpRight size={18} />}
                  tone="violet"
                />
              </div>

              <div className="overview-grid">
                <section className="panel schedule-panel">
                  <SectionTitle eyebrow="LIVE WORKSHOP VIEW" title="Workshop schedule">
                    <button className="text-button" onClick={() => setTab('Workshop')}>
                      Full schedule <ArrowRight size={14} />
                    </button>
                  </SectionTitle>
                  <div className="schedule-head">
                    <span>REPAIR ORDER</span>
                    <span>TECHNICIAN & SKILLS</span>
                    <span>TIME & PROMISE</span>
                    <span>STATUS</span>
                  </div>
                  {state?.repair_orders.map((o) => {
                    const tech: any = techMap.get(o.technician_id);
                    return (
                      <div className="schedule-row" key={o.id}>
                        <div className="ro-cell">
                          <span className={`priority-dot ${o.priority.toLowerCase()}`} />
                          <div>
                            <b>{o.id}</b>
                            <small>{o.concern}</small>
                          </div>
                        </div>
                        <div className="assignee">
                          <span className="mini-avatar">{o.technician_id.slice(-2)}</span>
                          <div>
                            <b>{tech ? tech.name : o.technician_id}</b>
                            <small className="table-sub">
                              {(tech?.skills || o.required_skills || []).join(' · ')}
                            </small>
                          </div>
                        </div>
                        <div className="time-cell">
                          <div>
                            {time(o.start_min)} – {time(o.end_min)}
                          </div>
                          <small className="table-sub">Promise {time(o.promise_min)}</small>
                        </div>
                        <div>
                          <span
                            className={`status-pill ${
                              o.status === 'WAITING_PARTS'
                                ? 'warning'
                                : o.status === 'IN_PROGRESS'
                                  ? 'info'
                                  : 'neutral'
                            }`}
                          >
                            {o.status.replace('_', ' ')}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                  <div className="panel-foot">
                    <span>
                      Showing all {orderCount} synthetic repair orders across {state?.bays.length ?? 4} bays and{' '}
                      {state?.technicians.length ?? 6} technicians
                    </span>
                    <button className="text-button" onClick={() => setTab('Workshop')}>
                      View workshop <ArrowRight size={14} />
                    </button>
                  </div>
                </section>

                <section className="panel disruption-panel">
                  <SectionTitle eyebrow="NEEDS ATTENTION" title="Active disruption" />
                  <div className="disruption-card">
                    <div className="disruption-top">
                      <span className="critical-label">
                        <span /> CRITICAL
                      </span>
                      <span className="event-id">{disruption?.event_id || 'EVT-SOLENOID-DELAY'}</span>
                    </div>
                    <div className="disruption-title">
                      <div className="part-icon">
                        <Package size={21} />
                      </div>
                      <div>
                        <h3>Solenoid delivery delayed</h3>
                        <p>{disruption?.target || 'RO-104'} · Heavy Bay B-04</p>
                      </div>
                    </div>
                    <div className="delay-track">
                      <div>
                        <small>ORIGINAL ETA</small>
                        <b>{disruption ? time(disruption.original_eta_min) : '1:30 PM'}</b>
                      </div>
                      <ArrowRight size={15} />
                      <div>
                        <small>REVISED ETA</small>
                        <b className="text-danger">{disruption ? time(disruption.revised_eta_min) : '4:30 PM'}</b>
                      </div>
                    </div>
                    <div className="impact-list">
                      <div>
                        <span>Customer promise</span>
                        <b>{metrics ? time(metrics.original_promise_min) : '4:00 PM'}</b>
                      </div>
                      <div>
                        <span>Unmitigated completion</span>
                        <b className="text-danger">
                          {metrics ? `${time(metrics.baseline_completion_min)} (Tick ${metrics.baseline_completion_tick})` : '6:30 PM'}
                        </b>
                      </div>
                      <div>
                        <span>Heavy bay blocked</span>
                        <b>{metrics ? `${metrics.heavy_bay_blocked_before_min} min → ${metrics.heavy_bay_blocked_after_min} min` : '195 min'}</b>
                      </div>
                    </div>
                    <button className="btn btn-primary btn-full" onClick={runRecovery} disabled={!!busy}>
                      <Zap size={15} /> Find recovery options
                    </button>
                  </div>
                  <div className="disruption-note">
                    <ShieldCheck size={15} />
                    <span>PRAVEX checks the whole-shop impact before recommending a change.</span>
                  </div>
                </section>
              </div>

              <div className="bottom-grid">
                <section className="panel">
                  <SectionTitle eyebrow="PROMISE PROTECTION" title="Promise tracker" />
                  {state?.repair_orders
                    .filter((o) => o.id === 'RO-104' || o.id === 'RO-102' || o.id === 'RO-103')
                    .map((o) => {
                      const r = state.readiness?.find((x) => x.repair_order_id === o.id);
                      const atRisk = r?.readiness === 'BLOCKED' || r?.readiness === 'AT_RISK' || o.end_min > o.promise_min;
                      return (
                        <div className="promise-row" key={o.id}>
                          <div className="promise-status">
                            <span className={`promise-icon ${atRisk ? '' : 'green'}`}>
                              {atRisk ? <Clock3 size={17} /> : <Check size={17} />}
                            </span>
                            <div>
                              <b>
                                {o.id} · {o.concern}
                              </b>
                              <small>Original promise · {time(o.promise_min)}</small>
                            </div>
                          </div>
                          <div className="promise-forecast">
                            <small>{atRisk ? 'CURRENT FORECAST' : 'FORECAST'}</small>
                            <b className={o.end_min > o.promise_min ? 'text-danger' : ''}>{time(o.end_min)}</b>
                          </div>
                          <span className={`status-pill ${atRisk ? 'warning' : 'success'}`}>
                            {atRisk ? r?.readiness || 'AT RISK' : 'ON TRACK'}
                          </span>
                        </div>
                      );
                    })}
                </section>
                <section className="panel kernel-panel">
                  <SectionTitle eyebrow="GUARDED EXECUTION" title="Promise Kernel" />
                  <div className="kernel-flow">
                    {['ADMIT', 'VERIFY', 'AUTHORISE', 'REVALIDATE', 'COMMIT', 'REPLAY'].map((s, i) => (
                      <div className="kernel-step" key={s}>
                        <span className={i < 2 ? 'done' : ''}>
                          {i < 2 ? (
                            <Check size={13} />
                          ) : i === 2 ? (
                            <Users size={13} />
                          ) : i === 3 ? (
                            <RefreshCw size={13} />
                          ) : i === 4 ? (
                            <LockKeyhole size={13} />
                          ) : (
                            <FileClock size={13} />
                          )}
                        </span>
                        <small>{s}</small>
                        {i < 5 && <i />}
                      </div>
                    ))}
                  </div>
                  <p>Agents propose. The Promise Kernel disposes. No model has commit authority.</p>
                  <button className="text-button" onClick={() => setTab('Verification')}>
                    View assurance controls <ArrowRight size={14} />
                  </button>
                </section>
              </div>
            </>
          )}

          {tab === 'Workshop' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">CAPACITY & RESOURCE VIEW</span>
                  <h1>Workshop schedule</h1>
                  <p>
                    {orderCount} repair orders · {state?.bays.length ?? 4} bays · {state?.technicians.length ?? 6}{' '}
                    technicians · synthetic day plan.
                  </p>
                </div>
                <button className="btn btn-primary" onClick={runRecovery} disabled={!!busy}>
                  <Workflow size={16} /> Re-plan whole shop
                </button>
              </div>
              <section className="panel">
                <SectionTitle eyebrow="RESOURCE ALLOCATION" title="Repair order board" />
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Repair order</th>
                        <th>Concern</th>
                        <th>Technician & Skills</th>
                        <th>Bay</th>
                        <th>Start</th>
                        <th>Finish</th>
                        <th>Promise</th>
                        <th>Readiness</th>
                      </tr>
                    </thead>
                    <tbody>
                      {state?.repair_orders.map((o) => {
                        const r = state.readiness?.find((x) => x.repair_order_id === o.id);
                        const tech: any = techMap.get(o.technician_id);
                        return (
                          <tr key={o.id}>
                            <td>
                              <b>{o.id}</b>
                              <small className="table-sub">{o.priority}</small>
                            </td>
                            <td>{o.concern}</td>
                            <td>
                              <b>{tech ? `${o.technician_id} · ${tech.name}` : o.technician_id}</b>
                              <small className="table-sub">{(tech?.skills || []).join(', ')}</small>
                            </td>
                            <td>{o.bay_id}</td>
                            <td>{time(o.start_min)}</td>
                            <td>{time(o.end_min)}</td>
                            <td>{time(o.promise_min)}</td>
                            <td>
                              <span
                                className={`status-pill ${
                                  r?.readiness === 'READY'
                                    ? 'success'
                                    : r?.readiness === 'AT_RISK'
                                      ? 'warning'
                                      : r?.readiness === 'UNKNOWN'
                                        ? 'danger'
                                        : 'info'
                                }`}
                              >
                                {r?.readiness || '—'}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
              <div className="resource-grid">
                {state?.bays.map((b) => (
                  <div className="resource-card" key={b.id}>
                    <div className="resource-icon">
                      <Factory size={17} />
                    </div>
                    <div>
                      <b>
                        {b.id} · {b.name}
                      </b>
                      <small>{b.capabilities.join(' · ')}</small>
                    </div>
                    <span className={`resource-state ${b.online ? 'online' : 'offline'}`}>
                      {b.online ? 'ONLINE' : 'OFFLINE'}
                    </span>
                  </div>
                ))}
              </div>
              <div className="resource-grid tech-grid">
                {state?.technicians.map((t) => (
                  <div className="resource-card" key={t.id}>
                    <div className="resource-icon">
                      <Users size={17} />
                    </div>
                    <div>
                      <b>
                        {t.id} · {t.name}
                      </b>
                      <small>Skills: {t.skills.join(', ')}</small>
                      <small>Certs: {t.certifications.join(', ')}</small>
                    </div>
                    <span className="resource-state online">SHIFT</span>
                  </div>
                ))}
              </div>
            </>
          )}

          {tab === 'Disruptions' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">EVENT INTAKE & BLAST RADIUS</span>
                  <h1>Disruption centre</h1>
                  <p>Source events are versioned, idempotent and scoped to this demo rooftop.</p>
                </div>
                <button className="btn btn-quiet" onClick={simulateEvent} disabled={!!busy}>
                  <Zap size={16} /> Ingest test event
                </button>
              </div>
              <section className="panel">
                <div className="event-card">
                  <div className="event-icon">
                    <AlertTriangle size={21} />
                  </div>
                  <div className="event-main">
                    <div className="event-head">
                      <b>Parts delay · {disruption?.target || 'RO-104'}</b>
                      <span className="status-pill warning">ACTIVE</span>
                    </div>
                    <p>
                      Solenoid ETA shifted from {disruption ? time(disruption.original_eta_min) : '1:30 PM'} to{' '}
                      {disruption ? time(disruption.revised_eta_min) : '4:30 PM'} (+{disruption?.delay_min || 180}{' '}
                      min). This threatens the original {metrics ? time(metrics.original_promise_min) : '4:00 PM'}{' '}
                      customer promise, blocks Heavy Bay B-04 for {metrics?.heavy_bay_blocked_before_min ?? 195} min,
                      and contends for technician T-04 across downstream RO-106.
                    </p>
                    <div className="event-meta">
                      <span>{disruption?.event_id || 'EVT-SOLENOID-DELAY'}</span>
                      <span>Source: synthetic adapter</span>
                      <span>Observed: 8:00 AM IST</span>
                    </div>
                  </div>
                </div>
                <div className="impact-strip">
                  <div>
                    <small>DIRECTLY AFFECTED</small>
                    <b>RO-104 · Heavy Bay B-04</b>
                  </div>
                  <div>
                    <small>DOWNSTREAM CONTENTION</small>
                    <b>RO-106 · Tech T-04</b>
                  </div>
                  <div>
                    <small>THREATENED PROMISE</small>
                    <b>{metrics ? time(metrics.original_promise_min) : '4:00 PM'}</b>
                  </div>
                  <div>
                    <small>BLAST RADIUS</small>
                    <b>Shop-wide re-plan</b>
                  </div>
                </div>
              </section>
            </>
          )}

          {tab === 'Recovery' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">WHOLE-SHOP OPTIMISATION</span>
                  <h1>Recovery options</h1>
                  <p>Supplier eligibility, P²/Welford ETA uncertainty and schedule trade-offs in one decision.</p>
                </div>
                <button className="btn btn-primary" onClick={runRecovery} disabled={!!busy}>
                  <RefreshCw size={15} /> Recompute
                </button>
              </div>
              {proposal ? (
                <>
                  <div className="recovery-summary">
                    <div className="recovery-summary-main">
                      <span className="status-pill success">
                        <CheckCircle2 size={13} />{' '}
                        {proposal.status === 'COMMITTED'
                          ? 'COMMITTED LOCALLY'
                          : proposal.status === 'STALE'
                            ? 'STALE — REPLAN REQUIRED'
                            : proposal.verification?.verdict === 'PASS'
                              ? 'INDEPENDENTLY VERIFIED'
                              : 'PROPOSAL GENERATED'}
                      </span>
                      <h2>
                        RO-104 can complete at{' '}
                        {time(proposal.recovery?.metrics?.ro104_completion_min ?? 945)}
                      </h2>
                      <p>
                        {(proposal.recovery?.metrics?.customer_promise_min ?? 960) -
                          (proposal.recovery?.metrics?.ro104_completion_min ?? 945)}{' '}
                        minutes ahead of the original customer promise, using the eligible regional hotshot offer (
                        {proposal.recovery?.metrics?.heavy_bay_blocked_avoided_min ?? 165} min heavy-bay blocked time
                        avoided).
                      </p>
                      <div className="recovery-tags">
                        <span>
                          <Truck size={14} /> {selectedOffer?.supplier_name}
                        </span>
                        <span>
                          <Clock3 size={14} /> Part ready {time(selectedOffer?.eta_p50 || 825)} (P50)
                        </span>
                        <span>
                          <Package size={14} /> Freight {money(selectedOffer?.freight || 0)}
                        </span>
                      </div>
                    </div>
                    <div className="recovery-result">
                      <small>COMPLETION FORECAST</small>
                      <strong>
                        {time(proposal.recovery?.metrics?.ro104_completion_min ?? 945).replace(/ (AM|PM)$/, '')}{' '}
                        <em>{time(proposal.recovery?.metrics?.ro104_completion_min ?? 945).slice(-2)}</em>
                      </strong>
                      <span>
                        Original promise · {time(proposal.recovery?.metrics?.customer_promise_min ?? 960)}
                      </span>
                    </div>
                  </div>

                  {proposal.status === 'COMMITTED' && (
                    <section className="panel commit-panel">
                      <SectionTitle eyebrow="PROMISE KERNEL · GUARDED COMMIT" title="Commit result & simulated outbox">
                        <span className="status-pill success">
                          COMMITTED · STATE v{commitResult?.state_version ?? proposal.committed_state_version ?? state?.state_version}
                        </span>
                      </SectionTitle>
                      <p className="fine-print">
                        Schedule state, audit record, and {committedOutbox.length || commitResult?.outbox_count || 3} local
                        simulated outbox intents committed atomically. No external DMS, supplier, or customer dispatch was
                        triggered.
                      </p>
                      <div className="outbox-grid">
                        {(committedOutbox.length > 0
                          ? committedOutbox
                          : (commitResult?.outbox_action_types || []).map((action_type) => ({
                              action_type,
                              status: commitResult?.outbox_status || 'SIMULATED_PENDING',
                              payload: { note: 'Local simulated intent only' },
                            }))
                        ).map((item: any, idx: number) => (
                          <div className="outbox-card" key={`${item.action_type}-${idx}`}>
                            <div className="outbox-card-head">
                              <b>{item.action_type}</b>
                              <span className="status-pill info">{item.status}</span>
                            </div>
                            <small>{item.payload?.note || 'Local simulated outbox intent'}</small>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {proposal.status === 'STALE' && (
                    <section className="panel stale-panel">
                      <SectionTitle eyebrow="FRESH-STATE GUARD" title="Proposal rejected as stale (OCC_VERSION_MISMATCH)">
                        <span className="status-pill danger">409 STALE_READ_SET</span>
                      </SectionTitle>
                      <p className="fine-print">
                        Authoritative state advanced after this proposal was generated. Zero business-state mutations and
                        zero outbox intents were created. Recompute a fresh recovery plan from the current snapshot.
                      </p>
                    </section>
                  )}

                  <div className="recovery-grid">
                    <section className="panel">
                      <SectionTitle eyebrow="SUPPLIER DECISION" title="Eligible offers" />
                      <div className="offer-row selected">
                        <div className="offer-check">
                          <Check size={16} />
                        </div>
                        <div className="offer-main">
                          <b>{selectedOffer?.supplier_name}</b>
                          <small>
                            Fitment verified · stock confirmed · quote valid (
                            {selectedOffer?.eta_stats?.estimation_method || 'P2_WELFORD_STREAMING'})
                          </small>
                          <span>
                            ETA P10 {time(selectedOffer?.eta_p10 || 0)} · P50 {time(selectedOffer?.eta_p50 || 0)} · P90{' '}
                            {time(selectedOffer?.eta_p90 || 0)}
                          </span>
                        </div>
                        <strong>{money(selectedOffer?.freight || 0)}</strong>
                      </div>
                      {proposal.recovery?.rejected_offers?.map((o: any) => (
                        <div className="offer-row rejected" key={o.supplier_id}>
                          <div className="offer-x">
                            <XCircle size={16} />
                          </div>
                          <div className="offer-main">
                            <b>{o.supplier_name}</b>
                            <small>{o.rejection_reasons.join(' · ')}</small>
                          </div>
                          <strong>{money(o.freight)}</strong>
                        </div>
                      ))}
                    </section>

                    <section className="panel">
                      <SectionTitle eyebrow="OBJECTIVE LEDGER" title="Baseline vs recovered" />
                      <div className="ledger-row">
                        <span>
                          Baseline ({money(proposal.recovery?.objective?.baseline_gross_usd ?? 0)} gross −{' '}
                          {money(proposal.recovery?.objective?.baseline_lateness_usd ?? 0)} late)
                        </span>
                        <b>{money(proposal.recovery?.objective?.baseline_usd ?? 0)}</b>
                      </div>
                      <div className="ledger-row">
                        <span>
                          Recovered ({money(proposal.recovery?.objective?.recovered_gross_usd ?? 0)} gross −{' '}
                          {money(proposal.recovery?.objective?.recovered_lateness_usd ?? 0)} late −{' '}
                          {money(proposal.recovery?.objective?.recovered_freight_usd ?? 0)} freight)
                        </span>
                        <b>{money(proposal.recovery?.objective?.recovered_usd ?? 0)}</b>
                      </div>
                      <div className="ledger-row total">
                        <span>Objective delta</span>
                        <b>{signedMoney(proposal.recovery?.objective?.delta_usd ?? 0)}</b>
                      </div>
                      <p className="fine-print">
                        Reconciled USD objective delta only ({ledger?.tick_minutes || 5}-min ticks). Not dealer profit,
                        revenue or ROI.
                      </p>
                    </section>
                  </div>

                  <section className="panel plan-panel">
                    <SectionTitle eyebrow="REPLANNED WORKSHOP" title="Proposed schedule" />
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>Repair order</th>
                            <th>Start</th>
                            <th>Finish</th>
                            <th>Technician</th>
                            <th>Bay</th>
                          </tr>
                        </thead>
                        <tbody>
                          {proposal.actions.map((a: any) => (
                            <tr key={a.operation_id}>
                              <td>
                                <b>{a.repair_order_id}</b>
                              </td>
                              <td>{time(a.start_min)}</td>
                              <td>{time(a.end_min)}</td>
                              <td>{a.technician_id}</td>
                              <td>{a.bay_id}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </section>

                  <div className="proposal-actions">
                    <div>
                      <b>Proposal {proposal.proposal_id.slice(0, 8)}</b>
                      <small>
                        Read-set v{proposal.read_set.state_version} ·{' '}
                        {proposal.engine || proposal.recovery?.engine || 'CP_SAT'} ·{' '}
                        {proposal.solver_status || proposal.recovery?.solver_status}
                        {(proposal.fallback_reason || proposal.recovery?.fallback_reason) &&
                          ` (${proposal.fallback_reason || proposal.recovery?.fallback_reason})`}{' '}
                        · Status {proposal.status}
                      </small>
                    </div>
                    <div>
                      <button
                        className="btn btn-quiet"
                        onClick={reject}
                        disabled={!!busy || proposal.status === 'COMMITTED' || proposal.status === 'REJECTED'}
                      >
                        Reject
                      </button>
                      <button
                        className="btn btn-primary"
                        onClick={() => setShowApprove(true)}
                        disabled={
                          !!busy ||
                          proposal.status === 'COMMITTED' ||
                          proposal.status === 'REJECTED' ||
                          proposal.status === 'STALE' ||
                          proposal.verification?.verdict !== 'PASS'
                        }
                      >
                        <LockKeyhole size={15} />{' '}
                        {proposal.status === 'COMMITTED' ? 'Committed' : 'Approve & commit'}
                      </button>
                    </div>
                  </div>
                </>
              ) : (
                <div className="empty-state">
                  <div className="empty-icon">
                    <Route size={25} />
                  </div>
                  <h3>No recovery proposal yet</h3>
                  <p>
                    Generate a whole-shop recovery plan to compare suppliers, inspect the schedule and run independent
                    C1–C7 verification.
                  </p>
                  <button className="btn btn-primary" onClick={runRecovery} disabled={!!busy}>
                    <Workflow size={16} /> Generate recovery plan
                  </button>
                </div>
              )}
            </>
          )}

          {tab === 'Promise tracker' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">CUSTOMER COMMITMENT CONTROL</span>
                  <h1>Promise tracker</h1>
                  <p>Original customer promises remain immutable; revised forecasts require approval.</p>
                </div>
              </div>
              <section className="panel">
                <SectionTitle eyebrow="PROMISE REGISTER" title="Customer commitments" />
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Repair order</th>
                        <th>Original promise</th>
                        <th>Baseline forecast</th>
                        <th>Recovery forecast</th>
                        <th>State</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(state?.repair_orders || []).map((o) => {
                        const baseOrder = replayLedger?.baseline?.per_order?.find(
                          (x: any) => x.repair_order_id === o.id
                        );
                        const recOrder = replayLedger?.recovered?.per_order?.find(
                          (x: any) => x.repair_order_id === o.id
                        );
                        const act = proposal?.actions?.find((a: any) => a.repair_order_id === o.id);
                        const baseEnd = baseOrder?.end_min ?? o.end_min;
                        const recEnd = act?.end_min ?? recOrder?.end_min;
                        const changed = recEnd !== undefined && recEnd !== baseEnd;
                        const isCrit = o.id === 'RO-104';
                        return (
                          <tr key={o.id}>
                            <td>
                              <b>{o.id}</b>
                              <small className="table-sub">{o.concern}</small>
                            </td>
                            <td>{time(o.promise_min)}</td>
                            <td className={baseEnd > o.promise_min ? 'text-danger' : ''}>{time(baseEnd)}</td>
                            <td className={recEnd !== undefined && recEnd <= o.promise_min ? 'text-green' : ''}>
                              {recEnd !== undefined ? time(recEnd) : '—'}
                            </td>
                            <td>
                              <span
                                className={`status-pill ${
                                  proposal?.status === 'COMMITTED' && isCrit
                                    ? 'success'
                                    : isCrit
                                      ? 'warning'
                                      : changed
                                        ? 'info'
                                        : 'success'
                                }`}
                              >
                                {proposal?.status === 'COMMITTED' && isCrit
                                  ? 'PROMISE PROTECTED'
                                  : isCrit
                                    ? 'APPROVAL REQUIRED'
                                    : changed
                                      ? 'RESCHEDULED'
                                      : 'UNCHANGED'}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>
            </>
          )}

          {tab === 'Verification' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">PROMISE KERNEL · SAFETY GATE</span>
                  <h1>Verification & governance</h1>
                  <p>Feasibility, authority and freshness are separate gates. A model cannot commit.</p>
                </div>
                <button className="btn btn-quiet" onClick={runArena} disabled={!!busy}>
                  <Play size={15} />
                  {busy === 'arena' ? 'Running arena…' : 'Run Agent Arena'}
                </button>
              </div>
              <section className="panel">
                <SectionTitle eyebrow="INDEPENDENT VERIFIER" title="C1–C7 hard constraints" />
                {(
                  proposal?.verification?.constraints || [
                    { constraint_id: 'C1', name: 'Skill and certification' },
                    { constraint_id: 'C2', name: 'Parts readiness' },
                    { constraint_id: 'C3', name: 'Precedence' },
                    { constraint_id: 'C4', name: 'Bay capability' },
                    { constraint_id: 'C5', name: 'Operating calendar' },
                    { constraint_id: 'C6', name: 'Technician exclusivity' },
                    { constraint_id: 'C7', name: 'Bay exclusivity and physical state' },
                  ]
                ).map((c: any) => (
                  <div className="constraint-row" key={c.constraint_id}>
                    <span
                      className={`constraint-check ${
                        c.passed === false ? 'fail' : c.passed === true ? 'pass' : ''
                      }`}
                    >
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
                            ? 'Independent check passed'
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
                      <b>Agent A ({arena.agent_a.proposal_id.slice(0, 8)})</b>
                      <strong>Committed once ({arena.agent_a.commit.outbox_count} outbox intents)</strong>
                      <small>
                        v{arena.initial_state_version} → v{arena.agent_a.commit.state_version} · C1–C7{' '}
                        {arena.agent_a.verification} ·{' '}
                        {arena.agent_a.ro104_window
                          ? `${time(arena.agent_a.ro104_window[0])}–${time(arena.agent_a.ro104_window[1])}`
                          : ''}
                      </small>
                    </div>
                    <div>
                      <span className="status-pill danger">STALE REJECTED (HTTP {arena.agent_b.commit.http_status || 409})</span>
                      <b>Agent B ({arena.agent_b.proposal_id.slice(0, 8)})</b>
                      <strong>
                        {arena.agent_b.commit.occ_code || arena.agent_b.commit.code} ({arena.agent_b.commit.code})
                      </strong>
                      <small>
                        Expected v{arena.agent_b.commit.expected_version}; current v{arena.agent_b.commit.actual_version} ·
                        0 outbox events · Status {arena.agent_b.original_proposal_status || 'STALE'}
                      </small>
                    </div>
                    {arena.agent_b_replanned && (
                      <div>
                        <span className="status-pill info">RE-PLANNED ON v{arena.agent_b_replanned.read_set_version}</span>
                        <b>Agent B New ({arena.agent_b_replanned.proposal_id.slice(0, 8)})</b>
                        <strong>
                          {arena.agent_b_replanned.status} (C1–C7 {arena.agent_b_replanned.verification})
                        </strong>
                        <small>
                          Brand-new proposal from v{arena.agent_b_replanned.read_set_version} · Never silently amended ·
                          Not auto-committed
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
                    Proposal read-sets are revalidated entity-by-entity immediately inside the SQLite transaction. A
                    stale proposal returns HTTP 409 (STALE_READ_SET / OCC_VERSION_MISMATCH) and is rejected without
                    outbox effects.
                  </p>
                </div>
              </div>
            </>
          )}

          {tab === 'History & audit' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">TRACEABLE DECISIONS</span>
                  <h1>History & audit</h1>
                  <p>Baseline vs recovered arithmetic, audit trace, and local simulated outbox intents.</p>
                </div>
                <button className="btn btn-quiet" onClick={refreshReplay}>
                  <RefreshCw size={15} /> Refresh trace
                </button>
              </div>
              {replay ? (
                <>
                  {replayLedger && (
                    <section className="panel replay-compare">
                      <SectionTitle eyebrow="PAIRED LEDGER COMPARISON" title="Baseline vs. recovered replay" />
                      <div className="replay-grid">
                        <div className="replay-col">
                          <span className="status-pill warning">UNMITIGATED BASELINE</span>
                          <b>
                            {time(replayLedger.baseline.critical_completion_min)} (Tick{' '}
                            {replayLedger.baseline.critical_completion_tick})
                          </b>
                          <small>
                            Heavy-bay blocked: {replayLedger.baseline.heavy_bay_blocked_min} min · Promise{' '}
                            {time(replayLedger.baseline.critical_promise_min)}{' '}
                            {replayLedger.baseline.critical_promise_met ? 'met' : 'missed'}
                          </small>
                          <div className="replay-math">
                            {money(replayLedger.baseline.gross_usd)} gross −{' '}
                            {money(replayLedger.baseline.lateness_usd)} lateness ={' '}
                            <b>{money(replayLedger.baseline.net_objective_usd)}</b>
                          </div>
                        </div>
                        <div className="replay-col">
                          <span className="status-pill success">RECOVERED PLAN</span>
                          <b>
                            {time(replayLedger.recovered.critical_completion_min)} (Tick{' '}
                            {replayLedger.recovered.critical_completion_tick})
                          </b>
                          <small>
                            Heavy-bay blocked: {replayLedger.recovered.heavy_bay_blocked_min} min (
                            {replayLedger.delta.heavy_bay_blocked_avoided_min} min avoided) · Promise{' '}
                            {replayLedger.recovered.critical_promise_met ? 'met' : 'missed'}
                          </small>
                          <div className="replay-math">
                            {money(replayLedger.recovered.gross_usd)} gross −{' '}
                            {money(replayLedger.recovered.lateness_usd)} lateness −{' '}
                            {money(replayLedger.recovered.freight_usd)} freight ={' '}
                            <b className="text-green">
                              {money(replayLedger.recovered.net_objective_usd)} (
                              {signedMoney(replayLedger.delta.net_objective_delta_usd)} Δ)
                            </b>
                          </div>
                        </div>
                      </div>
                    </section>
                  )}

                  <section className="panel outbox-section">
                    <SectionTitle
                      eyebrow="LOCAL SIMULATED DISPATCH"
                      title={`Outbox intents (${replay.outbox.length})`}
                    />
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
                        Zero outbox intents recorded. Approve a verified, fresh proposal to record local simulated
                        intents.
                      </p>
                    )}
                  </section>

                  <section className="panel">
                    <SectionTitle eyebrow="DECISION TRACE" title="Replay ledger" />
                    <div className="trace-list">
                      {[
                        ...(replay.events || []).map((x: any) => ({
                          label: 'EVENT INGESTED',
                          detail: `${x.event_type} · ${x.target}`,
                          time: x.observed_at,
                        })),
                        ...(replay.proposals || []).map((x: any) => ({
                          label: `PROPOSAL ${x.status}`,
                          detail: `${x.proposer_id} · ${x.proposal_id.slice(0, 8)}`,
                          time: x.expires_at,
                        })),
                        ...(replay.audit || []).map((x: any) => ({
                          label: x.event_type,
                          detail: x.payload?.reason || x.payload?.message || x.actor?.actor_id,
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
                          <time>{x.time ? new Date(x.time).toLocaleString() : ''}</time>
                        </div>
                      ))}
                    </div>
                  </section>

                  <section className="panel">
                    <SectionTitle eyebrow="CURRENT SNAPSHOT" title={`State version ${replay.state.state_version}`} />
                    <p className="fine-print">Snapshot hash · {replay.state.snapshot_hash}</p>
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
                  <p>Load the replay ledger to inspect decisions and audit records.</p>
                  <button className="btn btn-primary" onClick={refreshReplay}>
                    Load replay
                  </button>
                </div>
              )}
            </>
          )}

          {tab === 'Analytics' && (
            <>
              <div className="page-heading">
                <div>
                  <span className="eyebrow">DECISION LEDGER · SYNTHETIC ({analyticsMode} VIEW)</span>
                  <h1>Operational analytics</h1>
                  <p>
                    {analyticsMode === 'USD'
                      ? 'All metrics below reconcile directly to the synthetic S-MATH-01 USD decision ledger.'
                      : 'Separate unvalidated illustrative India planning assumptions (never combined with USD scenario metrics).'}
                  </p>
                </div>
                <div className="heading-actions">
                  <button
                    className={`btn ${analyticsMode === 'USD' ? 'btn-primary' : 'btn-quiet'}`}
                    onClick={() => setAnalyticsMode('USD')}
                  >
                    USD Scenario Ledger
                  </button>
                  <button
                    className={`btn ${analyticsMode === 'INR' ? 'btn-primary' : 'btn-quiet'}`}
                    onClick={() => setAnalyticsMode('INR')}
                  >
                    INR Planning Model (Separate)
                  </button>
                </div>
              </div>

              {analyticsMode === 'USD' ? (
                <>
                  <div className="stats-grid">
                    <StatCard
                      label="Recovered bay time"
                      value={metrics ? `${metrics.heavy_bay_blocked_avoided_min} min` : '—'}
                      sub={
                        metrics
                          ? `${metrics.heavy_bay_blocked_before_min} → ${metrics.heavy_bay_blocked_after_min} min blocked`
                          : 'Heavy-bay blocked time avoided'
                      }
                      icon={<Gauge size={18} />}
                      tone="green"
                    />
                    <StatCard
                      label="Completion vs promise"
                      value={metrics ? `${metrics.minutes_early_vs_promise} min early` : '—'}
                      sub={
                        metrics
                          ? `Tick ${metrics.baseline_completion_tick} → Tick ${metrics.recovered_completion_tick}`
                          : 'RO-104 recovered completion'
                      }
                      icon={<Clock3 size={18} />}
                      tone="blue"
                    />
                    <StatCard
                      label="Supplier freight"
                      value={metrics ? money(metrics.hotshot_freight_usd) : '—'}
                      sub="Regional hotshot option"
                      icon={<Truck size={18} />}
                      tone="amber"
                    />
                    <StatCard
                      label="Net objective delta"
                      value={metrics ? signedMoney(metrics.objective_delta_usd) : '—'}
                      sub="USD synthetic objective only"
                      icon={<ArrowUpRight size={18} />}
                      tone="violet"
                    />
                  </div>
                  <section className="panel">
                    <SectionTitle eyebrow="RECONCILED SCENARIO ARITHMETIC (USD)" title="Single-currency decision ledger" />
                    <div className="ledger-row">
                      <span>
                        Unmitigated baseline ({money(metrics?.baseline_gross_usd ?? 0)} gross −{' '}
                        {money(metrics?.baseline_lateness_usd ?? 0)} lateness)
                      </span>
                      <b>{money(metrics?.baseline_objective_usd ?? 0)}</b>
                    </div>
                    <div className="ledger-row">
                      <span>
                        Recovered schedule ({money(metrics?.recovered_gross_usd ?? 0)} gross −{' '}
                        {money(metrics?.recovered_lateness_usd ?? 0)} lateness −{' '}
                        {money(metrics?.hotshot_freight_usd ?? 0)} freight)
                      </span>
                      <b>{money(metrics?.recovered_objective_usd ?? 0)}</b>
                    </div>
                    <div className="ledger-row total">
                      <span>Net synthetic objective delta</span>
                      <b>{signedMoney(metrics?.objective_delta_usd ?? 0)}</b>
                    </div>
                    <p className="fine-print">
                      {metrics?.evidence || 'SYNTHETIC — NOT OBSERVED DEALER PERFORMANCE'}. Single scenario currency:
                      USD. Not dealer profit, revenue or ROI.
                    </p>
                  </section>
                </>
              ) : (
                <section className="panel">
                  <SectionTitle
                    eyebrow="ILLUSTRATIVE INDIA MODEL · INR ONLY"
                    title="Per-rooftop annual value assumptions"
                  />
                  <div className="inr-value">
                    <strong>₹{(metrics?.annual_rooftop_value_inr ?? 624000).toLocaleString('en-IN')}</strong>
                    <span>All modelled levers · annual · assumption-based</span>
                  </div>
                  <div className="ledger-row">
                    <span>Recovery only</span>
                    <b>₹{(metrics?.annual_recovery_only_inr ?? 296000).toLocaleString('en-IN')}</b>
                  </div>
                  <div className="ledger-row">
                    <span>All modelled levers</span>
                    <b>₹{(metrics?.annual_rooftop_value_inr ?? 624000).toLocaleString('en-IN')}</b>
                  </div>
                  <p className="fine-print">
                    {metrics?.financial_model_label}. Planning basis: 15,000 ROs/year, 5% stalls, ₹800 per sellable
                    bay-hour, ₹1,500 per stall, 10 technicians and 300 working days. No field validation is claimed, and
                    these INR figures are never combined with the USD S-MATH-01 ledger.
                  </p>
                </section>
              )}
            </>
          )}

          <footer className="app-footer">
            <span>PRAVEX · Promise Recovery and Assurance through Verified EXecution</span>
            <span>
              Host DMS remains authoritative <i /> Local synthetic environment
            </span>
          </footer>
        </div>
      </main>

      {showApprove && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setShowApprove(false);
          }}
        >
          <div className="modal" role="dialog" aria-modal="true" aria-labelledby="approve-title">
            <div className="modal-icon">
              <LockKeyhole size={21} />
            </div>
            <h2 id="approve-title">Approve recovery proposal?</h2>
            <p>
              This applies the proposed schedule to the local synthetic state and records local simulated outbox
              intents. It does not contact Tekion, suppliers or customers.
            </p>
            <label htmlFor="approval-reason">Approval reason</label>
            <textarea
              id="approval-reason"
              value={approvalReason}
              onChange={(e) => setApprovalReason(e.target.value)}
              rows={3}
            />
            <div className="modal-actions">
              <button className="btn btn-quiet" onClick={() => setShowApprove(false)}>
                Cancel
              </button>
              <button
                className="btn btn-primary"
                onClick={approve}
                disabled={!!busy || approvalReason.trim().length < 8}
              >
                {busy === 'approve' ? 'Committing…' : 'Confirm guarded commit'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
