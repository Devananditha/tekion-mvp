// The hub's floating boxes. one box per job:
// left = workshop + context, right = the thing being decided. Copy is written for a service manager.
import { useState, type ReactNode } from "react";
import type { ActivityItem, Arena, Assurance, Binding, Confidence, Disruptions, Hotspot, ImportReport, IntakeDraft, LatestRun, Ledger, NetworkQuote, Overview, Replay, RoDetail, RoRow } from "../types";
import { MAPPING_LABEL, NS, STATUS_LABEL, dur, hhmm, pct, relTime, usd, plannerLabel } from "../format";
import { FloatBox } from "./FloatBox";
import { ArenaBox, ConfidencePanel, ImportBox, IntakeBox, LedgerBox, QuoteBox, WatchList } from "./Promise";
import bench from "../generated/benchmark.json";
import type { Tab } from "../panels/Rails";

type Value = { committed_runs: number; saving_vs_advisor_usd: number; saving_vs_wait_usd: number; evidence_label: string } | null;

function Stat({ v, unit, label, tone, title }: { v: string | number | null; unit?: string; label: string; tone?: "alert" | "good"; title?: string }) {
  const missing = v === null || v === NS;
  return (
    <div className={`stat ${tone && !missing ? tone : ""}`} title={title}>
      <div className="stat-v">{missing ? <span className="ns">{NS}</span> : <>{v}{unit && <small>{unit}</small>}</>}</div>
      <div className="stat-l">{label}</div>
    </div>
  );
}

// ------------------------------------------------------------------ always on the left
export function WorkshopBox({ overview, auditOk }: { overview: Overview | null; auditOk: boolean | null }) {
  const c = overview?.status_counts ?? {};
  const risky = (c.BLOCKED ?? 0) + (c.DISRUPTED ?? 0) + (c.AT_RISK ?? 0);
  return (
    <FloatBox title="Workshop" meta={overview ? `revision ${overview.state_version}` : undefined} testid="kpis" className="l1">
      <div className="stats">
        <Stat v={overview?.open_ros ?? null} label="Open ROs" />
        <Stat v={overview ? risky : null} label="Need attention" tone={risky ? "alert" : "good"} title="Blocked, disrupted or at risk" />
        <Stat v={overview?.on_track_pct != null ? overview.on_track_pct.toFixed(0) : null} unit="%" label="On track" title={overview?.definitions.on_track_pct} />
        <Stat v={overview?.bay_utilization_pct != null ? overview.bay_utilization_pct.toFixed(0) : null} unit="%" label="Bays booked to close" title={overview?.definitions.bay_utilization_pct} />
        <Stat v={overview ? `${overview.bays.online}/${overview.bays.total}` : null} label="Bays up" tone={overview && overview.bays.online < overview.bays.total ? "alert" : undefined} />
        <Stat v={overview ? `${overview.technicians.available}/${overview.technicians.total}` : null} label="Techs on shift" />
        <Stat v={overview?.parts_ready_pct != null ? overview.parts_ready_pct.toFixed(0) : null} unit="%" label="Parts on hand" title={overview?.definitions.parts_ready_pct} />
        <Stat v={overview?.on_time_promise_pct != null ? pct(overview.on_time_promise_pct) : null} label="Promises kept" title={overview?.definitions.on_time_promise_pct} />
      </div>
      <div className="fbox-foot">
        <span>Tools: not connected</span>
        <span className={auditOk ? "ok" : auditOk === false ? "bad" : ""}>Audit {auditOk === null ? "…" : auditOk ? "intact" : "broken"}</span>
      </div>
    </FloatBox>
  );
}

export function RoList({ ros, selectedRo, onSelect }: { ros: RoRow[]; selectedRo: string | null; onSelect: (id: string) => void }) {
  return (
    <section className="dash-cluster ro-cluster" aria-label="Repair orders">
      <div className="cluster-h">Repair orders <small>{ros.length} open, worst first</small></div>
      <div className="ro-scroll" data-testid="ro-list">
        {ros.map((r) => (
          <button key={r.ro_id} className="ro-item" aria-pressed={selectedRo === r.ro_id} onClick={() => onSelect(r.ro_id)} data-testid={`ro-${r.ro_id}`}>
            <span className={`ro-dot d-${r.status}`} />
            <span className="ro-id">{r.ro_id}</span>
            <span className={`chip s-${r.status}`}>{STATUS_LABEL[r.status]}</span>
            <span className="ro-desc">{r.headline_job ?? r.concern ?? NS}, due {hhmm(r.promise_min)}</span>
          </button>
        ))}
        {!ros.length && <div className="empty">No open repair orders.</div>}
      </div>
    </section>
  );
}

