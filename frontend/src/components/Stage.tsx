import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { CarScene } from "../three/CarScene";
import type { Binding, Hotspot, Manifest } from "../types";
import { MAPPING_LABEL, STATUS_LABEL } from "../format";

interface Props {
  manifest: Manifest | null;
  hotspots: Hotspot[];
  selectedRo: string | null;
  binding: Binding | null;
  partOnly: boolean;
  onPartOnly: (v: boolean) => void;
  onSelectHotspot: (h: Hotspot) => void;
  onReset: () => void;
}

export interface StageHandle {
  toggleExplode(): void;
}

const LABEL_GAP = 24;
const COLLAPSE_MS = 380;

export const Stage = forwardRef<StageHandle, Props>(function Stage({ manifest, hotspots, selectedRo, binding, partOnly, onPartOnly, onSelectHotspot, onReset }, ref) {
  const host = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<CarScene | null>(null);
  const dotRefs = useRef(new Map<string, HTMLButtonElement>());
  const labelRefs = useRef(new Map<string, HTMLDivElement>());
  const svgRef = useRef<SVGSVGElement>(null);
  const shownAsm = useRef<string | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [err, setErr] = useState("");
  const [hover, setHover] = useState<{ h: Hotspot; x: number; y: number } | null>(null);
  const [exploded, setExploded] = useState(false);

  const comps = useMemo(() => new Map((manifest?.components ?? []).map((c) => [c.component_id, c])), [manifest]);
  const asms = useMemo(() => new Map((manifest?.assemblies ?? []).map((a) => [a.assembly_id, a])), [manifest]);
  const exact = !!binding?.explodable;
  const bindingKey = binding ? `${binding.assembly_id ?? ""}|${binding.component_ids.join(",")}|${exact}` : "";
  const asmId = binding?.assembly_id && asms.has(binding.assembly_id) ? binding.assembly_id : null;

  // labels while exploded: the assembly's parts (or only the repair parts); red only for confirmed parts
  const labelIds = useMemo(() => {
    if (!asmId || !exploded) return [];
    const all = (manifest?.components ?? []).filter((c) => c.assembly_id === asmId).map((c) => c.component_id);
    return partOnly && exact ? all.filter((i) => binding!.component_ids.includes(i)) : all;
  }, [asmId, exploded, partOnly, exact, binding, manifest]);

  // ---------------------------------------------------------------- scene lifecycle
  useEffect(() => {
    if (!manifest || !host.current) return;
    let sc: CarScene;
    try {
      sc = new CarScene(host.current, manifest, { onReady: () => setStatus("ready"), onError: (m) => { setErr(m); setStatus("error"); } }, "holo");
    } catch (e) {
      setErr(`WebGL unavailable: ${String(e)}`);
      setStatus("error");
      return;
    }
    sc.framing = 2.2;
    sceneRef.current = sc;
    void sc.load("/models/supra_a80_v1.glb");
    (window as unknown as { __pravexScene?: CarScene }).__pravexScene = sc;
    return () => {
      sc.dispose();
      sceneRef.current = null;
    };
  }, [manifest]);

  const visibleSpots = useMemo(
    () => (exploded ? hotspots.filter((h) => h.items.some((i) => i.ro_id === selectedRo)) : hotspots),
    [hotspots, exploded, selectedRo],
  );

  // ---------------------------------------------------------------- per-frame DOM projection (no React re-render)
  useEffect(() => {
    const sc = sceneRef.current;
    if (!sc) return;
    const v = new THREE.Vector3();
    sc.setFrameCallback(() => {
      for (const h of visibleSpots) {
        const el = dotRefs.current.get(h.hotspot_id);
        if (!el) continue;
        const first = h.items[0]?.component_ids[0];
        const live = first && h.kind === "part" ? sc.componentAnchor(first) : null;
        const p = sc.project(live ?? v.set(h.anchor[0], h.anchor[1], h.anchor[2]));
        el.style.transform = `translate(${p.x.toFixed(1)}px, ${p.y.toFixed(1)}px)`;
        el.style.visibility = p.visible ? "visible" : "hidden";
      }
      const svg = svgRef.current;
      if (!svg) return;
      const W = host.current?.clientWidth ?? 1;
      const pts: { id: string; x: number; y: number; side: number; ly: number }[] = [];
      for (const id of labelIds) {
        const a = sc.componentAnchor(id);
        if (!a) continue;
        const p = sc.project(a);
        pts.push({ id, x: p.x, y: p.y, side: p.x < W / 2 ? -1 : 1, ly: p.y });
      }
      for (const side of [-1, 1]) {
        const col = pts.filter((q) => q.side === side).sort((a, b) => a.y - b.y);
        for (let i = 1; i < col.length; i++) col[i].ly = Math.max(col[i].ly, col[i - 1].ly + LABEL_GAP);
      }
      let d = "";
      let dots = "";
      for (const q of pts) {
        const el = labelRefs.current.get(q.id);
        if (!el) continue;
        const lw = el.offsetWidth || 160;
        const ex = q.side < 0 ? 16 + lw : W - 16 - lw;
        el.style.top = `${q.ly}px`;
        el.style.left = `${q.side < 0 ? ex - lw : ex}px`;
        const knee = q.side < 0 ? ex + 18 : ex - 18;
        d += `M${q.x.toFixed(1)},${q.y.toFixed(1)} L${knee.toFixed(1)},${q.ly.toFixed(1)} L${ex.toFixed(1)},${q.ly.toFixed(1)} `;
        const red = exact && binding!.component_ids.includes(q.id);
        dots += `<circle cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="3" fill="${red ? "#ff6b6e" : "#b9fff8"}"/>`;
      }
      svg.querySelector("path")?.setAttribute("d", d);
      const g = svg.querySelector("g");
      if (g) g.innerHTML = dots;
    });
  }, [visibleSpots, labelIds, binding, exact, status]);

  // ---------------------------------------------------------------- react to selection
  useEffect(() => {
    const sc = sceneRef.current;
    if (!sc || status !== "ready") return;
    const timers: number[] = [];
    const later = (fn: () => void, ms: number) => timers.push(window.setTimeout(fn, sc.reducedMotion ? 0 : ms));
    const asm = asmId ? asms.get(asmId) ?? null : null;
    // switching from one exploded area to another: put the old one back together first
    const wait = sc.exploded && shownAsm.current && shownAsm.current !== asmId ? COLLAPSE_MS : 0;
    if (wait) {
      sc.explode(shownAsm.current, null, false);
      setExploded(false);
    }
    later(() => {
      shownAsm.current = asm ? asm.assembly_id : null;
      if (!selectedRo || !binding || !asm) {
        sc.setFocus(null, []);
        sc.explode(null, null, false);
        setExploded(false);
        sc.flyTo(null);
      } else if (exact) {
        sc.setFocus(asm.assembly_id, binding.component_ids);
        sc.flyTo(asm, 650, true);
        later(() => {
          sc.explode(asm.assembly_id, partOnly ? binding.component_ids : null, true);
          setExploded(true);
        }, 480);
      } else {
        // system or assembly level: show the area, explode only when asked, never mark a part red
        sc.explode(null, null, false);
        setExploded(false);
        sc.setFocus(asm.assembly_id, [], { region: true });
        sc.flyTo(asm, 650, false);
      }
    }, wait);
    return () => timers.forEach((t) => window.clearTimeout(t));
    // keyed on what the binding says, not on the object: a background refresh returns an equal binding as a new
    // object, and must not re-explode an assembly the user has just put back together
  }, [selectedRo, bindingKey, partOnly, status, asms, asmId, exact]);

  useEffect(() => setHover(null), [selectedRo, exploded]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector(".drawer")) onReset();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onReset]);

  const toggleExplode = () => {
    const sc = sceneRef.current;
    if (!sc || !asmId) return;
    const on = !exploded;
    if (on && !exact) sc.flyTo(asms.get(asmId) ?? null, 500, true);
    sc.explode(asmId, partOnly && exact ? binding!.component_ids : null, on);
    setExploded(on);
  };
  useImperativeHandle(ref, () => ({ toggleExplode }));

  const selectedAsm = asmId ? asms.get(asmId) : null;
  const title = selectedRo && selectedAsm ? `${selectedRo}, ${selectedAsm.label}` : "Bay floor";
  const subtitle = selectedRo
    ? binding
      ? `${MAPPING_LABEL[binding.mapping_state]}, ${binding.description ?? ""}`
      : "This RO has no physical location"
    : `${hotspots.length} work area${hotspots.length === 1 ? "" : "s"} on the car. Tap a marker to look closer.`;

  return (
    <div className="stage" ref={stageRef} data-testid="stage" data-scene={status} data-exploded={exploded ? "1" : "0"}>
      <div className="stage-canvas" ref={host} />
      {status === "loading" && <div className="stage-msg"><span><span className="spinner" /> Loading the car…</span></div>}
      {status === "error" && (
        <div className="stage-msg" role="alert">
          <div>
            <p>The 3D car can't be shown on this screen ({err.slice(0, 100)}).</p>
            <p className="muted">Every work area is listed here instead.</p>
            <div className="btn-row" style={{ justifyContent: "center" }}>
              {hotspots.map((h) => <button key={h.hotspot_id} className="btn" onClick={() => onSelectHotspot(h)}>{h.assembly_label} ({h.count})</button>)}
            </div>
          </div>
        </div>
      )}
      <div className="stage-title">
        <h1>{title}</h1>
        <p>{subtitle}</p>
        {exploded && !exact && <p className="stage-note">Whole area shown. Nothing is marked faulty until a part is confirmed.</p>}
      </div>
      <svg className="leaders" ref={svgRef} aria-hidden="true">
        <path d="" stroke="rgba(185,255,248,0.55)" strokeWidth="1" fill="none" />
        <g />
      </svg>
      {labelIds.map((id) => {
        const target = exact && binding!.component_ids.includes(id);
        return (
          <div key={id} className={`leader-label${target ? " target" : ""}`} ref={(el) => void (el ? labelRefs.current.set(id, el) : labelRefs.current.delete(id))} data-testid={target ? "label-target" : "label"}>
            {target ? "Replace: " : ""}
            {comps.get(id)?.label ?? id}
          </div>
        );
      })}
      {status === "ready" &&
        visibleSpots.map((h) => {
          const sel = !!selectedRo && h.items.some((i) => i.ro_id === selectedRo);
          return (
            <button
              key={h.hotspot_id}
              className={`hotspot${h.critical ? " critical" : ""}${h.kind !== "part" ? " region" : ""}${sel ? " selected" : ""}${sel && exploded ? " pinned" : ""}${selectedRo && !sel ? " dimmed" : ""}`}
              style={{ left: 0, top: 0 }}
              ref={(el) => void (el ? dotRefs.current.set(h.hotspot_id, el) : dotRefs.current.delete(h.hotspot_id))}
              aria-label={sel ? `${h.assembly_label}: ${exploded ? "put back together" : "take apart"}` : `${h.assembly_label}: ${h.count} repair order${h.count > 1 ? "s" : ""}, ${STATUS_LABEL[h.severity]}`}
              data-testid={`hotspot-${h.hotspot_id}`}
              onClick={() => (sel ? toggleExplode() : onSelectHotspot(h))}
              onMouseEnter={(e) => {
                if (exploded) return;
                const r = stageRef.current!.getBoundingClientRect();
                setHover({ h, x: e.clientX - r.left, y: e.clientY - r.top });
              }}
              onMouseLeave={() => setHover(null)}
              onFocus={(e) => {
                if (exploded) return;
                const r = stageRef.current!.getBoundingClientRect();
                const b = e.currentTarget.getBoundingClientRect();
                setHover({ h, x: b.left - r.left + 15, y: b.top - r.top + 15 });
              }}
              onBlur={() => setHover(null)}
            >
              <span className="halo" />
              <span className="core" />
              {h.count > 1 && !(sel && exploded) && <span className="count">{h.count}</span>}
            </button>
          );
        })}
      {hover && !exploded && (
        <div className="tip" style={{ left: hover.x, top: hover.y }} role="tooltip">
          <b>{hover.h.assembly_label}</b>
          {hover.h.items.slice(0, 4).map((i) => (
            <div className="tip-row" key={i.op_id}>
              <span><span className="num">{i.ro_id}</span> <span className="muted">{i.description}</span></span>
              <span className={`chip s-${i.status}`}>{STATUS_LABEL[i.status]}</span>
            </div>
          ))}
          {hover.h.count > 4 && <div className="faint">+{hover.h.count - 4} more</div>}
          <div className="faint" style={{ marginTop: 4 }}>{hover.h.explodable ? "Tap to take it apart" : "Area only. Tap to focus."}</div>
        </div>
      )}
      <div className="stage-tools">
        {asmId && exact && (
          <button className={`tool-btn${partOnly ? " on" : ""}`} aria-pressed={partOnly} onClick={() => onPartOnly(!partOnly)} data-testid="part-only">
            Repair part only
          </button>
        )}
        {asmId && (
          <button className="tool-btn" onClick={toggleExplode} data-testid="explode-toggle">
            {exploded ? "Put back together" : "Take apart"}
          </button>
        )}
        {selectedRo && (
          <button className="tool-btn" onClick={onReset} data-testid="reset-view">
            Reset view
          </button>
        )}
      </div>
      {!selectedRo && (
        <div className="stage-legend">
          <span><i className="lg-red" />Repair here</span>
          <span><i className="lg-region" />Area only</span>
          <span><i className="lg-sel" />Selected</span>
        </div>
      )}
      {manifest && (
        <div className="credit">
          Car model: Toyota Supra A80 by <a href="https://sketchfab.com/temich_" target="_blank" rel="noreferrer">temich</a>, CC BY-NC 4.0, modified
        </div>
      )}
    </div>
  );
});
