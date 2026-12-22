"""Rewrites a packed cinema room's KTX2 (KHR_texture_basisu) textures as PNG, so Blender can import it.

python3 android-xr/glb_png.py <in.glb> <out.glb>    (needs `ktx` from KTX-Software)

Geometry, nodes and Draco stay as they are; only the images change.
"""
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

src, dst = sys.argv[1], sys.argv[2]
data = Path(src).read_bytes()
jlen = struct.unpack("<I", data[12:16])[0]
g = json.loads(data[20:20 + jlen])
off = 20 + jlen
blen = struct.unpack("<I", data[off:off + 4])[0]
binary = data[off + 8:off + 8 + blen]

chunks, views = [], []


def append(blob):
    pos = sum(len(c) for c in chunks)
    chunks.append(blob + b"\0" * (-len(blob) % 4))
    return pos


# Re-lay the buffer: every view keeps its bytes except KTX2 images, which become PNG.
ktx_views = {img["bufferView"]: i for i, img in enumerate(g.get("images", [])) if img.get("mimeType") == "image/ktx2"}
with tempfile.TemporaryDirectory() as tmp:
    for vi, v in enumerate(g["bufferViews"]):
        blob = binary[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
        if vi in ktx_views:
            k, png = Path(tmp, f"{vi}.ktx2"), Path(tmp, f"{vi}.png")
            k.write_bytes(blob)
            subprocess.run(["ktx", "extract", "--transcode", "rgba8", str(k), str(png)], check=True)
            blob = png.read_bytes()
            g["images"][ktx_views[vi]]["mimeType"] = "image/png"
        v["byteOffset"] = append(blob)
        v["byteLength"] = len(blob)
        v.pop("byteStride", None) if vi in ktx_views else None

for t in g.get("textures", []):
    ext = t.get("extensions", {}).pop("KHR_texture_basisu", None)
    if ext is not None:
        t["source"] = ext["source"]
    if not t.get("extensions"):
        t.pop("extensions", None)
for key in ("extensionsUsed", "extensionsRequired"):
    if key in g:
        g[key] = [e for e in g[key] if e != "KHR_texture_basisu"]
        if not g[key]:
            del g[key]

body = b"".join(chunks)
g["buffers"][0]["byteLength"] = len(body)
js = json.dumps(g, separators=(",", ":")).encode()
js += b" " * (-len(js) % 4)
out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(body))
out += struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(body), 0x004E4942) + body
Path(dst).write_bytes(out)
print("decoded", len(ktx_views), "KTX2 images ->", dst)
