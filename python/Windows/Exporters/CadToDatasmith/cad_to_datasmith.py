"""CAD -> Unreal Datasmith (.udatasmith), an experimental custom-exporter sample.

The Asset Transformer SDK has no Datasmith exporter. This sample shows how to write one:
read the SDK scene (product tree, world matrices, triangle data, materials, metadata) and
hand it to a small format writer (datasmith_writer.py).

    python cad_to_datasmith.py --input <CAD file> --output <folder> [--optimise] [--up y|z]

It is a learning sample, not a supported exporter. See README.md for what has been checked.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES_ROOT = os.path.dirname(os.path.dirname(HERE))       # python/Windows
sys.path.insert(0, HERE)
sys.path.insert(0, SAMPLES_ROOT)

from pxz import algo, core, material, polygonal, scene  # noqa: E402

import datasmith_writer as ds  # noqa: E402
from ImportOptimiseExport import import_optimise_export as iox  # noqa: E402
from shared.shared_utils.pixyz_utils import pixyz_init  # noqa: E402

DEFAULT_COLOR = (0.7, 0.7, 0.72, 1.0)


# ---- Coordinate systems ---------------------------------------------------------------------------------
# SDK scene: millimetres, right-handed, Y-up for most CAD (Z-up with --up z).
# Unreal:    centimetres, left-handed, Z-up.
# AXES maps an SDK point to Unreal. Both are mirrors (det = -1), which turns right-handed
# into left-handed; triangle order stays as it is and normals are mapped like positions.
AXES = {
    "y": np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]], dtype=float),   # (x, y, z) -> (x, z, y)
    "z": np.array([[1, 0, 0], [0, -1, 0], [0, 0, 1]], dtype=float),  # (x, y, z) -> (x, -y, z)
}
MM_TO_CM = 0.1


class Exporter:
    def __init__(self, up: str = "y", keep_hidden: bool = False):
        self.axes = AXES[up]
        self.keep_hidden = keep_hidden
        self.meshes: dict[tuple[int, int], ds.Mesh] = {}     # (SDK mesh, fallback material) -> mesh
        self.materials: dict[int, ds.Material] = {}          # SDK material -> Datasmith material
        self.names: set[str] = set()
        self.stats = {"actors": 0, "mesh_actors": 0, "triangles": 0}

    # -- helpers ------------------------------------------------------------------------------------------
    def unique(self, base: str) -> str:
        name, i = ds.safe_name(base), 1
        while name in self.names:
            i += 1
            name = f"{ds.safe_name(base)}_{i}"
        self.names.add(name)
        return name

    def to_unreal_matrix(self, sdk_matrix) -> np.ndarray:
        """World matrix: C * M * C^-1, where C scales mm -> cm and swaps axes.

        The scale cancels in the rotation part, so only the translation is scaled.
        """
        m = np.array(sdk_matrix, dtype=float)       # 4x4, row-major, translation in the last column
        out = np.eye(4)
        out[:3, :3] = self.axes @ m[:3, :3] @ self.axes.T
        out[:3, 3] = MM_TO_CM * (self.axes @ m[:3, 3])
        return out

    # -- materials ----------------------------------------------------------------------------------------
    def material_name(self, mat: int) -> str:
        if mat not in self.materials:
            if mat:
                c = material.getMaterialMainColor(mat)         # works for every SDK material pattern
                label = core.getProperty(mat, "Name")
                color = (c.r, c.g, c.b, c.a)
            else:
                label, color = "Default", DEFAULT_COLOR
            self.materials[mat] = ds.Material(name=self.unique(f"M_{label}"), label=label, color=color)
        return self.materials[mat].name

    # -- triangle data ------------------------------------------------------------------------------------
    def mesh_name(self, occurrence: int) -> str | None:
        """Read the part's mesh once and reuse it for every occurrence that shares it."""
        part = scene.getComponent(occurrence, scene.ComponentType.Part)
        mesh_id = scene.getPartMesh(part)
        fallback = scene.getOccurrenceActiveMaterial(occurrence)   # material inherited from the tree
        key = (mesh_id, fallback)
        if key not in self.meshes:
            mesh = self.read_mesh(mesh_id, fallback, core.getProperty(occurrence, "Name"))
            if mesh is None:
                return None
            self.meshes[key] = mesh
        return self.meshes[key].name

    def read_mesh(self, mesh_id: int, fallback: int, label: str) -> ds.Mesh | None:
        md = polygonal.getMeshDefinition(mesh_id)
        if not md.vertices or not (md.triangles or md.quadrangles):
            return None                                # lines or points only

        verts = np.array([(p.x, p.y, p.z) for p in md.vertices], dtype=float)
        tris = np.array(md.triangles, dtype=np.int64).reshape(-1, 3)
        quads = np.array(md.quadrangles, dtype=np.int64).reshape(-1, 4)

        # Submeshes give each range of triangles and quads its own material.
        # No submeshes means the whole mesh uses the occurrence's material.
        faces, slots, slot_names = [], [], []
        for sub in (md.submeshes or [None]):
            if sub is None:
                t, q, mat = tris, quads, fallback
            else:
                t = tris[sub.firstTri:sub.firstTri + sub.triCount]
                q = quads[sub.firstQuad:sub.firstQuad + sub.quadCount]
                mat = sub.material or fallback
            chunk = np.concatenate([t, q[:, [0, 1, 2]], q[:, [0, 2, 3]]]) if len(q) else t
            if not len(chunk):
                continue
            name = self.material_name(mat)
            if name not in slot_names:
                slot_names.append(name)
            faces.append(chunk)
            slots.append(np.full(len(chunk), slot_names.index(name)))
        if not faces:
            return None
        faces = np.concatenate(faces)

        if len(md.normals) == len(md.vertices):
            normals = np.array([(p.x, p.y, p.z) for p in md.normals], dtype=float)
        else:
            normals = vertex_normals(verts, faces)

        uvs = None
        if 0 in md.uvChannels:
            uv = md.uvs[list(md.uvChannels).index(0)]
            uvs = np.array([(p.x, 1.0 - p.y) for p in uv], dtype=float)   # Unreal's V points down

        self.stats["triangles"] += len(faces)
        return ds.Mesh(name=self.unique(f"SM_{label}"), label=label,
                       positions=MM_TO_CM * verts @ self.axes.T,
                       normals=normals @ self.axes.T,
                       triangles=faces, tri_slot=np.concatenate(slots),
                       materials=slot_names, uvs=uvs)

    # -- product tree -------------------------------------------------------------------------------------
    def read_actor(self, occurrence: int) -> ds.Actor | None:
        if not self.keep_hidden and core.getProperty(occurrence, "Visible") == "Hidden":
            return None
        label = core.getProperty(occurrence, "Name")
        mesh = None
        matrix = scene.getGlobalMatrix(occurrence)
        if scene.hasComponent(occurrence, scene.ComponentType.Part):
            mesh = self.mesh_name(occurrence)
            # The mesh sits in the part's own frame, so its world matrix is the occurrence
            # matrix times the part transform (CAD unit scale, for one).
            part = scene.getComponent(occurrence, scene.ComponentType.Part)
            matrix = np.array(matrix) @ np.array(scene.getPartsTransforms([part])[0])
        children = [a for a in (self.read_actor(c) for c in scene.getChildren(occurrence)) if a]
        if mesh is None and not children:
            return None                                # empty assembly, sketch or suppressed part

        actor = ds.Actor(name=self.unique(f"A_{label}"), label=label, mesh=mesh, children=children,
                         matrix=self.to_unreal_matrix(matrix),
                         metadata=read_metadata(occurrence))
        self.stats["actors"] += 1
        self.stats["mesh_actors"] += mesh is not None
        return actor


