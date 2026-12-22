"""Renders a cinema room from the seated eye with a cyan quad where the app puts the main panel.

blender -b -P android-xr/placement-check.py -- --room <glb> --anchors <json> --out <prefix>
    [--mode apple|app] [--panel-pose <json>] [--props <props glb>] [--chirpy] [--panel-size WxH]

Writes <prefix>-seat.png (the seated eye, ~100 deg wide, looking down -Z) and <prefix>-overview.png
(behind and above the seat, walls culled from behind). --mode apple lays the quad on the screen
anchor as CinemaAnchors.pose does; app mirrors screenPanelPose in MainPanelOnScreen.kt; a
--panel-pose json {position, rotation [x,y,z,w], width, height} in room coords overrides both.
Yellow dots and outlines are the anchors' boards, the white dot is the room origin. --props loads
the room's <room>_props.glb at the room origin, as CinemaRoomProps.kt does, and lists where each prop
is and the room part nearest it. --chirpy adds a magenta box where chirpyPerch (ChirpyClips.kt) stands
Chirpy beside the panel, scaled as the panel is from its own --panel-size (meters, default 1.2x0.75),
and reports which of its points the room hides. Blender's glTF
importer can't read KTX2: decode a packed room first (glb-png.py).
"""
import argparse
import json
import math
import sys

import bpy
from mathutils import Matrix, Quaternion, Vector

p = argparse.ArgumentParser()
p.add_argument("--room", required=True)
p.add_argument("--anchors", required=True)
p.add_argument("--out", required=True)
p.add_argument("--mode", choices=["apple", "app"], default="apple")
p.add_argument("--panel-pose")
p.add_argument("--props")
p.add_argument("--chirpy", action="store_true")
p.add_argument("--panel-size", default="1.2x0.75")
p.add_argument("--width", type=int, default=1280)
p.add_argument("--height", type=int, default=720)
a = p.parse_args(sys.argv[sys.argv.index("--") + 1:])

# CinemaAnchors.BOARD_CLEARANCE and MainPanelOnScreen.SCREEN_WALL_GAP.
BOARD_CLEARANCE = 0.01
SCREEN_WALL_GAP = 0.3
# ChirpyClips.kt's CHIRPY_CLEARANCE_M and CHIRPY_FORWARD_M, and chirpy_companion.glb's bounds.
CHIRPY_CLEARANCE = 0.12
CHIRPY_FORWARD = 0.05
CHIRPY_SIZE = (0.108, 0.15)


def gl(v):
    """A glTF room-frame vector (+Y up, -Z forward) in Blender's frame (+Z up), as the importer maps it."""
    return Vector((v[0], -v[2], v[1]))


def unit(v):
    v = Vector(v)
    return v / v.length


anchors = json.load(open(a.anchors))
eye_h = anchors["eyeHeight"]
eye = Vector((0.0, eye_h, 0.0))
boards = {}
for key, b in anchors["boards"].items():
    right, normal = unit(b["right"]), unit(b["normal"])
    up = unit(normal.cross(right))
    boards[key] = dict(center=Vector(b["center"]), normal=normal, right=up.cross(normal), up=up,
                       width=b["size"][0], height=b["size"][1])


def panel():
    """The quad's center, basis (right, up, front) and size, all in glTF room coords."""
    if a.panel_pose:
        pose = json.load(open(a.panel_pose))
        x, y, z, w = pose["rotation"]
        m = Quaternion((w, x, y, z)).to_matrix()
        return Vector(pose["position"]), m.col[0], m.col[1], m.col[2], pose["width"], pose["height"], "pose"
    s = boards["screen"]
    if a.mode == "apple":
        # CinemaAnchors.pose(Screen, Seated): anchor + normal * clearance, raised by eyeHeight.
        c = s["center"] + s["normal"] * BOARD_CLEARANCE + eye
        return c, s["right"], s["up"], s["normal"], s["width"], s["height"], "apple"
    # screenPanelPose: slid toward the eye along its ray, scaled with it, SCREEN_WALL_GAP off the wall.
    wall = s["center"] + eye
    depth = (eye - wall).dot(s["normal"])
    k = (depth - SCREEN_WALL_GAP) / depth if depth > SCREEN_WALL_GAP else 1.0
    return eye + (wall - eye) * k, s["right"], s["up"], s["normal"], s["width"] * k, s["height"] * k, "app"


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.import_scene.gltf(filepath=a.room)
room_objects = list(scene.objects)
if a.props:
    bpy.ops.import_scene.gltf(filepath=a.props)
    prop_objects = [o for o in scene.objects if o not in room_objects and o.type == "MESH"]

    def box(o):
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        return Vector(min(q[i] for q in pts) for i in range(3)), Vector(max(q[i] for q in pts) for i in range(3))

    def gap(x, y):
        return Vector(max(0, y[0][i] - x[1][i], x[0][i] - y[1][i]) for i in range(3)).length

    room_boxes = [(o, box(o)) for o in room_objects if o.type == "MESH"]
    for o in sorted(prop_objects, key=lambda o: o.name):
        b = box(o)
        near = min(room_boxes, key=lambda r: gap(b, r[1]))
        print(f"PROPS {o.name} at {[round(v, 3) for v in (b[0] + b[1]) / 2]} (Blender frame), nearest room part "
              f"{near[0].name} {gap(b, near[1]):.3f} m")
