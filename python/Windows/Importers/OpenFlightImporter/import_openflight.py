"""OpenFlight (.flt) -> Asset Transformer scene, an experimental custom-importer sample.

The Asset Transformer SDK has no OpenFlight reader. This sample shows how to bring a format
in yourself: a plain-Python reader (flt_reader.py) parses the file, and this script builds
the SDK scene from it through the API, then exports it in any format the SDK writes:

  - one occurrence per OpenFlight node (group, object, LOD, switch, DOF), with its matrix;
  - one mesh per node that holds polygons, made with polygonal.createMeshFromDefinition,
    with normals, UVs and one submesh per material;
  - PBR materials from the face colours, material palette and textures (SGI textures are
    converted to PNG, see sgi_image.py);
  - Metadata components for the file header, comments (e.g. DIS tags), LOD ranges,
    switch masks and DOF limits, written as glTF extras / USD customData on export.

    python import_openflight.py --input model.flt --output model.glb [--lod-distance 0]

It is a learning sample, not a supported importer. See README.md for what has been checked.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES_ROOT = os.path.dirname(os.path.dirname(HERE))       # python/Windows
sys.path.insert(0, HERE)
sys.path.insert(0, SAMPLES_ROOT)

from pxz import core, geom, io, material, polygonal, scene  # noqa: E402

import flt_reader  # noqa: E402
import sgi_image  # noqa: E402
from shared.shared_utils.pixyz_utils import pixyz_init  # noqa: E402

# OpenFlight is Z-up. glTF, USD and Unity are Y-up: turn the model -90 degrees about X,
# (x, y, z) -> (x, z, -y). A rotation, not a mirror, so polygon winding is unchanged.
Z_UP_TO_Y_UP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float)


# --- matrices -----------------------------------------------------------------------------

def node_matrix(node: flt_reader.Node) -> np.ndarray:
    """An OpenFlight matrix record as an SDK matrix.

    OpenFlight stores row-major matrices for row vectors (v' = v M, translation in the last
    row). The SDK uses column vectors (translation in the last column): transpose.
    """
    return np.array(node.matrix, dtype=float).reshape(4, 4).T if node.matrix else np.eye(4)


def dof_frame(node: flt_reader.Node) -> np.ndarray:
    """A DOF node's local frame (origin and axes) in its parent's coordinates.

    Geometry under a DOF stays in the parent's coordinates; the frame only says where the
    pivot and axes are. Placing the DOF occurrence at that frame lets a tool rotate it about
    the right pivot, so its children are moved into the frame (see build_node).
    """
    o, px, pxy = (np.array(node.attrs[k], dtype=float) for k in ("origin", "x_axis_point", "xy_plane_point"))
    x, in_plane = px - o, pxy - o
    frame = np.eye(4)
    frame[:3, 3] = o
    if np.linalg.norm(x) > 1e-12 and np.linalg.norm(np.cross(x, in_plane)) > 1e-12:
        x /= np.linalg.norm(x)
        z = np.cross(x, in_plane)
        z /= np.linalg.norm(z)
        frame[:3, :3] = np.column_stack([x, np.cross(z, x), z])
    return frame


def as_sdk_matrix(m: np.ndarray) -> list:
    return [[float(v) for v in row] for row in m]


# --- materials ------------------------------------------------------------------------------

class Materials:
    """One SDK material per distinct look; textures are imported once each."""

    def __init__(self, db: flt_reader.Database, texture_dir: Path):
        self.db, self.texture_dir = db, texture_dir
        self.cache: dict = {}
        self.images: dict = {}
        self.missing: list = []

    def find_texture(self, name: str) -> Path | None:
        """Texture paths are often absolute paths from the modelling machine: try the name as
        written, then its file name next to the .flt and in a textures folder there."""
        here, base = self.db.path.parent, Path(name.replace("\\", "/")).name
        for candidate in (Path(name), here / name, here / base, here / "textures" / base, here / "Textures" / base):
            if candidate.is_file():
                return candidate
        return None

    def image(self, index: int) -> int:
        if index not in self.images:
            name = self.db.textures.get(index, "")
            src = self.find_texture(name) if name else None
            if src is None:
                self.missing.append(name or f"texture index {index}")
                self.images[index] = 0
            elif src.suffix.lower() in sgi_image.SGI_EXTENSIONS:
                self.texture_dir.mkdir(parents=True, exist_ok=True)
                png = self.texture_dir / (src.stem + ".png")
                sgi_image.sgi_to_png(src, png)
                self.images[index] = material.importImage(str(png))
            else:
                self.images[index] = material.importImage(str(src))
        return self.images[index]

    def get(self, s: flt_reader.Surface) -> int:
        palette = self.db.materials.get(s.material) if s.material >= 0 else None
        key = (s.texture, s.material, tuple(round(c, 4) for c in s.color), round(s.alpha, 4))
        if key in self.cache:
            return self.cache[key]
        diffuse = palette["diffuse"] if palette else (1.0, 1.0, 1.0)
        alpha = s.alpha * (palette["alpha"] if palette else 1.0)
        image = self.image(s.texture) if s.texture >= 0 else 0
        if image:
            name = Path(self.db.textures[s.texture].replace("\\", "/")).stem
        else:
            name = "color_" + "".join(f"{round(255 * c):02x}" for c in s.color)
        mat = material.createMaterial(name, "PBR")
        infos = material.getPBRMaterialInfos(mat)
        if image:
            tex = material.Texture()
            tex.image, tex.channel = image, 0
            tex.tilling, tex.offset = geom.Point2(1, 1), geom.Point2(0, 0)
            infos.albedo = ["texture", tex]
        else:
            # Without a texture, the face colour is modulated by the material's diffuse colour.
            r, g, b = (c * d for c, d in zip(s.color, diffuse))
            infos.albedo = ["color", core.ColorAlpha(r, g, b, alpha)]
        infos.opacity = ["coeff", alpha]
        infos.metallic = ["coeff", 0.0]
        infos.roughness = ["coeff", 0.8]
        material.setPBRMaterialInfos(mat, infos)
        self.cache[key] = mat
        return mat


# --- meshes -------------------------------------------------------------------------------

def newell_normal(points: np.ndarray) -> np.ndarray:
    """Polygon normal that also works for slightly non-planar polygons."""
    n = np.cross(points, np.roll(points, -1, axis=0)).sum(axis=0)
    length = np.linalg.norm(n)
    return n / length if length > 1e-20 else np.array([0.0, 0.0, 1.0])


def build_mesh(polygons: list, to_local: np.ndarray, materials: Materials, double_sided: bool) -> tuple[int, int]:
    """Make one SDK mesh from OpenFlight polygons; return (mesh id, triangle count).

    Vertices are not shared between polygons, so each polygon keeps its own normals and UVs.
    Polygons are fanned into triangles (OpenFlight polygons are convex) and grouped by
    material into submeshes.
    """
    normal_matrix = np.linalg.inv(to_local[:3, :3]).T
    has_uvs = any(p.uvs for p in polygons)
    by_material: dict = {}
    for p in polygons:
        by_material.setdefault(materials.get(p.surface), []).append(p)

    md = polygonal.MeshDefinition()
    vertices, normals, uvs, triangles, submeshes = [], [], [], [], []
    for mat, polys in by_material.items():
        first = len(triangles) // 3
        for p in polys:
            pts = np.array(p.positions, dtype=float) @ to_local[:3, :3].T + to_local[:3, 3]
            if p.normals:
                nrm = np.array(p.normals, dtype=float) @ normal_matrix.T
                nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-20)
            else:
                nrm = np.tile(newell_normal(pts), (len(pts), 1))
            sides = [(pts, nrm, False)]
            if double_sided and p.double_sided:
                sides.append((pts, -nrm, True))           # a back face for faces drawn from both sides
            for side_pts, side_nrm, flip in sides:
                base = len(vertices)
                vertices += [geom.Point3(*v) for v in side_pts]
                normals += [geom.Point3(*n) for n in side_nrm]
                if has_uvs:
                    uvs += [geom.Point2(*uv) for uv in (p.uvs or [(0.0, 0.0)] * len(p.positions))]
                for i in range(1, len(side_pts) - 1):
                    tri = (base, base + i + 1, base + i) if flip else (base, base + i, base + i + 1)
                    triangles += tri
        sub = polygonal.Submesh()
        sub.firstTri, sub.triCount = first, len(triangles) // 3 - first
        sub.firstQuad, sub.quadCount, sub.material = 0, 0, mat
        submeshes.append(sub)

    md.vertices, md.normals, md.triangles, md.submeshes = vertices, normals, triangles, submeshes
    if has_uvs:
        md.uvChannels, md.uvs = [0], [uvs]
    return polygonal.createMeshFromDefinition(md), len(triangles) // 3


# --- metadata -------------------------------------------------------------------------------

def add_metadata(occurrence: int, values: dict) -> None:
    values = {k: str(v) for k, v in values.items() if v not in (None, "", [], {})}
    if not values:
        return
    if scene.hasComponent(occurrence, scene.ComponentType.Metadata):
        comp = scene.getComponent(occurrence, scene.ComponentType.Metadata)
    else:
        comp = scene.addComponent(occurrence, scene.ComponentType.Metadata)
    scene.addMetadataBlock(comp, list(values), list(values.values()))


def node_metadata(node: flt_reader.Node) -> dict:
    md = {"flt.node_type": node.kind}
    a = node.attrs
    if node.kind == "lod":
        md["flt.lod.switch_in"], md["flt.lod.switch_out"] = a["switch_in"], a["switch_out"]
    elif node.kind == "switch":
        md["flt.switch.current_mask"] = a["current_mask"]
        md["flt.switch.masks"] = ", ".join(" ".join(f"{w:08x}" for w in m) for m in a["masks"])
    elif node.kind == "dof":
        md["flt.dof.origin"] = ", ".join(f"{v:g}" for v in a["origin"])
        for axis, lim in a["limits"].items():
            md[f"flt.dof.{axis}"] = f"{lim['min']:g} .. {lim['max']:g}"
    elif node.kind == "object" and a.get("shadow"):
        md["flt.object.shadow"] = "true"
    elif node.kind == "external_ref":
        md["flt.external_ref.file"] = a["file"]
    for i, text in enumerate(node.comments):
        md[f"flt.comment.{i}"] = text
    return md


# --- the scene ------------------------------------------------------------------------------

class Builder:
    def __init__(self, db, materials, lod_distance, keep_all, double_sided):
        self.db, self.materials = db, materials
        self.lod_distance, self.keep_all, self.double_sided = lod_distance, keep_all, double_sided
        self.counts = {"occurrences": 0, "meshes": 0, "triangles": 0, "dropped_variants": 0}
        self.external_refs: list = []

    def build_node(self, node, parent_occ: int, flt_world: np.ndarray, sdk_world: np.ndarray) -> None:
        """Create node under parent_occ.

        flt_world is where OpenFlight puts the node's geometry (product of its matrix records);
        sdk_world is where its SDK occurrence is. They differ under DOF nodes, whose occurrence
        sits at the DOF frame while OpenFlight keeps the geometry in the parent's coordinates.
        """
        occ = scene.createOccurrence(node.name or node.kind, parent_occ)
        self.counts["occurrences"] += 1
        local = node_matrix(node) @ (dof_frame(node) if node.kind == "dof" else np.eye(4))
        if not np.allclose(local, np.eye(4)):
            scene.setLocalMatrix(occ, as_sdk_matrix(local))
        flt_world = flt_world @ node_matrix(node)
        sdk_world = sdk_world @ local
        add_metadata(occ, node_metadata(node))
        if node.kind == "external_ref":
            self.external_refs.append(node.attrs["file"])

        if node.polygons:
            to_local = np.linalg.inv(sdk_world) @ flt_world
            mesh, tris = build_mesh(node.polygons, to_local, self.materials, self.double_sided)
            scene.createPartsFromMeshes([occ], [mesh])
            self.counts["meshes"] += 1
            self.counts["triangles"] += tris

        children = node.children if self.keep_all else flt_reader.visible_children(node, self.lod_distance)
        self.counts["dropped_variants"] += len(node.children) - len(children)
        for child in children:
            self.build_node(child, occ, flt_world, sdk_world)


def import_openflight(path: str, lod_distance: float = 0.0, keep_all: bool = False, up: str = "y",
                      double_sided: bool = True, texture_dir: str | None = None) -> tuple[int, dict]:
    """Read an OpenFlight file into the current SDK scene; return (root occurrence, report)."""
    db = flt_reader.read(path)
    name = Path(path).stem
    materials = Materials(db, Path(texture_dir) if texture_dir else Path(path).parent / f"{name}_textures")

    root = scene.createOccurrence(name, scene.getRoot())
    # File units to millimetres, then Z-up to Y-up, on the root only: the tree below keeps
    # the file's own numbers.
    root_matrix = np.diag([db.unit_mm, db.unit_mm, db.unit_mm, 1.0])
    if up == "y":
        root_matrix = Z_UP_TO_Y_UP @ root_matrix
    scene.setLocalMatrix(root, as_sdk_matrix(root_matrix))

    builder = Builder(db, materials, lod_distance, keep_all, double_sided)
    for child in db.root.children:
        builder.build_node(child, root, np.eye(4), np.eye(4))

    report = dict(builder.counts, materials=len(materials.cache),
                  textures=sum(1 for i in materials.images.values() if i),
                  missing_textures=materials.missing, external_refs=builder.external_refs,
                  skipped_records={f"opcode {k}": v for k, v in sorted(db.skipped.items())},
                  polygons_read=sum(db.stats[k] for k in ("faces", "meshes")),
                  hidden_or_non_solid=db.stats["skipped_hidden_or_non_solid"])
    add_metadata(root, {
        "flt.source_file": Path(path).name,
        **{f"flt.header.{k}": v for k, v in db.header.items()},
        "flt.lod_distance": "all LODs and switch states kept" if keep_all else lod_distance,
        "flt.missing_textures": ", ".join(materials.missing),
        "flt.external_refs": ", ".join(builder.external_refs),
        **{f"flt.comment.{i}": t for i, t in enumerate(db.root.comments)},
    })
    return root, report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="OpenFlight .flt file")
    ap.add_argument("--output", required=True, help="file to export: .glb, .usdz, .fbx, .pxz or any SDK export format")
    ap.add_argument("--lod-distance", type=float, default=0.0,
                    help="viewing distance, in file units, used to pick LOD children (default 0: most detailed)")
    ap.add_argument("--keep-all", action="store_true",
                    help="keep every LOD and switch state (they overlap) instead of picking one")
    ap.add_argument("--up", default="y", choices=["y", "z"],
                    help="up axis of the output (default y; OpenFlight itself is Z-up)")
    ap.add_argument("--single-sided", action="store_true",
                    help="do not add back faces for faces OpenFlight draws from both sides")
    args = ap.parse_args(argv)

    pixyz_init.initPixyz()
    if not core.checkLicense():
        print("No Asset Transformer licence: set AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT (see .env.example).")
        return 2

    t0 = time.time()
    out = Path(args.output).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    root, report = import_openflight(args.input, args.lod_distance, args.keep_all, args.up,
                                     not args.single_sided, str(out.parent / f"{out.stem}_textures"))

    aabb = scene.getAABB([root])
    print(f"Read {args.input}: {report['polygons_read']} polygons "
          f"({report['hidden_or_non_solid']} hidden or not solid, skipped)")
    print(f"  {report['occurrences']} nodes, {report['meshes']} meshes, {report['triangles']:,} triangles, "
          f"{report['materials']} materials, {report['textures']} textures; "
          f"{report['dropped_variants']} LOD / switch children left out")
    print(f"  bounding box (mm): ({aabb.low.x:.1f}, {aabb.low.y:.1f}, {aabb.low.z:.1f}) - "
          f"({aabb.high.x:.1f}, {aabb.high.y:.1f}, {aabb.high.z:.1f})")
    for key, label in (("missing_textures", "textures not found"), ("external_refs", "external references not loaded"),
                       ("skipped_records", "records not read")):
        if report[key]:
            print(f"  {label}: {report[key]}")

    # Metadata components become glTF node extras and USD customData.
    core.setModuleProperty("IO", "ExportMetadata", "True")
    # The occurrence handed to exportScene becomes the exported scene and its own node (with
    # the file-level metadata and the unit / up-axis matrix) is left out: wrap it.
    wrapper = scene.createOccurrence(f"{Path(args.input).stem}_export", scene.getRoot())
    scene.setParent(root, wrapper)
    io.exportScene(str(out), wrapper)
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB, {time.time() - t0:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