function Activity({ items, limit = 12 }: { items: ActivityItem[]; limit?: number }) {
  return (
    <ul className="activity">
      {items.slice(0, limit).map((a) => (
        <li key={a.seq}>
          <span>{a.text}<em>{a.detail}</em></span>
          <time>{relTime(a.at)}</time>
        </li>
      ))}
      {!items.length && <li className="faint">Nothing recorded yet.</li>}
    </ul>
  );
}

// ------------------------------------------------------------------ overview
type Sub = "repair" | "parts" | "availability" | "procedure";

function RoCard({ detail, binding, cluster, onSelect }: { detail: RoDetail; binding: Binding | null; cluster: Hotspot | null; onSelect: (id: string) => void }) {
  return (
    <>
      <div className="ro-head">
        <span className="ro-title">{detail.ro_id}</span>
        <span className={`chip s-${detail.status}`}>{STATUS_LABEL[detail.status]}</span>
      </div>
      <p className="concern">{detail.concern ?? NS}</p>
      <div className="promise-row">
        <span><small>Promised</small>{hhmm(detail.promise_min)}</span>
        <span><small>Planned finish</small>{detail.scheduled_finish_min === null ? <span className="ns">{NS}</span> : hhmm(detail.scheduled_finish_min)}</span>
        <span className={detail.slack_min < 0 ? "neg" : ""}><small>Slack</small>{dur(detail.slack_min)}</span>
      </div>
      {binding ? (
        <div className={`card ${binding.explodable ? "red" : ""}`}>
          <div className="card-h"><span>{binding.description ?? binding.operation_code}</span><span className="chip s-UNKNOWN">{MAPPING_LABEL[binding.mapping_state]}</span></div>
          <div className="muted small">Why here: {binding.evidence ?? NS}</div>
          {!binding.explodable && (
            <div className="callout">
              {binding.mapping_state === "SUBSYSTEM_ONLY"
                ? "Only the system is known. No part is marked until a technician finding or an operation code confirms it."
                : binding.mapping_state === "EXACT_ASSEMBLY"
                  ? "The job names the assembly, not a replaceable part, so nothing is marked as faulty."
                  : "The location isn't confirmed on this vehicle model."}
            </div>
          )}
        </div>
      ) : (
        <div className="callout">No physical location on the vehicle model.</div>
      )}
      {cluster && cluster.count > 1 && (
        <div className="callout info">
          {cluster.count} ROs here:{" "}
          {[...new Set(cluster.items.map((i) => i.ro_id))].slice(0, 8).map((r) => (
            <button key={r} className="pill" onClick={() => onSelect(r)} aria-pressed={r === detail.ro_id}>{r}</button>
          ))}
          {cluster.count > 8 && <span className="faint"> +{cluster.count - 8} in the list</span>}
        </div>
      )}
    </>
  );
}

