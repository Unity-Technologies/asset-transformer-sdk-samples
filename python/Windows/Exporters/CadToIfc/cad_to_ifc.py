"""CAD -> IFC with the Asset Transformer SDK and IfcOpenShell.

The SDK has no IFC exporter, so this sample reads the CAD product tree, tessellates it with
the SDK, and writes the IFC itself with IfcOpenShell:

    python cad_to_ifc.py --input <CAD file or folder> --output <folder> [--schema IFC4|IFC4X3] [--preset medium]
    python cad_to_ifc.py --input <folder> --output <folder> --formats glb,usdz   (also export through the SDK)
    python cad_to_ifc.py --plan --input <folder>                                 (how loose files split into models)
    python cad_to_ifc.py --list-formats

A folder is treated as one model (for example an assembly plus its part files).
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# this sample's package, and the samples root (python/Windows) for shared.shared_utils
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from cad2ifc import events, job, sdkload  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", help="CAD file, or folder whose files form one model")
    ap.add_argument("--output", help="folder for <name>.ifc and report.json")
    ap.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    ap.add_argument("--preset", default="medium", choices=list(sdkload.PRESETS))
    ap.add_argument("--name", help="IFC/project name (default: folder or file name)")
    ap.add_argument("--rules", help="extra classification rules JSON, tried before the built-ins (see rules.example.json)")
    ap.add_argument("--skip", default=sdkload.DEFAULT_SKIP, help="regex of node names to leave out ('' keeps all)")
    ap.add_argument("--keep-hidden", action="store_true")
    ap.add_argument("--no-metadata", action="store_true", help="omit Pset_CadMetadata")
    ap.add_argument("--up", default="y", choices=["y", "z"], help="CAD up axis (y: rotate to IFC Z-up, default)")
    ap.add_argument("--site", default="Site")
    ap.add_argument("--building", default="Building")
    ap.add_argument("--storey", default="Level 0")
    ap.add_argument("--json-events", action="store_true", help="machine-readable progress on stdout")
    ap.add_argument("--no-ifc", action="store_true", help="skip the IFC (only the --formats outputs)")
    ap.add_argument("--formats", default="", help="extra SDK exports, comma separated extensions: glb,fbx,usdz,jt...")
    ap.add_argument("--plan", action="store_true", help="only print how the files in --input split into models")
    ap.add_argument("--list-formats", action="store_true", help="print the SDK's export formats")
    a = ap.parse_args(argv)

    events.enable(a.json_events)
    if a.list_formats:
        sdkload.init_sdk()
        print(json.dumps(sdkload.export_formats(), indent=2))
        return 0
    if a.plan:
        if not a.input:
            ap.error("--plan needs --input")
        print(json.dumps(job.plan(a.input), indent=2))
        return 0
    if not a.input or not a.output:
        ap.error("--input and --output are required")

    opts = job.JobOptions(schema=a.schema, preset=a.preset, rules=a.rules, skip_pattern=a.skip or None,
                          keep_hidden=a.keep_hidden, include_metadata=not a.no_metadata, site=a.site,
                          building=a.building, storey=a.storey, name=a.name, up_axis=a.up, ifc=not a.no_ifc,
                          formats=[f.strip() for f in a.formats.split(",") if f.strip()])
    res = job.run(a.input, a.output, opts)
    events.emit("done" if res.ok else "failed", ok=res.ok, ifc=res.ifc, report=os.path.join(a.output, "report.json"),
                stats=res.report.get("stats"), error=res.report.get("error"),
                warnings=len(res.report.get("warnings", [])), seconds=res.report.get("timings", {}).get("total"))
    return 0 if res.ok else 2


if __name__ == "__main__":
    sys.exit(main())
