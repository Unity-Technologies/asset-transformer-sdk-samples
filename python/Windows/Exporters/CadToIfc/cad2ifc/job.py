"""One conversion: discover -> stage -> SDK load -> IFC write -> report.json."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field

from . import discover, events, sdkload
from .classify import Classifier
from .ifcwrite import IfcWriter

__version__ = "0.2.0"


@dataclass
class JobOptions:
    schema: str = "IFC4"
    preset: str = "medium"
    rules: str | None = None            # extra classification rules JSON
    skip_pattern: str | None = sdkload.DEFAULT_SKIP
    keep_hidden: bool = False
    include_metadata: bool = True
    site: str = "Site"
    building: str = "Building"
    storey: str = "Level 0"
    name: str | None = None             # override job / IFC name
    up_axis: str = "y"                  # up axis of the CAD scene: 'y' is rotated to IFC Z-up, 'z' is kept
    ifc: bool = True                    # write <name>.ifc
    formats: list[str] = field(default_factory=list)   # extra SDK exports by extension: glb, fbx, usdz, jt...


@dataclass
class JobResult:
    ok: bool
    ifc: str | None = None
    report: dict = field(default_factory=dict)


def run(input_path: str, output_dir: str, opts: JobOptions) -> JobResult:
    t0 = time.time()
    timings: dict[str, float] = {}
    report: dict = {"tool": "cad2ifc", "version": __version__, "input": os.path.abspath(input_path),
                    "schema": opts.schema, "preset": opts.preset, "warnings": []}
    os.makedirs(output_dir, exist_ok=True)
    stage_root = tempfile.mkdtemp(prefix="cad2ifc_")
    try:
        events.stage("licence", "Starting Asset Transformer SDK", 2)
        report["sdkVersion"] = sdkload.init_sdk()
        timings["init"] = time.time() - t0

        events.stage("discover", "Finding model files", 5)
        disc = discover.collect(input_path, sdkload.import_extensions())
        if not disc.files:
            raise RuntimeError("No importable CAD files found in the job")
        name = opts.name or disc.job_name
        discover.stage(disc, os.path.join(stage_root, "model"))
        report["files"] = [{"name": f.name, "source": f.source, "version": f.version} for f in disc.files]
        report["ignoredFiles"] = [os.path.basename(p) for p in disc.skipped]

        tops = resolve_tops(disc, opts, report)
        report["topLevel"] = tops
        events.emit("info", message=f"Top level: {', '.join(tops)}")
        timings["discover"] = time.time() - t0 - sum(timings.values())

        loader = sdkload.Loader(preset=opts.preset, skip_pattern=opts.skip_pattern, keep_hidden=opts.keep_hidden)
        model = loader.load([os.path.join(disc.stage_dir, t) for t in tops], name)
        report["skippedNodes"] = loader.skipped
        counts: dict[str, int] = {}
        for w in model.warnings:
            counts[w] = counts.get(w, 0) + 1
        report["warnings"].extend(w if n == 1 else f"{w} (x{n})" for w, n in counts.items())
        timings["sdk"] = time.time() - t0 - sum(timings.values())

        classifier = Classifier.from_file(opts.rules)
        outputs = []
        safe = _safe(name)

        def add_output(fmt: str, path: str):
            outputs.append({"format": fmt, "path": path, "bytes": os.path.getsize(path)})

        stats = None
        if opts.ifc:
            events.stage("write", f"Writing {opts.schema}", 60)
            writer = IfcWriter(schema=opts.schema, classifier=classifier, site=opts.site, building=opts.building,
                               storey=opts.storey, include_metadata=opts.include_metadata, up_axis=opts.up_axis,
                               application=f"Asset Transformer SDK samples: CAD to IFC {__version__}")
            ifc_path = os.path.join(output_dir, f"{safe}.ifc")
            stats = writer.write(model, ifc_path)
            add_output("ifc", ifc_path)
            report["ifc"] = ifc_path
            report["ifcBytes"] = os.path.getsize(ifc_path)
        timings["ifc"] = time.time() - t0 - sum(timings.values())

        if opts.formats:
            available = sdkload.export_formats()
            for i, fmt in enumerate(opts.formats):
                fmt = fmt.lower().lstrip(".")
                if fmt not in available:
                    report["warnings"].append(f"Export format '{fmt}' is not available in this SDK")
                    continue
                events.stage("export", f"Exporting {available[fmt]} (.{fmt})", 94 + 5 * i / len(opts.formats))
                path = os.path.join(output_dir, f"{safe}.{fmt}")
                try:
                    sdkload.export_scene(loader, path)
                    add_output(fmt, path)
                except Exception as e:
                    report["warnings"].append(f"Export to .{fmt} failed: {e}")
            timings["export"] = time.time() - t0 - sum(timings.values())

        report.update({"ok": True, "outputs": outputs, "stats": stats, "uniqueMeshes": len(model.meshes),
                       "elements": sum(1 for _ in model.nodes())})
        for w in report["warnings"]:
            events.warn(w)
        return JobResult(True, report.get("ifc"), report)
    except Exception as e:
        report.update({"ok": False, "error": f"{type(e).__name__}: {e}"})
        import traceback; report["traceback"] = traceback.format_exc()
        events.emit("error", message=report["error"])
        return JobResult(False, None, report)
    finally:
        timings["total"] = time.time() - t0
        report["timings"] = {k: round(v, 2) for k, v in timings.items()}
        with open(os.path.join(output_dir, "report.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, default=str)
        shutil.rmtree(stage_root, ignore_errors=True)


def resolve_tops(disc: discover.Discovery, opts: JobOptions, report: dict) -> list[str]:
    """Top-level files to import: assemblies nobody references, or every file when there are no assemblies.

    An assembly given as a single file is the only top level; the rest of its folder is only there for references.
    """
    if disc.chosen:
        chosen = next((f.name for f in disc.files if f.name.lower() == disc.chosen.lower()), None)
        if chosen:
            return [chosen]
    if not disc.assemblies:
        return [f.name for f in disc.files]
    events.stage("discover", f"Resolving top assembly among {len(disc.assemblies)}", 7)
    tree = assembly_tree(disc)
    tops = discover.pick_top_assemblies(tree)
    all_refs = set().union(*tree.values())
    skip = re.compile(opts.skip_pattern, re.IGNORECASE) if opts.skip_pattern else None
    unused = [f.name for f in disc.files if f not in disc.assemblies
              and os.path.splitext(f.name)[0].upper() not in all_refs
              and not (skip and skip.search(os.path.splitext(f.name)[0]))]
    if unused:
        report["warnings"].append(f"{len(unused)} part file(s) not used by any assembly: {', '.join(unused[:10])}")
    return tops


def assembly_tree(disc: discover.Discovery) -> dict[str, set[str]]:
    return {a.name: {n for raw in sdkload.subtree_names(disc.staged_path(a)) for n in discover.node_refs(raw)}
            for a in disc.assemblies}


def plan(input_dir: str) -> dict:
    """Split a folder of loose files into models: one group per top assembly (with every file it uses, all Creo
    versions, and its family-table/skeleton side files) and one group per standalone part. Used by the watcher
    for files dropped straight into the inbox instead of a model subfolder."""
    sdkload.init_sdk()
    disc = discover.collect(input_dir, sdkload.import_extensions())
    stage_root = tempfile.mkdtemp(prefix="cad2ifc_plan_")
    try:
        discover.stage(disc, stage_root)
        tree = assembly_tree(disc) if disc.assemblies else {}
        groups = discover.group_files(disc, tree)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
    return {"groups": groups}


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_. " else "_" for c in name).strip() or "model"
