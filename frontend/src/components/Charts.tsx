import { useEffect, useRef, useState } from "react";
import type { CurvePt } from "../types";
import { hhmm } from "../format";

export interface Series {
  name: string;
  color: string;
  dash?: string;
  points: CurvePt[];
}

export function CompletionChart({ series, nowMin }: { series: Series[]; nowMin?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 600, h: 160 });
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setSize({ w: Math.max(200, e.contentRect.width), h: Math.max(100, e.contentRect.height) }));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const pts = series[0]?.points ?? [];
  if (!pts.length) return <div className="empty">No schedule to chart yet.</div>;
  const pad = { l: 34, r: 12, t: 8, b: 20 };
  const x0 = pts[0].t_min;
  const x1 = pts[pts.length - 1].t_min;
  const X = (t: number) => pad.l + ((t - x0) / Math.max(1, x1 - x0)) * (size.w - pad.l - pad.r);
  const Y = (v: number) => pad.t + (1 - v / 100) * (size.h - pad.t - pad.b);
  return (
    <div ref={box} style={{ position: "relative", width: "100%", height: "100%" }}>
      <svg className="chart" width={size.w} height={size.h} role="img" aria-label="Cumulative share of repair orders finished by hour"
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const t = x0 + ((e.clientX - r.left - pad.l) / (size.w - pad.l - pad.r)) * (x1 - x0);
          let best = 0;
          pts.forEach((p, i) => { if (Math.abs(p.t_min - t) < Math.abs(pts[best].t_min - t)) best = i; });
          setHover(best);
        }}
        onMouseLeave={() => setHover(null)}>
        {[0, 25, 50, 75, 100].map((v) => (
          <g key={v}>
            <line className="grid" x1={pad.l} x2={size.w - pad.r} y1={Y(v)} y2={Y(v)} />
            <text x={pad.l - 6} y={Y(v) + 3} textAnchor="end">{v}%</text>
          </g>
        ))}
        {pts.map((p, i) => (i % 2 === 0 ? <text key={p.t_min} x={X(p.t_min)} y={size.h - 5} textAnchor="middle">{hhmm(p.t_min)}</text> : null))}
        {nowMin !== undefined && nowMin >= x0 && nowMin <= x1 && (
          <g>
            <line x1={X(nowMin)} x2={X(nowMin)} y1={pad.t} y2={size.h - pad.b} stroke="#DDA36B" strokeDasharray="3 3" opacity={0.7} />
            <text x={X(nowMin) + 4} y={pad.t + 9} style={{ fill: "#DDA36B" }}>now</text>
          </g>
        )}
        {series.map((s) => (
          <polyline key={s.name} fill="none" stroke={s.color} strokeWidth={2} strokeDasharray={s.dash} strokeLinejoin="round"
            points={s.points.map((p) => `${X(p.t_min).toFixed(1)},${Y(p.pct).toFixed(1)}`).join(" ")} />
        ))}
        {hover !== null && (
          <line x1={X(pts[hover].t_min)} x2={X(pts[hover].t_min)} y1={pad.t} y2={size.h - pad.b} stroke="rgba(248,246,240,.3)" />
        )}
      </svg>
      {hover !== null && (
        <div className="tip" style={{ left: X(pts[hover].t_min), top: 40 }}>
          <b className="num">{hhmm(pts[hover].t_min)}</b>
          {series.map((s) => (
            <div className="tip-row" key={s.name}>
              <span><i style={{ display: "inline-block", width: 10, height: 2, background: s.color, marginRight: 6, verticalAlign: "middle" }} />{s.name}</span>
              <span className="num">{s.points[hover]?.pct.toFixed(0)}%</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function Legend({ series }: { series: Series[] }) {
  return (
    <div className="legend">
      {series.map((s) => (
        <span key={s.name}>
          <i style={{ background: s.color }} />
          {s.name}
        </span>
      ))}
    </div>
  );
}
