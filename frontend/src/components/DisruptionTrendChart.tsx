import { DisruptionTrend } from '../types';

export default function DisruptionTrendChart({ trend }: { trend: DisruptionTrend | null }) {
  const days = trend?.days || [];
  const maxTotal = Math.max(
    4,
    ...days.map((d) => d.parts_delay + d.tech_absence + d.bay_outage)
  );

  return (
    <div className="trend-wrap">
      <div className="trend-bars">
        {days.map((d) => {
          const pH = (d.parts_delay / maxTotal) * 92;
          const tH = (d.tech_absence / maxTotal) * 92;
          const bH = (d.bay_outage / maxTotal) * 92;
          return (
            <div className="trend-col" key={d.date} title={`${d.date}: ${d.parts_delay} parts, ${d.tech_absence} tech, ${d.bay_outage} bay`}>
              <div className="trend-stack">
                {bH > 0 && <span className="seg bay" style={{ height: `${Math.max(6, bH)}px` }} />}
                {tH > 0 && <span className="seg tech" style={{ height: `${Math.max(6, tH)}px` }} />}
                {pH > 0 && <span className="seg parts" style={{ height: `${Math.max(6, pH)}px` }} />}
              </div>
              <small>{d.label}</small>
            </div>
          );
        })}
      </div>
      <div className="trend-legend">
        <span>
          <i className="dot navy" /> Parts Delay
        </span>
        <span>
          <i className="dot violet" /> Technician Absence
        </span>
        <span>
          <i className="dot blue" /> Bay Offline
        </span>
      </div>
    </div>
  );
}
