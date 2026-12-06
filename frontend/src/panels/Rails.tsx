import type { Overview } from "../types";
import { hhmm } from "../format";

export type Tab = "overview" | "confidence" | "disruptions" | "recovery" | "verification" | "impact";
export const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Vehicle Overview" },
  { id: "confidence", label: "Confidence" },
  { id: "disruptions", label: "Disruptions" },
  { id: "recovery", label: "Recovery" },
  { id: "verification", label: "Verification" },
  { id: "impact", label: "Impact" },
];

export function TopBar({ overview, onResetDemo, busy }: { overview: Overview | null; onResetDemo: () => void; busy: boolean }) {
  return (
    <header className="top">
      <div className="brand">
        <svg className="brand-mark" viewBox="0 0 28 28" aria-hidden="true">
          <path d="M4 22 L14 4 L24 22" fill="none" strokeWidth="2.4" strokeLinejoin="round" />
          <path d="M9 17 H19" stroke="#eef6f6" strokeWidth="2" />
          <circle cx="14" cy="22" r="2" />
        </svg>
        <span className="brand-name">PRAVEX</span>
        <span className="brand-sub">Service operations</span>
      </div>
      <div className="top-right">
        <span className="flag synthetic" data-testid="flag-synthetic">Synthetic demo data</span>
        <span className="flag partner">Partner integration not connected</span>
        <span className="clock" title="Workshop clock in the synthetic scenario">{overview ? hhmm(overview.now_min) : "--:--"}</span>
        <a className="ghost-btn" href="/cabin.html" target="_blank" rel="noreferrer" data-testid="open-cabin">Driver view</a>
        <button className="ghost-btn" onClick={onResetDemo} disabled={busy} data-testid="reset-demo">Reset demo</button>
        <span className="avatar" title={`Service manager, ${overview?.rooftop_id ?? ""}`}>SM</span>
      </div>
    </header>
  );
}

