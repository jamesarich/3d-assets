#!/usr/bin/env python3
# /// script
# requires-python = "==3.13.*"  # one Python everywhere, so every machine builds the same models
# dependencies = ["usd-core>=25.0", "trimesh>=4.0", "numpy", "pygltflib"]
# ///
"""Convert the flasher's device USDZ models to GLB.

Each USDZ is a set of triangulated meshes with a UsdPreviewSurface material.
The GLB keeps the mesh names, the PBR factors, each material's glow and opacity, Y up and meters, and carries the
layer metadata (copyright, dimensions, source image) in asset.extras. Prims
with their own translate and scale (the Face anchor and its parts) stay nodes
with that translation and scale, so apps can pose them; the rest are baked.

usage: usdz2glb.py <in.usdz>... --out <dir> [--static]
"""

import argparse
import json
import pathlib
import struct
import sys

import numpy as np
import pygltflib
import trimesh
from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade


def material_factors(prim):
    mat = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
    color, metallic, roughness, name = (0.8, 0.8, 0.8), 0.0, 0.5, "default"
    emissive, opacity = None, 1.0
    if mat:
        name = mat.GetPrim().GetName()
        shader = UsdShade.Shader(mat.GetPrim().GetChild("Surface"))
        inputs = {i.GetBaseName(): i.Get() for i in shader.GetInputs()}
        if inputs.get("diffuseColor") is not None:
            color = tuple(inputs["diffuseColor"])
        if inputs.get("metallic") is not None:
            metallic = float(inputs["metallic"])
        if inputs.get("roughness") is not None:
            roughness = float(inputs["roughness"])
        if inputs.get("emissiveColor") is not None:
            emissive = [float(c) for c in inputs["emissiveColor"]]
        if inputs.get("opacity") is not None:
            opacity = float(inputs["opacity"])
    return name, color, metallic, roughness, emissive, opacity


def pack(glb):
    """Rewrite the binary chunk with 16-bit indices wherever a mesh's vertices fit them."""
    data, blob = glb.binary_blob(), bytearray()
    indices = {p.indices for m in glb.meshes for p in m.primitives}
    # 65535 itself is reserved, so the last usable index is 65534.
    wide = {p.indices for m in glb.meshes for p in m.primitives
            if glb.accessors[p.attributes.POSITION].count > 65535}
    # By view, not accessor: trimesh points accessors with the same bytes at one view.
    for v, view in enumerate(glb.bufferViews):
        chunk = data[view.byteOffset:view.byteOffset + view.byteLength]
        users = [i for i, acc in enumerate(glb.accessors) if acc.bufferView == v]
        if users and all(i in indices and i not in wide
                         and glb.accessors[i].componentType == pygltflib.UNSIGNED_INT for i in users):
            chunk = np.frombuffer(chunk, dtype="<u4").astype("<u2").tobytes()
            for i in users:
                glb.accessors[i].componentType = pygltflib.UNSIGNED_SHORT
        blob += b"\0" * (-len(blob) % 4)
        view.byteOffset, view.byteLength = len(blob), len(chunk)
        blob += chunk
    blob += b"\0" * (-len(blob) % 4)
    glb.buffers[0].byteLength = len(blob)
    glb.set_binary_blob(bytes(blob))


