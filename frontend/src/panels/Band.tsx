import type { Assurance, BusinessModel, Confidence, Disruptions, LatestRun, RoDetail } from "../types";
import { BusinessBand } from "../hub/Promise";
import { CompletionChart, Legend, type Series } from "../components/Charts";
import { hhmm, usd, plannerLabel } from "../format";
import type { Tab } from "./Rails";

const C = { planned: "#47e6dc", noAction: "#ff6b6e", recovered: "#7dffb5" };

function Journey({ detail }: { detail: RoDetail }) {
  const now = detail.now_min;
  type Step = { key: string; title: string; sub: string; state: "done" | "now" | "blocked" | "todo" };
  const steps: Step[] = [{ key: "in", title: "Checked in", sub: detail.vehicle_label ?? "", state: "done" }];
  const disrupted = detail.status === "DISRUPTED" || detail.status === "BLOCKED";
  for (const o of detail.operations) {
    for (const p of o.parts) {
      const ready = p.ready_at_min ?? p.eta_p90_min;
      steps.push({
        key: `p-${o.op_id}-${p.part_id}`,
        title: "Part " + (ready !== null && ready <= now ? "ready" : "on order"),
        sub: `${p.part_id}, ${ready === null ? "ETA not supplied" : "ready " + hhmm(ready)}`,
        state: ready !== null && ready <= now ? "done" : disrupted ? "blocked" : "todo",
      });
    }
    const st = o.state === "COMPLETED" ? "done" : o.state === "IN_PROGRESS" ? "now" : disrupted && o.parts.some((p) => (p.ready_at_min ?? 0) > (o.start_min ?? 0)) ? "blocked" : "todo";
    steps.push({
      key: o.op_id,
      title: o.operation_code ? `${o.operation_code}` : o.required_skill,
      sub: `${o.description ?? ""}, ${o.start_min !== null ? hhmm(o.start_min) + "–" + hhmm(o.end_min) : "unscheduled"}${o.bay_id ? ", " + o.bay_id : ""}`,
      state: st,
    });
  }
  const fin = detail.scheduled_finish_min;
  steps.push({
    key: "out",
    title: "Ready for pickup",
    sub: `promise ${hhmm(detail.promise_min)}, ${fin === null ? "not scheduled today" : "plan " + hhmm(fin)}`,
    state: fin === null || fin > detail.promise_min ? "blocked" : "todo",
  });
  return (
    <div className="journey" data-testid="journey">
      {steps.map((s) => (
        <div key={s.key} className={`j-step ${s.state}`}>
          <span className="node" />
          <b>{s.title}</b>
          <span className="faint" style={{ display: "block", padding: "0 6px" }}>{s.sub}</span>
        </div>
      ))}
    </div>
  );
}

function ConfidenceStrip({ conf }: { conf: Confidence | null }) {
  if (!conf) return <div className="empty">Loading…</div>;
  const rows = [...conf.promises].sort((a, b) => a.promise_min - b.promise_min);
  return (
    <div className="strip" data-testid="confidence-strip">
      {rows.map((r) => (
        <div key={r.ro_id} className={`strip-col b-${r.band}`} title={`${r.ro_id} due ${hhmm(r.promise_min)}: ${Math.round(r.p_on_time * 100)}% likely`}>
          <span className="strip-bar" style={{ height: `${Math.max(3, r.p_on_time * 100)}%` }} />
          <span className="strip-l num">{r.ro_id.replace("RO-", "")}</span>
        </div>
      ))}
    </div>
  );
}

