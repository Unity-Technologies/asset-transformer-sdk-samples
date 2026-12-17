"""Work out which files in a dropped job are the model, before the SDK is involved.

A job is either a single CAD file or a folder of files that together form one model
(typically an assembly plus its parts). A single assembly file is staged with the other files in its
folder, because its parts are separate files the importer must find next to it. Creo keeps every save as name.ext.N, so only the
highest N of each name is used, and staged under its clean name so the Creo importer
resolves children against the same set of files.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field

CREO_VERSION = re.compile(r"^(?P<base>.+\.(?:prt|asm|drw|frm|lay|mfg))\.(?P<ver>\d+)$", re.IGNORECASE)

# Extensions that describe an assembly (may reference other files in the folder).
ASSEMBLY_EXTS = {".asm", ".sldasm", ".iam", ".catproduct", ".3dxml", ".plmxml", ".jt"}
# Files that never are geometry, even if the SDK would try to open them.
IGNORED_EXTS = {".idx", ".txt", ".log", ".pdf", ".xml", ".json", ".ini", ".bak", ".tmp", ".lck", ".drw", ".frm",
                ".lay", ".mfg", ".dwg", ".dxf"}
IGNORED_NAMES = {"desktop.ini", "thumbs.db"}


@dataclass
class StagedFile:
    source: str          # original path
    name: str            # clean file name used in the staging folder
    version: int | None  # Creo version number, None for non-versioned formats


@dataclass
class Discovery:
    job_name: str
    files: list[StagedFile] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)   # older Creo versions / non-geometry files
    stage_dir: str | None = None
    chosen: str | None = None  # clean name of the assembly given as a single file: the only top level

    def staged_path(self, f: StagedFile) -> str:
        return os.path.join(self.stage_dir or "", f.name)

    @property
    def assemblies(self) -> list[StagedFile]:
        return [f for f in self.files if os.path.splitext(f.name)[1].lower() in ASSEMBLY_EXTS]


def split_creo_version(file_name: str) -> tuple[str, int | None]:
    """'BRK100.asm.2' -> ('BRK100.asm', 2); 'part.step' -> ('part.step', None)."""
    m = CREO_VERSION.match(file_name)
    if not m:
        return file_name, None
    return m.group("base"), int(m.group("ver"))


def collect(input_path: str, import_exts: set[str] | None = None) -> Discovery:
    """List the model files of a job, keeping only the latest Creo version of each file.

    import_exts: lower-case extensions (with dot) the SDK can import; None accepts anything not ignored.
    """
    input_path = os.path.abspath(input_path)
    if os.path.isfile(input_path):
        job = os.path.basename(input_path)
        base, _ = split_creo_version(job)
        disc = Discovery(job_name=os.path.splitext(base)[0])
        candidates = [input_path]
        if os.path.splitext(base)[1].lower() in ASSEMBLY_EXTS:
            # Bring the parts along: without them the importer falls back to the simplified
            # display data stored in the assembly, which gives the wrong geometry.
            disc.chosen = base
            folder = os.path.dirname(input_path)
            candidates += [os.path.join(folder, n) for n in sorted(os.listdir(folder))
                           if n != job and os.path.isfile(os.path.join(folder, n))]
    else:
        disc = Discovery(job_name=os.path.basename(input_path.rstrip("\\/")))
        candidates = []
        for dirpath, _dirs, names in os.walk(input_path):
            for n in sorted(names):
                candidates.append(os.path.join(dirpath, n))

    best: dict[str, StagedFile] = {}
    for path in candidates:
        fname = os.path.basename(path)
        if fname.lower() in IGNORED_NAMES or fname.startswith("~$"):
            continue
        clean, ver = split_creo_version(fname)
        ext = os.path.splitext(clean)[1].lower()
        if ext in IGNORED_EXTS or (import_exts is not None and ext not in import_exts):
            disc.skipped.append(path)
            continue
        key = clean.lower()
        cur = best.get(key)
        if cur is None:
            best[key] = StagedFile(path, clean, ver)
        elif (ver or 0) > (cur.version or 0):
            disc.skipped.append(cur.source)
            best[key] = StagedFile(path, clean, ver)
        else:
            disc.skipped.append(path)
    disc.files = sorted(best.values(), key=lambda f: f.name.lower())
    return disc


def stage(disc: Discovery, stage_dir: str) -> None:
    """Copy the chosen files into one flat folder under their clean names."""
    os.makedirs(stage_dir, exist_ok=True)
    for f in disc.files:
        shutil.copy2(f.source, os.path.join(stage_dir, f.name))
    disc.stage_dir = stage_dir


def node_refs(name: str) -> set[str]:
    """Names a tree node may refer to: 'BRK100-A<BRK100>' -> {'BRK100-A', 'BRK100'}.

    SolidWorks and Inventor number instances ('Axle-1', 'Axle:1'), so the name without that suffix is added too.
    """
    out = set()
    for part in re.split(r"[<>]", name):
        part = part.strip()
        if part:
            out.add(part.upper())
            base = re.sub(r"[-:]\d+$", "", part)
            if base != part:
                out.add(base.upper())
    return out


def pick_top_assemblies(assembly_children: dict[str, set[str]]) -> list[str]:
    """Given {assembly file name: names of every node below it}, return the assemblies nobody else uses.

    Ties (two unrelated top assemblies in one folder) are all returned: they are written into the same IFC.
    """
    stems = {name: os.path.splitext(name)[0].upper() for name in assembly_children}
    used = set()
    for name, refs in assembly_children.items():
        for other, stem in stems.items():
            if other != name and stem in refs:
                used.add(other)
    tops = [n for n in assembly_children if n not in used]
    # Biggest first, so the main assembly leads the IFC tree.
    return sorted(tops, key=lambda n: -len(assembly_children[n]))


def group_files(disc: Discovery, tree: dict[str, set[str]]) -> list[dict]:
    """Split one folder's files into models.

    tree: {assembly file name: node names below it (upper case, from node_refs)}. Returns
    [{"name": model name, "files": [source paths]}] where each top assembly takes the files it uses
    (every Creo version of them), standalone parts become their own model, and side files that are not
    geometry (family-table .idx, skeleton parts, etc.) follow the assembly whose name they contain.
    """
    tops = pick_top_assemblies(tree) if tree else []
    stem = lambda name: os.path.splitext(name)[0].upper()
    by_clean: dict[str, list[str]] = {}
    for path in [f.source for f in disc.files] + disc.skipped:
        clean, _ = split_creo_version(os.path.basename(path))
        by_clean.setdefault(clean.lower(), []).append(path)

    groups: list[dict] = []
    claimed: set[str] = set()
    for top in tops:
        members = {top.lower()}
        refs = tree[top]
        for f in disc.files:
            if stem(f.name) in refs:
                members.add(f.name.lower())
        stems = {stem(m) for m in members}
        # side files: skeletons and other unreferenced files named after an assembly in this model
        for clean in by_clean:
            s = stem(clean)
            if clean not in members and any(s.startswith(a + "_") or a in s.split() for a in stems if a):
                members.add(clean)
        files = sorted(p for m in members for p in by_clean.get(m, []))
        claimed.update(files)
        groups.append({"name": os.path.splitext(top)[0], "files": files})

    leftovers = sorted(p for paths in by_clean.values() for p in paths if p not in claimed)
    geometry = [p for p in leftovers if split_creo_version(os.path.basename(p))[0].lower()
                in {f.name.lower() for f in disc.files}]
    if not groups:
        # no assemblies: every geometry file is its own model (all its versions together)
        seen: dict[str, dict] = {}
        for p in geometry:
            clean = split_creo_version(os.path.basename(p))[0]
            g = seen.setdefault(clean.lower(), {"name": os.path.splitext(clean)[0], "files": []})
            g["files"].append(p)
        groups = list(seen.values())
    else:
        for p in geometry:
            clean = split_creo_version(os.path.basename(p))[0]
            existing = next((g for g in groups if g["name"].lower() == os.path.splitext(clean)[0].lower()), None)
            if existing:
                existing["files"].append(p)
            else:
                groups.append({"name": os.path.splitext(clean)[0], "files": [p]})
    # non-geometry leftovers (readme, .idx without a matching name) ride with the first (largest) model
    rest = [p for p in leftovers if p not in geometry]
    if rest and groups:
        groups[0]["files"].extend(rest)
    return groups
