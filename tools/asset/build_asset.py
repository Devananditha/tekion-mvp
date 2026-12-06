"""PRAVEX vehicle asset pipeline: Toyota Supra A80 (CC-BY-NC 4.0, temich) -> semantic, explodable X-ray asset.

Outputs
  supra_a80_v1.glb            geometry only (our X-ray materials are applied at runtime), one node per component/layer
  supra_a80_v1.manifest.json  component catalogue: ids, assemblies, labels, layers, anchors, authored explode vectors

Model space: +Y up, +Z vehicle front, +X vehicle LEFT side (left-hand drive). Units: metres.
Every component node is baked in model space with an identity transform, so "original transform" is exactly
zero offset and reassembly cannot drift. Explode vectors are authored per component below and reviewed in renders.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys

import numpy as np
import trimesh

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from pieces import split_pieces  # noqa: E402

SRC = "supra_src.glb"
ASSET_ID, ASSET_VERSION, MAPPING_VERSION = "supra_a80", "1.0.0", "1.0.0"
CORNERS = {"FL": +1, "FR": -1, "RL": +1, "RR": -1}  # side sign: +1 = vehicle left (+X)
SIDE_WORD = {+1: "left", -1: "right"}
CORNER_WORD = {"FL": "Front-left", "FR": "Front-right", "RL": "Rear-left", "RR": "Rear-right"}

scene = trimesh.load(SRC, force="scene", process=False)
world: dict[str, trimesh.Trimesh] = {}
for node in scene.graph.nodes_geometry:
    T, g = scene.graph[node]
    m = scene.geometry[g].copy()
    m.apply_transform(T)
    world[node] = trimesh.Trimesh(m.vertices, m.faces, process=False)


def take(prefixes: tuple[str, ...]) -> list[str]:
    out = [n for n in world if n.startswith(prefixes)]
    for n in out:
        used.add(n)
    return out


def merge(names: list[str]) -> trimesh.Trimesh:
    return trimesh.util.concatenate([world[n] for n in names])


def sub(m: trimesh.Trimesh, face_idx: np.ndarray) -> trimesh.Trimesh:
    t = trimesh.Trimesh(m.vertices, m.faces[face_idx], process=False)
    t.remove_unreferenced_vertices()
    return t


used: set[str] = set()
components: list[dict] = []
meshes: dict[str, trimesh.Trimesh] = {}


def add_component(cid, mesh, *, assembly, label, layer, explode, system, role_hint="", aliases=(), op_codes=(), authored=False):
    meshes[f"C__{cid}"] = mesh
    lo, hi = mesh.bounds
    components.append({
        "component_id": cid, "gltf_node_name": f"C__{cid}", "assembly_id": assembly, "system": system,
        "label": label, "layer": layer, "anchor": np.round((lo + hi) / 2, 4).tolist(),
        "bbox": [np.round(lo, 4).tolist(), np.round(hi, 4).tolist()],
        "explode_vector": np.round(np.asarray(explode, float), 4).tolist(),
        "triangles": int(len(mesh.faces)), "role_hint": role_hint,
        "fitment_aliases": list(aliases), "operation_codes": list(op_codes),
        "geometry_source": "authored_by_pravex_simplified" if authored else "source_model_split",
    })


def unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v


# ------------------------------------------------------------------ wheel corners
def arc_pad(center_x: float, hub: np.ndarray, direction: np.ndarray, r_in: float, r_out: float, half_angle: float, thick: float) -> trimesh.Trimesh:
    """Brake pad (friction block on a backing plate) as an annular sector in the wheel's Y-Z plane."""
    base_ang = np.arctan2(direction[1], direction[2])
    angs = np.linspace(base_ang - half_angle, base_ang + half_angle, 14)
    verts, faces = [], []
    for xo in (-thick / 2, thick / 2):
        for r in (r_in, r_out):
            for a in angs:
                verts.append([center_x + xo, hub[1] + r * np.sin(a), hub[2] + r * np.cos(a)])
    n = len(angs)
    def vid(layer, ring, i):  # layer: 0/1 (x), ring: 0 inner / 1 outer
        return layer * 2 * n + ring * n + i
    for i in range(n - 1):
        for layer in (0, 1):  # faces
            a, b, c, d = vid(layer, 0, i), vid(layer, 0, i + 1), vid(layer, 1, i + 1), vid(layer, 1, i)
            faces += [[a, b, c], [a, c, d]]
        for ring in (0, 1):  # inner/outer curved walls
            a, b, c, d = vid(0, ring, i), vid(0, ring, i + 1), vid(1, ring, i + 1), vid(1, ring, i)
            faces += [[a, b, c], [a, c, d]]
    for i in (0, n - 1):  # end caps
        a, b, c, d = vid(0, 0, i), vid(0, 1, i), vid(1, 1, i), vid(1, 0, i)
        faces += [[a, b, c], [a, c, d]]
    return trimesh.Trimesh(np.array(verts), np.array(faces), process=False)


