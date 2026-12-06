import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cabinApi, type Analysis, type CabinRo, type Handover, type Vehicle } from "./api";
import { HoloStage, type HoloHandle } from "./HoloStage";
import type { Manifest } from "../types";
import { hhmm } from "../format";

type Mode = "report" | "visit" | "pickup";
const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms));
const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const dayLabel = (m: number) => (m >= 1440 ? `tomorrow ${hhmm(m - 1440)}` : hhmm(m));

export default function CabinApp() {
  const holo = useRef<HoloHandle>(null);
  const [boot, setBoot] = useState<"start" | "ready" | "error">("start");
  const [err, setErr] = useState("");
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [vehicle, setVehicle] = useState<Vehicle | null>(null);
  const [mode, setMode] = useState<Mode>("visit");
  const [roId, setRoId] = useState<string | null>(null);
  const [ro, setRo] = useState<CabinRo | null>(null);
  const [text, setText] = useState("");
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [booked, setBooked] = useState<{ ro_id: string; start_min: number; promise_min: number } | null>(null);
  const [handover, setHandover] = useState<Handover | null>(null);
  const [caption, setCaption] = useState("");
  const [stamp, setStamp] = useState(false);
  const [labels, setLabels] = useState<{ id: string; text: string; tone: "target" | "fresh" }[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const comps = useMemo(() => new Map((manifest?.components ?? []).map((c) => [c.component_id, c.label])), [manifest]);

  const refreshVehicle = useCallback(async () => {
    const v = await cabinApi.vehicle();
    setVehicle(v);
    return v;
  }, []);

  useEffect(() => {
    (async () => {
      try {
        await cabinApi.connect();
        setManifest(await cabinApi.manifest());
        const v = await refreshVehicle();
        setRoId(v.repair_orders.find((r) => r.status !== "COMPLETED")?.ro_id ?? v.repair_orders[0]?.ro_id ?? null);
        setBoot("ready");
      } catch (e) {
        setErr(String(e));
        setBoot("error");
      }
    })();
  }, [refreshVehicle]);

  // load the selected visit
  useEffect(() => {
    if (!roId) return;
    let live = true;
    (async () => {
      const [r, h] = await Promise.all([cabinApi.ro(roId), cabinApi.handover(roId)]);
      if (!live) return;
      setRo(r);
      setHandover(h);
    })().catch((e) => setNotice(String(e)));
    return () => {
      live = false;
    };
  }, [roId]);

  // drive the hologram from the mode and the data
  const showVisit = useCallback(() => {
    const h = holo.current;
    if (!h || !ro) return;
    const exact = ro.focus.mapping_state === "EXACT_PART" && ro.focus.component_ids.length > 0;
    h.focus(ro.focus.assembly_id, exact ? ro.focus.component_ids : [], { explode: exact, region: !exact });
    setLabels(exact ? ro.focus.component_ids.map((id) => ({ id, text: comps.get(id) ?? id, tone: "target" })) : []);
  }, [ro, comps]);

  const sceneReadyTick = useSceneReady(holo);
  useEffect(() => {
    if (!sceneReadyTick || stamp) return;
    if (mode === "visit") showVisit();
    if (mode === "report") {
      if (analysis?.focus_assembly) holo.current?.focus(analysis.focus_assembly, [], { region: true });
      else holo.current?.overview();
      setLabels([]);
    }
    if (mode === "pickup" && !stamp) {
      holo.current?.overview();
      setLabels([]);
    }
  }, [mode, showVisit, analysis, sceneReadyTick, stamp]);

  const analyse = async () => {
    if (text.trim().length < 3) {
      setNotice("Describe what you notice first.");
      return;
    }
    setBusy(true);
    setNotice("");
    setBooked(null);
    try {
      setAnalysis(await cabinApi.analyse(text));
    } catch (e) {
      setNotice(String(e));
    } finally {
      setBusy(false);
    }
  };

  const book = async (start: number) => {
    setBusy(true);
    try {
      const b = await cabinApi.book(text, start);
      setBooked(b);
      await refreshVehicle();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const closeJob = async () => {
    if (!roId) return;
    setBusy(true);
    try {
      await cabinApi.simulateJobClose(roId);
      setHandover(await cabinApi.handover(roId));
      setRo(await cabinApi.ro(roId));
      await refreshVehicle();
    } catch (e) {
      setNotice(String(e));
    } finally {
      setBusy(false);
    }
  };

  const replay = async () => {
    const h = holo.current;
    if (!h || !handover?.ready || !handover.assembly_id) return;
    const ids = handover.replaced_component_ids ?? [];
    const name = (i: string) => comps.get(i) ?? i;
    setStamp(false);
    if (reduced()) {
      h.focus(handover.assembly_id, [], { explode: false, fresh: ids });
      setLabels(ids.map((id) => ({ id, text: `New: ${name(id)}`, tone: "fresh" })));
      setCaption("New parts fitted and checked");
      setStamp(true);
      return;
    }
    setCaption("Here's the part of your car we worked on");
    h.focus(handover.assembly_id, ids, { explode: true });
    setLabels(ids.map((id) => ({ id, text: `Worn: ${name(id)}`, tone: "target" })));
    await sleep(2300);
    setCaption("Worn parts removed, new parts fitted");
    h.focus(handover.assembly_id, [], { explode: true, fresh: ids });
    setLabels(ids.map((id) => ({ id, text: `New: ${name(id)}`, tone: "fresh" })));
    await sleep(2300);
    setCaption("Reassembled and checked");
    h.explode(false);
    setLabels([]);
    await sleep(1100);
    setStamp(true);
    setCaption("");
  };

  if (boot !== "ready") {
    return (
      <div className="cabin-boot" role={boot === "error" ? "alert" : "status"}>
        {boot === "start" ? "Starting PRAVEX…" : <>The Cabin couldn't reach the PRAVEX API. Start the API and reload.<br /><span className="dim">{err}</span></>}
      </div>
    );
  }

  return (
    <div className="cabin" data-testid="cabin">
      <header className="cabin-top">
        <span className="cabin-brand">PRAVEX <b>Cabin</b></span>
        <span className="chip exp">Driver view</span>
        <span className="chip syn" data-testid="flag-synthetic">Synthetic demo data</span>
        <span className="cabin-clock">{hhmm(vehicle?.now_min ?? null)}</span>
        <a className="cabin-link" href="/" target="_blank" rel="noreferrer">Open the manager hub</a>
      </header>

      <div className="windscreen" aria-hidden="true" />
      <HoloStage ref={holo} manifest={manifest} labels={labels} />
      <div className="beam" aria-hidden="true" />

      {/* floating holo panels */}
      {mode === "visit" && ro && (
        <>
          <section className="holo-panel left" aria-label="Your visit" data-testid="panel-journey">
            <h2>Your visit: {ro.ro_id}</h2>
            <p className="dim">{ro.concern}</p>
            <ol className="hsteps">
              {ro.steps.map((s) => (
                <li key={s.key} className={s.state}>
                  <span className="dot" />
                  <span>
                    {s.title}
                    {s.time_min !== null && <em>, {dayLabel(s.time_min)}</em>}
                  </span>
                </li>
              ))}
            </ol>
          </section>
          <section className="holo-panel right" aria-label="Timing" data-testid="panel-promise">
            <h2>{ro.status_text}</h2>
            <div className="big">
              <span>
                <small>Promised</small>
                {hhmm(ro.promise_min)}
              </span>
              <span>
                <small>Expected</small>
                {ro.expected_finish_min === null ? "TBC" : hhmm(ro.expected_finish_min)}
              </span>
            </div>
            <p data-testid="promise-message">{ro.message}</p>
            {ro.parts.map((p) => (
              <div key={p.name} className="part-row">
                <span>{p.name}</span>
                <span className={p.ready ? "ok" : "wait"}>{p.ready ? "ready" : `arrives ${hhmm(p.ready_at_min)}`}</span>
              </div>
            ))}
          </section>
        </>
      )}
      {mode === "report" && analysis && (
        <section className="holo-panel right" aria-label="What we heard" data-testid="panel-heard">
          <h2>What we heard</h2>
          <div className="big single">{analysis.heard ?? "Not sure yet"}</div>
          <p>{analysis.needs ?? analysis.note}</p>
          <p className="dim">Location: {analysis.mapping_state === "SUBSYSTEM_ONLY" ? "system level, not a specific part" : "not confirmed"}</p>
        </section>
      )}
      {mode === "pickup" && stamp && handover?.ready && (
        <section className="holo-panel right stamp" aria-label="Handover" data-testid="panel-stamp">
          <h2>Ready for pickup</h2>
          {handover.work?.map((w) => (
            <p key={w.description}>
              <b>{w.description}</b>
              {w.finding && <span className="dim">, {w.finding}</span>}
            </p>
          ))}
          <div className="seal">
            <span>{handover.verification?.checks}</span>
            <span className="dim">
              Finished {hhmm(handover.finished_min ?? null)}, promised {hhmm(handover.promise_min ?? null)}
              {handover.on_time ? ", on time" : ""}
            </span>
            {handover.audit_head && <span className="mono">Audit record {handover.audit_head}</span>}
          </div>
        </section>
      )}
      {caption && <div className="caption" aria-live="polite">{caption}</div>}

      {/* the dashboard */}
      <svg className="dash" viewBox="0 0 1600 420" preserveAspectRatio="none" aria-hidden="true">
        <path className="dash-body" d="M0,120 C380,40 1220,40 1600,120 L1600,420 L0,420 Z" />
        <path className="dash-strip" d="M0,122 C380,42 1220,42 1600,122" />
        <path className="dash-strip low" d="M0,300 C420,250 1180,250 1600,300" />
      </svg>

      <div className="cluster" aria-label="Instrument cluster">
        <div className="dim">{vehicle?.vehicle_label}</div>
        {vehicle?.repair_orders.map((r) => (
          <button key={r.ro_id} className={`cluster-ro ${r.ro_id === roId ? "on" : ""}`} onClick={() => { setRoId(r.ro_id); setStamp(false); setMode("visit"); }} data-testid={`cab-ro-${r.ro_id}`}>
            <b>{r.ro_id}</b> <span>{r.status_text}</span>
          </button>
        ))}
      </div>

      <main className="console" aria-label="Centre screen">
        <nav className="console-tabs" role="tablist">
          {(["report", "visit", "pickup"] as Mode[]).map((m, i) => (
            <button key={m} role="tab" aria-selected={mode === m} onClick={() => { setMode(m); setStamp(false); setCaption(""); }} data-testid={`mode-${m}`}>
              <span className="n">{i + 1}</span>
              {{ report: "Report a problem", visit: "Your visit", pickup: "Pickup" }[m]}
            </button>
          ))}
        </nav>
        <div className="console-body">
          {mode === "report" && (
            <>
              <label htmlFor="symptom">What do you notice, and where?</label>
              <textarea id="symptom" rows={2} value={text} maxLength={500} onChange={(e) => setText(e.target.value)} placeholder="Grinding noise from the front right wheel when I brake" data-testid="symptom" />
              <div className="examples">
                {vehicle?.examples.map((x) => (
                  <button key={x} onClick={() => setText(x)}>{x}</button>
                ))}
              </div>
              <div className="row">
                <button className="primary" onClick={analyse} disabled={busy} data-testid="analyse">{busy ? "Checking…" : "Check it"}</button>
                {analysis?.slots.map((s) => (
                  <button key={s.start_min} onClick={() => book(s.start_min)} disabled={busy || !!booked} data-testid="slot">
                    Book {s.label === "today" ? `today ${hhmm(s.start_min)}` : `tomorrow ${hhmm(s.start_min - 1440)}`}
                  </button>
                ))}
              </div>
              {booked && (
                <p className="ok" data-testid="booked">
                  Booked {booked.ro_id}: drop-off {dayLabel(booked.start_min)}. Your workshop sees it now.{" "}
                  <button className="linkish" onClick={() => { setRoId(booked.ro_id); setMode("visit"); }}>Track this visit</button>
                </p>
              )}
            </>
          )}
          {mode === "visit" && ro && (
            <>
              <p className="lead">{ro.message}</p>
              <p className="dim">The hologram shows where the work is. Red marks parts being replaced; a dashed outline means only the system is known so far.</p>
              <div className="row">
                <button onClick={() => holo.current?.explode(true)}>Take apart</button>
                <button onClick={() => holo.current?.explode(false)}>Put back together</button>
              </div>
            </>
          )}
          {mode === "pickup" && (
            <>
              {handover?.ready ? (
                <>
                  <p className="lead">Your car is ready. Watch what we did.</p>
                  <div className="row">
                    <button className="primary" onClick={replay} data-testid="replay">Play the handover</button>
                  </div>
                </>
              ) : (
                <>
                  <p className="lead">{handover?.message ?? "Loading…"}</p>
                  <div className="row">
                    <button onClick={closeJob} disabled={busy} data-testid="sim-close">Demo: technician closes the job</button>
                  </div>
                  <p className="dim">Demo only. In production this arrives from the dealership system when the technician signs the job off.</p>
                </>
              )}
            </>
          )}
          {notice && <p className="err" role="alert">{notice}</p>}
        </div>
      </main>
      <footer className="cabin-foot">Vehicle model: Toyota Supra A80 by temich, CC BY-NC 4.0, modified. Representative vehicle, not yours.</footer>
    </div>
  );
}

/** Re-render once the hologram scene has loaded so the first focus lands. */
function useSceneReady(ref: React.RefObject<HoloHandle | null>): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => {
      if (ref.current?.ready()) {
        setTick((t) => t + 1);
        window.clearInterval(id);
      }
    }, 200);
    return () => window.clearInterval(id);
  }, [ref]);
  return tick;
}
