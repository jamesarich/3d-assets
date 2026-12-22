"""Moves a cinema room so a new seat becomes its origin, and its board anchors with it.

Google's environment guidance keeps geometry 1 m from the user and nothing above 0.9 m within 1.5 m.
Some of the scenes' seats sit closer than that, so the room shifts under a nearby seat that clears it.

    blender -b <room>.blend -P android-xr/reseat.py -- <x> <y> <anchors.json>

x and y are Blender meters from the scene's seat (y forward, toward the screen). The .blend is saved in
place; the anchors (meters from the seat: x right, y up, z back) are rewritten in place. The screen
stays on its wall but shrinks about the eye so it fills the same angle as from the scene's seat: a
screen sized for that farther seat overfills the view, and in the fire lookout ran down behind
the sill.
"""

import json
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
dx, dy, anchors = float(args[0]), float(args[1]), args[2]

for o in bpy.context.scene.objects:
    # The seat's camera stays at the origin: the room's light is captured from it.
    if o.parent is None and o != bpy.context.scene.camera:
        o.location -= Vector((dx, dy, 0))
bpy.ops.wm.save_mainfile()

with open(anchors) as f:
    data = json.load(f)
for key, board in data["boards"].items():
    center = board["center"]
    if key == "screen":
        # A wall facing the seat (+Z normal): the eye's forward distance to it shrinks by dy.
        k = (-center[2] - dy) / -center[2]
        center[0] = round((center[0] - dx) * k, 4)
        center[1] = round(center[1] * k, 4)
        board["size"] = [round(s * k, 4) for s in board["size"]]
    else:
        center[0] = round(center[0] - dx, 4)
    center[2] = round(center[2] + dy, 4)
with open(anchors, "w") as f:
    json.dump(data, f, indent=2, sort_keys=True)
    f.write("\n")
print("XR reseated", dx, dy, flush=True)
