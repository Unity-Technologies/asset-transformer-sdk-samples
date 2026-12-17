"""Neutral in-memory model between the SDK loader and the IFC writer.

Keeping this free of pxz means the IFC writer can be unit-tested without a licence.
Units: millimetres. Matrices: 4x4 row-major numpy arrays, translation in the last column.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class MeshGroup:
    """One colour of a mesh: a self-contained triangle set."""
    color: tuple[float, float, float, float]   # linear-ish RGBA 0..1 as the SDK reports it
    material: str                              # source material name, for the style name
    positions: np.ndarray                      # (n, 3) float64
    normals: np.ndarray | None                 # (n, 3) or None
    triangles: np.ndarray                      # (m, 3) int, 0-based


@dataclass
class Mesh:
    key: str                     # stable id (SDK mesh id + material fallback)
    groups: list[MeshGroup] = field(default_factory=list)

    @property
    def triangle_count(self) -> int:
        return sum(len(g.triangles) for g in self.groups)


@dataclass
class Body:
    mesh: str                    # Mesh.key
    world: np.ndarray            # body placement in world space


@dataclass
class Node:
    """An element in the product tree: an assembly or a part."""
    name: str                    # display name ('BRK100-A')
    generic: str | None          # Creo generic / family name ('BRK100')
    kind: str                    # 'assembly' | 'part'
    world: np.ndarray            # node placement in world space
    path: str                    # unique tree path, used for deterministic GlobalIds
    metadata: dict[str, str] = field(default_factory=dict)
    bodies: list[Body] = field(default_factory=list)
    children: list["Node"] = field(default_factory=list)
    source_file: str | None = None
    missing: bool = False        # referenced component with no geometry in the job

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Model:
    name: str
    roots: list[Node] = field(default_factory=list)
    meshes: dict[str, Mesh] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    source_format: str | None = None
    sdk_version: str | None = None

    def nodes(self):
        for r in self.roots:
            yield from r.walk()
