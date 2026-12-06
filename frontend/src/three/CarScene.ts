// X-ray car scene: feature-edge lines + Fresnel shell + bloom, with per-assembly explode.
// The GLB has one root node per manifest component (C__<id>) and per context layer (L__<layer>);
// model space is +Y up, +Z front, +X vehicle left, metres. Explode = node.position = origin + v * t.
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import type { Assembly, Component, Manifest } from "../types";

export type PartRole = "context" | "dim" | "assembly" | "target" | "region" | "fresh";
export type SceneTheme = "xray" | "holo";

const COLORS = {
  context: new THREE.Color("#5aa9d2"),
  assembly: new THREE.Color("#a9d3ea"),
  target: new THREE.Color("#ff5c60"),
  region: new THREE.Color("#d8fff9"),
  fresh: new THREE.Color("#7dffb5"),
};
const HOLO = { context: new THREE.Color("#47e6dc"), assembly: new THREE.Color("#b9fff8"), bg: "#060d14" };

function shellMaterial(color: THREE.Color, k: number, alpha: number): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    uniforms: { c: { value: color.clone() }, k: { value: k }, a: { value: alpha } },
    vertexShader: `varying vec3 vN; varying vec3 vV;
      void main(){ vec4 mv = modelViewMatrix*vec4(position,1.0); vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix*mv; }`,
    fragmentShader: `uniform vec3 c; uniform float k; uniform float a; varying vec3 vN; varying vec3 vV;
      void main(){ float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 3.0); gl_FragColor = vec4(c*(0.006+f*k), (0.02+f*0.3)*a); }`,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
}

function lineMaterial(color: THREE.Color, opacity: number): THREE.LineBasicMaterial {
  return new THREE.LineBasicMaterial({ color: color.clone(), transparent: true, opacity, blending: THREE.AdditiveBlending, depthWrite: false });
}

interface PartNode {
  node: THREE.Object3D;
  origin: THREE.Vector3;
  comp?: Component;
  shell: THREE.Mesh[];
  lines: THREE.LineSegments[];
  role: PartRole;
}

export interface SceneCallbacks {
  onFrame?: () => void;
  onReady?: () => void;
  onError?: (msg: string) => void;
}

const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

export class CarScene {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  private composer: EffectComposer;
  private bloom: UnrealBloomPass;
  private parts = new Map<string, PartNode>();
  private mats: Record<PartRole, { shell: THREE.ShaderMaterial; line: THREE.LineBasicMaterial }>;
  private manifest: Manifest;
  private explodeT = 0;
  private explodeFrom = 0;
  private explodeTo = 0;
  private explodeStart = 0;
  private explodeMs = 520;
  private explodeIds = new Set<string>();
  private camAnim: { from: THREE.Vector3; to: THREE.Vector3; tFrom: THREE.Vector3; tTo: THREE.Vector3; start: number; ms: number } | null = null;
  private raf = 0;
  private disposed = false;
  private ring: THREE.Mesh;
  private projector: THREE.Group | null = null;
  private ro: ResizeObserver;
  reducedMotion = false;
  framing = 2.05;
  private baseCtxOpacity = 0.3;
  private baseBloom = 0.5;
  ready = false;
  idleSpin = true;

  readonly theme: SceneTheme;

