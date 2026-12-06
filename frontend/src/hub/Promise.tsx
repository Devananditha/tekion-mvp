// Boxes for Promise Confidence, supplier-message intake, Agent Arena, the Verified Promise Ledger
// and the business model. Same FloatBox language as the rest of the hub.
import { useState } from "react";
import type { Arena, BusinessModel, Confidence, Evidence, ImportReport, IntakeDraft, Ledger, NetworkQuote, PromiseRow } from "../types";
import { NS, hhmm, inr, inrShort } from "../format";
import { FloatBox } from "./FloatBox";

const BAND_LABEL: Record<PromiseRow["band"], string> = { LIKELY: "Likely", AT_RISK: "At risk", BROKEN: "Late on plan" };

function Prob({ p, band }: { p: number; band: PromiseRow["band"] }) {
  return (
    <span className={`pbar b-${band}`} title={`${Math.round(p * 100)}% chance of finishing by the promise`}>
      <span style={{ width: `${Math.max(2, p * 100)}%` }} />
    </span>
  );
}

// ------------------------------------------------------------------ Promise Confidence
export function WatchList({ conf, onSelect }: { conf: Confidence | null; onSelect: (ro: string) => void }) {
  const rows = conf ? conf.promises.filter((r) => r.band !== "LIKELY") : [];
  return (
    <FloatBox key="watch" title="Watch list" meta={conf ? `${conf.summary.at_risk} at risk, ${conf.summary.already_broken} late` : undefined} testid="watch-list" tone={rows.length ? "alert" : undefined} className="l2">
      {conf ? (
        rows.length ? (
          <ul className="watch">
            {rows.map((r) => (
              <li key={r.ro_id}>
                <button className="watch-row" onClick={() => onSelect(r.ro_id)} data-testid={`watch-${r.ro_id}`}>
                  <span className="num">{r.ro_id}</span>
                  <Prob p={r.p_on_time} band={r.band} />
                  <span className="num pv">{Math.round(r.p_on_time * 100)}%</span>
                </button>
                <div className="faint small">
                  Due {hhmm(r.promise_min)}, {r.planned_finish_min === null ? "carried to tomorrow" : `plan ${hhmm(r.planned_finish_min)}, ${r.p90_finish_min === null ? "often not finished today" : `9 in 10 days by ${hhmm(r.p90_finish_min)}`}`}
                </div>
                {r.planned_finish_min !== null && <div className="muted small">{BAND_LABEL[r.band]}: {r.driver}</div>}
              </li>
            ))}
          </ul>
        ) : (
          <div className="empty">Every open promise is likely to be kept.</div>
        )
      ) : (
        <div className="empty">Loading…</div>
      )}
    </FloatBox>
  );
}

export function ConfidencePanel({ conf, ev, busy, onProtect, onVerify }: { conf: Confidence | null; ev: Evidence | undefined; busy: boolean; onProtect: () => void; onVerify: () => void }) {
  const s = conf?.summary;
  const prot = ev?.mode === "protect" ? ev : undefined;
  return (
    <FloatBox key="conf" title="Promise Confidence" meta={conf ? `${conf.samples} days` : undefined} testid="confidence-panel" tone="focus" className="r1">
      {s ? (
        <>
          <div className="big-figure">
            <span><small>Expected promises kept</small>{s.expected_kept.toFixed(1)}<small className="of"> of {s.open_promises}</small></span>
            <span className={s.at_risk ? "warn" : "good"}><small>At risk now</small>{s.at_risk}</span>
          </div>
          {!prot && <p className="small">
            The plan keeps {s.planned_on_time} promises on paper. Replayed against late parts and jobs that overrun book time, it keeps about{" "}
            <b>{s.expected_kept.toFixed(1)}</b>. Protect re-plans the day so the weak ones get slack before they break.
          </p>}
          {prot?.confidence && prot.billing_basis ? (
            <div className="callout info" data-testid="protect-result">
              Protection plan ready: expected kept {prot.confidence.before.expected_kept.toFixed(1)} → <b>{prot.confidence.after.expected_kept.toFixed(1)}</b>, no promise broken that the current plan keeps.
              {prot.confidence.protect_moves?.length ? <span className="faint small" style={{ display: "block" }}>{prot.confidence.protect_moves.join("; ")}</span> : null}
              <div className="btn-row"><button className="btn primary" onClick={onVerify} data-testid="protect-verify">Check and approve</button></div>
            </div>
          ) : (
            <div className="btn-row">
              <button className="btn primary" onClick={onProtect} disabled={busy || !s.at_risk} data-testid="protect">{busy ? "Searching…" : "Protect these promises"}</button>
            </div>
          )}
          {!prot && <div className="faint small">{conf?.model.duration}; parts {conf?.model.part_arrival}. {conf?.model.label}.</div>}
        </>
      ) : (
        <div className="empty">Loading…</div>
      )}
    </FloatBox>
  );
}

