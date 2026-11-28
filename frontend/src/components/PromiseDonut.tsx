import { Readiness } from '../types';

export default function PromiseDonut({ readiness }: { readiness: Readiness[] }) {
  const total = readiness.length || 1;
  const blocked = readiness.filter((r) => r.readiness === 'BLOCKED' || r.readiness === 'UNKNOWN').length;
  const atRisk = readiness.filter((r) => r.readiness === 'AT_RISK').length;
  const onTime = Math.max(0, total - blocked - atRisk);
  const onTimePct = Math.round((onTime / total) * 100);
  const atRiskPct = Math.round((atRisk / total) * 100);
  const blockedPct = Math.max(0, 100 - onTimePct - atRiskPct);

  const radius = 42;
  const circumference = 2 * Math.PI * radius;
  const onTimeLen = (onTime / total) * circumference;
  const atRiskLen = (atRisk / total) * circumference;
  const blockedLen = (blocked / total) * circumference;

  return (
    <div className="donut-card">
      <svg width="116" height="116" viewBox="0 0 116 116" aria-label={`Promise performance ${onTimePct}% on-time`}>
        <circle cx="58" cy="58" r={radius} fill="none" stroke="#eef2f6" strokeWidth="14" />
        <circle
          cx="58"
          cy="58"
          r={radius}
          fill="none"
          stroke="#22c55e"
          strokeWidth="14"
          strokeDasharray={`${onTimeLen} ${circumference}`}
          transform="rotate(-90 58 58)"
        />
        {atRisk > 0 && (
          <circle
            cx="58"
            cy="58"
            r={radius}
            fill="none"
            stroke="#f59e0b"
            strokeWidth="14"
            strokeDasharray={`${atRiskLen} ${circumference}`}
            strokeDashoffset={-onTimeLen}
            transform="rotate(-90 58 58)"
          />
        )}
        {blocked > 0 && (
          <circle
            cx="58"
            cy="58"
            r={radius}
            fill="none"
            stroke="#ef4444"
            strokeWidth="14"
            strokeDasharray={`${blockedLen} ${circumference}`}
            strokeDashoffset={-(onTimeLen + atRiskLen)}
            transform="rotate(-90 58 58)"
          />
        )}
        <text x="58" y="55" textAnchor="middle" className="donut-pct">
          {onTimePct}%
        </text>
        <text x="58" y="71" textAnchor="middle" className="donut-sub">
          On-Time
        </text>
      </svg>

      <div className="donut-legend">
        <div>
          <span className="dot green" />
          <span>On-Time ({onTime})</span>
          <b>{onTimePct}%</b>
        </div>
        <div>
          <span className="dot amber" />
          <span>At Risk ({atRisk})</span>
          <b>{atRiskPct}%</b>
        </div>
        <div>
          <span className="dot red" />
          <span>Blocked ({blocked})</span>
          <b>{blockedPct}%</b>
        </div>
      </div>
    </div>
  );
}