def convert(src: pathlib.Path, dst: pathlib.Path, static=False):
    """static bakes every transform, leaves out the parts hidden at scale 0 and joins what shares a
    material, for an app that shows a poseable model without posing it."""
    stage = Usd.Stage.Open(str(src))
    assert UsdGeom.GetStageUpAxis(stage) == "Y", src
    assert UsdGeom.GetStageMetersPerUnit(stage) == 1.0, src
    scene = trimesh.Scene()
    trs = {}  # node name -> (translation, scale) for prims that keep their own transform
    posed = set()  # their paths: a parent is found by path, since a name can repeat
    joined = {}  # static only: mesh name -> what goes in it
    baked = set()  # paths of prims with a rotate or matrix: they and all under them are baked

    def ancestors(prim):
        p = prim.GetParent()
        while p and p.GetPath() != Sdf.Path.absoluteRootPath:
            yield p
            p = p.GetParent()

    def posed_parent(prim):
        return next((p.GetName() for p in ancestors(prim) if p.GetPath() in posed), None)

    def own_trs(prim):
        """The prim's own translate and scale, or None when it is baked into its world matrix:
        it has no transform, one other than translate and scale, or sits under such a prim."""
        if static or any(p.GetPath() in baked for p in ancestors(prim)):
            return None
        ops = {op.GetOpType(): op.Get() for op in UsdGeom.Xformable(prim).GetOrderedXformOps()}
        if not ops:
            return None
        if not set(ops) <= {UsdGeom.XformOp.TypeTranslate, UsdGeom.XformOp.TypeScale}:
            baked.add(prim.GetPath())
            return None
        t = [float(c) for c in ops.get(UsdGeom.XformOp.TypeTranslate, (0, 0, 0))]
        sc = [float(c) for c in ops.get(UsdGeom.XformOp.TypeScale, (1, 1, 1))]
        return t, sc

    def matrix(t, sc):
        m = np.diag([*sc, 1.0])
        m[:3, 3] = t
        return m

    for prim in stage.Traverse():
        own = own_trs(prim) if prim.IsA(UsdGeom.Xformable) else None
        if own and not prim.IsA(UsdGeom.Mesh):
            # the parent first: this prim's own name may be its parent's
            parent = posed_parent(prim)
            trs[prim.GetName()] = own
            posed.add(prim.GetPath())
            scene.graph.update(frame_from=parent or scene.graph.base_frame,
                               frame_to=prim.GetName(), matrix=matrix(*own))
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        counts = np.array(mesh.GetFaceVertexCountsAttr().Get())
        assert (counts == 3).all(), f"{src}: {prim.GetPath()} is not triangulated"
        faces = np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
        points = np.array(mesh.GetPointsAttr().Get(), dtype=np.float64)
        xf = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(Usd.TimeCode.Default())
        m = np.array(xf, dtype=np.float64).T  # USD is row-vector; trimesh wants column-vector
        if static and abs(np.linalg.det(m)) < 1e-12:
            continue
        if mesh.GetOrientationAttr().Get() == "leftHanded":
            faces = faces[:, ::-1]
        name, color, metallic, roughness, emissive, opacity = material_factors(prim)
        normals = mesh.GetNormalsAttr().Get()
        assert normals is not None and mesh.GetNormalsInterpolation() == "vertex", src
        tm = trimesh.Trimesh(
            vertices=points, faces=faces, vertex_normals=np.array(normals, dtype=np.float64), process=False
        )
        if not own:
            tm.apply_transform(m)
        tm.visual = trimesh.visual.TextureVisuals(
            material=trimesh.visual.material.PBRMaterial(
                name=name,
                baseColorFactor=[*color, opacity],
                alphaMode="BLEND" if opacity < 0.9 else None,  # nearly solid: no sorting
                metallicFactor=metallic,
                roughnessFactor=roughness,
                emissiveFactor=emissive,
            )
        )
        if static:
            own_name = prim.GetName() in ("Screen", "Display")  # apps look these up
            joined.setdefault(prim.GetName() if own_name else f"Part_{name}", []).append(tm)
        elif own:
            parent = posed_parent(prim)
            trs[prim.GetName()] = own
            posed.add(prim.GetPath())
            scene.add_geometry(tm, node_name=prim.GetName(), geom_name=prim.GetName(),
                               parent_node_name=parent, transform=matrix(*own))
        else:
            scene.add_geometry(tm, node_name=prim.GetName(), geom_name=prim.GetName())

    for name, meshes in joined.items():
        tm = trimesh.Trimesh(
            vertices=np.vstack([m.vertices for m in meshes]),
            faces=np.vstack([m.faces + k for m, k in zip(meshes, np.cumsum([0] + [len(m.vertices) for m in meshes]))]),
            vertex_normals=np.vstack([m.vertex_normals for m in meshes]), process=False,
        )
        tm.visual = trimesh.visual.TextureVisuals(material=meshes[0].visual.material)
        scene.add_geometry(tm, node_name=name, geom_name=name)

    layer = dict(stage.GetRootLayer().customLayerData)
    glb = pygltflib.GLTF2.load_from_bytes(scene.export(file_type="glb", include_normals=True))
    for mesh_ in glb.meshes:
        for prim_ in mesh_.primitives:
            assert prim_.attributes.NORMAL is not None, f"{src}: {mesh_.name} lost its normals"
            for acc in (prim_.attributes.POSITION, prim_.attributes.NORMAL):
                glb.bufferViews[glb.accessors[acc].bufferView].target = pygltflib.ARRAY_BUFFER
            glb.bufferViews[glb.accessors[prim_.indices].bufferView].target = pygltflib.ELEMENT_ARRAY_BUFFER
    # glTF nodes take translation and scale rather than a matrix, so a scale of 0 stays animatable.
    for node in glb.nodes:
        if node.name in trs:
            node.matrix = None
            node.translation, node.scale = trs[node.name]
    glb.asset.copyright = layer.pop("copyright", None)
    glb.asset.generator = "usdz2glb.py (trimesh) from " + layer.pop("generator", "usdz")
    extras = {}
    for k, v in layer.items():
        extras[k] = list(v) if isinstance(v, Gf.Vec3f) else v
    glb.asset.extras = extras
    pack(glb)
    glb.save_binary(str(dst))
    return len(scene.geometry)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", nargs="+", type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--static", action="store_true", help="bake a poseable model into one mesh for each material")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for src in args.inputs:
        dst = args.out / (src.stem + ".glb")
        n = convert(src, dst, args.static)
        print(f"{src.name} -> {dst.name} ({n} meshes, {dst.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
