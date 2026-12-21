"""Open a cinema room .blend, report what a glb export keeps, and export it.

blender -b <room>.blend --python-exit-code 1 -P android-xr/export.py -- <out.glb> [--props] [--anchors <room>_anchors.json] [--check-only]

A "Props" collection (props.py) is left out of the room; --props exports only it, with
its NLA tracks as glTF animations. --anchors writes the seat clearance check into that anchors file
as `clearance: {clear, inside}`, which the app reads to pull its panel in front of the seat;
--check-only stops after the report, without exporting.
"""
import json
import math
import os
import sys
from collections import Counter

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
out = args[0]
scene = bpy.context.scene
props = bpy.data.collections.get("Props")
prop_objects = set(props.all_objects) if props else set()
if "--props" in args:
    if not prop_objects:
        raise SystemExit("no Props collection")
    for o in scene.objects:
        o.select_set(o in prop_objects)
    bpy.ops.export_scene.gltf(
        filepath=out, export_format="GLB", use_selection=True, export_apply=True, export_cameras=False,
        export_lights=False, export_yup=True, export_animations=True, export_animation_mode="NLA_TRACKS",
        export_force_sampling=True,
    )
    print("XR props glb", out, os.path.getsize(out), "bytes")
    raise SystemExit(0)

# Node types glTF can carry from a Principled BSDF; anything else in a material
# is procedural and needs baking to survive.
GLTF_OK = {
    "BSDF_PRINCIPLED", "OUTPUT_MATERIAL", "TEX_IMAGE", "NORMAL_MAP", "MIX_RGB",
    "MIX", "SEPARATE_COLOR", "SEPARATE_RGB", "UVMAP", "TEX_COORD", "MAPPING",
    "EMISSION", "BSDF_TRANSPARENT", "VALUE", "RGB",
}

# Android XR's environment clearance, from the seat at the origin: nothing within
# 1 m, and nothing above 0.9 m within 1.5 m. Floor-level geometry is left out.
NEAR_M, BAND_M, BAND_TOP_M, FLOOR_M = 1.0, 1.5, 0.9, 0.05

meshes = [o for o in scene.objects if o.type == "MESH" and o not in prop_objects]
deps = bpy.context.evaluated_depsgraph_get()
verts = tris = 0
clearance = Counter()
for o in meshes:
    m = o.evaluated_get(deps).to_mesh()
    m.calc_loop_triangles()
    verts += len(m.vertices)
    tris += len(m.loop_triangles)
    world = o.matrix_world
    for v in m.vertices:
        p = world @ v.co
        r = math.hypot(p.x, p.y)
        if p.z > FLOOR_M and (r < NEAR_M or (r < BAND_M and p.z > BAND_TOP_M)):
            clearance[o.name] += 1
    o.evaluated_get(deps).to_mesh_clear()

types = Counter(o.type for o in scene.objects)
procedural = {}
for mat in bpy.data.materials:
    if not mat.use_nodes or mat.users == 0:
        continue
    extra = sorted({n.type for n in mat.node_tree.nodes} - GLTF_OK)
    if extra:
        procedural[mat.name] = extra
no_uv = [o.name for o in meshes if not o.data.uv_layers]

print("XR objects", dict(types))
print("XR meshes", len(meshes), "verts", verts, "tris", tris)
print("XR materials", sum(1 for m in bpy.data.materials if m.users), "procedural", len(procedural))
for name, extra in sorted(procedural.items()):
    print("XR   proc", name, ",".join(extra))
print("XR meshes without UVs", len(no_uv), no_uv[:15])
for name, count in clearance.most_common(15):
    print("XR WARNING clearance", name, count, "verts inside the seat's 1 m / 1.5 m above 0.9 m bands")
if "--anchors" in args:
    anchors_path = args[args.index("--anchors") + 1]
    data = {}
    if os.path.exists(anchors_path):
        with open(anchors_path) as f:
            data = json.load(f)
    data["clearance"] = {"clear": not clearance, "inside": dict(clearance.most_common(15))}
    with open(anchors_path, "w") as f:
        json.dump(data, f, indent=2)
    print("XR clearance written", anchors_path, "clear" if not clearance else "blocked")
print("XR lights", [(o.name, o.data.type, round(o.data.energy, 1)) for o in scene.objects if o.type == "LIGHT"][:20])
if "--check-only" in args:
    sys.exit(0)

for o in scene.objects:
    o.select_set(o not in prop_objects)
bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_cameras=False,
    export_lights=False,
    export_yup=True,
)
print("XR glb", out, os.path.getsize(out), "bytes")
