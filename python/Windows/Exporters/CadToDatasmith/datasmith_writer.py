"""Minimal writer for Unreal Datasmith scenes (.udatasmith + .udsmesh).

No SDK dependency: give it meshes, materials and an actor tree already in Unreal space
(centimetres, Z-up, left-handed) and it writes:

    <out>/<Name>.udatasmith            scene description (XML)
    <out>/<Name>_Assets/<mesh>.udsmesh one binary file per static mesh

The .udsmesh layout follows what Unreal's Datasmith importer reads: a UDatasmithMesh
property stream holding one FRawMesh. It was written from public format notes, not from
Epic code. See the README for its status.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import struct
from dataclasses import dataclass, field
from xml.sax.saxutils import quoteattr

import numpy as np

FORMAT_VERSION = "1.0.0"
SDK_VERSION = "4.24E0"   # oldest Datasmith XML schema with every element written here
MAX_UV_CHANNELS = 8      # FRawMesh always stores 8 texture-coordinate arrays


def safe_name(text: str) -> str:
    """Datasmith element names become Unreal asset names: keep [A-Za-z0-9_] only."""
    name = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "Unnamed"
    return name if not name[0].isdigit() else "N" + name


@dataclass
class Material:
    name: str
    label: str
    color: tuple[float, float, float, float]   # linear RGBA, 0..1
    roughness: float = 0.5
    metallic: float = 0.0


@dataclass
class Mesh:
    name: str
    label: str
    positions: np.ndarray       # (V, 3) float, cm
    normals: np.ndarray         # (V, 3) float, unit length, per vertex
    triangles: np.ndarray       # (T, 3) int, indices into positions
    tri_slot: np.ndarray        # (T,) int, index into materials for each triangle
    materials: list[str]        # material names, one per slot
    uvs: np.ndarray | None = None   # (V, 2) float, per vertex


@dataclass
class Actor:
    name: str
    label: str
    matrix: np.ndarray                  # 4x4 world transform, Unreal space, column vectors
    mesh: str | None = None             # set for an ActorMesh
    children: list["Actor"] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)


# ---- .udsmesh -------------------------------------------------------------------------------------------

def _string(buf: io.BytesIO, text: str) -> None:
    data = text.encode("utf-8") + b"\0"
    buf.write(struct.pack("<I", len(data)))
    buf.write(data)


def _array(buf: io.BytesIO, data: np.ndarray | None, dtype: str) -> None:
    """TArray: int32 element count, then the elements."""
    if data is None or len(data) == 0:
        buf.write(struct.pack("<I", 0))
        return
    arr = np.ascontiguousarray(data, dtype=dtype)
    buf.write(struct.pack("<I", len(arr)))
    buf.write(arr.tobytes())


def _raw_mesh(mesh: Mesh) -> bytes:
    """FRawMesh: per-triangle, per-vertex and per-wedge (triangle corner) arrays."""
    wedges = mesh.triangles.reshape(-1).astype(np.uint32)
    buf = io.BytesIO()
    buf.write(struct.pack("<ii", 1, 0))                          # raw mesh version, licensee version
    _array(buf, mesh.tri_slot, "<i4")                            # FaceMaterialIndices
    _array(buf, np.zeros(len(mesh.triangles)), "<u4")            # FaceSmoothingMasks (normals are explicit)
    _array(buf, mesh.positions, "<f4")                           # VertexPositions
    _array(buf, wedges, "<u4")                                   # WedgeIndices
    _array(buf, None, "<f4")                                     # WedgeTangentX (Unreal computes)
    _array(buf, None, "<f4")                                     # WedgeTangentY
    _array(buf, mesh.normals[wedges], "<f4")                     # WedgeTangentZ = normals
    channels = [] if mesh.uvs is None else [mesh.uvs[wedges]]
    for i in range(MAX_UV_CHANNELS):                             # WedgeTexCoords[0..7]
        _array(buf, channels[i] if i < len(channels) else None, "<f4")
    _array(buf, None, "u1")                                      # WedgeColors
    _array(buf, None, "<i4")                                     # MaterialIndexToImportIndex
    return buf.getvalue()


def udsmesh_bytes(mesh: Mesh) -> bytes:
    raw = _raw_mesh(mesh)
    body = io.BytesIO()
    _string(body, mesh.name)
    body.write(b"\x00\x01\x00\x00\x00")         # MeshName (empty FName) and bIsCollisionMesh
    _string(body, "SourceModels")
    _string(body, "StructProperty")
    body.write(b"\0" * 8)
    _string(body, "DatasmithMeshSourceModel")
    body.write(b"\0" * 25)
    body.write(struct.pack("<II", len(raw), len(raw)))   # bulk data size, twice
    body.write(struct.pack("<II", 125, 0))
    body.write(raw)
    body.write(b"\0" * 20)                       # end of the property stream
    payload = body.getvalue()
    return struct.pack("<II", 1, len(payload)) + payload


# ---- .udatasmith ----------------------------------------------------------------------------------------

def _decompose(m: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """4x4 -> translation, quaternion (w, x, y, z), scale."""
    t = m[:3, 3]
    lin = m[:3, :3]
    s = np.linalg.norm(lin, axis=0)
    s[s == 0] = 1.0
    if np.linalg.det(lin) < 0:                   # mirrored part: put the mirror on X
        s[0] = -s[0]
    r = lin / s
    tr = r[0, 0] + r[1, 1] + r[2, 2]
    if tr > 0:
        k = 0.5 / np.sqrt(tr + 1.0)
        q = (0.25 / k, (r[2, 1] - r[1, 2]) * k, (r[0, 2] - r[2, 0]) * k, (r[1, 0] - r[0, 1]) * k)
    elif r[0, 0] > r[1, 1] and r[0, 0] > r[2, 2]:
        k = 2.0 * np.sqrt(1.0 + r[0, 0] - r[1, 1] - r[2, 2])
        q = ((r[2, 1] - r[1, 2]) / k, 0.25 * k, (r[0, 1] + r[1, 0]) / k, (r[0, 2] + r[2, 0]) / k)
    elif r[1, 1] > r[2, 2]:
        k = 2.0 * np.sqrt(1.0 + r[1, 1] - r[0, 0] - r[2, 2])
        q = ((r[0, 2] - r[2, 0]) / k, (r[0, 1] + r[1, 0]) / k, 0.25 * k, (r[1, 2] + r[2, 1]) / k)
    else:
        k = 2.0 * np.sqrt(1.0 + r[2, 2] - r[0, 0] - r[1, 1])
        q = ((r[1, 0] - r[0, 1]) / k, (r[0, 2] + r[2, 0]) / k, (r[1, 2] + r[2, 1]) / k, 0.25 * k)
    q = np.array(q)
    return t, q / np.linalg.norm(q), s


def _transform_xml(m: np.ndarray) -> str:
    t, q, s = _decompose(m)
    return (f'<Transform tx="{t[0]:.6f}" ty="{t[1]:.6f}" tz="{t[2]:.6f}" '
            f'qw="{q[0]:.8f}" qx="{q[1]:.8f}" qy="{q[2]:.8f}" qz="{q[3]:.8f}" '
            f'sx="{s[0]:.6f}" sy="{s[1]:.6f}" sz="{s[2]:.6f}"/>')


def _actor_xml(a: Actor, out: list[str], indent: str) -> None:
    tag = "ActorMesh" if a.mesh else "Actor"
    out.append(f"{indent}<{tag} name={quoteattr(a.name)} label={quoteattr(a.label)}>")
    if a.mesh:
        out.append(f"{indent}\t<mesh name={quoteattr(a.mesh)}/>")
    out.append(f"{indent}\t{_transform_xml(a.matrix)}")
    if a.children:
        out.append(f"{indent}\t<children>")
        for c in a.children:
            _actor_xml(c, out, indent + "\t\t")
        out.append(f"{indent}\t</children>")
    out.append(f"{indent}</{tag}>")


def _metadata_xml(a: Actor, out: list[str]) -> None:
    if a.metadata:
        out.append(f'\t<MetaData name={quoteattr("MetaData_" + a.name)} reference={quoteattr("Actor." + a.name)}>')
        for k, v in a.metadata.items():
            out.append(f'\t\t<KeyValueProperty name={quoteattr(safe_name(k))} type="String" val={quoteattr(v)}/>')
        out.append("\t</MetaData>")
    for c in a.children:
        _metadata_xml(c, out)


def _material_xml(m: Material) -> list[str]:
    r, g, b, a = m.color
    lines = [f"\t<UEPbrMaterial name={quoteattr(m.name)} label={quoteattr(m.label)}>",
             "\t\t<Expressions>",
             f'\t\t\t<Color constant="(R={r:.6f},G={g:.6f},B={b:.6f},A=1.000000)"/>',
             f'\t\t\t<Scalar constant="{m.roughness:.6f}"/>',
             f'\t\t\t<Scalar constant="{m.metallic:.6f}"/>']
    if a < 0.999:
        lines.append(f'\t\t\t<Scalar constant="{a:.6f}"/>')
    lines += ["\t\t</Expressions>",
              '\t\t<BaseColor expression="0" OutputIndex="0"/>',
              '\t\t<Roughness expression="1" OutputIndex="0"/>',
              '\t\t<Metallic expression="2" OutputIndex="0"/>']
    if a < 0.999:
        lines += ['\t\t<Opacity expression="3" OutputIndex="0"/>', '\t\t<Blendmode value="2"/>']   # 2 = translucent
    lines.append("\t</UEPbrMaterial>")
    return lines


def write_scene(out_dir: str, scene_name: str, actors: list[Actor], meshes: list[Mesh],
                materials: list[Material], host: str = "Asset Transformer SDK",
                host_version: str = "") -> str:
    """Write <out_dir>/<scene_name>.udatasmith and its _Assets folder. Returns the .udatasmith path."""
    assets = f"{scene_name}_Assets"
    os.makedirs(os.path.join(out_dir, assets), exist_ok=True)

    xml = ['<?xml version="1.0" encoding="utf-8"?>',
           "<DatasmithUnrealScene>",
           f"\t<Version>{FORMAT_VERSION}</Version>",
           f"\t<SDKVersion>{SDK_VERSION}</SDKVersion>",
           f"\t<Host>{host}</Host>",
           f'\t<Application Vendor="Unity" ProductName={quoteattr(host)} ProductVersion={quoteattr(host_version)}/>']

    for a in actors:
        _actor_xml(a, xml, "\t")

    for m in meshes:
        data = udsmesh_bytes(m)
        rel = f"{assets}/{m.name}.udsmesh"
        with open(os.path.join(out_dir, rel), "wb") as f:
            f.write(data)
        xml.append(f"\t<StaticMesh name={quoteattr(m.name)} label={quoteattr(m.label)}>")
        for i, mat in enumerate(m.materials):
            xml.append(f'\t\t<Material id="{i}" name={quoteattr(mat)}/>')
        xml.append(f"\t\t<file path={quoteattr(rel)}/>")
        xml.append('\t\t<LightmapUV value="-1"/>')
        xml.append(f'\t\t<Hash value="{hashlib.md5(data).hexdigest()}"/>')
        xml.append("\t</StaticMesh>")

    for m in materials:
        xml.extend(_material_xml(m))

    for a in actors:
        _metadata_xml(a, xml)

    xml.append("</DatasmithUnrealScene>")
    path = os.path.join(out_dir, f"{scene_name}.udatasmith")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(xml) + "\n")
    return path
