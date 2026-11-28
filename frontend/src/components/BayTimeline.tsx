import { useState } from 'react';
import { Order } from '../types';

type Action = { repair_order_id: string; bay_id: string; start_min: number; end_min: number };
type Props = { orders: Order[]; bays: any[]; recovered?: Action[]; now?: number };

const T0 = 480; // 8:00 AM
const T1 = 1200; // 8:00 PM
const span = T1 - T0;
const pct = (m: number) => `${(Math.min(Math.max(m, T0), T1) - T0) / span * 100}%`;
const hh = (m: number) => `${Math.floor(m / 60) % 12 || 12}${m >= 720 ? 'p' : 'a'}`;

/** Bay-by-time view: current plan vs verified recovery plan, plotted only from API data. */
export default function BayTimeline({ orders, bays, recovered, now = 810 }: Props) {
  const [view, setView] = useState<'current' | 'recovered'>(recovered ? 'recovered' : 'current');
  const active = view === 'recovered' && recovered ? recovered : null;
  const rows = orders.map((o) => {
    const a = active?.find((x) => x.repair_order_id === o.id);
    return { o, bay: a?.bay_id ?? o.bay_id, start: a?.start_min ?? o.start_min, end: a?.end_min ?? o.end_min };
  });
  const ticks = Array.from({ length: (T1 - T0) / 120 + 1 }, (_, i) => T0 + i * 120);
  return (
    <div className="gantt" role="group" aria-label="Bay schedule timeline">
      <div className="gantt-bar">
        <div className="gantt-legend">
          <span><i className="lg ok" />On promise</span>
          <span><i className="lg late" />Late vs promise</span>
          <span><i className="lg hold" />Waiting on part</span>
          <span><i className="lg now" />Now</span>
        </div>
        <div className="seg" role="tablist">
          <button role="tab" aria-selected={view === 'current'} className={view === 'current' ? 'on' : ''} onClick={() => setView('current')}>Current plan</button>
          <button role="tab" aria-selected={view === 'recovered'} disabled={!recovered} className={view === 'recovered' ? 'on' : ''} onClick={() => setView('recovered')} title={recovered ? '' : 'Run recovery to compare'}>Recovered plan</button>
        </div>
      </div>
      <div className="gantt-axis">
        <span className="gantt-label">BAY</span>
        <div className="gantt-track axis">{ticks.map((t) => <b key={t} style={{ left: pct(t) }}>{hh(t)}</b>)}</div>
      </div>
      {bays.map((b) => (
        <div className="gantt-lane" key={b.id}>
          <span className="gantt-label"><b>{b.name}</b><small>{b.online ? `${b.lift_capacity_kg} kg` : 'OFFLINE'}</small></span>
          <div className="gantt-track">
            {ticks.map((t) => <u key={t} style={{ left: pct(t) }} />)}
            <s className="now-line" style={{ left: pct(now) }} />
            {rows.filter((r) => r.bay === b.id).map(({ o, start, end }) => {
              const late = end > o.promise_min;
              const hold = o.status === 'WAITING_PARTS' && view === 'current';
              return (
                <div key={o.id} tabIndex={0}
                  className={`gantt-block ${hold ? 'hold' : late ? 'late' : 'ok'}`}
                  style={{ left: pct(start), width: `calc(${pct(end)} - ${pct(start)})` }}
                  title={`${o.id} ${o.concern} · ${start}–${end} min · promise ${o.promise_min}`}>
                  <b>{o.id}</b><small>{o.concern}</small>
                  <i className="promise-tick" style={{ left: `calc((${o.promise_min} - ${start}) / ${Math.max(end - start, 1)} * 100%)`, display: o.promise_min > start && o.promise_min < end ? 'block' : 'none' }} />
                </div>
              );
            })}
          </div>
        </div>
      ))}
      <p className="fine-print">Bars use start/end minutes from the API. Red = completion after the original promise. Recovered plan is the proposal's verified actions.</p>
    </div>
  );
}