for mat in bpy.data.materials:
    mat.use_backface_culling = True  # lets the overview see in through the back wall

world = bpy.data.worlds.new("Black")
world.color = (0.02, 0.02, 0.02)
scene.world = world


def emissive(name, rgba, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = rgba
    em.inputs["Strength"].default_value = 1.0
    if alpha < 1.0:
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        mix.inputs["Fac"].default_value = alpha
        nt.links.new(tr.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs["Surface"])
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "BLENDED"
        else:
            m.blend_method = "BLEND"
    else:
        nt.links.new(em.outputs[0], out.inputs["Surface"])
    return m


CYAN = (0.0, 1.0, 1.0, 1.0)
YELLOW = (1.0, 0.85, 0.0, 1.0)
WHITE = (1.0, 1.0, 1.0, 1.0)
cyan_fill = emissive("PanelFill", CYAN, 0.45)
cyan_edge = emissive("PanelEdge", CYAN)
yellow = emissive("Marker", YELLOW)
white = emissive("Origin", WHITE)


def rect(name, center, right, up, front, w, h, mat, edge=None, thickness=0.01):
    """A w x h quad at a glTF-frame center facing +front, optionally with a solid outline."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-w / 2, -h / 2, 0), (w / 2, -h / 2, 0), (w / 2, h / 2, 0), (-w / 2, h / 2, 0)], [], [(0, 1, 2, 3)])
    basis = Matrix((gl(right), gl(up), gl(front))).transposed().to_4x4()
    basis.translation = gl(center)
    objs = []
    if mat is not None:
        o = bpy.data.objects.new(name, mesh)
        o.matrix_world = basis
        o.data.materials.append(mat)
        scene.collection.objects.link(o)
        objs.append(o)
    if edge is not None:
        o = bpy.data.objects.new(name + "Edge", mesh.copy())
        o.matrix_world = basis
        o.data.materials.clear()  # the copy brings the fill's
        o.data.materials.append(edge)
        wf = o.modifiers.new("wire", "WIREFRAME")
        wf.thickness = thickness
        wf.use_replace = True
        scene.collection.objects.link(o)
        objs.append(o)
    return objs


def dot(name, at, mat, r=0.035):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=gl(at), segments=16, ring_count=8)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    return o


labels = []


def label(text, at, mat, size=0.09):
    cu = bpy.data.curves.new(text, "FONT")
    cu.body = text
    cu.size = size
    cu.align_x = "CENTER"
    o = bpy.data.objects.new("Label." + text, cu)
    o.location = gl(at) + Vector((0, 0, 0.06))
    o.data.materials.append(mat)
    scene.collection.objects.link(o)
    labels.append(o)


center, right, up, front, w, h, how = panel()
# Which of the quad's center, corners and edge midpoints the room hides from the eye (behind a wall
# or glass), cast before any marker exists.
depsgraph = bpy.context.evaluated_depsgraph_get()
hidden = []
for i in (-1, 0, 1):
    for j in (-1, 0, 1):
        at = gl(center + right * (i * w / 2) + up * (j * h / 2))
        ray = at - gl(eye)
        hit, where, _n, _f, obj, _m = scene.ray_cast(depsgraph, gl(eye), ray.normalized(), distance=ray.length - 0.005)
        if hit:
            hidden.append(f"({i},{j}) by {obj.name} {ray.length - (where - gl(eye)).length:.3f} m short")
print(f"PLACEMENT {how} hidden: {'; '.join(hidden) if hidden else 'none of 9 points'}")


def chirpy():
    """Chirpy's feet center, basis and size in room coords: chirpyPerch in the panel's space, scaled by its fit."""
    pw, ph = (float(v) for v in a.panel_size.split("x"))
    fit = min(w / pw, h / ph)
    feet = center + right * -(pw / 2 + CHIRPY_CLEARANCE) * fit + up * (-ph / 2) * fit + front * CHIRPY_FORWARD * fit
    return feet, CHIRPY_SIZE[0] * fit, CHIRPY_SIZE[1] * fit


if a.chirpy:
    feet, cw, ch = chirpy()
    chirpy_hidden = []
    for i in (-1, 0, 1):
        for j in (0, 1, 2):
            at = gl(feet + right * (i * cw / 2) + up * (j * ch / 2))
            ray = at - gl(eye)
            hit, where, _n, _f, obj, _m = scene.ray_cast(depsgraph, gl(eye), ray.normalized(), distance=ray.length - 0.005)
            if hit:
                chirpy_hidden.append(f"({i},{j}) by {obj.name} {ray.length - (where - gl(eye)).length:.3f} m short")
    print(f"PLACEMENT chirpy hidden: {'; '.join(chirpy_hidden) if chirpy_hidden else 'none of 9 points'}")
    print(f"PLACEMENT chirpy feet={[round(v, 4) for v in feet]} size={cw:.3f}x{ch:.3f}")
rect("Panel", center, right, up, front, w, h, cyan_fill, cyan_edge, 0.015)
if a.chirpy:
    magenta = emissive("Chirpy", (1.0, 0.0, 1.0, 1.0))
    rect("Chirpy", feet + up * (ch / 2), right, up, front, cw, ch, magenta)
print(f"PLACEMENT {how} center={[round(v, 4) for v in center]} normal={[round(v, 4) for v in front]} "
      f"size={w:.4f}x{h:.4f} distance_from_eye={(center - eye).length:.3f}")

origin = Vector((0, 0, 0))
dot("Origin", origin, white, 0.05)
label("origin", origin, white)
for key, b in boards.items():
    at = b["center"] + eye
    rect("Board." + key, at, b["right"], b["up"], b["normal"], b["width"], b["height"], None, yellow, 0.008)
    dot("Anchor." + key, at, yellow)
    label(key, at, yellow)
    print(f"ANCHOR {key} center={[round(v, 4) for v in at]} normal={[round(v, 4) for v in b['normal']]} "
          f"size={b['width']}x{b['height']}")


def camera(name, location, look_at, hfov):
    data = bpy.data.cameras.new(name)
    data.sensor_fit = "HORIZONTAL"
    data.angle = math.radians(hfov)
    data.clip_start = 0.02
    data.clip_end = 2000.0
    cam = bpy.data.objects.new(name, data)
    cam.location = location
    d = look_at - location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam)
    return cam


seat_eye = gl(eye)
seat = camera("Seat", seat_eye, seat_eye + Vector((0, 1, 0)), 100)
screen_at = gl(boards["screen"]["center"] + eye) if "screen" in boards else seat_eye + Vector((0, 2.5, 0))
# Overview: back from the seat and up, short of whatever the rays from the eye hit first.
depsgraph = bpy.context.evaluated_depsgraph_get()


def free(origin, direction, limit):
    hit, at, *_ = scene.ray_cast(depsgraph, origin, direction.normalized(), distance=limit)
    return (at - origin).length if hit else limit


back = 0.85 * free(seat_eye, Vector((0, -1, 0.35)), 3.0)
overview_at = seat_eye + Vector((0, -1, 0.35)).normalized() * back
overview = camera("Overview", overview_at, screen_at, 120)
print(f"PLACEMENT overview camera {[round(v, 2) for v in overview_at]} (Blender frame)")

try:
    scene.render.engine = "BLENDER_EEVEE"
except TypeError:
    scene.render.engine = "BLENDER_EEVEE_NEXT"
scene.view_settings.view_transform = "Standard"
scene.render.resolution_x = a.width
scene.render.resolution_y = a.height
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.use_stamp = True
for flag in ("date", "time", "render_time", "frame", "frame_range", "memory", "hostname", "camera",
             "lens", "scene", "marker", "filename", "sequencer_strip", "marker"):
    setattr(scene.render, "use_stamp_" + flag, False)
scene.render.use_stamp_note = True
room_name = a.room.rsplit("/", 1)[-1].removesuffix(".glb")

for cam, suffix in ((seat, "seat"), (overview, "overview")):
    scene.camera = cam
    for o in labels:
        o.rotation_euler = (cam.location - o.location).to_track_quat("Z", "Y").to_euler()
    scene.render.stamp_note_text = f"{room_name}  {how}  {suffix}  panel {w:.2f}x{h:.2f} m"
    scene.render.filepath = f"{a.out}-{suffix}.png"
    bpy.ops.render.render(write_still=True)
    print("PLACEMENT render", scene.render.filepath)
