import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { CarScene } from "../three/CarScene";
import type { Manifest } from "../types";

export interface HoloHandle {
  overview(): void;
  focus(assembly: string | null, targets: string[], opts?: { explode?: boolean; region?: boolean; fresh?: string[] }): void;
  explode(on: boolean): void;
  ready(): boolean;
}

interface Label {
  id: string;
  text: string;
  tone: "target" | "fresh";
}

export const HoloStage = forwardRef<HoloHandle, { manifest: Manifest | null; labels: Label[] }>(function HoloStage({ manifest, labels }, ref) {
  const host = useRef<HTMLDivElement>(null);
  const sc = useRef<CarScene | null>(null);
  const asmRef = useRef<string | null>(null);
  const labelEls = useRef(new Map<string, HTMLDivElement>());
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const asms = useMemo(() => new Map((manifest?.assemblies ?? []).map((a) => [a.assembly_id, a])), [manifest]);

  useEffect(() => {
    if (!manifest || !host.current) return;
    let scene: CarScene;
    try {
      scene = new CarScene(host.current, manifest, { onReady: () => setState("ready"), onError: () => setState("error") }, "holo");
    } catch {
      setState("error");
      return;
    }
    scene.framing = 3.1;
    sc.current = scene;
    void scene.load("/models/supra_a80_v1.glb");
    (window as unknown as { __cabinScene?: CarScene }).__cabinScene = scene;
    return () => {
      scene.dispose();
      sc.current = null;
    };
  }, [manifest]);

  useEffect(() => {
    const scene = sc.current;
    if (!scene) return;
    scene.setFrameCallback(() => {
      labels.forEach((l, i) => {
        const el = labelEls.current.get(l.id);
        const a = scene.componentAnchor(l.id);
        if (!el || !a) return;
        const p = scene.project(a);
        // stack labels of neighbouring parts so they never sit on top of each other
        el.style.transform = `translate(${(p.x + 26).toFixed(1)}px, ${(p.y - 34 + i * 28).toFixed(1)}px)`;
        el.style.visibility = p.visible ? "visible" : "hidden";
      });
    });
  }, [labels, state]);

  useImperativeHandle(ref, () => ({
    ready: () => state === "ready",
    overview() {
      const s = sc.current;
      if (!s) return;
      s.explode(null, null, false);
      s.setFocus(null, []);
      s.flyTo(null);
      asmRef.current = null;
    },
    focus(assembly, targets, opts = {}) {
      const s = sc.current;
      const asm = assembly ? asms.get(assembly) ?? null : null;
      if (!s) return;
      asmRef.current = asm ? asm.assembly_id : null;
      s.setFocus(asm ? asm.assembly_id : null, targets, { region: opts.region, fresh: opts.fresh });
      s.flyTo(asm, 700, !!opts.explode);
      if (asm && opts.explode) window.setTimeout(() => s.explode(asm.assembly_id, null, true), s.reducedMotion ? 0 : 520);
      else s.explode(null, null, false);
    },
    explode(on) {
      const s = sc.current;
      if (s && asmRef.current) s.explode(asmRef.current, null, on);
    },
  }), [asms, state]);

  return (
    <div className="holo-stage" data-testid="holo-stage" data-scene={state}>
      <div className="holo-canvas" ref={host} />
      <div className="holo-scan" aria-hidden="true" />
      {state === "error" && <div className="holo-msg">The hologram can't be shown on this screen. Your visit details are still below.</div>}
      {labels.map((l) => (
        <div key={l.id} className={`holo-label ${l.tone}`} data-testid={`holo-label-${l.tone}`} ref={(el) => void (el ? labelEls.current.set(l.id, el) : labelEls.current.delete(l.id))}>
          {l.text}
        </div>
      ))}
    </div>
  );
});
