"""The star-only sky the space cupola's dome carries, so the live globe the app turns (CinemaEarth.kt)
is the only Earth in view: the Apple app's starTexture (CinemaEarth.swift), 2400 stars spread evenly over the
sphere on its seed, as an equirectangular PNG.

  blender -b --factory-startup --python-exit-code 1 -P android-xr/stars.py -- <out.png> [width]
"""
import math
import sys

import bpy
import numpy as np

args = sys.argv[sys.argv.index("--") + 1 :]
out = args[0]
width = int(args[1]) if len(args) > 1 else 4096
height = width // 2
MASK = (1 << 64) - 1
seed = 0x9E3779B97F4A7C15


def nxt():
    global seed
    seed = (seed * 6364136223846793005 + 1442695040888963407) & MASK
    return (seed >> 11) / float(1 << 53)


px = np.zeros((height, width, 4), dtype=np.float32)
px[:, :, 3] = 1.0
for _ in range(2400):
    x = int(nxt() * width)
    y = int(math.acos(1 - 2 * nxt()) / math.pi * (height - 1))
    level = int(60 + nxt() ** 3 * 195)
    # Blender's rows run up from the bottom.
    px[height - 1 - y, x, :3] = (level / 255, level / 255, min(level + 12, 255) / 255)
img = bpy.data.images.new("Stars", width, height)
img.pixels.foreach_set(px.ravel())
img.filepath_raw = out
img.file_format = "PNG"
img.save()
print("XR stars", width, "x", height, flush=True)
