"""CAD -> faceted STEP (.stp), an experimental custom-exporter sample.

Some Asset Transformer SDK runtimes have no STEP exporter, and a tessellated model has no
exact geometry left to export. This sample shows how to write STEP yourself: read each
part's triangles and world matrix from the SDK scene, and hand them to a small format
writer (step_writer.py) that turns closed bodies into faceted solids.

    python cad_to_step.py --input <CAD file> --output <file.stp> [--optimise]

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

from pxz import core, polygonal, scene  # noqa: E402

import step_writer  # noqa: E402
from ImportOptimiseExport import import_optimise_export as iox  # noqa: E402
from shared.shared_utils.pixyz_utils import pixyz_init  # noqa: E402

# STEP readers take +Z as up. Most CAD in the SDK scene is Y-up, so for --up y the sample turns
# the model by +90 degrees about X: (x, y, z) -> (x, -z, y). This is a rotation, not a mirror,
# so triangle order (and with it, which side of a face is outside) is unchanged.
TO_Z_UP = {
    "y": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float),
    "z": np.eye(3),
}


def world_matrix(occurrence: int, part: int) -> np.ndarray:
    """Where the part's mesh sits in the world.

    Mesh vertices are in the part's own frame. The occurrence's global matrix places that
    frame, and the part transform adds anything the part carries itself (for example the
    unit scale of an inch CAD file). Using the global matrix alone misplaces such parts.
    """
    return np.array(scene.getGlobalMatrix(occurrence)) @ np.array(scene.getPartsTransforms([part])[0])


def read_triangles(part: int):
    """(vertices (N, 3), triangles (M, 3)) in the part frame, or None for a part with no faces."""
    mesh = scene.getPartMesh(part)
    if not mesh:
        return None
    md = polygonal.getMeshDefinition(mesh)
    if not md.vertices or not (md.triangles or md.quadrangles):
        return None                                    # lines or points only
    verts = np.array([(p.x, p.y, p.z) for p in md.vertices], dtype=float)
    tris = np.array(md.triangles, dtype=np.int64).reshape(-1, 3)
    # The SDK keeps planar four-sided faces as quads: split each one into two triangles.
    quads = np.array(md.quadrangles, dtype=np.int64).reshape(-1, 4)
    if len(quads):
        tris = np.concatenate([tris, quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
    return verts, tris


def export_step(root: int, path: str, name: str, up: str, weld_tolerance: float, keep_hidden: bool) -> dict:
    writer = step_writer.StepWriter(path, name, weld_tolerance=weld_tolerance,
                                    originating_system=f"Asset Transformer SDK {core.getVersion()}")
    skipped = 0
    try:
        for occurrence in scene.getPartOccurrences(root):
            if not keep_hidden and core.getProperty(occurrence, "Visible") == "Hidden":
                continue
            part = scene.getComponent(occurrence, scene.ComponentType.Part)
            mesh = read_triangles(part)
            if mesh is None:
                skipped += 1
                continue
            verts, tris = mesh
            m = world_matrix(occurrence, part)
            world = verts @ m[:3, :3].T + m[:3, 3]     # row-major, translation in the last column
            world = world @ TO_Z_UP[up].T
            label = core.getProperty(occurrence, "Name") or "part"
            if writer.add_part(label, world, tris) is None:
                skipped += 1
    finally:
        stats = writer.close()
    stats["skipped_parts"] = skipped
    return stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="CAD file (for an assembly, its top assembly file)")
    ap.add_argument("--output", required=True, help="the .stp file to write")
    ap.add_argument("--name", help="root assembly name (default: input file name)")
    ap.add_argument("--up", default="y", choices=["y", "z"], help="CAD up axis (default y); STEP is written Z-up")
    ap.add_argument("--optimise", action="store_true", help="also run the Import Optimize Export reduction steps")
    ap.add_argument("--weld-tolerance", type=float, default=1e-3,
                    help="merge vertices closer than this, in mm (default 0.001)")
    ap.add_argument("--keep-hidden", action="store_true", help="keep hidden CAD nodes")
    args = ap.parse_args(argv)

    pixyz_init.initPixyz()
    if not core.checkLicense():
        print("No Asset Transformer licence: set AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT (see .env.example).")
        return 2

    name = args.name or os.path.splitext(os.path.basename(args.input))[0]
    t0 = time.time()

    # 1. Import and tessellate with the same steps as the Import Optimize Export sample.
    #    prepareModel sews the CAD (repairCAD) before tessellating, which is what lets
    #    each body come out watertight and become a solid in the STEP file.
    root = iox.importModel(args.input)
    iox.prepareModel(root)
    if args.optimise:
        iox.optimiseModel(root, name)

    # 2. Read every part's triangles and write the STEP file.
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    s = export_step(root, args.output, name, args.up, args.weld_tolerance, args.keep_hidden)

    print(f"Wrote {args.output} ({os.path.getsize(args.output) / 1e6:.1f} MB, {time.time() - t0:.1f} s)")
    print(f"  {s['parts']} parts, {s['solids']} solids, {s['open_shells']} open shells, {s['faces']:,} faces")
    print(f"  {s['flipped_solids']} solids turned outward, {s['degenerate_faces']} zero-area faces, "
          f"{s['skipped_parts']} parts without faces")
    if s["open_shells"]:
        print(f"  open-shell edges: {s['boundary_edges']} boundary, {s['non_manifold_edges']} non-manifold, "
              f"{s['misoriented_edges']} misoriented")
    return 0


if __name__ == "__main__":
    sys.exit(main())
