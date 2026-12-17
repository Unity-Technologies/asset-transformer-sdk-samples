"""Write a Model as IFC (IFC4 default) with IfcOpenShell.

- Assemblies -> IfcElementAssembly, aggregating their children (CAD hierarchy kept).
- Parts -> class from classify.py (fasteners, brackets, plates...) or IfcBuildingElementProxy.
- Geometry: one IfcRepresentationMap per unique SDK mesh (IfcTriangulatedFaceSet per colour);
  every body is an IfcMappedItem, so repeated parts are stored once.
- GlobalIds are derived from the tree path, so re-converting the same model keeps the ids.
"""
from __future__ import annotations

import uuid

import ifcopenshell
import ifcopenshell.api.context
import ifcopenshell.api.project
import ifcopenshell.api.pset
import ifcopenshell.api.root
import ifcopenshell.api.unit
import ifcopenshell.guid
import numpy as np

from . import events
from .classify import Classifier, classify_node, description
from .model import Mesh, Model, Node

GUID_NAMESPACE = uuid.UUID("6f1d7c1e-8a52-4d3f-9b8e-2b0f4c5e9a10")
TOL = 1e-6


def _guid(*parts: str) -> str:
    return ifcopenshell.guid.compress(uuid.uuid5(GUID_NAMESPACE, "|".join(parts)).hex)


def _ifc_text(v: str, limit: int = 255) -> str:
    v = str(v).replace("\r", " ").replace("\n", " ")
    return v[:limit]


