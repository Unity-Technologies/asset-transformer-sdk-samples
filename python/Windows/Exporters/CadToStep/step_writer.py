"""A small faceted STEP (ISO 10303-21, AP214) writer in plain Python.

It turns triangle meshes into STEP solids: every triangle becomes one planar face. A body
whose triangles close up into a watertight, consistently oriented shell is written as a
MANIFOLD_SOLID_BREP (a solid other CAD tools can measure). Any other body is written as an
open shell inside a SHELL_BASED_SURFACE_MODEL.

The file holds one root assembly with one product per part. Geometry is written in world
coordinates (millimetres) and every part sits at the identity placement.

This is a learning sample. It writes no colours, no layers and no exact (curved) geometry.
"""
from __future__ import annotations

import numpy as np


# ---- STEP text helpers ----------------------------------------------------------------------------------

def step_str(s: str) -> str:
    """STEP string literal body: ASCII only, quotes doubled, backslashes dropped."""
    s = "".join(c if 32 <= ord(c) < 127 and c != "\\" else "_" for c in (s or ""))
    return s.replace("'", "''")


def num(x: float) -> str:
    """STEP REAL: always has a decimal point."""
    s = f"{x:.6f}".rstrip("0")
    return "0." if s in ("-0.", "-.") else s


def _unit(v):
    n = (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) ** 0.5
    return (v[0] / n, v[1] / n, v[2] / n) if n > 1e-300 else None


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _perpendicular(n):
    """Any unit vector perpendicular to the unit vector n."""
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    return _unit(_cross(n, a))


# ---- Mesh topology --------------------------------------------------------------------------------------

def weld(vertices: np.ndarray, triangles: np.ndarray, tolerance: float = 1e-3):
    """Merge vertices that fall in the same `tolerance` grid cell and drop collapsed triangles.

    Tessellators duplicate vertices along CAD face edges and normal seams. Welding them is
    what lets neighbouring triangles share edges, so a closed body can be recognised.
    Returns (points as a list of tuples, triangles as a list of (a, b, c)).
    """
    keys = np.round(vertices / tolerance).astype(np.int64)
    _, first, remap = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    remap = remap.reshape(-1)
    points = [tuple(p) for p in vertices[first].tolist()]
    tris = remap[triangles]
    keep = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
    return points, [tuple(t) for t in tris[keep].tolist()]


def _edge_uses(tris):
    """Undirected edge -> list of (triangle index, directed edge) that use it."""
    uses = {}
    for t, (a, b, c) in enumerate(tris):
        for u, v in ((a, b), (b, c), (c, a)):
            uses.setdefault((u, v) if u < v else (v, u), []).append((t, (u, v)))
    return uses


def split_bodies(tris):
    """Group triangles into edge-connected bodies (union-find). Returns a list of triangle lists."""
    parent = list(range(len(tris)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_by_edge = {}
    for t, (a, b, c) in enumerate(tris):
        for u, v in ((a, b), (b, c), (c, a)):
            o = first_by_edge.setdefault((u, v) if u < v else (v, u), t)
            if o != t:
                ra, rb = find(o), find(t)
                if ra != rb:
                    parent[ra] = rb
    groups = {}
    for t in range(len(tris)):
        groups.setdefault(find(t), []).append(tris[t])
    return list(groups.values())


def orient_consistently(tris):
    """Flip triangles so that neighbours cross each shared edge in opposite directions.

    Per-face tessellation can leave whole CAD faces inside out. This walks the body
    breadth-first; edges used by more than two triangles do not propagate.
    """
    tris = list(tris)
    uses = _edge_uses(tris)
    done = [False] * len(tris)
    for seed in range(len(tris)):
        if done[seed]:
            continue
        done[seed] = True
        queue = [seed]
        while queue:
            t = queue.pop()
            a, b, c = tris[t]
            for u, v in ((a, b), (b, c), (c, a)):
                users = uses[(u, v) if u < v else (v, u)]
                if len(users) != 2:
                    continue
                o = users[0][0] if users[1][0] == t else users[1][0]
                if done[o]:
                    continue
                oa, ob, oc = tris[o]
                if (u, v) in ((oa, ob), (ob, oc), (oc, oa)):   # same direction: flip it
                    tris[o] = (oa, oc, ob)
                done[o] = True
                queue.append(o)
    return tris


def edge_report(tris):
    """(boundary, non-manifold, misoriented) edge counts. All zero means a closed solid."""
    boundary = non_manifold = misoriented = 0
    for users in _edge_uses(tris).values():
        if len(users) == 1:
            boundary += 1
        elif len(users) > 2:
            non_manifold += 1
        elif users[0][1] == users[1][1]:
            misoriented += 1
    return boundary, non_manifold, misoriented


def signed_volume(points, tris) -> float:
    """Positive when the triangles face outwards."""
    s = 0.0
    for a, b, c in tris:
        p, q, r = points[a], points[b], points[c]
        s += (p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0])
              + p[2] * (q[0] * r[1] - q[1] * r[0]))
    return s / 6.0