for c, s in CORNERS.items():
    tyre_src = world[f"WHEEL_{c}_Wheel2A_0"]
    rim_src = world[f"WHEEL_{c}_DISK1_0"]
    used.update({f"WHEEL_{c}_Wheel2A_0", f"WHEEL_{c}_DISK1_0", f"WHEEL_{c}_DISK2_0", f"CALIPER_{c}_CaliperGloss.008_0"})
    hub_center = (tyre_src.bounds[0] + tyre_src.bounds[1]) / 2
    out = np.array([s, 0.0, 0.0])
    # tyre: the large torus piece; the remaining small pieces (dust shield, valve) stay with the disc assembly
    tp = split_pieces(tyre_src)
    tp.sort(key=lambda f: -len(f))
    tyre = sub(tyre_src, tp[0])
    shield = sub(tyre_src, np.concatenate(tp[1:])) if len(tp) > 1 else None
    # rim vs hub: pieces whose extent is small and near the axle are the hub cap + lug nuts
    rp = split_pieces(rim_src)
    hub_faces, rim_faces = [], []
    for f in rp:
        b = sub(rim_src, f).bounds
        ext = (b[1] - b[0])[1:]
        (hub_faces if ext.max() < 0.075 else rim_faces).append(f)
    rim = sub(rim_src, np.concatenate(rim_faces))
    hub = sub(rim_src, np.concatenate(hub_faces))
    disc = world[f"WHEEL_{c}_DISK2_0"]
    if shield is not None:
        disc = trimesh.util.concatenate([disc, shield])
    caliper = world[f"CALIPER_{c}_CaliperGloss.008_0"]
    cal_c = (caliper.bounds[0] + caliper.bounds[1]) / 2
    radial = unit([0.0, cal_c[1] - hub_center[1], cal_c[2] - hub_center[2]])
    r_cal = float(np.hypot(cal_c[1] - hub_center[1], cal_c[2] - hub_center[2]))
    disc_lo, disc_hi = disc.bounds
    # pads straddle the rotor ring inside the caliper jaws
    inner_x = cal_c[0] - s * 0.028
    outer_x = cal_c[0] + s * 0.028
    pad_inner = arc_pad(inner_x, hub_center, radial, r_cal - 0.055, r_cal + 0.012, np.radians(24), 0.018)
    pad_outer = arc_pad(outer_x, hub_center, radial, r_cal - 0.055, r_cal + 0.012, np.radians(24), 0.018)
    asm = f"corner_{c}"
    word = CORNER_WORD[c]
    add_component(f"tyre_{c}", tyre, assembly=asm, label=f"{word} tyre", layer="mechanical", system="wheels", explode=out * 0.62,
                  aliases=("tire", "tyre"), op_codes=("TYR-RPL", "TYR-RPR", "TYR-ROT"))
    add_component(f"rim_{c}", rim, assembly=asm, label=f"{word} wheel rim", layer="mechanical", system="wheels", explode=out * 0.42,
                  aliases=("wheel", "alloy"), op_codes=("WHL-RPL",))
    add_component(f"wheel_hub_{c}", hub, assembly=asm, label=f"{word} hub cap & lug nuts", layer="mechanical", system="wheels", explode=out * 0.27,
                  aliases=("hub", "lug"), op_codes=("HUB-INS",))
    add_component(f"brake_disc_{c}", disc, assembly=asm, label=f"{word} brake disc / rotor", layer="mechanical", system="brakes", explode=out * 0.13,
                  aliases=("rotor", "disc"), op_codes=("BRK-ROT",))
    add_component(f"brake_caliper_{c}", caliper, assembly=asm, label=f"{word} brake caliper", layer="mechanical", system="brakes",
                  explode=radial * 0.20 + out * 0.06, aliases=("caliper",), op_codes=("BRK-CAL",))
    add_component(f"brake_pad_inner_{c}", pad_inner, assembly=asm, label=f"{word} inner brake pad", layer="mechanical", system="brakes",
                  explode=radial * 0.40 + out * 0.02 + np.array([0, 0.06, 0]), aliases=("pad",), op_codes=("BRK-PAD",), authored=True)
    add_component(f"brake_pad_outer_{c}", pad_outer, assembly=asm, label=f"{word} outer brake pad", layer="mechanical", system="brakes",
                  explode=radial * 0.40 + out * 0.16 + np.array([0, 0.06, 0]), aliases=("pad",), op_codes=("BRK-PAD",), authored=True)

