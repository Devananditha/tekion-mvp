import { useEffect, useState } from "react";
import { api } from "../api";
import type { Explain, RoDetail, WhatIf } from "../types";
import { dur, usd } from "../format";

type Mode = "explain" | "whatif" | "simulate" | null;

export function Dock({ selectedRo, detail, onAssurance, onEngineFinding, onResetDemo, busy, status }: {
  selectedRo: string | null;
  detail: RoDetail | null;
  onAssurance: () => void;
  onEngineFinding: () => void;
  onResetDemo: () => void;
  busy: boolean;
  status: string;
}) {
  const [mode, setMode] = useState<Mode>(null);
  const [explain, setExplain] = useState<Explain | null>(null);
  const [wi, setWi] = useState<WhatIf | null>(null);
  const [wiBusy, setWiBusy] = useState(false);
  const [err, setErr] = useState("");
  const [targets, setTargets] = useState<{ parts: string[]; techs: string[]; bays: string[] }>({ parts: [], techs: [], bays: [] });
  const [kind, setKind] = useState("PARTS_DELAY");
  const [target, setTarget] = useState("");
  const [delay, setDelay] = useState(120);

  useEffect(() => {
    // capture phase + deferred close so the stage's handler still sees the drawer and ignores this Escape
    const k = (e: KeyboardEvent) => e.key === "Escape" && window.setTimeout(() => setMode(null), 0);
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, []);

  const open = async (m: Mode) => {
    setErr("");
    if (mode === m) return setMode(null);
    setMode(m);
    try {
      if (m === "explain") setExplain(await api.explain(selectedRo ?? undefined));
      if (m === "whatif") {
        const s = (await api.state()).snapshot;
        const t = { parts: s.parts.map((p) => p.part_id), techs: s.technicians.map((x) => x.tech_id), bays: s.bays.filter((b) => b.online).map((b) => b.bay_id) };
        setTargets(t);
        const own = detail?.operations.flatMap((o) => o.parts.map((p) => p.part_id))[0];
        setKind("PARTS_DELAY");
        setTarget(own ?? t.parts[0] ?? "");
        setWi(null);
      }
    } catch (e) {
      setErr(String(e));
    }
  };

  const runWhatIf = async () => {
    setWiBusy(true);
    setErr("");
    try {
      setWi(await api.whatif(kind, target, delay));
    } catch (e) {
      setErr(String(e));
    } finally {
      setWiBusy(false);
    }
  };

  const list = kind === "TECH_ABSENCE" ? targets.techs : kind === "BAY_OUTAGE" ? targets.bays : targets.parts;

  return (
    <>
      <footer className="dock panel">
        <span className="dock-brand"><span className="pulse" />PRAVEX AI</span>
        <button className="dock-btn" aria-expanded={mode === "explain"} onClick={() => open("explain")} data-testid="dock-explain">Explain</button>
        <button className="dock-btn" aria-expanded={mode === "whatif"} onClick={() => open("whatif")} data-testid="dock-whatif">What-if</button>
        <button className="dock-btn" aria-expanded={mode === "simulate"} onClick={() => open("simulate")} data-testid="dock-simulate">Simulate DMS update</button>
        <button className="dock-btn" onClick={onAssurance} data-testid="dock-assurance">Assurance</button>
        <span className="dock-out" aria-live="polite">{status}</span>
      </footer>
      {mode && (
        <div className="drawer" role="dialog" aria-label={mode} data-testid={`drawer-${mode}`}>
          {mode === "explain" && (
            <>
              <h2>Why PRAVEX says this {selectedRo && <span className="num muted">{selectedRo}</span>}<button className="ghost-btn" onClick={() => setMode(null)}>Close</button></h2>
              {explain ? explain.lines.map((l, i) => <p key={i}>{l}</p>) : <p><span className="spinner" /> Reading the current plan…</p>}
              {explain && <div className="src">Source: {explain.source}. {explain.grounding}</div>}
            </>
          )}
          {mode === "whatif" && (
            <>
              <h2>What if… <span className="faint" style={{ fontSize: 11.5 }}>sandbox: nothing is saved or sent</span><button className="ghost-btn" onClick={() => setMode(null)}>Close</button></h2>
              <div className="form-row">
                <select value={kind} onChange={(e) => { setKind(e.target.value); setTarget((e.target.value === "TECH_ABSENCE" ? targets.techs : e.target.value === "BAY_OUTAGE" ? targets.bays : targets.parts)[0] ?? ""); }} aria-label="Scenario">
                  <option value="PARTS_DELAY">a part arrives later</option>
                  <option value="PART_ARRIVES">a part arrives at</option>
                  <option value="TECH_ABSENCE">a technician leaves</option>
                  <option value="BAY_OUTAGE">a bay goes offline</option>
                </select>
                <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Target">
                  {list.map((x) => <option key={x}>{x}</option>)}
                </select>
                {kind !== "BAY_OUTAGE" && (
                  <label>
                    {kind === "TECH_ABSENCE" ? "in" : kind === "PART_ARRIVES" ? "now +" : "by"} <input type="range" min={0} max={360} step={15} value={delay} onChange={(e) => setDelay(+e.target.value)} /> <span className="num">{dur(delay)}</span>
                  </label>
                )}
                <button className="btn primary" onClick={runWhatIf} disabled={wiBusy || !target} data-testid="whatif-run">{wiBusy ? "Planning…" : "Test it"}</button>
              </div>
              {wi && !wi.accepted && <p className="r-FAIL">{wi.reason}</p>}
              {wi?.accepted && (
                <table className="t" data-testid="whatif-result">
                  <thead><tr><th>If this happens…</th><th>Modelled cost</th><th>Late ROs</th><th>Carried over</th><th>Late time today</th></tr></thead>
                  <tbody>
                    {([["Wait for parts", wi.scenario_no_action!], ["Advisor rule", wi.scenario_advisor_rule!], ["PRAVEX plan", wi.scenario_pravex!]] as const).map(([n, o], i) => (
                      <tr key={n} style={i === 2 ? { color: "var(--orange)", fontWeight: 600 } : undefined}>
                        <td>{n}</td><td className="num">{usd(o.cost_usd)}</td><td className="num">{o.late_ros}</td><td className="num">{o.carried_ros}</td><td className="num">{dur(o.late_minutes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {wi?.accepted && <div className="src">{wi.blast_radius!.broken_jobs} jobs would break, {wi.blast_radius!.ros_at_risk} ROs at risk. {wi.note}.</div>}
            </>
          )}
          {mode === "simulate" && (
            <>
              <h2>Simulate a DMS update<button className="ghost-btn" onClick={() => setMode(null)}>Close</button></h2>
              <p>RO-318 arrived with an engine noise complaint, so PRAVEX shows the engine bay only. Push the technician's finding from the DMS and watch the location resolve to the exact parts.</p>
              <div className="btn-row">
                <button className="btn primary" disabled={busy} onClick={() => { onEngineFinding(); setMode(null); }} data-testid="sim-engine">Sync technician finding for RO-318</button>
                <button className="btn" disabled={busy} onClick={() => { onResetDemo(); setMode(null); }}>Reload the demo day</button>
              </div>
              <div className="src">Simulated DMS sync. Recorded in the audit log as SOURCE_SYNC; it is not a PRAVEX decision.</div>
            </>
          )}
          {err && <p className="r-FAIL">{err}</p>}
        </div>
      )}
    </>
  );
}
