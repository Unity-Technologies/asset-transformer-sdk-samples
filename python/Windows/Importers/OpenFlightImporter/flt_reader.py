"""A small OpenFlight (.flt) reader in plain Python: no SDK, no third-party packages.

OpenFlight is a binary, big-endian stream of records. Every record starts with a 2-byte
opcode and a 2-byte length. PUSH / POP records open and close the children of the record
before them, which is how the file describes its tree. This reader keeps what a scene
needs and records the rest as metadata:

  - nodes: group, object, LOD, switch, DOF, with names, matrices and comments;
  - polygons: face records (opcode 5) with their vertex lists, and mesh records
    (opcode 84) with a local vertex pool and mesh primitives;
  - palettes: vertex, colour, texture and material.

The result is plain Python data (Database, Node, Polygon) that import_openflight.py turns
into an Asset Transformer scene. Written from the OpenFlight 16.x specification; files
from revision 15.7 onwards read the same way.

Not read: instances (61/62), external references (63, listed only), light points, sounds,
text, clip regions, curves, morph vertices, texture attribute (.attr) files. See README.md.
"""
from __future__ import annotations

import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# Opcodes used below.
HEADER, GROUP, OBJECT, FACE, PUSH, POP = 1, 2, 4, 5, 10, 11
DOF, PUSH_SUBFACE, POP_SUBFACE, PUSH_EXTENSION, POP_EXTENSION = 14, 19, 20, 21, 22
COMMENT, COLOR_PALETTE, LONG_ID, MATRIX = 31, 32, 33, 49
EXTERNAL_REF, TEXTURE_PALETTE, VERTEX_PALETTE = 63, 64, 67
VERTEX_C, VERTEX_CN, VERTEX_CNT, VERTEX_CT, VERTEX_LIST = 68, 69, 70, 71, 72
LOD, MESH, LOCAL_VERTEX_POOL, MESH_PRIMITIVE, SWITCH, MATERIAL_PALETTE = 73, 84, 85, 86, 96, 113

NODE_KINDS = {GROUP: "group", OBJECT: "object", DOF: "dof", LOD: "lod", SWITCH: "switch",
              EXTERNAL_REF: "external_ref"}
# Header unit codes and their size in millimetres (the Asset Transformer scene unit).
UNITS_MM = {0: ("meters", 1000.0), 1: ("kilometers", 1e6), 4: ("feet", 304.8),
            5: ("inches", 25.4), 8: ("nautical miles", 1.852e6)}

# OpenFlight numbers flag bits from the most significant bit: "bit 0" is 0x80000000.
FACE_NO_COLOR, FACE_PACKED_COLOR, FACE_HIDDEN = 1 << 30, 1 << 28, 1 << 26
DRAW_SOLID_BACKFACE_CULLED, DRAW_SOLID_DOUBLE_SIDED, DRAW_SURROUND = 0, 1, 4
OBJECT_SHADOW = 1 << 26


@dataclass
class Surface:
    """How a polygon looks: one Asset Transformer material per distinct Surface."""
    texture: int = -1                      # texture palette index, -1 = none
    material: int = -1                     # material palette index, -1 = none
    color: tuple = (1.0, 1.0, 1.0)         # face colour, RGB 0..1
    alpha: float = 1.0                     # 1 - face transparency


@dataclass
class Polygon:
    positions: list                        # [(x, y, z)], counter-clockwise seen from the front
    normals: list | None                   # [(i, j, k)] or None when the vertices have none
    uvs: list | None                       # [(u, v)] or None when the vertices have none
    surface: Surface
    double_sided: bool = False


@dataclass
class Node:
    kind: str                              # database, group, object, dof, lod, switch, external_ref
    name: str = ""
    matrix: list | None = None             # 16 floats, row-major, row vectors (v' = v M)
    comments: list = field(default_factory=list)
    children: list = field(default_factory=list)
    polygons: list = field(default_factory=list)
    attrs: dict = field(default_factory=dict)   # kind-specific values (LOD ranges, DOF frame, ...)


@dataclass
class Database:
    path: Path
    header: dict
    unit_mm: float                         # size of one file unit in millimetres
    root: Node
    colors: list                           # colour palette, 1024 RGB tuples 0..1
    textures: dict                         # {pattern index: file name as written in the file}
    materials: dict                        # {index: {name, diffuse, alpha, ...}}
    skipped: Counter                       # opcodes this reader does not handle, with counts
    stats: Counter


def _cstr(data: bytes, start: int, size: int) -> str:
    return data[start:start + size].split(b"\0", 1)[0].decode("latin-1").strip()