class IfcWriter:
    def __init__(self, schema: str = "IFC4", classifier: Classifier | None = None, site: str = "Site",
                 building: str = "Building", storey: str = "Level 0", application: str = "Asset Transformer SDK samples: CAD to IFC",
                 include_metadata: bool = True, up_axis: str = "y"):
        self.schema = schema
        self.classifier = classifier or Classifier()
        self.names = (site, building, storey)
        self.application = application
        self.include_metadata = include_metadata
        # The SDK scene is Y-up; IFC is Z-up. 'y' rotates (x, y, z) -> (x, -z, y), 'z' writes coordinates as-is.
        self.up = up_matrix(up_axis)
        self.stats = {"elements": 0, "assemblies": 0, "parts": 0, "mappedItems": 0, "representationMaps": 0,
                      "triangles": 0, "styles": 0, "byClass": {}, "baked": 0, "noGeometry": 0}

    # ---- entry point ------------------------------------------------------------------------------
    def write(self, model: Model, path: str) -> dict:
        f = self.f = ifcopenshell.api.project.create_file(version=self.schema)
        self.model = model
        self._maps: dict[str, object] = {}
        self._baked: dict[tuple, object] = {}
        self._styles: dict[tuple, object] = {}
        self._dirs: dict[tuple, object] = {}

        project = ifcopenshell.api.root.create_entity(f, ifc_class="IfcProject", name=model.name)
        project.GlobalId = _guid(model.name, "project")
        length = ifcopenshell.api.unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI")
        area = ifcopenshell.api.unit.add_si_unit(f, unit_type="AREAUNIT")
        volume = ifcopenshell.api.unit.add_si_unit(f, unit_type="VOLUMEUNIT")
        ifcopenshell.api.unit.assign_unit(f, units=[length, area, volume])
        model_ctx = ifcopenshell.api.context.add_context(f, context_type="Model")
        self.body_ctx = ifcopenshell.api.context.add_context(f, context_type="Model", context_identifier="Body",
                                                             target_view="MODEL_VIEW", parent=model_ctx)

        site_name, building_name, storey_name = self.names
        site = self._spatial("IfcSite", site_name, project, "site")
        building = self._spatial("IfcBuilding", building_name, site, "building")
        storey = self._spatial("IfcBuildingStorey", storey_name, building, "storey")
        self.storey_placement = storey.ObjectPlacement

        total = sum(1 for _ in model.nodes()) or 1
        self._done = 0
        self._total = total
        tops = []
        for root in model.roots:
            tops.append(self._element(root, parent=None, parent_world=np.eye(4)))
        f.createIfcRelContainedInSpatialStructure(_guid(model.name, "contains"), None, None, None, tops, storey)

        events.stage("write", "Saving IFC", 92)
        f.write(path)
        self.stats["representationMaps"] = len(self._maps) + len(self._baked)
        self.stats["styles"] = len(self._styles)
        return self.stats

    # ---- spatial ----------------------------------------------------------------------------------
    def _spatial(self, cls: str, name: str, parent, key: str):
        el = ifcopenshell.api.root.create_entity(self.f, ifc_class=cls, name=name)
        el.GlobalId = _guid(self.model.name, key)
        rel_to = getattr(parent, "ObjectPlacement", None)
        el.ObjectPlacement = self.f.createIfcLocalPlacement(rel_to, self._axis(np.eye(4)))
        self.f.createIfcRelAggregates(_guid(self.model.name, key, "rel"), None, None, None, parent, [el])
        return el

    # ---- elements ---------------------------------------------------------------------------------
    def _element(self, node: Node, parent, parent_world: np.ndarray):
        f = self.f
        c = classify_node(self.classifier, node)
        cls, predefined, object_type = c.ifc, c.predefined, c.object_type
        self.stats["assemblies" if node.kind == "assembly" else "parts"] += 1
        if not f.schema_identifier.upper().startswith("IFC4") and cls in ("IfcMechanicalFastener", "IfcDiscreteAccessory"):
            predefined = None  # IFC2x3 has no PredefinedType on these
        el = ifcopenshell.api.root.create_entity(f, ifc_class=cls, predefined_type=predefined,
                                                 name=_ifc_text(node.name))
        el.GlobalId = _guid(self.model.name, node.path)
        el.ObjectType = _ifc_text(object_type)
        desc = description(node.metadata)
        if desc:
            el.Description = _ifc_text(desc)
        if hasattr(el, "Tag"):
            el.Tag = _ifc_text(node.metadata.get("DOCUMENT_ID") or node.generic or node.name)
        self.stats["elements"] += 1
        self.stats["byClass"][cls] = self.stats["byClass"].get(cls, 0) + 1

        # Placement: rigid part of the node matrix, relative to the parent element (or the storey).
        world = _rigid(self.up @ node.world)
        rel = np.linalg.inv(parent_world) @ world
        rel_to = parent.ObjectPlacement if parent is not None else self.storey_placement
        el.ObjectPlacement = f.createIfcLocalPlacement(rel_to, self._axis(rel))

        if node.bodies:
            items = [self._mapped_item(np.linalg.inv(world) @ self.up @ b.world, b.mesh) for b in node.bodies]
            items = [i for i in items if i is not None]
            if items:
                shape = f.createIfcShapeRepresentation(self.body_ctx, "Body", "MappedRepresentation", items)
                el.Representation = f.createIfcProductDefinitionShape(None, None, [shape])
        if node.kind == "part" and el.Representation is None:
            self.stats["noGeometry"] += 1

        self._psets(el, node)

        self._done += 1
        if self._done % 25 == 0:
            events.emit("progress", stage="write", percent=60 + 30 * self._done / self._total,
                        message=f"{self._done}/{self._total} elements")

        kids = [self._element(c, el, world) for c in node.children]
        if kids:
            # Created directly: the api helper rewrites placements and purges shared directions.
            f.createIfcRelAggregates(_guid(self.model.name, node.path, "rel"), None, None, None, el, kids)
        return el

    def _psets(self, el, node: Node):
        src = {"SourceFile": node.source_file or "", "TreePath": _ifc_text(node.path, 1000),
               "SourceFormat": self.model.source_format or "", "ConvertedWith": self.application,
               "AssetTransformerSdk": self.model.sdk_version or ""}
        if node.generic:
            src["GenericName"] = node.generic
        if node.missing:
            src["GeometryMissing"] = True
        self._pset(el, node, "Pset_CadSource", src)
        if self.include_metadata and node.metadata:
            self._pset(el, node, "Pset_CadMetadata", {_ifc_text(k): _ifc_text(v) for k, v in node.metadata.items()})

    def _pset(self, el, node: Node, name: str, props: dict):
        pset = ifcopenshell.api.pset.add_pset(self.f, product=el, name=name)
        ifcopenshell.api.pset.edit_pset(self.f, pset=pset, properties=props)
        pset.GlobalId = _guid(self.model.name, node.path, name)
        for rel in pset.DefinesOccurrence:
            rel.GlobalId = _guid(self.model.name, node.path, name, "rel")

    # ---- geometry ---------------------------------------------------------------------------------
    def _mapped_item(self, rel: np.ndarray, mesh_key: str):
        mesh = self.model.meshes.get(mesh_key)
        if mesh is None or not mesh.groups:
            return None
        op = _operator(rel)
        if op is None:
            # Mirrored or sheared placement: IFC transformation operators cannot express it, bake the vertices.
            key = (mesh_key, np.round(rel, 9).tobytes())
            rmap = self._baked.get(key)
            if rmap is None:
                rmap = self._baked[key] = self._rep_map(mesh, rel)
                self.stats["baked"] += 1
            target = self.f.createIfcCartesianTransformationOperator3D(None, None, self._point((0, 0, 0)), None, None)
        else:
            rmap = self._maps.get(mesh_key)
            if rmap is None:
                rmap = self._maps[mesh_key] = self._rep_map(mesh, None)
            target = self._make_operator(op)
        self.stats["mappedItems"] += 1
        return self.f.createIfcMappedItem(rmap, target)

    def _rep_map(self, mesh: Mesh, bake: np.ndarray | None):
        f = self.f
        items = []
        for g in mesh.groups:
            pos = g.positions
            nrm = g.normals
            if bake is not None:
                pos = pos @ bake[:3, :3].T + bake[:3, 3]
                if nrm is not None:
                    nrm = nrm @ np.linalg.inv(bake[:3, :3])
                    nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
                tris = g.triangles[:, [0, 2, 1]] if np.linalg.det(bake[:3, :3]) < 0 else g.triangles
            else:
                tris = g.triangles
            plist = f.createIfcCartesianPointList3D([tuple(map(float, p)) for p in np.round(pos, 6)])
            normals = None
            if nrm is not None and self.schema != "IFC2X3":
                normals = [tuple(map(float, n)) for n in np.round(nrm, 5)]
            fs = f.createIfcTriangulatedFaceSet(plist, normals, None, [tuple(int(i) + 1 for i in t) for t in tris], None)
            self.stats["triangles"] += len(tris)
            f.createIfcStyledItem(fs, [self._style(g.color, g.material)], None)
            items.append(fs)
        rep = f.createIfcShapeRepresentation(self.body_ctx, "Body", "Tessellation", items)
        return f.createIfcRepresentationMap(self._axis(np.eye(4)), rep)

    def _style(self, color, name: str):
        key = tuple(round(c, 4) for c in color)
        st = self._styles.get(key)
        if st is None:
            f = self.f
            rgb = f.createIfcColourRgb(None, *key[:3])
            transparency = max(0.0, min(1.0, 1.0 - key[3]))
            rendering = f.createIfcSurfaceStyleRendering(rgb, transparency, None, None, None, None, None, None, "NOTDEFINED")
            st = self._styles[key] = f.createIfcSurfaceStyle(_ifc_text(f"{name} {len(self._styles) + 1}"), "BOTH", [rendering])
        return st

    def _point(self, p):
        return self.f.createIfcCartesianPoint(tuple(float(round(v, 6)) for v in p))

    def _dir(self, d):
        key = tuple(round(float(v), 9) for v in d)
        e = self._dirs.get(key)
        if e is None:
            e = self._dirs[key] = self.f.createIfcDirection(key)
        return e

    def _axis(self, m: np.ndarray):
        z = m[:3, 2]
        x = m[:3, 0]
        if np.allclose(z, (0, 0, 1), atol=TOL) and np.allclose(x, (1, 0, 0), atol=TOL):
            return self.f.createIfcAxis2Placement3D(self._point(m[:3, 3]), None, None)
        return self.f.createIfcAxis2Placement3D(self._point(m[:3, 3]), self._dir(z), self._dir(x))

    def _make_operator(self, op):
        axes, origin, scales = op
        f = self.f
        a1 = None if np.allclose(axes[0], (1, 0, 0), atol=TOL) else self._dir(axes[0])
        a2 = None if np.allclose(axes[1], (0, 1, 0), atol=TOL) else self._dir(axes[1])
        a3 = None if np.allclose(axes[2], (0, 0, 1), atol=TOL) else self._dir(axes[2])
        s1, s2, s3 = scales
        if abs(s1 - s2) < TOL and abs(s1 - s3) < TOL:
            scale = None if abs(s1 - 1) < TOL else float(s1)
            return f.createIfcCartesianTransformationOperator3D(a1, a2, self._point(origin), scale, a3)
        return f.createIfcCartesianTransformationOperator3DnonUniform(a1, a2, self._point(origin), float(s1), a3,
                                                                      float(s2), float(s3))


