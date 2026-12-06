import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, setToken } from "./api";
import type { ActivityItem, Arena, Assurance, Binding, BusinessModel, Confidence, Disruptions, Hotspot, ImportReport, IntakeDraft, LatestRun, Ledger, Manifest, Overview, Replay, RoDetail, RoRow } from "./types";
import { Stage, type StageHandle } from "./components/Stage";
import { TABS, TopBar, type Tab } from "./panels/Rails";
import { Band } from "./panels/Band";
import { Dock } from "./panels/Dock";
import { RoList, WorkshopBox, useTabBoxes } from "./hub/Boxes";
import { usd } from "./format";

type Value = Awaited<ReturnType<typeof api.valueSummary>>;

function pickBinding(bs: Binding[]): Binding | null {
  return bs.find((b) => b.explodable) ?? bs.find((b) => b.assembly_id) ?? bs[0] ?? null;
}

export default function App() {
  const [boot, setBoot] = useState<"starting" | "ready" | "error">("starting");
  const [bootErr, setBootErr] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [ros, setRos] = useState<RoRow[]>([]);
  const [hotspots, setHotspots] = useState<Hotspot[]>([]);
  const [activity, setActivity] = useState<ActivityItem[]>([]);
  const [disruptions, setDisruptions] = useState<Disruptions | null>(null);
  const [latest, setLatest] = useState<LatestRun | null>(null);
  const [assurance, setAssurance] = useState<Assurance | null>(null);
  const [replay, setReplay] = useState<Replay | null>(null);
  const [value, setValue] = useState<Value | null>(null);
  const [auditOk, setAuditOk] = useState<boolean | null>(null);
  const [confidence, setConfidence] = useState<Confidence | null>(null);
  const [ledger, setLedger] = useState<Ledger | null>(null);
  const [business, setBusiness] = useState<BusinessModel | null>(null);
  const [arena, setArena] = useState<Arena | null>(null);
  const [selectedRo, setSelectedRo] = useState<string | null>(null);
  const [detail, setDetail] = useState<RoDetail | null>(null);
  const [binding, setBinding] = useState<Binding | null>(null);
  const [partOnly, setPartOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [toast, setToast] = useState<{ msg: string; err?: boolean } | null>(null);
  const selRef = useRef<string | null>(null);
  selRef.current = selectedRo;

  const notify = (msg: string, err = false) => {
    setToast({ msg, err });
    window.setTimeout(() => setToast(null), err ? 6000 : 3500);
  };

  const loadSelection = useCallback(async (ro: string | null) => {
    if (!ro) {
      setDetail(null);
      setBinding(null);
      return;
    }
    const [d, b] = await Promise.all([api.repairOrder(ro), api.bindings(ro)]);
    if (selRef.current !== ro) return;
    setDetail(d);
    setBinding(pickBinding(b.bindings));
  }, []);

  const refresh = useCallback(async () => {
    const [ov, rl, hs, ac, lr, vs, dz, au, cf, lg] = await Promise.all([
      api.overview(), api.repairOrders(), api.hotspots(), api.activity(), api.latestRun(), api.valueSummary(), api.disruptions(), api.auditVerify(),
      api.confidence(), api.ledger(),
    ]);
    setConfidence(cf);
    setLedger(lg);
    setOverview(ov);
    setRos(rl.repair_orders);
    setHotspots(hs.hotspots);
    setActivity(ac.items);
    setLatest(lr);
    setValue(vs);
    setDisruptions(dz);
    setAuditOk(au.ok);
    const pid = lr.is_current ? lr.proposal?.proposal_id : undefined;
    if (pid) {
      const a = await api.assurance(pid);
      setAssurance(a);
      setReplay(a.status === "COMMITTED" ? await api.replay(pid) : null);
    } else {
      setAssurance(null);
      setReplay(null);
    }
    if (selRef.current) await loadSelection(selRef.current);
  }, [loadSelection]);

  // ---------------------------------------------------------------- boot: session -> (fixture if empty) -> data
  useEffect(() => {
    (async () => {
      try {
        await api.health();
        const s = await api.session();
        setToken(s.token);
        setManifest(await api.manifest());
        setBusiness(await api.businessModel());
        let needsSeed = false;
        try {
          const ov = await api.overview();
          needsSeed = ov.open_ros === 0;
        } catch (e) {
          if (e instanceof ApiError && (e.status === 404 || e.status === 409)) needsSeed = true;
          else throw e;
        }
        if (needsSeed) await api.loadHub();
        await refresh();
        setBoot("ready");
      } catch (e) {
        setBootErr(e instanceof Error ? e.message : String(e));
        setBoot("error");
      }
    })();
  }, [refresh]);

  const stageRef = useRef<StageHandle>(null);
  const selectRo = useCallback(
    async (ro: string | null) => {
      if (ro && ro === selRef.current) {
        stageRef.current?.toggleExplode(); // tapping the selected RO again takes it apart or puts it back
        return;
      }
      setSelectedRo(ro);
      selRef.current = ro;
      try {
        await loadSelection(ro);
      } catch (e) {
        notify(`Could not load ${ro}: ${String(e)}`, true);
      }
    },
    [loadSelection],
  );

  const onSelectHotspot = (h: Hotspot) => {
    setTab("overview");
    void selectRo(h.items[0].ro_id);
  };
  const reset = useCallback(() => void selectRo(null), [selectRo]);

  const act = async (label: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setStatus(label);
    try {
      await fn();
      await refresh();
      if (done) {
        setStatus(done);
        notify(done);
      } else setStatus("");
    } catch (e) {
      const m = e instanceof Error ? e.message : String(e);
      setStatus(`${label} failed: ${m}`);
      notify(`${label} failed: ${m}`, true);
    } finally {
      setBusy(false);
    }
  };

  const runRecovery = () =>
    act("Planning recovery…", async () => {
      const r = await api.runRecovery();
      if (!r.verification?.ok) throw new Error("the verifier rejected the plan");
      setTab("recovery");
    }, "Recovery plan ready and verified C1–C7");

  const approve = (reason: string) =>
    act("Committing…", async () => {
      const pid = latest?.proposal?.proposal_id;
      if (!pid) throw new Error("no proposal");
      const r = await api.approve(pid, reason);
      if (r.status !== "COMMITTED") throw new Error(`commit returned ${r.status}`);
    }, "Plan committed. Write-back queued in shadow mode.");

  const protect = async () => {
    let answer: string | null = null;
    try {
      await act("Searching for a safer plan…", async () => {
        try {
          const r = await api.protect();
          if (!r.verification?.ok) throw new Error("the verifier rejected the plan");
        } catch (e) {
          // 409 is an answer, not a failure: nothing safer exists, or the plan must be recovered first
          if (e instanceof ApiError && e.status === 409) {
            answer = e.detail;
            return;
          }
          throw e;
        }
      }, undefined);
    } finally {
      // shown after act() has refreshed the screen, so the refresh cannot clear it
      if (answer) {
        notify(answer);
        setStatus(answer);
      }
    }
  };

  const runArena = () => act("Running the agent arena…", async () => setArena(await api.arena()), "Arena finished: only fresh, verified proposals got through");

  const extract = (text: string): Promise<IntakeDraft> => api.intakeExtract(text);
  const confirmIntake = (text: string, d: IntakeDraft) =>
    act("Updating the part ETA…", async () => {
      if (!d.part_id || d.revised_eta_min === null) throw new Error("the draft has no part or ETA");
      await api.intakeConfirm(text, d.part_id, d.revised_eta_min);
    }, "ETA updated from the supplier message. Check what broke, then recover.");

  const importRos = async (name: string, b64: string, mode: "check" | "load"): Promise<ImportReport> => {
    if (mode === "check") return api.importRos(name, b64, "check");
    let out: ImportReport | null = null;
    await act("Loading repair orders…", async () => { out = await api.importRos(name, b64, "load"); }, "Repair orders imported");
    if (!out) throw new Error("the import did not finish");
    return out;
  };

  const drain = () => act("Sending to DMS…", async () => api.drain(), "Write-back delivered to the shadow DMS");
  const engineFinding = () =>
    act("Syncing technician finding…", async () => {
      await api.engineFinding();
      setTab("overview");
      setSelectedRo("RO-318");
      selRef.current = "RO-318";
    }, "RO-318 now located: alternator and accessory belt");
  const resetDemo = () =>
    act("Reloading demo day…", async () => {
      await api.loadHub();
      setSelectedRo(null);
      selRef.current = null;
      setDetail(null);
      setBinding(null);
      setTab("overview");
    }, "Demo day reloaded");

  // the marker cluster holding the selected RO's located job (derived, so it never goes stale)
  const cluster = useMemo(
    () => (selectedRo ? hotspots.find((h) => h.items.some((i) => i.ro_id === selectedRo && (!binding || i.op_id === binding.op_id))) ?? null : null),
    [hotspots, selectedRo, binding],
  );
  const boxes = useTabBoxes({
    tab, detail, binding, cluster, activity, disruptions, latest, assurance, replay, value, busy, auditOk,
    onSelect: (r) => void selectRo(r), onRun: runRecovery, onApprove: approve, onDrain: drain, onTab: setTab,
    confidence, ledger, arena, onProtect: protect, onArena: runArena, onExtract: extract, onConfirm: confirmIntake, onImport: importRos, onQuote: api.quote,
  });
  const disruptionCount = disruptions?.cards.length ?? 0;
  const saving = useMemo(() => (latest?.is_current ? latest.run?.evidence.saving_vs_advisor_usd : null), [latest]);

  if (boot !== "ready") {
    return (
      <div className="stage-msg" style={{ position: "fixed" }} role={boot === "error" ? "alert" : "status"}>
        {boot === "starting" ? (
          <span><span className="spinner" /> Connecting to the PRAVEX API…</span>
        ) : (
          <div>
            <p>The hub could not reach the PRAVEX API.</p>
            <p className="muted num">{bootErr}</p>
            <p className="muted">Start the backend with <span className="num">make dev</span> (or <span className="num">docker compose up</span>) and reload.</p>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="app holo-hub" data-testid="app">
      <div className="backdrop" aria-hidden="true">
        <div className="windscreen" />
        <div className="beam" />
      </div>
      <svg className="dash" viewBox="0 0 1600 420" preserveAspectRatio="none" aria-hidden="true">
        <path className="dash-body" d="M0,110 C380,30 1220,30 1600,110 L1600,420 L0,420 Z" />
        <path className="dash-strip" d="M0,112 C380,32 1220,32 1600,112" />
        <path className="dash-strip low" d="M0,330 C420,290 1180,290 1600,330" />
      </svg>
      <TopBar overview={overview} onResetDemo={resetDemo} busy={busy} />
      <Stage ref={stageRef} manifest={manifest} hotspots={hotspots} selectedRo={selectedRo} binding={binding} partOnly={partOnly} onPartOnly={setPartOnly} onSelectHotspot={onSelectHotspot} onReset={reset} />

      <div className="float-col left" key={`l-${tab}`}>
        <WorkshopBox overview={overview} auditOk={auditOk} />
        {boxes.left}
      </div>
      <div className="float-col right" key={`r-${tab}`}>{boxes.right}</div>

      <RoList ros={ros} selectedRo={selectedRo} onSelect={(r) => { setTab("overview"); void selectRo(r); }} />
      <main className="console" aria-label="Centre console">
        <nav className="console-tabs" role="tablist" aria-label="Hub views">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)} data-testid={`tab-${t.id}`}>
              {t.label}
              {t.id === "disruptions" && disruptionCount > 0 && <span className="badge">{disruptionCount}</span>}
              {t.id === "confidence" && (confidence?.summary.at_risk ?? 0) > 0 && <span className="badge warn">{confidence?.summary.at_risk}</span>}
            </button>
          ))}
        </nav>
        <Band tab={tab} detail={detail} disruptions={disruptions} latest={latest} assurance={assurance} onRun={runRecovery} busy={busy} confidence={confidence} business={business} />
      </main>
      <Dock selectedRo={selectedRo} detail={detail} onAssurance={() => setTab("verification")} onEngineFinding={engineFinding} onResetDemo={resetDemo} busy={busy}
        status={status || (saving != null ? `Current plan saves ${usd(saving)} against the advisor rule (modelled).` : "Pick an RO, then ask why, test a change, or check the proof.")} />
      {toast && <div className={`toast${toast.err ? " err" : ""}`} role="status">{toast.msg}</div>}
    </div>
  );
}