  constructor(private host: HTMLElement, manifest: Manifest, private cb: SceneCallbacks = {}, theme: SceneTheme = "xray") {
    this.theme = theme;
    this.manifest = manifest;
    this.reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, preserveDrawingBuffer: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 0.95;
    const bg = theme === "holo" ? HOLO.bg : "#0a1119";
    this.scene.background = new THREE.Color(bg);
    this.scene.fog = new THREE.FogExp2(bg, 0.035);
    host.appendChild(this.renderer.domElement);
    this.renderer.domElement.setAttribute("aria-hidden", "true");

    this.camera = new THREE.PerspectiveCamera(30, 1, 0.05, 100);
    this.camera.position.set(-5.6, 2.6, 5.4);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.minDistance = 1.2;
    this.controls.maxDistance = 14;
    this.controls.maxPolarAngle = Math.PI * 0.49;
    this.controls.target.set(0, 0.55, 0);
    this.controls.addEventListener("start", () => {
      this.idleSpin = false;
      this.camAnim = null;
    });

    const ctx = theme === "holo" ? HOLO.context : COLORS.context;
    const asmC = theme === "holo" ? HOLO.assembly : COLORS.assembly;
    this.baseCtxOpacity = theme === "holo" ? 0.22 : 0.3;
    this.mats = {
      context: { shell: shellMaterial(ctx, theme === "holo" ? 0.12 : 0.16, 1), line: lineMaterial(ctx, theme === "holo" ? 0.22 : 0.3) },
      dim: { shell: shellMaterial(ctx, 0.05, 0.4), line: lineMaterial(ctx, 0.07) },
      assembly: { shell: shellMaterial(asmC, 0.22, 1), line: lineMaterial(asmC, 0.85) },
      fresh: { shell: shellMaterial(COLORS.fresh, 0.8, 1.5), line: lineMaterial(COLORS.fresh, 1) },
      target: { shell: shellMaterial(COLORS.target, 0.9, 1.6), line: lineMaterial(COLORS.target, 1) },
      region: { shell: shellMaterial(COLORS.region, 0.28, 1.1), line: lineMaterial(COLORS.region, 0.7) },
    };

    // floor: faint grid (x-ray) or a projector disc with rotating HUD ticks (hologram)
    if (theme === "xray") {
      const grid = new THREE.GridHelper(30, 120, 0x24394a, 0x182634);
      (grid.material as THREE.Material).transparent = true;
      (grid.material as THREE.Material).opacity = 0.5;
      this.scene.add(grid);
    } else {
      this.projector = new THREE.Group();
      const add = (r0: number, r1: number, op: number, seg = 160, th0 = 0, len = Math.PI * 2) => {
        const m = new THREE.Mesh(
          new THREE.RingGeometry(r0, r1, seg, 1, th0, len),
          new THREE.MeshBasicMaterial({ color: 0x47e6dc, transparent: true, opacity: op, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }),
        );
        m.rotation.x = -Math.PI / 2;
        this.projector!.add(m);
        return m;
      };
      add(0, 2.6, 0.05, 96);
      add(2.55, 2.6, 0.6);
      add(2.2, 2.22, 0.35);
      for (let i = 0; i < 48; i++) add(2.62, 2.78, i % 4 === 0 ? 0.7 : 0.3, 4, (i / 48) * Math.PI * 2, 0.025);
      for (let i = 0; i < 3; i++) add(1.6, 1.64, 0.5, 64, (i / 3) * Math.PI * 2, 1.2);
      this.projector.position.y = 0.004;
      this.scene.add(this.projector);
    }
    this.ring = new THREE.Mesh(
      new THREE.RingGeometry(2.75, 2.79, 160),
      new THREE.MeshBasicMaterial({ color: 0x477d9b, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 0.003;
    this.scene.add(this.ring);
    const ring2 = new THREE.Mesh(
      new THREE.RingGeometry(3.05, 3.06, 160),
      new THREE.MeshBasicMaterial({ color: 0x315d7a, transparent: true, opacity: 0.35, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    ring2.rotation.x = -Math.PI / 2;
    ring2.position.y = 0.002;
    this.scene.add(ring2);

    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(512, 512), 0.5, 0.45, 0.3);
    this.composer.addPass(this.bloom);
    this.composer.addPass(new OutputPass());

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    this.loop = this.loop.bind(this);
    this.raf = requestAnimationFrame(this.loop);
  }

  async load(url: string): Promise<void> {
    const loader = new GLTFLoader();
    loader.setMeshoptDecoder(MeshoptDecoder);
    const byNode = new Map(this.manifest.components.map((c) => [c.gltf_node_name, c]));
    try {
      const gltf = await loader.loadAsync(url);
      const root = gltf.scene;
      for (const node of [...root.children]) {
        const comp = byNode.get(node.name);
        const p: PartNode = { node, origin: node.position.clone(), comp, shell: [], lines: [], role: "context" };
        node.traverse((o) => {
          const m = o as THREE.Mesh;
          if (!m.isMesh) return;
          if (!m.geometry.attributes.normal) m.geometry.computeVertexNormals(); // the compressed asset ships positions only
          m.material = this.mats.context.shell;
          m.renderOrder = 1;
          p.shell.push(m);
          const angle = comp ? 24 : 30;
          const eg = new THREE.EdgesGeometry(m.geometry, angle);
          const ls = new THREE.LineSegments(eg, this.mats.context.line);
          ls.renderOrder = 2;
          m.add(ls);
          p.lines.push(ls);
        });
        this.parts.set(comp ? comp.component_id : node.name, p);
      }
      this.scene.add(root);
      this.ready = true;
      this.cb.onReady?.();
    } catch (e) {
      this.cb.onError?.(String(e));
    }
  }

  private setRole(p: PartNode, role: PartRole) {
    p.role = role;
    const m = this.mats[role];
    p.shell.forEach((s) => (s.material = m.shell));
    p.lines.forEach((l) => (l.material = m.line));
  }

  /** Visual state. focusAssembly null = overview. targets = repair components (red). */
  setFocus(focusAssembly: string | null, targets: string[], opts: { region?: boolean; fresh?: string[] } = {}) {
    const tset = new Set(targets);
    const fset = new Set(opts.fresh ?? []);
    for (const [, p] of this.parts) {
      if (p.comp && fset.has(p.comp.component_id)) {
        this.setRole(p, "fresh");
        continue;
      }
      if (!focusAssembly) {
        this.setRole(p, p.comp && tset.has(p.comp.component_id) ? "target" : "context");
        continue;
      }
      const inAsm = p.comp?.assembly_id === focusAssembly;
      if (p.comp && tset.has(p.comp.component_id)) this.setRole(p, "target");
      else if (inAsm) this.setRole(p, opts.region ? "region" : "assembly");
      else this.setRole(p, "dim");
    }
  }

  explode(assemblyId: string | null, partOnly: string[] | null, on: boolean) {
    const ids = new Set<string>();
    if (assemblyId) {
      for (const c of this.manifest.components) {
        if (c.assembly_id !== assemblyId) continue;
        if (partOnly && !partOnly.includes(c.component_id)) continue;
        ids.add(c.component_id);
      }
    }
    // parts leaving the explode set snap back with the collapse
    if (on) {
      const same = ids.size === this.explodeIds.size && [...ids].every((i) => this.explodeIds.has(i));
      if (!same) {
        this.explodeT = 0; // a different set starts from assembled; the previous set returns home
        this.explodeIds = ids;
        this.applyExplode();
      }
    }
    this.explodeFrom = this.explodeT;
    this.explodeTo = on ? 1 : 0;
    this.explodeStart = performance.now();
    if (this.reducedMotion) {
      this.explodeT = this.explodeTo;
      this.applyExplode();
    }
  }

  get exploded(): boolean {
    return this.explodeTo > 0;
  }

  private applyExplode() {
    const k = easeInOut(this.explodeT);
    for (const [id, p] of this.parts) {
      if (!p.comp) continue;
      const v = p.comp.explode_vector;
      const t = this.explodeIds.has(id) ? k : 0;
      p.node.position.set(p.origin.x + v[0] * t, p.origin.y + v[1] * t, p.origin.z + v[2] * t);
    }
  }

  flyTo(asm: Assembly | null, ms = 650, exploding = false) {
    const tTo = asm ? new THREE.Vector3(...asm.anchor) : new THREE.Vector3(0, 0.55, 0);
    if (asm && exploding) {
      // aim at the middle of the exploded cluster, not the assembled anchor
      const comps = this.manifest.components.filter((c) => c.assembly_id === asm.assembly_id);
      const mid = new THREE.Vector3();
      comps.forEach((c) => mid.add(new THREE.Vector3(...c.explode_vector)));
      if (comps.length) tTo.add(mid.multiplyScalar(0.5 / comps.length));
    }
    // authored offsets frame the assembled corner; pull back so the exploded parts and labels fit
    const to = asm ? tTo.clone().add(new THREE.Vector3(...asm.camera_offset).multiplyScalar(this.framing)) : new THREE.Vector3(-5.6, 2.6, 5.4);
    this.idleSpin = !asm;
    if (this.reducedMotion) {
      this.camera.position.copy(to);
      this.controls.target.copy(tTo);
      return;
    }
    this.camAnim = { from: this.camera.position.clone(), to, tFrom: this.controls.target.clone(), tTo, start: performance.now(), ms };
  }

  /** World anchor of a component including its current explode offset. */
  componentAnchor(id: string): THREE.Vector3 | null {
    const p = this.parts.get(id);
    if (!p?.comp) return null;
    const a = p.comp.anchor;
    return new THREE.Vector3(a[0] + (p.node.position.x - p.origin.x), a[1] + (p.node.position.y - p.origin.y), a[2] + (p.node.position.z - p.origin.z));
  }

  project(v: THREE.Vector3): { x: number; y: number; visible: boolean } {
    const w = this.host.clientWidth;
    const h = this.host.clientHeight;
    const p = v.clone().project(this.camera);
    return { x: ((p.x + 1) / 2) * w, y: ((1 - p.y) / 2) * h, visible: p.z < 1 && p.z > -1 };
  }

  private resize() {
    const w = Math.max(1, this.host.clientWidth);
    const h = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = "100%";
    this.renderer.domElement.style.height = "100%";
    this.composer.setSize(w, h);
    this.bloom.resolution.set(w, h);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  private loop(now: number) {
    if (this.disposed) return;
    this.raf = requestAnimationFrame(this.loop);
    if (this.explodeT !== this.explodeTo) {
      const u = Math.min(1, (now - this.explodeStart) / this.explodeMs);
      this.explodeT = this.explodeFrom + (this.explodeTo - this.explodeFrom) * u;
      if (u >= 1) {
        this.explodeT = this.explodeTo;
        if (this.explodeTo === 0) this.explodeIds = new Set();
      }
      this.applyExplode();
    }
    if (this.camAnim) {
      const u = Math.min(1, (now - this.camAnim.start) / this.camAnim.ms);
      const k = easeInOut(u);
      this.camera.position.lerpVectors(this.camAnim.from, this.camAnim.to, k);
      this.controls.target.lerpVectors(this.camAnim.tFrom, this.camAnim.tTo, k);
      if (u >= 1) this.camAnim = null;
    } else if (this.idleSpin && !this.reducedMotion) {
      const a = 0.0009;
      const p = this.camera.position.clone().sub(this.controls.target);
      p.applyAxisAngle(new THREE.Vector3(0, 1, 0), a);
      this.camera.position.copy(this.controls.target).add(p);
    }
    this.controls.update();
    // far away every line stacks on its neighbours and blows out to white: dim lines and bloom with distance
    const far = Math.min(1, Math.max(0, (this.camera.position.distanceTo(this.controls.target) - 3.2) / 5));
    this.mats.context.line.opacity = this.baseCtxOpacity * (1 - 0.55 * far);
    this.mats.context.shell.uniforms.a.value = 1 - 0.5 * far;
    this.bloom.strength = this.baseBloom * (1 - 0.55 * far);
    if (this.projector && !this.reducedMotion) this.projector.rotation.y = now / 9000;
    const pulse = 0.5 + 0.5 * Math.sin(now / 380);
    this.mats.target.line.opacity = 0.75 + 0.25 * pulse;
    this.mats.target.shell.uniforms.k.value = 0.7 + 0.4 * pulse;
    this.mats.fresh.line.opacity = 0.8 + 0.2 * pulse;
    this.composer.render();
    this.cb.onFrame?.();
  }

  setFrameCallback(fn: (() => void) | undefined) {
    this.cb.onFrame = fn;
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
