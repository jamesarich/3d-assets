"""Authors a cinema room's looping props and exports them alone as <room>_props.glb.

blender -b <work>/<room>.blend --python-exit-code 1 -P android-xr/props.py -- <out_props.glb>

The props are small unlit low-poly meshes in a "Props" collection, placed from the room's own
objects, so the glb shares the room's frame and loads at the room origin. Motion is keyframed
transforms only (no drivers, shaders or KHR_animation_pointer); each NLA track becomes one glTF
animation that loops on its own, its last key equal to its first.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Matrix, Vector

out = sys.argv[sys.argv.index("--") + 1]
room = os.path.basename(bpy.data.filepath).split(".")[0]
scene = bpy.context.scene
FPS = 24
scene.render.fps = FPS
rng = random.Random(7)

props = bpy.data.collections.new("Props")
scene.collection.children.link(props)
mats = {}


def unlit(rgb, alpha=1.0):
    """Emission-only material: the exporter writes it as black base color plus emissive."""
    key = (rgb, alpha)
    if key in mats:
        return mats[key]
    mat = bpy.data.materials.new(f"Prop{len(mats)}")
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0, 0, 0, 1)
    bsdf.inputs["Emission Color"].default_value = (*rgb, 1)
    bsdf.inputs["Emission Strength"].default_value = 1.0
    if alpha < 1:
        bsdf.inputs["Alpha"].default_value = alpha
        mat.surface_render_method = "BLENDED"
    mats[key] = mat
    return mat


def bounds(*stems):
    objs = [o for o in scene.objects if o.name.split(".")[0] in stems]
    if not objs:
        raise SystemExit(f"props: {room} has none of {stems}")
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    lo = Vector(min(p[i] for p in pts) for i in range(3))
    hi = Vector(max(p[i] for p in pts) for i in range(3))
    return lo, hi, (lo + hi) / 2


def add(name, mesh_op, location, mat, **kw):
    mesh_op(location=(0, 0, 0), **kw)
    o = bpy.context.active_object
    o.name = name
    for c in o.users_collection:
        c.objects.unlink(o)
    props.objects.link(o)
    o.location = location
    o.data.materials.append(mat)
    return o


def cone(name, at, r, h, mat, verts=6):
    o = add(name, bpy.ops.mesh.primitive_cone_add, at, mat, vertices=verts, radius1=r, radius2=0, depth=h)
    # Pivot at the base, so a scale flicker grows from what burns.
    o.data.transform(Matrix.Translation((0, 0, h / 2)))
    return o


def cube(name, at, size, mat):
    return add(name, bpy.ops.mesh.primitive_cube_add, at, mat, size=size)


def keys(obj, track, channels):
    """channels: {path: (frames, interpolation)}, frames [(seconds, value)] whose first and last
    values match, so the loop is seamless. One action per object, pushed to an NLA track: the
    exporter merges same-named tracks across objects into one animation."""
    obj.animation_data_create()
    for path, (frames, _) in channels.items():
        for t, v in frames:
            setattr(obj, path, v)
            obj.keyframe_insert(path, frame=round(t * FPS))
    action = obj.animation_data.action
    action.name = f"{track}_{obj.name}"
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = channels[fc.data_path][1]
    t = obj.animation_data.nla_tracks.new()
    t.name = track
    t.strips.new(track, 0, action)
    obj.animation_data.action = None


def flicker(obj, track, period, steps, lo=0.7, hi=1.15):
    """Scale jitter around 1 that returns to its start at the period."""
    vals = [Vector((rng.uniform(0.85, 1.1),) * 2 + (rng.uniform(lo, hi),)) for _ in range(steps)]
    frames = [(period * i / steps, vals[i]) for i in range(steps)] + [(period, vals[0])]
    keys(obj, track, {"scale": (frames, "LINEAR")})


def blink_frames(period, on, phase=0.0):
    """STEP visibility through scale: on for `on` of the period starting at `phase`."""
    a, b = phase * period, (phase + on) * period
    frames = sorted({(0.0, 0.0), (a, 1.0), (min(b, period), 0.0), (period, 0.0)})
    if b > period:
        frames = [(0.0, 1.0), (b - period, 0.0), (a, 1.0), (period, 1.0)]
    return [(t, Vector((v,) * 3)) for t, v in frames]


def blink(obj, track, period, on, phase=0.0):
    keys(obj, track, {"scale": (blink_frames(period, on, phase), "CONSTANT")})


def spin(obj, track, period, axis=2, turns=1):
    steps = 8 * turns
    frames = []
    for i in range(steps + 1):
        e = Vector(obj.rotation_euler)
        e[axis] = 2 * math.pi * turns * i / steps
        frames.append((period * i / steps, e))
    keys(obj, track, {"rotation_euler": (frames, "LINEAR")})


def sway(obj, track, period, amp, axis=0):
    frames = []
    for i in range(13):
        e = Vector(obj.rotation_euler)
        e[axis] += amp * math.sin(2 * math.pi * i / 12)
        frames.append((period * i / 12, e))
    keys(obj, track, {"rotation_euler": (frames, "LINEAR")})


FLAME = [unlit((1.0, 0.45, 0.05)), unlit((1.0, 0.75, 0.2))]
RED, GREEN, AMBER = unlit((1, 0.05, 0.02)), unlit((0.1, 1, 0.2)), unlit((1, 0.6, 0.05))


def flames(prefix, center, n, r, h, spread):
    for i in range(n):
        a = 2 * math.pi * i / n
        at = center + Vector((math.cos(a) * spread, math.sin(a) * spread, 0)) if n > 1 else center
        flicker(cone(f"{prefix}{i}", at, r * rng.uniform(0.8, 1.1), h * rng.uniform(0.7, 1.1), FLAME[i % 2]), "flicker", 2.0, 12)


def window_flames(prefix, lo, hi, n=3, depth=0.004):
    """A row of flat flames on a +Y-facing firebox window, inside its outline and just proud of it,
    so they read as the fire behind the glass rather than standing in the room."""
    w, h = hi.x - lo.x, hi.z - lo.z
    for i in range(n):
        at = Vector((lo.x + w * (i + 0.5) / n, hi.y + depth, lo.z))
        o = cone(f"{prefix}{i}", at, w / (2 * n) * rng.uniform(0.8, 1.0), h * 0.8 * rng.uniform(0.75, 1.0), FLAME[i % 2])
        o.data.transform(Matrix.Scale(0.2, 4, (0, 1, 0)))
        flicker(o, "flicker", 2.0, 12, 0.7, 1.0)


def leds(prefix, at, dx, colors, period, size=0.012):
    for i, mat in enumerate(colors):
        blink(cube(f"{prefix}{i}", at + Vector(dx) * i, size, mat), "blink", period, rng.uniform(0.2, 0.6), rng.random())


def build():
    if room == "fire_lookout":
        lo, hi, c = bounds("StoveWindow")
        window_flames("StoveFlame", lo, hi)
        lo, hi, c = bounds("LanternMantle")
        flicker(cone("LanternFlame", Vector((c.x, c.y, lo.z)), 0.012, 0.05, FLAME[1]), "flicker", 2.0, 12, 0.85, 1.1)
    elif room == "sar_tent":
        lo, hi, c = bounds("DoorRoll")
        # The roll's own door width (it overhangs 0.05 m each side), hung from under the roll outside
        # the canvas, so its sway never swings back through the wall either side of the doorway.
        w, h = hi.y - lo.y - 0.1, 0.25
        mesh = bpy.data.meshes.new("DoorFlap")
        mesh.from_pydata([(0, -w / 2, 0), (0, w / 2, 0), (0, w / 2, -h), (0, -w / 2, -h)], [], [(0, 1, 2, 3)])
        mesh.materials.append(unlit((0.55, 0.4, 0.22)))
        flap = bpy.data.objects.new("DoorFlap", mesh)
        props.objects.link(flap)
        flap.location = Vector((c.x, c.y, lo.z))
        sway(flap, "flap", 6.0, 0.08, axis=1)
        lo, hi, c = bounds("LampBulb")
        flicker(cone("LampFlame", Vector((c.x, c.y, lo.z + 0.01)), 0.012, 0.045, FLAME[1]), "flicker", 2.0, 12, 0.85, 1.1)
        lo, hi, c = bounds("LEDs")
        leds("NodeLED", Vector((c.x - 0.01, c.y, c.z)), (0, 0.015, 0), [GREEN, RED], 1.5, 0.008)
    elif room == "lighthouse":
        lo, hi, c = bounds("LensRib", "BeltPrism", "CatadioptricPrism")
        hub = bpy.data.objects.new("BeamHub", None)
        props.objects.link(hub)
        hub.location = Vector((c.x, c.y, (lo.z + hi.z) / 2))
        # Each beam starts 4.6 m out, past the far panes, so it sweeps outside the glass only.
        for i in range(2):
            b = add(f"Beam{i}", bpy.ops.mesh.primitive_cone_add, Vector(), unlit((1, 0.95, 0.75), 0.18), vertices=8, radius1=0.3, radius2=1.2, depth=8.0, end_fill_type="NOTHING")
            b.data.transform(Matrix.Rotation(math.pi * i, 4, "Z") @ Matrix.Rotation(math.pi / 2, 4, "Y") @ Matrix.Translation((0, 0, 4.6 + 4.0)))
            b.location = hub.location
            b.parent = hub
            b.matrix_parent_inverse = Matrix.Translation(-hub.location)
        spin(hub, "beam", 30.0)
    elif room == "castle_tower":
        lo, hi, c = bounds("Coal")
        for i in range(8):
            e = cube(f"Ember{i}", Vector((c.x + rng.uniform(-0.12, 0.12), c.y + rng.uniform(-0.12, 0.12), hi.z)), 0.012, AMBER)
            start, p = e.location.copy(), 3.0
            top = start + Vector((rng.uniform(-0.1, 0.1), rng.uniform(-0.1, 0.1), rng.uniform(0.5, 0.9)))
            ph = rng.random()
            # Rise from the coals, vanish at the top and reappear below, offset per ember.
            cut = (1 - ph) * p
            path = [(0.0, start.lerp(top, ph)), (cut - 0.05, top), (cut, start), (p, start.lerp(top, ph))]
            keys(e, "embers", {"location": (path, "LINEAR"), "scale": (blink_frames(p, 0.95, (1 - ph + 0.02) % 1), "CONSTANT")})
    elif room == "ham_shack":
        lo, hi, c = bounds("Amplifier")
        leds("RigLED", Vector((hi.x + 0.002, lo.y + 0.06, hi.z - 0.04)), (0, 0.03, 0), [RED, GREEN, AMBER, GREEN], 1.5)
        lo, hi, c = bounds("LEDs")
        leds("NodeLED", Vector((c.x, c.y + 0.012, c.z)), (0, 0.015, 0), [GREEN, RED], 1.5, 0.008)
    elif room == "city_rooftop":
        lo, hi, c = bounds("Mast")
        blink(add("MastBeacon", bpy.ops.mesh.primitive_ico_sphere_add, Vector((c.x, c.y, hi.z + 0.03)), RED, subdivisions=1, radius=0.04), "beacon", 2.0, 0.25)
        lo, hi, c = bounds("TankFinial")
        blink(add("TankBeacon", bpy.ops.mesh.primitive_ico_sphere_add, Vector((c.x, c.y, hi.z + 0.04)), RED, subdivisions=1, radius=0.05), "beacon", 2.0, 0.25, 0.5)
    elif room == "space_cupola":
        lo, hi, c = bounds("DriftBag")
        pen = add("FloatingPen", bpy.ops.mesh.primitive_cylinder_add, Vector((c.x - 0.2, c.y + 0.5, c.z + 0.2)), unlit((0.2, 0.35, 0.8)), vertices=6, radius=0.006, depth=0.14)
        pen.rotation_euler = (0.6, 0.3, 0)
        spin(pen, "drift", 20.0, axis=1)
        lo, hi, c = bounds("RadioDisplay")
        leds("RadioLED", Vector((lo.x - 0.002, hi.y + 0.015, c.z)), (0, 0.015, 0), [GREEN, AMBER], 1.5, 0.008)
    elif room == "sky_deck":
        lo, hi, c = bounds("MastWhip")
        blink(add("WhipBeacon", bpy.ops.mesh.primitive_ico_sphere_add, Vector((c.x, c.y, hi.z + 0.03)), RED, subdivisions=1, radius=0.04), "beacon", 2.0, 0.25)
        cloud = unlit((0.95, 0.96, 1.0), 0.55)
        for i in range(4):
            y, z, p = 9 + 3 * i, rng.uniform(-3, 1), 90.0
            puff = add(f"Cloud{i}", bpy.ops.mesh.primitive_ico_sphere_add, Vector(), cloud, subdivisions=1, radius=1)
            puff.scale = (rng.uniform(2, 3.5), 1.2, 0.7)
            ph = i / 4
            # A slow pass left to right; it wraps at the period, hidden by the frame of the glass.
            x0 = -14 + 28 * ph
            fr = [(0.0, Vector((x0, y, z))), ((1 - ph) * p - 0.01, Vector((14, y, z))), ((1 - ph) * p, Vector((-14, y, z))), (p, Vector((x0, y, z)))]
            keys(puff, "drift", {"location": (fr if ph else fr[:2], "LINEAR")})
    else:
        raise SystemExit(f"props: no props for {room}")


room = room.split("-")[0] if room.startswith("castle_tower") else room
build()

objs = list(props.all_objects)
for o in scene.objects:
    o.select_set(o in objs)
scene.frame_start, scene.frame_end = 0, 90 * FPS
bpy.ops.export_scene.gltf(
    filepath=out,
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_cameras=False,
    export_lights=False,
    export_yup=True,
    export_animations=True,
    export_animation_mode="NLA_TRACKS",
    export_force_sampling=True,
    export_optimize_animation_size=True,
)
print("XR props", room, len(objs), "objects", os.path.getsize(out), "bytes", flush=True)
