import { ReactNode } from 'react';

export default function StatCard({
  label,
  value,
  sub,
  icon,
  tone = 'navy',
  badge,
}: {
  label: string;
  value: string;
  sub: string;
  icon: ReactNode;
  tone?: string;
  badge?: string;
}) {
  return (
    <div className="stat-card">
      <div className={`stat-icon ${tone}`}>{icon}</div>
      <div className="stat-copy">
        <div className="stat-head">
          <span>{label}</span>
          <em className="synthetic-mini-chip">{badge || 'SYNTHETIC'}</em>
        </div>
        <strong>{value}</strong>
        <small>{sub}</small>
      </div>
    </div>
  );
}
