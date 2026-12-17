"""Asset Transformer SDK side: import, tessellate and read the product tree into a Model."""
from __future__ import annotations

import os
import re

import numpy as np

from . import events
from .classify import split_instance_name
from .model import Body, Mesh, MeshGroup, Model, Node

# maxSag (mm), maxAngle (deg)
PRESETS = {
    "low": (0.5, 30.0),
    "medium": (0.1, 15.0),
    "high": (0.03, 8.0),
}

DEFAULT_SKIP = r"_SKEL\d*$|^SKEL(ETON)?[_\d]"
DEFAULT_COLOR = (0.7, 0.7, 0.72, 1.0)
BODY_NAME = re.compile(r"^(Body|Solid|Shell|Surface|Mesh|Volume)[ _]?\d*$", re.IGNORECASE)

pxz = core = io = scene = algo = polygonal = material = None


def init_sdk() -> str:
    """Initialise pxz once per process through the samples' shared init (licence from env / .env)."""
    global pxz, core, io, scene, algo, polygonal, material
    if pxz is None:
        import pxz as _pxz
        from pxz import algo as _algo, core as _core, io as _io, material as _mat, polygonal as _poly, scene as _scene
        from shared.shared_utils.pixyz_utils import pixyz_init
        pxz, core, io, scene, algo, polygonal, material = _pxz, _core, _io, _scene, _algo, _poly, _mat
        pixyz_init.initPixyz()
    if not core.checkLicense():
        raise RuntimeError("No Asset Transformer SDK licence seat available "
                           "(set AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT, see .env.example)")
    return core.getVersion()


def import_extensions() -> set[str]:
    exts = set()
    for f in io.getImportFormats():
        for e in f.extensions:
            e = e.lower().lstrip("*")
            if e.startswith("."):
                exts.add(e)
    return exts


def _name(o: int) -> str:
    return core.getProperty(o, "Name")


def _children(o: int) -> list[int]:
    return list(scene.getChildren(o))


def _unwrap(root: int) -> int:
    """importScene returns a file node; descend through single-child wrappers that carry nothing."""
    o = root
    while True:
        kids = _children(o)
        if len(kids) != 1 or scene.hasComponent(o, scene.ComponentType.Part):
            return o
        o = kids[0]


def subtree_names(path: str) -> set[str]:
    """Import an assembly just to list every node name below it (for top-assembly detection)."""
    core.resetSession()
    root = io.importScene(path)
    names: set[str] = set()
    stack = _children(root)
    while stack:
        o = stack.pop()
        names.add(_name(o))
        stack.extend(_children(o))
    core.resetSession()
    return names


