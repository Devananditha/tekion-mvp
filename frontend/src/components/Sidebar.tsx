import {
  AlertTriangle,
  BarChart3,
  Clock3,
  Factory,
  FileWarning,
  Gauge,
  History,
  LayoutDashboard,
  ShieldCheck,
  Swords,
  Workflow,
} from 'lucide-react';
import { ScenariosPayload, Tab } from '../types';

const nav: { name: Tab; icon: any; group: string }[] = [
  { name: 'Overview', icon: LayoutDashboard, group: 'WORKSPACE' },
  { name: 'Workshop', icon: Factory, group: 'WORKSPACE' },
  { name: 'Disruptions', icon: AlertTriangle, group: 'WORKSPACE' },
  { name: 'Recovery', icon: Workflow, group: 'WORKSPACE' },
  { name: 'Promise tracker', icon: Clock3, group: 'WORKSPACE' },
  { name: 'Verification', icon: ShieldCheck, group: 'GOVERNANCE' },
  { name: 'Agent Arena', icon: Swords, group: 'GOVERNANCE' },
  { name: 'History & audit', icon: History, group: 'GOVERNANCE' },
  { name: 'Analytics', icon: BarChart3, group: 'INSIGHTS' },
  { name: 'Engine & Benchmarks', icon: Gauge, group: 'INSIGHTS' },
  { name: 'Operations Hub', icon: FileWarning, group: 'V2 ENGINE' },
];

const groupedNav = ['WORKSPACE', 'GOVERNANCE', 'INSIGHTS', 'V2 ENGINE'];

export default function Sidebar({
  tab,
  onSelectTab,
  riskCount,
  scenarios,
  activeScenarioId,
  onSwitchScenario,
  onOpenBoundary,
  busy,
}: {
  tab: Tab;
  onSelectTab: (tab: Tab) => void;
  riskCount: number;
  scenarios: ScenariosPayload | null;
  activeScenarioId: string;
  onSwitchScenario: (scenarioId: string) => void;
  onOpenBoundary?: () => void;
  busy: string;
}) {
  return (
    <aside className="sidebar" aria-label="Primary navigation">
      <div className="brand">
        <div className="brand-mark">
          <Workflow size={20} />
        </div>
        <div>
          <b>PRAVEX</b>
          <small>OPERATIONS INTELLIGENCE</small>
        </div>
      </div>

      <div className="rooftop-switch">
        <span className="rooftop-dot" />
        <div className="rooftop-select-wrap">
          <label htmlFor="scenario-switcher" className="rooftop-label">
            ACTIVE ROOFTOP SCENARIO
          </label>
          <select
            id="scenario-switcher"
            aria-label="Active scenario selector"
            className="rooftop-select"
            value={activeScenarioId}
            onChange={(e) => onSwitchScenario(e.target.value)}
            disabled={!!busy}
          >
            {(scenarios?.scenarios || [
              { scenario_id: 'S-MATH-01', label: 'Stage 2 Golden Replay', currency: 'USD' },
              { scenario_id: 'BLR-HERO-01', label: 'Metro Auto Rooftop #01 · Whitefield', currency: 'INR' },
            ]).map((s) => (
              <option key={s.scenario_id} value={s.scenario_id}>
                {s.scenario_id} · {s.currency}
              </option>
            ))}
          </select>
          <small className="rooftop-sub">
            {activeScenarioId === 'BLR-HERO-01'
              ? 'Metro Auto Group · Rooftop #01 (Whitefield)'
              : 'Demo rooftop · Synthetic golden replay'}
          </small>
        </div>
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
                  aria-current={tab === n.name ? 'page' : undefined}
                  onClick={() => onSelectTab(n.name)}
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
  );
}