def up_matrix(up_axis: str) -> np.ndarray:
    """SDK scene (Y-up) -> IFC/Revit (Z-up): (x, y, z) -> (x, -z, y). 'z' keeps the coordinates."""
    m = np.eye(4)
    if up_axis.lower() == "y":
        m[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    return m


def _rigid(m: np.ndarray) -> np.ndarray:
    """Closest rotation + translation of a (possibly scaled/mirrored) matrix, for element placements."""
    out = np.eye(4)
    out[:3, 3] = m[:3, 3]
    r = m[:3, :3]
    u, _s, vt = np.linalg.svd(r)
    rot = u @ vt
    if np.linalg.det(rot) < 0:
        return out  # mirrored: keep identity rotation, the body operators/baking carry the rest
    out[:3, :3] = rot
    return out


def _operator(m: np.ndarray):
    """Decompose into IFC operator terms (orthonormal right-handed axes, origin, per-axis scale), or None."""
    r = m[:3, :3]
    scales = np.linalg.norm(r, axis=0)
    if np.any(scales < 1e-12):
        return None
    axes = (r / scales).T  # rows = image of x, y, z
    if not np.allclose(axes @ axes.T, np.eye(3), atol=1e-6) or np.linalg.det(axes) < 0:
        return None
    return axes, m[:3, 3], scales