function Inspection({ detail }: { detail: RoDetail }) {
  const [sub, setSub] = useState<Sub>("repair");
  const parts = detail.operations.flatMap((o) => o.parts.map((p) => ({ ...p, op: o })));
  return (
    <>
      <div className="subtabs" role="tablist" aria-label="Inspection">
        {(["repair", "parts", "availability", "procedure"] as Sub[]).map((s) => (
          <button key={s} role="tab" className="subtab" aria-selected={sub === s} onClick={() => setSub(s)} data-testid={`sub-${s}`}>
            {{ repair: "Jobs", parts: "Parts", availability: "Sourcing", procedure: "Procedure" }[s]}
          </button>
        ))}
      </div>
      {sub === "repair" && (
        <>
          {detail.operations.map((o) => (
            <div className="job" key={o.op_id}>
              <div className="card-h"><span className="num">{o.op_id}</span><span className="faint">{o.state.toLowerCase().replace("_", " ")}</span></div>
              <div>{o.description ?? o.required_skill}</div>
              {o.finding && <div className="muted small">Finding: {o.finding}</div>}
              <div className="faint small">
                {o.start_min !== null ? `${hhmm(o.start_min)}–${hhmm(o.end_min)}` : "not scheduled"}, {o.bay_id ?? "no bay"}, {o.tech_id ?? "no tech"}, {o.duration_min} min
              </div>
            </div>
          ))}
          {detail.reasons.length > 0 && (
            <div className="section">
              <h3>Why it's flagged</h3>
              {detail.reasons.slice(0, 4).map((r) => <div key={r} className="muted small">{r}</div>)}
            </div>
          )}
          <div className="faint small" style={{ marginTop: 6 }}>{detail.vehicle_label ?? NS}, {detail.vehicle_state.toLowerCase()}{detail.immobilised_bay_id ? ` on ${detail.immobilised_bay_id}` : ""}</div>
        </>
      )}
      {sub === "parts" && (
        parts.length ? parts.map((p) => (
          <div className="job" key={p.part_id}>
            <div className="card-h"><span className="num">{p.part_id}</span><span>qty {p.qty}</span></div>
            <dl className="kv">
              <dt>For</dt><dd>{p.op.components.map((c) => c.label).join(", ") || p.op.description}</dd>
              <dt>On hand at</dt><dd className="num">{hhmm(p.ready_at_min)}</dd>
              <dt>ETA p50 / p90</dt><dd className="num">{hhmm(p.eta_p50_min)} / {hhmm(p.eta_p90_min)}</dd>
              <dt>Price</dt><dd>{NS}</dd>
            </dl>
            <div className="faint small">Synthetic part number. No OEM catalogue connected.</div>
          </div>
        )) : <div className="empty">No parts on this RO.</div>
      )}
      {sub === "availability" && (
        detail.supplier_offers.length ? (
          <>
            <table className="t">
              <thead><tr><th>Supplier</th><th>ETA p90</th><th>Freight</th><th>Fitment</th></tr></thead>
              <tbody>
                {detail.supplier_offers.map((f) => (
                  <tr key={f.offer_id}>
                    <td><span className="num">{f.supplier_id}</span><div className="faint small">{f.qty_available} in stock</div></td>
                    <td className="num">{hhmm(f.eta_p90_min)}</td>
                    <td className="num">{usd(f.freight_usd)}</td>
                    <td className={f.fitment_verified ? "r-PASS" : "r-FAIL"}>{f.fitment_verified ? "verified" : "unverified"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="faint small" style={{ marginTop: 6 }}>Synthetic offers. Unverified fitment is never used (C2).</div>
          </>
        ) : <div className="empty">No other suppliers for this RO.</div>
      )}
      {sub === "procedure" && (
        <div className="empty" data-testid="procedure">
          <b>Procedure not connected</b>
          <p>No OEM procedure feed is connected, so there are no steps, torque values or labour times here.</p>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ the box set for each tab
export interface BoxProps {
  tab: Tab;
  detail: RoDetail | null;
  binding: Binding | null;
  cluster: Hotspot | null;
  activity: ActivityItem[];
  disruptions: Disruptions | null;
  latest: LatestRun | null;
  assurance: Assurance | null;
  replay: Replay | null;
  value: Value;
  busy: boolean;
  auditOk: boolean | null;
  onSelect: (ro: string) => void;
  onRun: () => void;
  onApprove: (reason: string) => void;
  onDrain: () => void;
  onTab: (t: Tab) => void;
  confidence: Confidence | null;
  ledger: Ledger | null;
  arena: Arena | null;
  onProtect: () => void;
  onArena: () => void;
  onExtract: (text: string) => Promise<IntakeDraft>;
  onConfirm: (text: string, d: IntakeDraft) => Promise<void>;
  onImport: (name: string, b64: string, mode: "check" | "load") => Promise<ImportReport>;
  onQuote: (jobs: { duration_min: number; required_skill: string; required_bay_capability: string; required_cert?: string | null }[]) => Promise<NetworkQuote>;
}

export function useTabBoxes(p: BoxProps): { left: ReactNode; right: ReactNode[] } {
  const ev = p.latest?.is_current ? p.latest.run?.evidence : undefined;
  const defaultReason = ev?.mode === "protect" ? "Give the at-risk promises slack before they break" : "Recover today's promises after the parts delay and bay outage";
  const [reasonState, setReason] = useState<{ run: string | undefined; text: string } | null>(null);
  const reason = reasonState && reasonState.run === ev?.run_id ? reasonState.text : defaultReason;
  const prop = p.latest?.is_current ? p.latest.proposal : null;

  if (p.tab === "overview") {
    return {
      left: p.detail ? (
        <FloatBox key={`ins-${p.detail.ro_id}`} title="Inspection" meta={p.detail.ro_id} className="l2">
          <Inspection detail={p.detail} />
        </FloatBox>
      ) : (
        <FloatBox key="act" title="Latest" meta="audit log" className="l2">
          <Activity items={p.activity} />
        </FloatBox>
      ),
      right: [
        p.detail ? (
          <FloatBox key={`ro-${p.detail.ro_id}`} title="Selected RO" meta={p.detail.vehicle_label ?? undefined} testid="inspector" tone={p.detail.status === "DISRUPTED" || p.detail.status === "BLOCKED" ? "alert" : "focus"} className="r1">
            <RoCard detail={p.detail} binding={p.binding} cluster={p.cluster} onSelect={p.onSelect} />
          </FloatBox>
        ) : (
          <FloatBox key="none" title="Selected RO" testid="inspector" className="r1">
            <p className="empty">No RO selected. Tap a marker on the car, or pick one from the list.</p>
          </FloatBox>
        ),
        p.detail ? (
          <FloatBox key="act2" title="Latest" meta="audit log" className="r2" defaultOpen={false}>
            <Activity items={p.activity} limit={8} />
          </FloatBox>
        ) : (
          <ImportBox key="import" busy={p.busy} onImport={p.onImport} />
        ),
      ],
    };
  }

  if (p.tab === "confidence") {
    return {
      left: <WatchList conf={p.confidence} onSelect={(r) => { p.onSelect(r); p.onTab("overview"); }} />,
      right: [
        <ConfidencePanel key="conf" conf={p.confidence} ev={ev} busy={p.busy} onProtect={p.onProtect} onVerify={() => p.onTab("verification")} />,
        <QuoteBox key="quote" busy={p.busy} onQuote={p.onQuote} />,
      ],
    };
  }

  if (p.tab === "disruptions") {
    const d = p.disruptions;
    return {
      left: (
        <FloatBox key="dis" title="What broke" meta={d ? `${d.blast_radius.broken_jobs} jobs, ${d.blast_radius.ros_at_risk} ROs` : undefined} testid="disruption-cards" tone="alert" className="l2">
          {d?.cards.map((c) => (
            <div key={c.kind + c.target_id} className="card red">
              <div className="card-h"><span>{c.title}</span><span className="faint small">{c.kind.replace("_", " ").toLowerCase()}</span></div>
              <div className="small" style={{ marginTop: 6 }}>
                <span className="muted">Hits: </span>
                {c.affected_ros.length ? c.affected_ros.map((r) => <button key={r} className="pill" onClick={() => { p.onSelect(r); p.onTab("overview"); }}>{r}</button>) : "nothing yet"}
              </div>
              {c.cascade_ros.length > 0 && <div className="muted small" style={{ marginTop: 4 }}>Knock-on: {c.cascade_ros.join(", ")}</div>}
              <div className="faint small" style={{ marginTop: 4 }}>{c.events.length ? `From ${c.events[0].source}, event ${c.events[0].event_id}` : "Seen in the current workshop state"}</div>
            </div>
          ))}
          {d && !d.cards.length && <div className="empty">Nothing is breaking the plan.</div>}
        </FloatBox>
      ),
      right: [
        <FloatBox key="risk" title="Promises at risk" meta={d ? `${d.promises_at_risk.length} ROs` : undefined} className="r1">
          {d && (
            <>
              <table className="t">
                <thead><tr><th>RO</th><th>Due</th><th>Priority</th></tr></thead>
                <tbody>{d.promises_at_risk.map((r) => <tr key={r.ro_id}><td className="num">{r.ro_id}</td><td className="num">{hhmm(r.promise_min)}</td><td>{r.priority}</td></tr>)}</tbody>
              </table>
              <div className="muted small" style={{ marginTop: 6 }}>Bays with broken jobs: {d.bays_impacted.join(", ") || "none"}</div>
            </>
          )}
          <div className="btn-row">
            <button className="btn primary" onClick={p.onRun} disabled={p.busy} data-testid="run-recovery">{p.busy ? "Planning…" : "Run recovery"}</button>
          </div>
        </FloatBox>,
        <IntakeBox key="intake" busy={p.busy} onExtract={p.onExtract} onConfirm={p.onConfirm} />,
      ],
    };
  }

  if (p.tab === "recovery") {
    const counts = new Map<string, number>();
    prop?.actions.forEach((a) => counts.set(a.action_type, (counts.get(a.action_type) ?? 0) + 1));
    return {
      left: ev ? (
        <FloatBox key="chg" title="What the plan changes" meta={`${prop?.actions.length ?? 0} actions`} className="l2">
          {[...counts.entries()].map(([k, v]) => <div key={k} className="line"><span className="num">{v}</span> {k.replace(/_/g, " ").toLowerCase()}</div>)}
          {Object.entries(ev.sourcing).map(([part, o]) => (
            <div key={part} className="callout info">Source {part} through {o.offer_id}: on hand by {hhmm(o.eta_p90_min)} (p90), freight {usd(o.freight_usd)}.</div>
          ))}
          {!Object.keys(ev.sourcing).length && <div className="muted small">No part is re-sourced; the gain comes from re-sequencing.</div>}
        </FloatBox>
      ) : null,
      right: [
        <FloatBox key="plan" title="Recovery plan" meta={prop ? prop.status.toLowerCase() : "not run"} testid="recovery-panel" tone={ev ? "focus" : undefined} className="r1">
          {ev && prop ? (
            <>
              <div className="big-figure">
                <span className="good"><small>{ev.mode === "protect" ? "Promises moved to safe" : "Promises kept vs advisor rule"}</small>{ev.billing_basis ? `+${ev.billing_basis.promises_protected}` : NS}</span>
                <span className="good"><small>Cost vs advisor rule</small>{ev.impact.cost_reduction_vs_advisor_pct !== null ? `${ev.impact.cost_reduction_vs_advisor_pct >= 0 ? "−" : "+"}${Math.abs(ev.impact.cost_reduction_vs_advisor_pct)}%` : NS}</span>
              </div>
              <dl className="kv">
                {ev.billing_basis && ev.mode !== "protect" && <><dt>Broken promises</dt><dd className="num">advisor {ev.billing_basis.broken_promises_counterfactual} → PRAVEX {ev.billing_basis.broken_promises_pravex}</dd></>}
                {ev.confidence && <><dt>Expected kept</dt><dd className="num" title={`Replayed on simulated days; before = ${ev.confidence.before_label ?? "before"}`}>{ev.confidence.before.expected_kept.toFixed(1)} → {ev.confidence.after.expected_kept.toFixed(1)}</dd></>}
                <dt>Modelled cost</dt><dd className="num">{usd(ev.pravex_cost.total_usd)}</dd>
                <dt>Bay-hours kept</dt><dd className="num">{ev.impact.bay_hours_recovered.toFixed(1)} h</dd>
                <dt>Late ROs</dt><dd className="num">{ev.impact.late_ros.no_action} → {ev.impact.late_ros.pravex}</dd>
                <dt>Carried over</dt><dd className="num">{ev.impact.carried_ros.no_action} → {ev.impact.carried_ros.pravex}</dd>
                {ev.technician_pay && <><dt>Technician pay</dt><dd data-testid="tech-pay" className={ev.technician_pay.flagged.length ? "warn" : undefined} title={ev.technician_pay.note}>{ev.technician_pay.changed.length === 0 ? "no change" : ev.technician_pay.flagged.length ? `${ev.technician_pay.flagged.map((r) => `${r.tech_id} −${Math.abs(r.delta_h).toFixed(1)} h`).join(", ")}: talk to them first` : `${ev.technician_pay.changed.length} tech(s) shift, no one loses over 1 h`}</dd></>}
                <dt>Planner</dt><dd>{plannerLabel(ev.planner)}{ev.optimality_gap !== null && ev.optimality_gap < 0.99 ? `, within ${(ev.optimality_gap * 100).toFixed(0)}% of bound` : ""}</dd>
              </dl>
              <div className="btn-row">
                <button className="btn primary" onClick={() => p.onTab("verification")} data-testid="go-verify">Check and approve</button>
                <button className="btn" onClick={p.onRun} disabled={p.busy}>{p.busy ? "Planning…" : "Re-run"}</button>
              </div>
              <div className="faint small">{ev.impact.label}</div>
            </>
          ) : (
            <div className="empty">
              No plan for the current state.
              <div className="btn-row" style={{ justifyContent: "center" }}>
                <button className="btn primary" onClick={p.onRun} disabled={p.busy} data-testid="run-recovery">{p.busy ? "Planning…" : "Run recovery"}</button>
              </div>
            </div>
          )}
        </FloatBox>,
        ev ? (
          <FloatBox key="moves" title="Finish times that move" meta={`${ev.ro_changes.filter((r) => r.delta_min > 0).length} earlier, ${ev.ro_changes.filter((r) => r.delta_min < 0).length} later`} className="r2">
            <table className="t">
              <thead><tr><th>RO</th><th>Due</th><th>Wait</th><th>PRAVEX</th></tr></thead>
              <tbody>{[...ev.ro_changes].sort((a, b) => b.delta_min - a.delta_min).slice(0, 8).map((r) => (
                <tr key={r.ro_id}><td className="num">{r.ro_id}</td><td className="num">{hhmm(r.promise_min)}</td><td className={`num ${r.finish_no_action_min > r.promise_min ? "bad" : ""}`}>{hhmm(r.finish_no_action_min)}</td><td className={`num ${r.finish_pravex_min > r.promise_min ? "bad" : "good"}`}>{hhmm(r.finish_pravex_min)}</td></tr>
              ))}</tbody>
            </table>
            <div className="faint small" style={{ marginTop: 6 }}>Low-priority work moves later to protect waiters and bay time.</div>
          </FloatBox>
        ) : null,
      ],
    };
  }

  if (p.tab === "verification") {
    const a = p.assurance;
    const committed = a?.status === "COMMITTED";
    const allPass = a?.checks.every((c) => c.result === "PASS") ?? false;
    return {
      left: a ? (
        <FloatBox key="checks" title="Independent checks" meta={a.verifier_version ?? undefined} className="l2">
          {a.checks.map((c) => (
            <div className="check-row" key={c.constraint_id}>
              <span className="check-id">{c.constraint_id}</span>
              <span>{c.label}{c.violations.map((v) => <span key={v.message} className="r-FAIL small" style={{ display: "block" }}>{v.message}</span>)}</span>
              <span className={`r-${c.result}`}>{c.result}</span>
            </div>
          ))}
        </FloatBox>
      ) : null,
      right: [
        <FloatBox key="auth" title="Approve" meta={a ? a.status.toLowerCase() : undefined} testid="verification-panel" tone={a && !committed ? "focus" : undefined} className="r1">
          {a ? (
            <>
              <dl className="kv">
                <dt>State</dt>
                {committed ? <dd className="r-PASS">checked at commit ({a.freshness.read_set_entities} records)</dd> : <dd className={a.freshness.fresh ? "r-PASS" : "r-FAIL"}>{a.freshness.fresh ? `fresh (${a.freshness.read_set_entities} records read)` : `stale: ${a.freshness.stale_entities.slice(0, 3).join(", ")}`}</dd>}
                <dt>Plan hash</dt><dd className="mono-s">{a.proposal_hash.slice(0, 20)}…</dd>
                <dt>Expires</dt><dd className="num">{new Date(a.expires_at).toLocaleTimeString()}</dd>
                <dt>Audit chain</dt><dd className={p.auditOk ? "r-PASS" : p.auditOk === false ? "r-FAIL" : ""}>{p.auditOk === null ? NS : p.auditOk ? "intact" : "broken"}</dd>
              </dl>
              {!committed ? (
                <>
                  <label className="muted small" htmlFor="reason">Reason, saved with your approval</label>
                  <textarea id="reason" className="field" value={reason} onChange={(e) => setReason({ run: ev?.run_id, text: e.target.value })} rows={2} />
                  <div className="btn-row">
                    <button className="btn primary" disabled={p.busy || !allPass || !a.freshness.fresh || reason.trim().length < 3} onClick={() => p.onApprove(reason)} data-testid="approve">Approve and commit</button>
                  </div>
                  {(!allPass || !a.freshness.fresh) && <div className="callout">Locked: every check has to pass on fresh state. Re-run recovery.</div>}
                </>
              ) : (
                <div data-testid="committed">
                  <div className="callout info">Committed{a.commit_result?.new_state_version ? ` as state v${a.commit_result.new_state_version}` : ""}. Write-backs are queued for the DMS (shadow mode).</div>
                  {p.replay && (
                    <>
                      {p.replay.approvals.map((ap) => <div key={ap.approved_at} className="small">Approved by <b>{ap.actor_id}</b> ({ap.actor_role}): “{ap.reason}”</div>)}
                      <div className="muted small" style={{ marginTop: 6 }}>{p.replay.audit.length} audit rows, outbox {Object.entries(p.replay.outbox.reduce<Record<string, number>>((m, o) => ((m[o.status] = (m[o.status] ?? 0) + 1), m), {})).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(", ") || "empty"}</div>
                      <div className="btn-row"><button className="btn" onClick={p.onDrain} disabled={p.busy} data-testid="drain">Send to DMS (shadow)</button></div>
                    </>
                  )}
                </div>
              )}
            </>
          ) : (
            <div className="empty">Nothing to check yet. Run recovery first.</div>
          )}
        </FloatBox>,
        <ArenaBox key="arena" arena={p.arena} busy={p.busy} onRun={p.onArena} />,
      ],
    };
  }

  // impact
  return {
    left: (
      <FloatBox key="bench" title="Benchmark" meta={`${bench.days} synthetic days`} testid="bench-box" className="l2">
        <div className="stats">
          <Stat v={`${bench.broken_per_day_advisor}→${bench.broken_per_day_pravex}`} label="Broken promises a day" tone="good" title="Advisor rule (today's practice) vs PRAVEX" />
          <Stat v={bench.cost_reduction_pct} unit="%" label="Lower modelled cost" tone="good" />
        </div>
        <p className="small">PRAVEX broke fewer promises than the advisor rule on {bench.no_more_broken_days_pct}% of days or matched it, never more, and kept <b>{bench.fewer_broken_pct}% fewer</b> promises broken overall while costing less. Inside the interactive budget it captures {bench.promise_capture_pct}% of what a 30-second search saves. Every plan passed the independent verifier.</p>
        <p className="faint small">Source: docs/SCORECARD.md. Synthetic data only.</p>
      </FloatBox>
    ),
    right: [
      <FloatBox key="imp" title="Impact" meta="modelled" testid="impact-panel" className="r1">
        {ev && (
          <div className="stats">
            <Stat v={ev.impact.cost_reduction_vs_advisor_pct ?? null} unit="%" label="Lower cost vs advisor" tone="good" />
            <Stat v={ev.impact.bay_hours_recovered.toFixed(1)} unit="h" label="Bay-hours kept" tone="good" />
            <Stat v={`${ev.impact.late_ros.no_action}→${ev.impact.late_ros.pravex}`} label="Late ROs" />
            <Stat v={`${ev.impact.carried_ros.no_action}→${ev.impact.carried_ros.pravex}`} label="Carried over" />
          </div>
        )}
        <dl className="kv">
          <dt>Committed runs</dt><dd className="num">{p.value?.committed_runs ?? NS}</dd>
          <dt>vs advisor rule</dt><dd className="num">{usd(p.value?.saving_vs_advisor_usd)}</dd>
          <dt>vs waiting</dt><dd className="num">{usd(p.value?.saving_vs_wait_usd)}</dd>
        </dl>
        <div className="faint small">Counts only plans a manager approved. Modelled on synthetic state, so this is not booked revenue.</div>
      </FloatBox>,
      <LedgerBox key="ledger" ledger={p.ledger} />,
    ],
  };
}