class Loader:
    def __init__(self, preset: str = "medium", skip_pattern: str | None = DEFAULT_SKIP, keep_hidden: bool = False,
                 repair_tolerance: float = 0.1):
        if preset not in PRESETS:
            raise ValueError(f"unknown preset {preset!r} (use {', '.join(PRESETS)})")
        self.preset = preset
        self.skip = re.compile(skip_pattern, re.IGNORECASE) if skip_pattern else None
        self.keep_hidden = keep_hidden
        self.repair_tolerance = repair_tolerance
        self.model: Model | None = None
        self._mesh_cache: dict[tuple[int, int], str] = {}
        self._color_cache: dict[int, tuple[tuple[float, float, float, float], str]] = {}
        self.skipped: list[str] = []
        self.skipped_occurrences: list[int] = []
        self.roots: list[int] = []

    # ---- import ----------------------------------------------------------------------------------------
    def load(self, files: list[str], model_name: str) -> Model:
        self.model = Model(name=model_name, sdk_version=core.getVersion())
        core.resetSession()
        roots = []
        for i, f in enumerate(files):
            events.stage("import", f"Importing {os.path.basename(f)}", 10 + 25 * i / max(1, len(files)))
            roots.append(io.importScene(f))
        self.model.source_format = ", ".join(sorted({os.path.splitext(f)[1].lstrip(".").upper() for f in files}))

        sag, angle = PRESETS[self.preset]
        events.stage("tessellate", f"Repair + tessellate ({self.preset}: sag {sag} mm, angle {angle} deg)", 40)
        try:
            algo.repairCAD(roots, self.repair_tolerance, False)
        except Exception as e:  # repair is best effort; some formats arrive as meshes already
            events.warn(f"repairCAD skipped: {e}")
        algo.tessellate(roots, sag, -1, angle, True, 0, 1, 0.0, False, False, False, False)
        try:
            algo.deleteLines(roots)
        except Exception:
            pass

        self.roots = roots
        self.files = files
        events.stage("read", "Reading product tree and meshes", 55)
        self._read_roots()
        return self.model

    def _read_roots(self) -> None:
        for root, f in zip(self.roots, self.files):
            top = _unwrap(root)
            node = self._read(top, path=os.path.basename(f), source=os.path.basename(f), is_top=True)
            if node is not None:
                self.model.roots.append(node)

    # ---- tree --------------------------------------------------------------------------------------------
    def _hidden(self, o: int) -> bool:
        return not self.keep_hidden and core.getProperty(o, "Visible") == "Hidden"

    def _metadata(self, o: int) -> dict[str, str]:
        if not scene.hasComponent(o, scene.ComponentType.Metadata):
            return {}
        comp = scene.getComponent(o, scene.ComponentType.Metadata)
        out = {}
        for pv in scene.getMetadatasDefinitions([comp])[0]:
            if pv.value not in (None, ""):
                out[pv.name] = pv.value
        return out

    def _read(self, o: int, path: str, source: str, is_top: bool = False) -> Node | None:
        raw = _name(o)
        if self.skip and self.skip.search(raw) and not is_top:
            self.skipped.append(raw)
            self.skipped_occurrences.append(o)
            return None
        if self._hidden(o):
            self.skipped.append(raw + " (hidden)")
            self.skipped_occurrences.append(o)
            return None

        name, generic = split_instance_name(raw)
        if is_top:
            name = re.sub(r"\.(asm|prt|sldasm|iam|catproduct|stp|step|jt)(\.\d+)?$", "", name, flags=re.IGNORECASE)
        node_world = np.array(scene.getGlobalMatrix(o), dtype=float)
        kids = [k for k in _children(o) if not self._hidden(k)]
        has_part = scene.hasComponent(o, scene.ComponentType.Part)
        # Bodies of one part (Creo 'Body 1', a cosmetic-thread shell repeating the part name) versus real
        # sub-parts of an assembly (STEP leaves with their own product names).
        body_kids = bool(kids) and all(not _children(k) and scene.hasComponent(k, scene.ComponentType.Part)
                                       and (_name(k) == raw or BODY_NAME.match(_name(k))) for k in kids)

        node = Node(name=name, generic=generic, kind="assembly", world=node_world, path=path,
                    metadata=self._metadata(o), source_file=source)

        if has_part or body_kids:
            node.kind = "part"
            if has_part:
                node.bodies.append(self._body(o))
            for k in kids:
                node.bodies.append(self._body(k))
                for key, val in self._metadata(k).items():   # Creo puts part parameters on the body too
                    node.metadata.setdefault(key, val)
            return node

        if not kids:
            node.kind = "part"
            node.missing = True
            self.model.warnings.append(f"'{raw}' has no geometry (component file not supplied?)")
            return node

        seen: dict[str, int] = {}
        for k in kids:
            kname = _name(k)
            seen[kname] = seen.get(kname, 0) + 1
            child = self._read(k, path=f"{path}/{kname}#{seen[kname]}", source=source)
            if child is not None:
                node.children.append(child)
        return node

    # ---- geometry -----------------------------------------------------------------------------------------
    def _color(self, mat: int):
        if mat in self._color_cache:
            return self._color_cache[mat]
        if mat:
            c = material.getMaterialMainColor(mat)
            res = ((c.r, c.g, c.b, c.a), _name(mat))
        else:
            res = (DEFAULT_COLOR, "Default")
        self._color_cache[mat] = res
        return res

    def _body(self, o: int) -> Body:
        part = scene.getComponent(o, scene.ComponentType.Part)
        mesh_id = scene.getPartMesh(part)
        fallback = scene.getOccurrenceActiveMaterial(o)
        key = (mesh_id, fallback)
        if key not in self._mesh_cache:
            mkey = f"m{mesh_id}_{fallback}"
            self.model.meshes[mkey] = self._mesh(mkey, mesh_id, fallback)
            self._mesh_cache[key] = mkey
        # The mesh sits in the part's own frame: world = occurrence matrix x part transform
        # (the part transform carries the CAD unit scale, for one).
        world = np.array(scene.getGlobalMatrix(o), dtype=float) @ np.array(scene.getPartsTransforms([part])[0], dtype=float)
        return Body(mesh=self._mesh_cache[key], world=world)

    def _mesh(self, key: str, mesh_id: int, fallback: int) -> Mesh:
        md = polygonal.getMeshDefinition(mesh_id)
        verts = np.array([(p.x, p.y, p.z) for p in md.vertices], dtype=float).reshape(-1, 3)
        norms = None
        if len(md.normals) == len(md.vertices) and len(md.vertices):
            norms = np.array([(p.x, p.y, p.z) for p in md.normals], dtype=float)
        tris = np.array(md.triangles, dtype=np.int64).reshape(-1, 3)
        quads = np.array(md.quadrangles, dtype=np.int64).reshape(-1, 4)

        by_mat: dict[int, list[np.ndarray]] = {}
        subs = list(md.submeshes)
        if not subs:
            subs = [None]
        for s in subs:
            if s is None:
                t, q, mat = tris, quads, fallback
            else:
                t = tris[s.firstTri:s.firstTri + s.triCount]
                q = quads[s.firstQuad:s.firstQuad + s.quadCount]
                mat = s.material or fallback
            parts = [t]
            if len(q):
                parts += [q[:, [0, 1, 2]], q[:, [0, 2, 3]]]
            by_mat.setdefault(mat, []).extend(p for p in parts if len(p))

        mesh = Mesh(key=key)
        for mat, chunks in by_mat.items():
            if not chunks:
                continue
            t = np.concatenate(chunks)
            used, inverse = np.unique(t.ravel(), return_inverse=True)
            color, mname = self._color(mat)
            mesh.groups.append(MeshGroup(color=color, material=mname, positions=verts[used],
                                         normals=None if norms is None else norms[used],
                                         triangles=inverse.reshape(-1, 3)))
        return mesh


def export_formats() -> dict[str, str]:
    """Export extension (no dot) -> format name, as the SDK reports them."""
    out = {}
    for f in io.getExportFormats():
        for e in f.extensions:
            out[e.lower().lstrip("*.")] = f.name
    return out


def export_scene(loader: "Loader", path: str) -> None:
    """Export the loaded scene (minus skipped skeleton/hidden nodes) through the SDK's own exporters."""
    if loader.skipped_occurrences:
        scene.deleteOccurrences(loader.skipped_occurrences)
        loader.skipped_occurrences = []
    io.exportScene(path, 0)