# ------------------------------------------------------------------ engine bay (clusters reviewed in renders)
eng_node = [n for n in world if n.startswith("ENGINE")][0]
used.add(eng_node)
eng = world[eng_node]
eng_pieces = split_pieces(eng)
clusters = json.load(open("engine_clusters.json"))
ENGINE_LABELS = {
    2: ("engine_block_head", "Engine block & cylinder head", (0.0, 1.0, 0.0), 0.34, ("ENG-HEAD", "ENG-GSK")),
    4: ("cowl_ignition_coils", "Cowl, firewall & ignition coils", (0.0, 0.5, -1.0), 0.26, ("IGN-COIL",)),
    1: ("accessory_drive_belt", "Accessory drive: pulleys & belt", (0.0, 0.25, 1.0), 0.34, ("ENG-BELT",)),
    5: ("alternator", "Alternator & A/C compressor", (0.6, 0.1, 0.8), 0.32, ("ELE-ALT", "ENG-NOISE")),
    3: ("strut_tower_right", "Right strut tower & turbo", (-1.0, 0.45, 0.0), 0.30, ("SUS-STR",)),
    8: ("strut_tower_left", "Left strut tower", (1.0, 0.45, 0.0), 0.30, ("SUS-STR",)),
    0: ("brake_booster", "Brake booster & master cylinder", (0.8, 0.6, -0.4), 0.28, ("BRK-MC",)),
    9: ("intake_plenum", "Intake plenum & throttle body", (-0.8, 0.7, -0.3), 0.28, ("ENG-INT",)),
    6: ("air_filter_box", "Air filter box", (-0.7, 0.5, 0.7), 0.30, ("ENG-AIR",)),
    7: ("fluid_reservoirs", "Coolant & washer reservoirs", (0.7, 0.4, 0.8), 0.30, ("CLN-RES",)),
}
support_faces = []
for cl in clusters:
    cid, label, d, dist, ops = ENGINE_LABELS[cl["k"]]
    idx = list(cl["piece_idx"])
    if cid == "alternator":
        # long, thin pieces in this group are the radiator support frame and lines, not the alternator
        keep = []
        for i in idx:
            ext = sub(eng, eng_pieces[i]).extents
            (support_faces if ext.max() > 0.3 else keep).append(i)
        idx = keep
    fi = np.concatenate([eng_pieces[i] for i in idx])
    add_component(cid, sub(eng, fi), assembly="engine_bay", label=label, layer="mechanical", system="engine",
                  explode=unit(d) * dist, op_codes=ops)
if support_faces:
    add_component("radiator_support", sub(eng, np.concatenate([eng_pieces[i] for i in support_faces])), assembly="engine_bay",
                  label="Radiator support & lines", layer="mechanical", system="engine", explode=[0.0, -0.05, 0.34], op_codes=("CLN-RAD",))

# ------------------------------------------------------------------ doors (vehicle left = +X)
for side, s in (("L", +1), ("R", -1)):
    w = SIDE_WORD[s].capitalize()
    asm = f"door_{side}"
    outer = merge(take((f"Door{side}Paint", f"Door{side}Coloured_", f"Door{side}Base", f"Door{side}Carbon2")))
    glass = merge(take((f"Door{side}Glass",)))
    trim = merge(take((f"Door{side}Interior", f"Door{side}Grille9")))
    add_component(f"door_outer_panel_{side}", outer, assembly=asm, label=f"{w} door outer panel", layer="body", system="body",
                  explode=[s * 0.42, 0.0, 0.05], op_codes=("BDY-DOR",))
    add_component(f"door_glass_{side}", glass, assembly=asm, label=f"{w} door window glass", layer="glass", system="body",
                  explode=[s * 0.22, 0.34, 0.0], op_codes=("BDY-GLS", "BDY-REG"))
    add_component(f"door_trim_panel_{side}", trim, assembly=asm, label=f"{w} door trim panel & speaker", layer="cabin", system="body",
                  explode=[s * 0.2, 0.0, -0.05], op_codes=("INT-TRM",))