def vertex_normals(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals, for meshes the SDK gave no normals for."""
    fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
    n = np.zeros_like(verts)
    for i in range(3):
        np.add.at(n, faces[:, i], fn)
    length = np.linalg.norm(n, axis=1, keepdims=True)
    return np.divide(n, length, out=np.tile([0.0, 0.0, 1.0], (len(n), 1)), where=length > 0)


def read_metadata(occurrence: int) -> dict[str, str]:
    """CAD and PDM properties (part number, revision, material...) stored on the occurrence."""
    if not scene.hasComponent(occurrence, scene.ComponentType.Metadata):
        return {}
    comp = scene.getComponent(occurrence, scene.ComponentType.Metadata)
    return {pv.name: pv.value for pv in scene.getMetadatasDefinitions([comp])[0] if pv.value}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="CAD file (for an assembly, its top assembly file)")
    ap.add_argument("--output", required=True, help="folder for <name>.udatasmith and <name>_Assets/")
    ap.add_argument("--name", help="scene name (default: input file name)")
    ap.add_argument("--up", default="y", choices=["y", "z"], help="CAD up axis (default y)")
    ap.add_argument("--optimise", action="store_true", help="also run the Import Optimize Export reduction steps")
    ap.add_argument("--keep-hidden", action="store_true", help="keep hidden CAD nodes")
    args = ap.parse_args(argv)

    pixyz_init.initPixyz()
    if not core.checkLicense():
        print("No Asset Transformer licence: set AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT (see .env.example).")
        return 2

    name = ds.safe_name(args.name or os.path.splitext(os.path.basename(args.input))[0])
    t0 = time.time()

    # 1. Import and tessellate with the same steps as the Import Optimize Export sample.
    root = iox.importModel(args.input)
    iox.prepareModel(root)
    if args.optimise:
        iox.optimiseModel(root, name)
    # Unreal needs texture coordinates for lighting; keep any the CAD has, add box-mapped ones elsewhere.
    algo.mapUvOnAABB([root], False, 100.0, 0, False)

    # 2. Read the scene into Datasmith actors, meshes and materials.
    exporter = Exporter(up=args.up, keep_hidden=args.keep_hidden)
    top = exporter.read_actor(root)
    if top is None:
        print("Nothing to export: no visible geometry.")
        return 1

    # 3. Write the files.
    os.makedirs(args.output, exist_ok=True)
    path = ds.write_scene(args.output, name, [top], list(exporter.meshes.values()),
                          list(exporter.materials.values()), host_version=core.getVersion())
    s = exporter.stats
    print(f"Wrote {path}")
    print(f"  {s['actors']} actors ({s['mesh_actors']} with a mesh), {len(exporter.meshes)} unique meshes, "
          f"{len(exporter.materials)} materials, {s['triangles']:,} triangles, {time.time() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