// ------------------------------------------------------------------ Promise Quote: the promise to give at write-up
const QUOTE_JOBS: { label: string; minutes: number; skill: string; bay: string; cert?: string }[] = [
  { label: "Maintenance", minutes: 45, skill: "general", bay: "general" },
  { label: "Brakes", minutes: 90, skill: "general", bay: "general" },
  { label: "Diagnosis", minutes: 60, skill: "diagnostics", bay: "general" },
  { label: "Electrical", minutes: 120, skill: "electrical", bay: "general" },
  { label: "Alignment", minutes: 60, skill: "alignment", bay: "alignment" },
  { label: "EV service", minutes: 120, skill: "ev", bay: "ev", cert: "ev_hv" },
  { label: "Transmission", minutes: 180, skill: "transmission", bay: "heavy" },
];

export function QuoteBox({ busy, onQuote }: { busy: boolean; onQuote: (jobs: { duration_min: number; required_skill: string; required_bay_capability: string; required_cert?: string | null }[]) => Promise<NetworkQuote> }) {
  const [job, setJob] = useState(0);
  const [minutes, setMinutes] = useState(QUOTE_JOBS[0].minutes);
  const [q, setQ] = useState<NetworkQuote | null>(null);
  const [err, setErr] = useState("");
  const j = QUOTE_JOBS[job];
  return (
    <FloatBox key="quote" title="Quote a promise" meta="Nothing is saved" testid="quote-box" className="r2">
      <div className="btn-row quote-row">
        <select className="field" value={job} aria-label="Job" data-testid="quote-job" onChange={(e) => { const k = Number(e.target.value); setJob(k); setMinutes(QUOTE_JOBS[k].minutes); setQ(null); }}>
          {QUOTE_JOBS.map((x, i) => <option key={x.label} value={i}>{x.label}</option>)}
        </select>
        <input className="field num" type="number" min={5} max={600} step={5} value={minutes} aria-label="Book time in minutes" onChange={(e) => { setMinutes(Number(e.target.value)); setQ(null); }} />
        <span className="muted small">min</span>
        <button className="btn" disabled={busy || minutes < 5 || minutes > 600} data-testid="quote-run" onClick={async () => {
          setErr("");
          try { setQ(await onQuote([{ duration_min: minutes, required_skill: j.skill, required_bay_capability: j.bay, required_cert: j.cert ?? null }])); } catch (e) { setErr(String(e)); }
        }}>Quote</button>
      </div>
      {q && (
        <div className={`card quote-card ${q.recommendation.where === "tomorrow" ? "red" : ""}`} data-testid="quote-result">
          <div className="small">
            {q.recommendation.where === "home" && <>Promise <b>{hhmm(q.recommendation.promise_min ?? 0)}</b> here, 90% sure{q.home.calibrated ? <span className="faint" data-testid="quote-calibrated" title="Confidence levels re-mapped from this store's own quote history"> (calibrated on this store's history)</span> : null}</>}
            {q.recommendation.where === "sister" && <>Offer <b>{q.recommendation.store}</b> ({q.recommendation.drive_min} min): back here by <b>{hhmm(q.recommendation.back_at_home_min ?? 0)}</b></>}
            {q.recommendation.where === "tomorrow" && <>No room in the group today: offer tomorrow morning</>}
          </div>
          <div className="faint small">
            {q.home.recommended
              ? `Here: ${(q.home.options ?? []).filter((o) => o.promise_min !== null).map((o) => `${Math.round(o.confidence * 100)}% sure ${hhmm(o.promise_min ?? 0)}`).join("; ")}`
              : "No same-day room here without moving promised work."}
          </div>
          {q.sisters.length > 0 && (
            <div className="faint small" data-testid="quote-network">
              Group: {q.sisters.slice(0, 2).map((o) => `${o.store} ${hhmm(o.promise_min)}, back ${hhmm(o.back_at_home_min)}`).join("; ")}
            </div>
          )}
          {q.home.existing_promises_affected?.length ? <div className="faint small">Squeezes {q.home.existing_promises_affected.length} promise(s) already made here.</div> : null}
        </div>
      )}
      {err && <div className="callout">{err}</div>}
    </FloatBox>
  );
}

// ------------------------------------------------------------------ AI intake: supplier message -> draft -> confirm
const SAMPLE = "Hi, SYN-PAD-FR-0001 front pads x1 now arriving 3:45 pm today, sorry for the delay";

export function IntakeBox({ busy, onExtract, onConfirm }: { busy: boolean; onExtract: (t: string) => Promise<IntakeDraft>; onConfirm: (t: string, d: IntakeDraft) => Promise<void> }) {
  const [text, setText] = useState(SAMPLE);
  const [draft, setDraft] = useState<IntakeDraft | null>(null);
  const [err, setErr] = useState("");
  return (
    <FloatBox key="intake" title="Supplier message" meta="AI reads it, a person confirms" testid="intake-box" className="r2">
      <label className="muted small" htmlFor="intake-text">Paste an email or WhatsApp from a supplier</label>
      <textarea id="intake-text" className="field" rows={3} value={text} onChange={(e) => { setText(e.target.value); setDraft(null); }} data-testid="intake-text" />
      <div className="btn-row">
        <button className="btn" disabled={busy || text.trim().length < 5} data-testid="intake-extract" onClick={async () => {
          setErr("");
          try { setDraft(await onExtract(text)); } catch (e) { setErr(String(e)); }
        }}>Read message</button>
      </div>
      {draft && (
        <div className={`card ${draft.accepted ? "" : "red"}`} data-testid="intake-draft">
          {draft.accepted ? (
            <>
              <dl className="kv">
                <dt>Part</dt><dd className="num">{draft.part_id}</dd>
                <dt>New ETA</dt><dd className="num">{hhmm(draft.revised_eta_min)}</dd>
                <dt>Quantity</dt><dd className="num">{draft.quantity ?? NS}</dd>
                <dt>Read by</dt><dd>{draft.method}{draft.flags.length ? `, flags: ${draft.flags.join(", ")}` : ""}</dd>
              </dl>
              <div className="btn-row">
                <button className="btn primary" disabled={busy} data-testid="intake-confirm" onClick={async () => { await onConfirm(text, draft); setDraft(null); }}>Confirm and update ETA</button>
              </div>
              <div className="faint small">The server reads the message again and refuses if anything differs from this draft.</div>
            </>
          ) : (
            <div className="small">Not applied: {draft.reason.toLowerCase().replace(/_/g, " ")}. Nothing in the message changes the workshop until a person confirms a clean draft.</div>
          )}
        </div>
      )}
      {err && <div className="callout">{err}</div>}
    </FloatBox>
  );
}

// ------------------------------------------------------------------ repair-order import
const OUTCOME_TEXT: Record<string, string> = { quarantined: "Set aside", skipped: "Skipped", duplicate: "Duplicate", accepted: "Loaded with a note" };

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

export function ImportBox({ busy, onImport }: { busy: boolean; onImport: (name: string, b64: string, mode: "check" | "load") => Promise<ImportReport> }) {
  const [file, setFile] = useState<{ name: string; b64: string } | null>(null);
  const [rep, setRep] = useState<ImportReport | null>(null);
  const [err, setErr] = useState("");
  const run = async (mode: "check" | "load") => {
    if (!file) return;
    setErr("");
    try { setRep(await onImport(file.name, file.b64, mode)); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const c = rep?.counts;
  return (
    <FloatBox key="import" title="Import repair orders" meta="DMS export" testid="import-box" className="r2" defaultOpen={false}>
      <label className="muted small" htmlFor="import-file">CSV, TSV, Excel or JSON, in whatever layout your DMS writes</label>
      <input id="import-file" className="field" type="file" accept=".csv,.txt,.tsv,.xlsx,.json" data-testid="import-file" onChange={async (e) => {
        const f = e.target.files?.[0];
        setRep(null);
        setErr("");
        if (!f) { setFile(null); return; }
        if (f.size > 2_000_000) { setFile(null); setErr("That file is over 2 MB. Split it and import each part."); return; }
        setFile({ name: f.name, b64: toBase64(await f.arrayBuffer()) });
      }} />
      <div className="btn-row">
        <button className="btn" disabled={busy || !file} data-testid="import-check" onClick={() => void run("check")}>Check file</button>
        {rep && !rep.loaded && rep.counts.repair_orders > 0 && (
          <button className="btn primary" disabled={busy} data-testid="import-load" onClick={() => void run("load")}>Load {rep.counts.repair_orders} repair orders</button>
        )}
      </div>
      {rep && c && (
        <div className="card" data-testid="import-report">
          <dl className="kv">
            <dt>File</dt><dd>{rep.file_format}</dd>
            <dt>Ready</dt><dd className="num">{c.accepted} jobs on {c.repair_orders} repair orders</dd>
            <dt>Set aside</dt><dd className="num">{c.quarantined}</dd>
            <dt>Skipped</dt><dd className="num">{c.skipped + c.duplicate}</dd>
          </dl>
          {rep.loaded && <div className="callout info" data-testid="import-loaded">Loaded. The new repair orders are on the board and in the audit log.</div>}
          {rep.problems.map((m) => <div key={m} className="callout">{m}</div>)}
          {rep.rows.length > 0 && (
            <table className="t">
              <thead><tr><th>Row</th><th>RO</th><th>What happened</th></tr></thead>
              <tbody>
                {rep.rows.slice(0, 12).map((r) => (
                  <tr key={r.row}><td className="num">{r.row}</td><td className="num">{r.ro_id ?? NS}</td><td className="small">{OUTCOME_TEXT[r.outcome]}: {r.reason || r.warnings.join("; ")}</td></tr>
                ))}
              </tbody>
            </table>
          )}
          {rep.rows.length > 12 && <div className="faint small">{rep.rows.length - 12} more rows have notes.</div>}
        </div>
      )}
      {err && <div className="callout">{err}</div>}
    </FloatBox>
  );
}

// ------------------------------------------------------------------ Agent Arena
export function ArenaBox({ arena, busy, onRun }: { arena: Arena | null; busy: boolean; onRun: () => void }) {
  return (
    <FloatBox key="arena" title="Agent Arena" meta={arena ? `sandbox, ${arena.elapsed_ms.toFixed(0)} ms` : "sandbox copy"} testid="arena-box" className="r2" defaultOpen={true}>
      <p className="small">Several AI agents act on a private copy of this workshop at once. The kernel lets through only proposals that pass every check on fresh state.</p>
      {arena ? (
        <ol className="arena">
          {arena.rounds.map((r) => (
            <li key={r.round} className={r.outcome.includes("COMMITTED") ? "mixed" : r.outcome === "VERIFIED" ? "ok" : "no"}>
              <b>{r.title}</b>
              <span className="small">{r.attempt}</span>
              <span className="small out">{r.outcome}{r.checks_failed?.length ? `, ${r.checks_failed.join(", ")}` : ""}</span>
              {r.detail && <span className="faint small">{r.detail}</span>}
            </li>
          ))}
          <li className={arena.audit.ok ? "ok" : "no"}><b>Audit chain of the sandbox</b><span className="small">{arena.audit.ok ? `intact, ${arena.audit.rows} rows` : "broken"}</span></li>
        </ol>
      ) : null}
      <div className="btn-row">
        <button className="btn" onClick={onRun} disabled={busy} data-testid="arena-run">{arena ? "Run again" : "Run the arena"}</button>
      </div>
    </FloatBox>
  );
}

// ------------------------------------------------------------------ Verified Promise Ledger
export function LedgerBox({ ledger }: { ledger: Ledger | null }) {
  if (!ledger) return null;
  const t = ledger.totals;
  const ok = ledger.verification.audit_chain_ok && ledger.verification.all_entries_verified;
  return (
    <FloatBox key="ledger" title="Verified Promise Ledger" meta={`${t.entries} entries`} testid="ledger-box" tone={ok ? undefined : "alert"} className="r2">
      <div className="stats three">
        <div className="stat good"><div className="stat-v">{t.promises_protected}</div><div className="stat-l">Promises protected</div></div>
        <div className="stat good"><div className="stat-v">{t.bay_hours_recovered.toFixed(1)}<small>h</small></div><div className="stat-l">Bay-hours recovered</div></div>
        <div className="stat"><div className="stat-v">{inr(t.dealer_value)}</div><div className="stat-l">Dealer value</div></div>
      </div>
      <div className={`verify-line ${ok ? "ok" : "bad"}`} data-testid="ledger-verified">{ok ? "Every entry re-verified against the audit chain" : `Verification problem: ${ledger.verification.problems[0] ?? "audit chain broken"}`}</div>
      {ledger.entries.length ? (
        <table className="t">
          <thead><tr><th>#</th><th>Run</th><th>Kept</th><th>Fee</th></tr></thead>
          <tbody>{ledger.entries.slice(-5).map((e) => (
            <tr key={e.entry_hash}><td className="num">{e.seq}</td><td>{e.mode === "protect" ? "protect" : "recover"}<div className="faint small mono-s">{e.entry_hash.slice(0, 12)}…</div></td><td className="num">{e.promises_protected}</td><td className="num">{inr(e.fee)}</td></tr>
          ))}</tbody>
        </table>
      ) : (
        <div className="empty">An entry appears when a manager approves a plan.</div>
      )}
      <div className="invoice" data-testid="invoice">
        {ledger.invoice_preview.lines.map((l) => (
          <div key={l.item}><span>{l.item} <span className="faint">× {l.qty}</span></span><span className="num">{inr(l.amount)}</span></div>
        ))}
        <div className="tot"><span>Invoice preview, this month</span><span className="num">{inr(ledger.invoice_preview.total)}</span></div>
      </div>
      <div className="faint small">Dealer keeps at least {Math.round(ledger.price_book.dealer_share_min * 100)}% of every verified rupee. {ledger.label}</div>
    </FloatBox>
  );
}

export function BusinessBand({ bm }: { bm: BusinessModel | null }) {
  if (!bm) return <div className="empty">Loading…</div>;
  const p = bm.per_rooftop_year;
  const max = Math.max(...bm.scale.map((s) => s.dealer_value));
  return (
    <div className="biz" data-testid="business-model">
      <div className="biz-col">
        <div className="muted small">One rooftop, one year</div>
        <dl className="kv">
          <dt>Promises protected</dt><dd className="num">{p.promises_protected_per_year.toLocaleString("en-IN")}</dd>
          <dt>Value to the dealer</dt><dd className="num">{inrShort(p.dealer_value)}</dd>
          <dt>PRAVEX revenue</dt><dd className="num">{inrShort(p.pravex_revenue)}</dd>
          <dt>Dealer return</dt><dd className="num good">{p.dealer_roi_multiple}×</dd>
          <dt>Gross margin</dt><dd className="num">{p.gross_margin_pct}%</dd>
        </dl>
      </div>
      <div className="biz-col">
        <div className="muted small">At scale (annual)</div>
        {bm.scale.map((s) => (
          <div key={s.rooftops} className="bar-row">
            <span className="num">{s.rooftops.toLocaleString("en-IN")} rooftops</span>
            <span className="bar-track"><span className="bar-fill" style={{ width: `${(100 * s.dealer_value) / max}%`, display: "block" }} /></span>
            <span className="num" style={{ textAlign: "right" }}>{inrShort(s.pravex_arr)} ARR</span>
          </div>
        ))}
        <div className="faint small">{bm.channel}</div>
      </div>
      <div className="biz-col tiers">
        {bm.tiers.map((t) => (
          <div key={t.tier}><b>{t.tier}</b> <span className="faint small">{t.price}</span><div className="small muted">{t.what}</div></div>
        ))}
      </div>
    </div>
  );
}