# mirrors: one source mesh for both sides, split by X sign
mir_src = world["DoorRColoured.001_Mirror_0"]
used.add("DoorRColoured.001_Mirror_0")
mp = split_pieces(mir_src)
for side, s in (("L", +1), ("R", -1)):
    faces = [f for f in mp if np.sign(sub(mir_src, f).centroid[0]) == s]
    if faces:
        add_component(f"door_mirror_{side}", sub(mir_src, np.concatenate(faces)), assembly=f"door_{side}",
                      label=f"{SIDE_WORD[s].capitalize()} door mirror", layer="body", system="body", explode=[s * 0.3, 0.1, 0.12], op_codes=("BDY-MIR",))

# ------------------------------------------------------------------ hood, boot, cabin
add_component("hood_panel", merge(take(("HoodPaint", "HoodCarbon1", "HoodGrille1"))), assembly="hood", label="Hood / bonnet",
              layer="body", system="body", explode=[0, 0.42, 0.08], op_codes=("BDY-HOD",))
add_component("hood_frame", merge(take(("HoodColoured",))), assembly="hood", label="Front fascia & hood frame", layer="body",
              system="body", explode=[0, 0.12, 0.3], op_codes=("BDY-BMP",))
add_component("boot_lid", merge(take(("TRUNK_C", "TRBASE", "TrunkInterior", "TR_CARBON"))), assembly="boot", label="Boot lid / hatch",
              layer="body", system="body", explode=[0, 0.38, -0.1], op_codes=("BDY-BOT",))
add_component("boot_glass", merge(take(("TrunkGlass",))), assembly="boot", label="Rear hatch glass", layer="glass", system="body",
              explode=[0, 0.6, -0.05], op_codes=("BDY-GLS",))
add_component("boot_spoiler", merge(take(("TrunkDuckTail", "TRUNK_CARBON", "TrunkLight"))), assembly="boot", label="Rear spoiler & brake light",
              layer="body", system="body", explode=[0, 0.3, -0.35], op_codes=("BDY-SPL",))
for who, s in (("driver", +1), ("passenger", -1)):
    pre = "Driver" if who == "driver" else "Passenger"
    add_component(f"seat_{who}", merge(take((f"{pre}SeatInterior",))), assembly="cabin", label=f"{pre} seat", layer="cabin",
                  system="cabin", explode=[s * 0.12, 0.42, 0.0], op_codes=("INT-SEA",))
    add_component(f"seat_belt_{who}", merge(take((f"{pre}SeatBelt",))), assembly="cabin", label=f"{pre} seat belt", layer="cabin",
                  system="cabin", explode=[s * 0.3, 0.2, 0.0], op_codes=("INT-BLT",))
add_component("steering_wheel", merge(take(("STEER",))), assembly="cabin", label="Steering wheel & column", layer="cabin", system="cabin",
              explode=[0, 0.12, -0.3], op_codes=("STR-WHL",))

# ------------------------------------------------------------------ lights: split the shared light mesh into four clusters
lt = world["LIGHT_LightD_0"]
used.add("LIGHT_LightD_0")
lp = split_pieces(lt)
red = world["GLASSS_GlassRed.002_0"]
used.add("GLASSS_GlassRed.002_0")
for key, (zsign, s) in {"headlight_L": (+1, +1), "headlight_R": (+1, -1), "taillight_L": (-1, +1), "taillight_R": (-1, -1)}.items():
    faces = [f for f in lp if np.sign(sub(lt, f).centroid[2]) == zsign and np.sign(sub(lt, f).centroid[0]) == s]
    parts = [sub(lt, np.concatenate(faces))] if faces else []
    if zsign < 0:
        rf = [f for f in split_pieces(red) if np.sign(sub(red, f).centroid[0]) == s]
        if rf:
            parts.append(sub(red, np.concatenate(rf)))
    if parts:
        word = "headlight" if zsign > 0 else "tail light"
        add_component(key, trimesh.util.concatenate(parts), assembly="lighting", label=f"{SIDE_WORD[s].capitalize()} {word}", layer="light",
                      system="electrical", explode=[s * 0.18, 0.12, zsign * 0.3], op_codes=("ELE-LMP",))

