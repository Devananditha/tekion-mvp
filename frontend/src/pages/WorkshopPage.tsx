import { Factory, Users, Workflow } from 'lucide-react';
import SectionTitle from '../components/SectionTitle';
import WorkshopGantt from '../components/WorkshopGantt';
import { Order, Proposal, State } from '../types';
import { formatTime } from '../lib/format';

export default function WorkshopPage({
  state,
  proposal,
  recommendedActions,
  busy,
  onRunRecovery,
  onSelectOrder,
}: {
  state: State | null;
  proposal: Proposal | null;
  recommendedActions?: any[];
  busy: string;
  onRunRecovery: (navigateToRecovery?: boolean) => void;
  onSelectOrder: (order: Order) => void;
}) {
  const orderCount = state?.repair_orders.length ?? 0;
  const bayCount = state?.bays.length ?? 4;
  const techCount = state?.technicians.length ?? 6;
  const techMap = new Map((state?.technicians || []).map((t: any) => [t.id, t]));

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">CAPACITY &amp; RESOURCE VIEW</span>
          <h1>Workshop schedule</h1>
          <p>
            {orderCount} repair orders · {state?.operations?.length || orderCount} operations · {bayCount} bays ·{' '}
            {techCount} technicians · synthetic day plan.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => onRunRecovery(true)} disabled={!!busy}>
          <Workflow size={16} /> Re-plan whole shop
        </button>
      </div>

      {state && (
        <section className="panel plan-panel">
          <SectionTitle eyebrow="INTERACTIVE BAY TIMELINE" title="All service bays &amp; operations" />
          <WorkshopGantt
            state={state}
            proposal={proposal}
            recommendedActions={recommendedActions}
            onSelectOrder={onSelectOrder}
            compact={false}
          />
        </section>
      )}

      <section className="panel">
        <SectionTitle eyebrow="RESOURCE ALLOCATION" title="Repair order board" />
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Repair order</th>
                <th>Concern</th>
                <th>Technician &amp; Skills</th>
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
                  <tr key={o.id} onClick={() => onSelectOrder(o)} className="clickable-row">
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
                    <td>{formatTime(o.start_min)}</td>
                    <td>{formatTime(o.end_min)}</td>
                    <td>{formatTime(o.promise_min)}</td>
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
              <small>{(b.capabilities || []).join(' · ')}</small>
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
              <small>Skills: {(t.skills || []).join(', ')}</small>
              <small>Certs: {(t.certifications || []).join(', ')}</small>
            </div>
            <span className="resource-state online">SHIFT</span>
          </div>
        ))}
      </div>
    </>
  );
}