export function Band({ tab, detail, disruptions, latest, assurance, onRun, busy, confidence, business }: { tab: Tab; detail: RoDetail | null; disruptions: Disruptions | null; latest: LatestRun | null; assurance: Assurance | null; onRun: () => void; busy: boolean; confidence: Confidence | null; business: BusinessModel | null }) {
  const ev = latest?.is_current ? latest.run?.evidence : undefined;
  if (tab === "confidence") {
    return (
      <section className="panel band" aria-label="Promise confidence by due time">
        <div className="panel-h">
          Chance each promise is kept <small>ordered by due time, {confidence ? `${confidence.samples} simulated days` : ""}</small>
        </div>
        <div className="band-body"><ConfidenceStrip conf={confidence} /></div>
      </section>
    );
  }
  if (tab === "impact") {
    return (
      <section className="panel band" aria-label="Business model">
        <div className="panel-h">Business model <small>India price book, paid per verified promise</small></div>
        <div className="band-body"><BusinessBand bm={business} /></div>
      </section>
    );
  }
  if (tab === "overview") {
    return (
      <section className="panel band" aria-label="Repair journey">
        <div className="panel-h">
          Journey {detail ? <small>{detail.ro_id}, {detail.concern ?? ""}</small> : null}
        </div>
        <div className="band-body">{detail ? <Journey detail={detail} /> : <div className="empty">Pick an RO to follow it from check-in to pickup.</div>}</div>
      </section>
    );
  }
  if (tab === "disruptions") {
    const s = disruptions?.impact_series;
    const series: Series[] = s
      ? [
          { name: "Original plan", color: C.planned, dash: "5 4", points: s.planned },
          { name: "If nothing changes", color: C.noAction, points: s.after_disruption_no_action },
          ...(s.recovered ? [{ name: "PRAVEX plan", color: C.recovered, points: s.recovered }] : []),
        ]
      : [];
    return (
      <section className="panel band" aria-label="Completion impact">
        <div className="panel-h">
          ROs finished by hour <Legend series={series} />
        </div>
        <div className="band-body" style={{ display: "grid", gridTemplateColumns: "1fr 210px", gap: 14 }}>
          <div style={{ minHeight: 0 }}>{s ? <CompletionChart series={series} nowMin={disruptions?.now_min} /> : <div className="empty">Loading…</div>}</div>
          <div style={{ fontSize: 12 }}>
            {disruptions && (
              <>
                <div className="muted">If nothing changes</div>
                <div className="num" style={{ fontSize: 20, color: "var(--red)" }}>{usd(disruptions.modelled_exposure.no_action_cost.total_usd)}</div>
                <div className="muted">{disruptions.modelled_exposure.late_ros} late ROs, {disruptions.modelled_exposure.carried_ros} carried over</div>
                {ev && (
                  <>
                    <div className="muted" style={{ marginTop: 8 }}>With the PRAVEX plan</div>
                    <div className="num" style={{ fontSize: 20, color: "var(--fresh)" }}>{usd(ev.pravex_cost.total_usd)}</div>
                    <div className="muted">{ev.impact.late_ros.pravex} late ROs, {ev.impact.carried_ros.pravex} carried over</div>
                  </>
                )}
                <div className="faint" style={{ marginTop: 8, fontSize: 10.5 }}>Modelled exposure on synthetic data with configured rates. Not booked revenue.</div>
              </>
            )}
          </div>
        </div>
      </section>
    );
  }
  if (tab === "recovery") {
    const vs = ev?.variants ?? [];
    const max = Math.max(1, ...vs.map((v) => v.cost.total_usd));
    return (
      <section className="panel band" aria-label="Recovery options">
        <div className="panel-h">
          Ways to recover, ranked promise-first <small>{ev ? `${plannerLabel(ev.planner)}, ${(ev.elapsed_ms / 1000).toFixed(2)} s` : "no current run"}</small>
        </div>
        <div className="band-body">
          {vs.length ? (
            <div className="bars" data-testid="variants">
              {vs.map((v) => (
                <div key={v.variant_id} className={`bar-row${v.variant_id === "PRAVEX" ? " best" : ""}`}>
                  <span>{v.label}</span>
                  <span className="bar-track"><span className="bar-fill" style={{ width: `${(100 * v.cost.total_usd) / max}%`, display: "block" }} /></span>
                  <span className="num" style={{ textAlign: "right" }}>{v.late_ros} broken<span className="faint">, {usd(v.cost.total_usd)}</span></span>
                </div>
              ))}
              <div className="faint" style={{ fontSize: 11 }}>Broken = finishes after its promise, including work carried to tomorrow. PRAVEX ranks plans by broken promises first, then modelled cost (lateness, carried-over labour, freight, overtime, churn; synthetic data, configured rates). The cheapest plan is shown so the trade-off is visible.</div>
            </div>
          ) : (
            <div className="empty">
              No recovery run for the current workshop state.
              <div className="btn-row" style={{ justifyContent: "center" }}>
                <button className="btn primary" onClick={onRun} disabled={busy} data-testid="run-recovery-band">{busy ? "Planning…" : "Run recovery"}</button>
              </div>
            </div>
          )}
        </div>
      </section>
    );
  }
  // verification
  return (
    <section className="panel band" aria-label="Constraint checks">
      <div className="panel-h">
        Checks C1–C7 <small>{assurance ? `verifier ${assurance.verifier_version ?? ""}, ${assurance.verify_ms?.toFixed(1) ?? "?"} ms` : "no proposal yet"}</small>
      </div>
      <div className="band-body">
        {assurance ? (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 8 }} data-testid="check-strip">
            {assurance.checks.map((c) => (
              <div key={c.constraint_id} className={`card ${c.result === "FAIL" ? "red" : ""}`} style={{ margin: 0 }}>
                <div className="card-h"><span className="num">{c.constraint_id}</span><span className={`r-${c.result}`}>{c.result}</span></div>
                <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>{c.label}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">Run recovery to produce a proposal for the verifier.</div>
        )}
      </div>
    </section>
  );
}