# ------------------------------------------------------------------ static context layers (never explode)
LAYERS = [
    ("body_outer", ("CAR_PAINT", "TOYOTA", "TOYOTAm", "BLACKBODY", "CARBON_Carbon1", "LICENSE", "LicensePlate", "ManufacturerPlate", "GRILLE7")),
    ("body_structure", ("CHASSIS", "CARBON_2", "CARBONENG", "GRILLE_", "GRILLE6", "GRILLE9")),
    ("glass", ("GLASSS_GlassMtl", "GLASS_INSIDE")),
    ("cabin", ("INTERIOR", "SHIFTER", "HandBrake")),
]
for layer, pre in LAYERS:
    names = [n for n in world if n.startswith(pre) and n not in used]
    used.update(names)
    if names:
        meshes[f"L__{layer}"] = merge(names)
left = sorted(set(world) - used)
if left:
    meshes["L__misc"] = merge(left)

# ------------------------------------------------------------------ export
out = trimesh.Scene()
for name, m in meshes.items():
    out.add_geometry(m, node_name=name, geom_name=name)
glb = out.export(file_type="glb")
open("supra_a80_v1.raw.glb", "wb").write(glb)

assemblies = {}
for comp in components:
    a = assemblies.setdefault(comp["assembly_id"], {"assembly_id": comp["assembly_id"], "system": comp["system"], "components": []})
    a["components"].append(comp["component_id"])
for a in assemblies.values():
    boxes = np.array([c["bbox"] for c in components if c["assembly_id"] == a["assembly_id"]])
    lo, hi = boxes[:, 0].min(0), boxes[:, 1].max(0)
    a["anchor"] = np.round((lo + hi) / 2, 4).tolist()
    a["label"] = {"engine_bay": "Engine bay", "hood": "Hood", "boot": "Boot / hatch", "cabin": "Cabin", "lighting": "Lighting"}.get(
        a["assembly_id"], a["assembly_id"].replace("corner_", "").replace("door_", "") + (" wheel & brake corner" if a["assembly_id"].startswith("corner") else " door"))
    if a["assembly_id"].startswith("corner_"):
        a["label"] = CORNER_WORD[a["assembly_id"][-2:]] + " wheel & brake corner"
    if a["assembly_id"].startswith("door_"):
        a["label"] = ("Left" if a["assembly_id"].endswith("L") else "Right") + " door"

CAMERAS = {
    "engine_bay": [1.7, 1.9, 2.3], "hood": [1.9, 1.6, 2.6], "boot": [1.9, 1.5, -2.6], "cabin": [1.6, 1.9, 1.0], "lighting": [1.9, 1.0, 3.0],
    "door_L": [3.0, 1.1, 1.2], "door_R": [-3.0, 1.1, 1.2],
}
for a in assemblies.values():
    aid = a["assembly_id"]
    if aid.startswith("corner_"):
        s_ = CORNERS[aid[-2:]]
        a["camera_offset"] = [s_ * 0.95, 0.6, -1.75]  # rear-outside, looking across the explode axis so parts spread on screen
    else:
        a["camera_offset"] = CAMERAS.get(aid, [2.0, 1.5, 2.0])
ids = [c["component_id"] for c in components]
assert len(ids) == len(set(ids)), "duplicate component ids"
manifest = {
    "asset_id": ASSET_ID, "asset_version": ASSET_VERSION, "mapping_version": MAPPING_VERSION,
    "vehicle": {"make": "Toyota", "model": "Supra", "variant": "A80 (MK4)", "drive_side": "LHD"},
    "coordinate_system": {"up": "+Y", "front": "+Z", "vehicle_left": "+X", "units": "m"},
    "license": {"name": "CC-BY-NC-4.0", "author": "temich (https://sketchfab.com/temich_)",
                "source": "https://sketchfab.com/3d-models/toyota-supra-mk4-a80-61d402d6de904374bfe5a98907c85b1d",
                "modifications": "split into semantic components, engine-bay grouping, authored brake pads, materials removed"},
    "notes": "Visual operational aid, not an OEM engineering twin. Engine-bay groups are visual groupings reviewed in renders.",
    "layers": sorted({n.split("__", 1)[1] for n in meshes if n.startswith("L__")}),
    "assemblies": list(assemblies.values()),
    "components": components,
}
open("supra_a80_v1.manifest.json", "w").write(json.dumps(manifest, indent=1))
print("components", len(components), "assemblies", len(assemblies), "layers", manifest["layers"])
print("triangles", sum(len(m.faces) for m in meshes.values()), "raw bytes", len(glb), "unassigned->misc", left)