def _get(fmt: str, data: bytes, offset: int, default=None):
    """Unpack big-endian fields, or return default when an older, shorter record lacks them."""
    size = struct.calcsize(">" + fmt)
    if offset + size > len(data):
        return default
    values = struct.unpack_from(">" + fmt, data, offset)
    return values if len(values) > 1 else values[0]


def _packed_rgb(abgr: int) -> tuple:
    """Packed colours are stored as bytes a, b, g, r."""
    return ((abgr & 0xFF) / 255.0, ((abgr >> 8) & 0xFF) / 255.0, ((abgr >> 16) & 0xFF) / 255.0)


def records(data: bytes):
    """Yield (byte offset, opcode, record bytes) for every record in the file."""
    pos = 0
    while pos + 4 <= len(data):
        opcode, length = struct.unpack_from(">HH", data, pos)
        if length < 4:
            raise ValueError(f"corrupt record at byte {pos} (opcode {opcode}, length {length})")
        yield pos, opcode, data[pos:pos + length]
        pos += length


class _Reader:
    def __init__(self, path: Path):
        self.path = path
        self.header: dict = {}
        self.unit_mm = 1000.0
        self.colors = [(1.0, 1.0, 1.0)] * 1024
        self.textures: dict = {}
        self.materials: dict = {}
        self.vertex_palette_at = 0           # vertex list offsets count from this record
        self.vertices: dict = {}             # {offset in palette: (position, normal, uv)}
        self.skipped: Counter = Counter()
        self.stats: Counter = Counter()

    # --- palettes and vertices ----------------------------------------------------------

    def header_record(self, r: bytes):
        unit_code = _get("b", r, 62, 0)
        unit_name, self.unit_mm = UNITS_MM.get(unit_code, (f"unit code {unit_code}", 1000.0))
        self.header = {"id": _cstr(r, 4, 8), "format_revision": _get("i", r, 12),
                       "edit_revision": _get("i", r, 16), "last_saved": _cstr(r, 20, 32),
                       "units": unit_name}

    def color_palette(self, r: bytes):
        self.colors = [_packed_rgb(_get("I", r, 132 + 4 * i, 0xFFFFFFFF)) for i in range(1024)]

    def indexed_color(self, index: int) -> tuple:
        """Colour indices pack a palette entry and an intensity: entry * 128 + intensity."""
        entry, intensity = divmod(index, 128)
        r, g, b = self.colors[entry % 1024]
        k = intensity / 127.0
        return (r * k, g * k, b * k)

    def vertex(self, pos: int, opcode: int, r: bytes):
        xyz = _get("3d", r, 8)
        normal = uv = None
        if opcode in (VERTEX_CN, VERTEX_CNT):
            normal = _get("3f", r, 32)
        if opcode == VERTEX_CNT:
            uv = _get("2f", r, 44)
        elif opcode == VERTEX_CT:
            uv = _get("2f", r, 32)
        self.vertices[pos - self.vertex_palette_at] = (xyz, normal, uv)

    # --- polygons ----------------------------------------------------------------------

    def surface(self, r: bytes, shift: int) -> tuple[Surface, int, bool]:
        """Read the look of a face (shift 0) or mesh (shift 4: a mesh has 4 more bytes at 12).

        Returns (surface, draw type, hidden).
        """
        draw_type = _get("b", r, 18 + shift, 0)
        flags = _get("I", r, 44 + shift, 0)
        if flags & FACE_NO_COLOR:
            color = (1.0, 1.0, 1.0)
        elif flags & FACE_PACKED_COLOR:
            color = _packed_rgb(_get("I", r, 56 + shift, 0xFFFFFFFF))
        else:
            index = _get("I", r, 68 + shift, 0xFFFFFFFF)
            if index == 0xFFFFFFFF:                       # older files: 16-bit colour name index
                index = _get("H", r, 20 + shift, 0)
            color = self.indexed_color(index)
        transparency = _get("H", r, 40 + shift, 0)
        s = Surface(texture=_get("h", r, 28 + shift, -1), material=_get("h", r, 30 + shift, -1),
                    color=color, alpha=1.0 - transparency / 65535.0)
        return s, draw_type, bool(flags & FACE_HIDDEN)

    @staticmethod
    def keep(draw_type: int, hidden: bool) -> bool:
        """Solid polygons only: wireframe (2, 3) and light (8-10) draw types are skipped."""
        return not hidden and draw_type in (DRAW_SOLID_BACKFACE_CULLED, DRAW_SOLID_DOUBLE_SIDED, DRAW_SURROUND)

    def face_polygon(self, face: dict, vertex_list: bytes) -> Polygon | None:
        offsets = struct.unpack_from(f">{(len(vertex_list) - 4) // 4}i", vertex_list, 4)
        verts = [self.vertices[o] for o in offsets if o in self.vertices]
        if len(verts) < 3:
            return None
        return Polygon(positions=[v[0] for v in verts],
                       normals=[v[1] for v in verts] if all(v[1] for v in verts) else None,
                       uvs=[v[2] for v in verts] if all(v[2] for v in verts) else None,
                       surface=face["surface"], double_sided=face["double_sided"])

    @staticmethod
    def local_vertex_pool(r: bytes) -> list:
        """A mesh's own vertices; the attribute mask says which fields each vertex has."""
        count, mask = _get("I", r, 4), _get("I", r, 8)
        has_pos, has_index, has_rgba, has_normal = (bool(mask & (1 << b)) for b in (31, 30, 29, 28))
        uv_layers = [bool(mask & (1 << b)) for b in range(27, 19, -1)]     # base UV, then UV1..7
        out, pos = [], 12
        for _ in range(count):
            xyz = normal = uv = None
            if has_pos:
                xyz = struct.unpack_from(">3d", r, pos); pos += 24
            if has_index or has_rgba:
                pos += 4                                  # vertex colour (not used)
            if has_normal:
                normal = struct.unpack_from(">3f", r, pos); pos += 12
            for layer, present in enumerate(uv_layers):
                if present:
                    if layer == 0:
                        uv = struct.unpack_from(">2f", r, pos)
                    pos += 8
            out.append((xyz, normal, uv))
        return out

    @staticmethod
    def mesh_primitive(r: bytes) -> list[list[int]]:
        """Vertex index lists, one per polygon, from a strip, fan or indexed polygon."""
        kind, size, count = _get("h", r, 4), _get("h", r, 6), _get("I", r, 8)
        fmt = {1: "B", 2: "H", 4: "I"}[size]
        idx = list(struct.unpack_from(f">{count}{fmt}", r, 12))
        if kind == 1:                                     # triangle strip: every other one is flipped
            return [[idx[i], idx[i + 1], idx[i + 2]] if i % 2 == 0 else [idx[i + 1], idx[i], idx[i + 2]]
                    for i in range(count - 2)]
        if kind == 2:                                     # triangle fan
            return [[idx[0], idx[i], idx[i + 1]] for i in range(1, count - 1)]
        if kind == 3:                                     # quad strip
            return [[idx[i], idx[i + 1], idx[i + 3], idx[i + 2]] for i in range(0, count - 3, 2)]
        return [idx]                                      # 4: indexed polygon

    # --- nodes ------------------------------------------------------------------------

    @staticmethod
    def node(opcode: int, r: bytes) -> Node:
        n = Node(kind=NODE_KINDS[opcode], name=_cstr(r, 4, 8))
        if opcode == OBJECT:
            n.attrs["shadow"] = bool(_get("I", r, 12, 0) & OBJECT_SHADOW)
        elif opcode == LOD:
            # Visible while switch_out <= viewing distance < switch_in (file units).
            n.attrs["switch_in"], n.attrs["switch_out"] = _get("2d", r, 16)
            n.attrs["center"] = _get("3d", r, 40)
        elif opcode == SWITCH:
            current, count, words = _get("3i", r, 16)
            masks = [_get(f"{words}I", r, 28 + 4 * words * m) for m in range(count)]
            n.attrs["current_mask"] = current
            n.attrs["masks"] = [list(m) if isinstance(m, tuple) else [m] for m in masks]
        elif opcode == DOF:
            n.attrs["origin"] = _get("3d", r, 16)
            n.attrs["x_axis_point"] = _get("3d", r, 40)
            n.attrs["xy_plane_point"] = _get("3d", r, 64)
            axes = ("translate_z", "translate_y", "translate_x", "pitch", "roll", "yaw",
                    "scale_z", "scale_y", "scale_x")
            limits = {}
            for i, axis in enumerate(axes):
                lo, hi, cur, inc = _get("4d", r, 88 + 32 * i)
                if lo != hi and not axis.startswith("scale"):
                    limits[axis] = {"min": lo, "max": hi, "current": cur}
            n.attrs["limits"] = limits
        elif opcode == EXTERNAL_REF:
            n.name = _cstr(r, 4, 200)
            n.attrs["file"] = n.name
        return n

    # --- the record stream ------------------------------------------------------------

    def read(self) -> Database:
        data = self.path.read_bytes()
        root = Node(kind="database")
        stack: list = [root]       # open parents: Nodes, or dicts for faces and meshes
        last = root                # the record PUSH would open
        mesh_pool: list = []

        def owner() -> Node:
            """The node polygons belong to: the innermost open Node (faces can nest as subfaces)."""
            return next(item for item in reversed(stack) if isinstance(item, Node))

        for pos, opcode, r in records(data):
            self.stats["records"] += 1
            if opcode in (PUSH, PUSH_SUBFACE):
                stack.append(last)
            elif opcode in (POP, POP_SUBFACE) and len(stack) > 1:
                stack.pop()
            elif opcode in (PUSH_EXTENSION, POP_EXTENSION):
                pass
            elif opcode == HEADER:
                self.header_record(r)
            elif opcode == COLOR_PALETTE:
                self.color_palette(r)
            elif opcode == TEXTURE_PALETTE:
                self.textures[_get("i", r, 204)] = _cstr(r, 4, 200)
            elif opcode == MATERIAL_PALETTE:
                self.materials[_get("i", r, 4)] = {
                    "name": _cstr(r, 8, 12), "ambient": _get("3f", r, 24), "diffuse": _get("3f", r, 36),
                    "specular": _get("3f", r, 48), "emissive": _get("3f", r, 60),
                    "shininess": _get("f", r, 72), "alpha": _get("f", r, 76)}
            elif opcode == VERTEX_PALETTE:
                self.vertex_palette_at = pos
            elif opcode in (VERTEX_C, VERTEX_CN, VERTEX_CNT, VERTEX_CT):
                self.vertex(pos, opcode, r)
            elif opcode in NODE_KINDS:
                last = self.node(opcode, r)
                owner().children.append(last)
                self.stats[last.kind] += 1
            elif opcode in (FACE, MESH):
                surface, draw_type, hidden = self.surface(r, 0 if opcode == FACE else 4)
                last = {"kind": "face" if opcode == FACE else "mesh", "surface": surface,
                        "keep": self.keep(draw_type, hidden),
                        "double_sided": draw_type == DRAW_SOLID_DOUBLE_SIDED}
                self.stats["faces" if opcode == FACE else "meshes"] += 1
                if not last["keep"]:
                    self.stats["skipped_hidden_or_non_solid"] += 1
            elif opcode == VERTEX_LIST:
                face = stack[-1]
                if isinstance(face, dict) and face["keep"]:
                    poly = self.face_polygon(face, r)
                    if poly:
                        owner().polygons.append(poly)
            elif opcode == LOCAL_VERTEX_POOL:
                mesh_pool = self.local_vertex_pool(r)
            elif opcode == MESH_PRIMITIVE:
                mesh = stack[-1]
                if isinstance(mesh, dict) and mesh["keep"]:
                    for loop in self.mesh_primitive(r):
                        verts = [mesh_pool[i] for i in loop]
                        owner().polygons.append(Polygon(
                            positions=[v[0] for v in verts],
                            normals=[v[1] for v in verts] if all(v[1] for v in verts) else None,
                            uvs=[v[2] for v in verts] if all(v[2] for v in verts) else None,
                            surface=mesh["surface"], double_sided=mesh["double_sided"]))
            elif opcode == COMMENT:
                text = r[4:].split(b"\0", 1)[0].decode("latin-1").strip()
                (last if isinstance(last, Node) else owner()).comments.append(text)
            elif opcode == LONG_ID and isinstance(last, Node):
                last.name = _cstr(r, 4, len(r) - 4)
            elif opcode == MATRIX and isinstance(last, Node):
                last.matrix = list(_get("16f", r, 4))
            else:
                self.skipped[opcode] += 1

        return Database(path=self.path, header=self.header, unit_mm=self.unit_mm, root=root,
                        colors=self.colors, textures=self.textures, materials=self.materials,
                        skipped=self.skipped, stats=self.stats)


def read(path) -> Database:
    """Read an OpenFlight file into a Database (plain Python data, no SDK calls)."""
    return _Reader(Path(path)).read()


def visible_children(node: Node, lod_distance: float) -> list:
    """The children a viewer would draw: LODs in range at lod_distance, the active switch mask."""
    kids = list(node.children)
    if node.kind == "switch" and node.attrs["masks"]:
        # One bit per child, in child order: bit i of word i // 32.
        mask = node.attrs["masks"][node.attrs["current_mask"] % len(node.attrs["masks"])]
        kids = [c for i, c in enumerate(kids) if i // 32 < len(mask) and mask[i // 32] & (1 << (i % 32))]
    return [c for c in kids if c.kind != "lod"
            or c.attrs["switch_out"] <= lod_distance < c.attrs["switch_in"]]