# ---- Writer ---------------------------------------------------------------------------------------------

class StepWriter:
    """Streams an AP214 STEP file. Use add_part() once per part, then close()."""

    def __init__(self, path: str, root_name: str, weld_tolerance: float = 1e-3,
                 originating_system: str = "Asset Transformer SDK"):
        self.f = open(path, "w", encoding="ascii", newline="\n")
        self.n = 0
        self.weld_tolerance = weld_tolerance
        self.stats = {"parts": 0, "solids": 0, "open_shells": 0, "faces": 0, "degenerate_faces": 0,
                      "flipped_solids": 0, "boundary_edges": 0, "non_manifold_edges": 0,
                      "misoriented_edges": 0}
        name = step_str(root_name)
        self.f.write(
            "ISO-10303-21;\nHEADER;\n"
            "FILE_DESCRIPTION(('faceted BRep from tessellated CAD'),'2;1');\n"
            f"FILE_NAME('{name}.stp','',(''),(''),'asset-transformer-sdk-samples','{step_str(originating_system)}','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\n"
            "ENDSEC;\nDATA;\n")

        # Shared context: application protocol, units (mm, radians) and the geometric context.
        app = self.e("APPLICATION_CONTEXT('automotive design')")
        self.e(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
        self.prod_ctx = self.e(f"PRODUCT_CONTEXT('',#{app},'mechanical')")
        self.pd_ctx = self.e(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")
        lu = self.e("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
        au = self.e("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
        su = self.e("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
        unc = self.e(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#{lu},'distance_accuracy_value','')")
        self.ctx = self.e(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
                          f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{lu},#{au},#{su}))REPRESENTATION_CONTEXT('',''))")

        # The root assembly product.
        self.root_pd, root_pds = self._product(root_name)
        self.root_axis = self._axis()
        self.root_rep = self.e(f"SHAPE_REPRESENTATION('',(#{self.root_axis}),#{self.ctx})")
        self.e(f"SHAPE_DEFINITION_REPRESENTATION(#{root_pds},#{self.root_rep})")

    def e(self, body: str) -> int:
        """Write one entity instance and return its #id."""
        self.n += 1
        self.f.write(f"#{self.n}={body};\n")
        return self.n

    def _point(self, p) -> int:
        return self.e(f"CARTESIAN_POINT('',({num(p[0])},{num(p[1])},{num(p[2])}))")

    def _dir(self, d) -> int:
        return self.e(f"DIRECTION('',({num(d[0])},{num(d[1])},{num(d[2])}))")

    def _axis(self) -> int:
        o = self._point((0.0, 0.0, 0.0))
        return self.e(f"AXIS2_PLACEMENT_3D('',#{o},#{self._dir((0, 0, 1))},#{self._dir((1, 0, 0))})")

    def _product(self, name: str):
        s = step_str(name)
        prod = self.e(f"PRODUCT('{s}','{s}','',(#{self.prod_ctx}))")
        self.e(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")
        pdf = self.e(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
        pd = self.e(f"PRODUCT_DEFINITION('design','',#{pdf},#{self.pd_ctx})")
        pds = self.e(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
        return pd, pds

    def _faces(self, points, tris, pt_ids, vx_ids, edges) -> list[int]:
        """One planar ADVANCED_FACE per triangle. Edges are shared through `edges`."""
        faces = []
        for a, b, c in tris:
            pa, pb, pc = points[a], points[b], points[c]
            normal = _unit(_cross(_sub(pb, pa), _sub(pc, pa)))
            if normal is None:
                # A zero-area sliver. Keep it so the shell stays closed: any plane
                # through its edge is valid for a face with no area.
                self.stats["degenerate_faces"] += 1
                normal = _perpendicular(_unit(_sub(pb, pa)) or _unit(_sub(pc, pa)) or (1.0, 0.0, 0.0))
            ref = _unit(_sub(pb, pa))
            if ref is None or abs(sum(ref[i] * normal[i] for i in range(3))) > 1e-6:
                ref = _perpendicular(normal)
            for i in (a, b, c):
                if i not in pt_ids:
                    pt_ids[i] = self._point(points[i])
                    vx_ids[i] = self.e(f"VERTEX_POINT('',#{pt_ids[i]})")
            oriented = []
            for u, v in ((a, b), (b, c), (c, a)):
                key = (u, v) if u < v else (v, u)
                eid = edges.get(key)
                if eid is None:
                    d = _sub(points[key[1]], points[key[0]])
                    length = (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) ** 0.5
                    vec = self.e(f"VECTOR('',#{self._dir(_unit(d) or (1.0, 0.0, 0.0))},{num(max(length, 1e-6))})")
                    line = self.e(f"LINE('',#{pt_ids[key[0]]},#{vec})")
                    eid = edges[key] = self.e(f"EDGE_CURVE('',#{vx_ids[key[0]]},#{vx_ids[key[1]]},#{line},.T.)")
                oriented.append(self.e(f"ORIENTED_EDGE('',*,*,#{eid},{'.T.' if u < v else '.F.'})"))
            loop = self.e("EDGE_LOOP('',(#{},#{},#{}))".format(*oriented))
            bound = self.e(f"FACE_OUTER_BOUND('',#{loop},.T.)")
            plane_axis = self.e(f"AXIS2_PLACEMENT_3D('',#{pt_ids[a]},#{self._dir(normal)},#{self._dir(ref)})")
            plane = self.e(f"PLANE('',#{plane_axis})")
            faces.append(self.e(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))
        self.stats["faces"] += len(faces)
        return faces

    def add_part(self, name: str, vertices: np.ndarray, triangles: np.ndarray):
        """Add one part.

        vertices:  (N, 3) world-space positions in millimetres.
        triangles: (M, 3) vertex indices.
        Returns (solids, open shells) for the part, or None if it had no usable triangles.
        """
        points, tris = weld(np.asarray(vertices, dtype=float), np.asarray(triangles, dtype=np.int64),
                            self.weld_tolerance)
        if not tris:
            return None
        solids, opens = [], []
        pt_ids, vx_ids, edges = {}, {}, {}
        for body in split_bodies(tris):
            body = orient_consistently(body)
            boundary, non_manifold, misoriented = edge_report(body)
            if not (boundary or non_manifold or misoriented):
                if signed_volume(points, body) < 0:            # inside out: turn it the right way
                    body = [(a, c, b) for a, b, c in body]
                    self.stats["flipped_solids"] += 1
                faces = self._faces(points, body, pt_ids, vx_ids, edges)
                shell = self.e("CLOSED_SHELL('',({}))".format(",".join(f"#{i}" for i in faces)))
                solids.append(self.e(f"MANIFOLD_SOLID_BREP('{step_str(name)}',#{shell})"))
            else:
                self.stats["boundary_edges"] += boundary
                self.stats["non_manifold_edges"] += non_manifold
                self.stats["misoriented_edges"] += misoriented
                faces = self._faces(points, body, pt_ids, vx_ids, edges)
                opens.append(self.e("OPEN_SHELL('',({}))".format(",".join(f"#{i}" for i in faces))))

        # The part's product and its shape representations.
        pd, pds = self._product(name)
        axis = self._axis()
        geometry = []
        if solids:
            geometry.append(self.e("ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{},{}),#{})".format(
                self._axis(), ",".join(f"#{s}" for s in solids), self.ctx)))
        if opens:
            model = self.e("SHELL_BASED_SURFACE_MODEL('{}',({}))".format(
                step_str(name), ",".join(f"#{s}" for s in opens)))
            geometry.append(self.e(f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',(#{self._axis()},#{model}),#{self.ctx})"))
        part_rep = self.e(f"SHAPE_REPRESENTATION('',(#{axis}),#{self.ctx})")
        self.e(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{part_rep})")
        for g in geometry:
            self.e(f"SHAPE_REPRESENTATION_RELATIONSHIP('','',#{part_rep},#{g})")

        # Place the part in the root assembly at the identity transform.
        self.stats["parts"] += 1
        nauo = self.e("NEXT_ASSEMBLY_USAGE_OCCURRENCE('NAUO{0}','{1}','',#{2},#{3},$)".format(
            self.stats["parts"], step_str(name), self.root_pd, pd))
        nauo_pds = self.e(f"PRODUCT_DEFINITION_SHAPE('','',#{nauo})")
        idt = self.e(f"ITEM_DEFINED_TRANSFORMATION('','',#{axis},#{self.root_axis})")
        rel = self.e(f"(REPRESENTATION_RELATIONSHIP('','',#{part_rep},#{self.root_rep})"
                     f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#{idt})SHAPE_REPRESENTATION_RELATIONSHIP())")
        self.e(f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{rel},#{nauo_pds})")
        self.stats["solids"] += len(solids)
        self.stats["open_shells"] += len(opens)
        return len(solids), len(opens)

    def close(self) -> dict:
        self.f.write("ENDSEC;\nEND-ISO-10303-21;\n")
        self.f.close()
        return self.stats
