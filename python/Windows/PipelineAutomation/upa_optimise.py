"""Pipeline Automation "Execute custom script" sample: CAD -> optimised GLB.

This file is the script body of an Execute custom script step. Pipeline
Automation runs it in a managed container where the Asset Transformer SDK is
already initialised and licensed, so it has:
  - no pxz.initialize() and no licence code;
  - argparse as its only input. The step's `parameters` string becomes the
    command line, and template expressions such as {{inputParameters.ratio}}
    are resolved there, not inside this script;
  - /workspace/input for the files the Get asset step downloaded, and
    /workspace/output for what the Add file step will upload.

It cannot write to Asset Manager: the pipeline does that with Create asset and
Add file steps after it (see pipeline.template.json).

To try it on your machine first, run run_local.py, which initialises the SDK
and then calls main() here.
"""

import argparse
import json
import os
import time

from pxz import algo, core, io, scene

# Assembly files are tried first, so an assembly is imported with its parts
# rather than one part on its own.
ASSEMBLY_EXTS = (".sldasm", ".catproduct", ".iam", ".asm", ".prt", ".3dxml", ".plmxml")
PART_EXTS = (".step", ".stp", ".jt", ".igs", ".iges", ".x_t", ".x_b", ".sat", ".catpart",
             ".sldprt", ".ipt", ".3dm", ".fbx", ".obj", ".gltf", ".glb", ".usd", ".usdz", ".ifc")

# Tessellation presets. sag_ratio is the chord error relative to the model's
# bounding box: lower is finer.
QUALITY = {
    "low":    {"max_sag": 0.5,  "sag_ratio": 0.0008, "max_angle": 25.0},
    "medium": {"max_sag": 0.1,  "sag_ratio": 0.0003, "max_angle": 15.0},
    "high":   {"max_sag": 0.05, "sag_ratio": 0.0001, "max_angle": 10.0},
}


def find_input(input_dir, file_name=None):
    """Return the file to import.

    With --file, that file. Otherwise the largest assembly file, because the
    top assembly of a CAD folder is usually the biggest one and sub-assemblies
    sit next to it. With no assembly, the first CAD or mesh file.
    """
    found = []
    for folder, _, files in os.walk(input_dir):
        for name in sorted(files):
            found.append(os.path.join(folder, name))
    if file_name:
        for path in found:
            if os.path.basename(path).lower() == os.path.basename(file_name).lower():
                return path
        raise FileNotFoundError(f"{file_name} is not under {input_dir}")
    assemblies = [p for p in found if p.lower().endswith(ASSEMBLY_EXTS)]
    if assemblies:
        return max(assemblies, key=os.path.getsize)
    for path in found:
        if path.lower().endswith(PART_EXTS):
            return path
    raise FileNotFoundError(f"No CAD or mesh file found under {input_dir}: {found}")


def stats(root):
    return {
        "triangles": scene.getPolygonCount([root], asTriangleCount=True),
        "parts": len(scene.getPartOccurrences(root)),
    }


def optimise(root, quality, ratio):
    tess = QUALITY[quality]
    print(f"Tessellating ({quality}: {tess})")
    # A CAD import is BREP surfaces: tessellate first so there are triangles to decimate.
    algo.tessellateRelativelyToAABB(
        [root],
        maxSag=tess["max_sag"],
        sagRatio=tess["sag_ratio"],
        maxLength=-1,
        maxAngle=tess["max_angle"],
        createNormals=True,
        uvMode=algo.UVGenerationMode.NoUV,
        uvChannel=0,
        uvPadding=0.0,
        createTangents=False,
        createFreeEdges=False,
        keepBRepShape=False,
        overrideExistingTessellation=False,
    )
    after_tessellation = stats(root)
    print(f"After tessellation: {after_tessellation}")

    if ratio < 1.0:
        # decimateTarget takes a percentage: 50.0 keeps half the triangles.
        print(f"Decimating to {ratio * 100:.0f}% of the triangles")
        algo.decimateTarget([root], ["ratio", ratio * 100.0])
    return after_tessellation


def main(argv=None):
    parser = argparse.ArgumentParser(description="Import CAD, tessellate, decimate, export.")
    parser.add_argument("--input-dir", default="/workspace/input", help="Folder the Get asset step downloaded to")
    parser.add_argument("--output-dir", default="/workspace/output", help="Folder the Add file step uploads")
    parser.add_argument("--quality", choices=sorted(QUALITY), default="medium", help="Tessellation preset")
    parser.add_argument("--ratio", type=float, default=0.5, help="Share of triangles to keep, 0-1 (1 = no decimation)")
    parser.add_argument("--format", default="glb", help="Export extension, for example glb, fbx or usdz")
    parser.add_argument("--file", default=None, help="File to import, by name (default: the largest assembly)")
    parser.add_argument("--name", default=None, help="Output file name without extension (default: input file name)")
    args = parser.parse_args(argv)
    print(f"Arguments: {vars(args)}")
    print(f"Asset Transformer SDK {core.getVersion()}")

    if not 0.0 < args.ratio <= 1.0:
        parser.error("--ratio must be between 0 and 1")

    start = time.time()
    source = find_input(args.input_dir, args.file)
    print(f"Importing {source}")
    root = io.importScene(source)
    imported = stats(root)

    tessellated = optimise(root, args.quality, args.ratio)
    final = stats(root)
    print(f"Final: {final}")

    os.makedirs(args.output_dir, exist_ok=True)
    name = args.name or os.path.splitext(os.path.basename(source))[0]
    output = os.path.join(args.output_dir, f"{name}.{args.format.lstrip('.')}")
    print(f"Exporting {output}")
    io.exportScene(output, root)

    # A small report next to the model: Add file uploads it too, and it is
    # easy to read back from the job's output.
    report = {
        "source": os.path.relpath(source, args.input_dir),
        "output": os.path.basename(output),
        "sdkVersion": core.getVersion(),
        "settings": {"quality": args.quality, "ratio": args.ratio},
        "imported": imported,
        "tessellated": tessellated,
        "final": final,
        "seconds": round(time.time() - start, 1),
    }
    with open(os.path.join(args.output_dir, f"{name}.report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report))
    return report


if __name__ == "__main__":
    main()
