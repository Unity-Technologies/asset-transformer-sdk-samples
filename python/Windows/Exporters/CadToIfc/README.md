# CAD to IFC (experimental)

> **Experimental learning sample.** This shows how to build a custom exporter on the Asset Transformer SDK. It is not a supported IFC exporter: check the output in your own BIM tools before relying on it.

This sample converts a CAD model (a single file, or a folder holding an assembly and its parts) into an IFC file for BIM tools. It works in two steps:

1. The Asset Transformer SDK reads and tessellates the CAD.
2. [IfcOpenShell](https://ifcopenshell.org/) writes the IFC.

The same run can also write any of the SDK's own export formats (GLB, FBX, USD, JT and others).

The SDK has no IFC exporter of its own. This sample shows how to build a custom exporter: walk the SDK scene (tree, meshes, materials and metadata) and write the target format with a third-party library. `cad2ifc/sdkload.py` is the part to read for that:

- **Triangle data:** `polygonal.getMeshDefinition` gives vertices, normals, triangles, quads and per-material submeshes.
- **Placement:** a part's world matrix is `scene.getGlobalMatrix(occurrence)` times `scene.getPartsTransforms([part])[0]`. The part transform can carry the CAD unit scale (inches to millimetres for this SolidWorks model), so leaving it out puts the geometry in the wrong place.
- **Materials and metadata:** `scene.getOccurrenceActiveMaterial`, `material.getMaterialMainColor` and `scene.getMetadatasDefinitions`.

## Requirements

- The Python environment set up in the [top-level README](../../../../README.md): Python 3.12 with `pxz`, and a licence server set in `.env`.
- IfcOpenShell and numpy:

```powershell
pip install -r python\Windows\Exporters\CadToIfc\requirements.txt
```

## Usage

Run the commands from the `python/Windows` folder.

```powershell
python Exporters\CadToIfc\cad_to_ifc.py --input shared\shared_models\SkidLoaderSolidworks --output _out\skidloader
```

The `--output` folder receives:

- `<name>.ifc`
- `report.json`: element counts, warnings and timings.
- Any extra formats you asked for.

| Option | Default | What it does |
| --- | --- | --- |
| `--input` | | A CAD file, or a folder whose files form one model. An assembly file brings the other files in its own folder with it, so its parts are found; pass the folder if the parts are in subfolders |
| `--output` | | Output folder |
| `--schema` | `IFC4` | `IFC4` or `IFC4X3` |
| `--preset` | `medium` | Tessellation quality: `low`, `medium` or `high` |
| `--name` | folder or file name | IFC project name |
| `--rules` | | Your own classification rules, tried before the built-in ones (see `rules.example.json`) |
| `--formats` | | Extra SDK exports as a comma-separated list, e.g. `glb,usdz,fbx` |
| `--no-ifc` | | Write only the `--formats` outputs |
| `--up` | `y` | The CAD's up axis. `y` is rotated to IFC's Z-up. |
| `--site`, `--building`, `--storey` | `Site`, `Building`, `Level 0` | Names for the spatial structure |
| `--skip` | skeleton models | Regex of node names to leave out (`''` keeps everything) |
| `--keep-hidden` | | Keep hidden CAD nodes |
| `--no-metadata` | | Leave out `Pset_CadMetadata` |
| `--json-events` | | Print machine-readable progress on stdout, for a watcher or UI |
| `--plan` | | Only print how the files in `--input` split into models |
| `--list-formats` | | Print the SDK's export formats |

### Loose files

When `--input` is a folder of loose files, the sample groups them into models before converting:

- **Assemblies:** each top assembly becomes one model, together with every file it references.
- **Standalone parts:** each part that no assembly uses becomes its own model.
- **Creo files:** only the newest `name.prt.N` and `name.asm.N` are used.

`--plan` shows the grouping without converting anything.

## What the IFC contains

- **Spatial structure:** Project > Site > Building > Storey, in millimetres.
- **Product tree:** the CAD tree is kept as `IfcElementAssembly` aggregates. Family and instance names are split, so `BRK100-A<BRK100>` becomes Name `BRK100-A` and ObjectType `BRK100`.
- **Classification:** each part is classified by its standard number and description:
  - DIN/ISO bolts, screws, nuts, washers, rivets and pins become `IfcMechanicalFastener`.
  - Brackets, clips and fixings become `IfcDiscreteAccessory`.
  - Plates become `IfcPlate`.
  - Profiles and rails become `IfcMember`.
  - Anything else becomes `IfcBuildingElementProxy`.
- **Geometry:** `IfcTriangulatedFaceSet` with the CAD colours. Each unique part mesh is stored once and reused through `IfcMappedItem`.
- **Property sets:**
  - `Pset_CadSource`: source file, tree path and SDK version.
  - `Pset_CadMetadata`: every CAD and PDM parameter on the part (description, revision, material and so on).
- **Stable ids:** GlobalIds are derived from the tree path. Re-converting a model keeps them, so BIM tools can track changes between versions.

## Classification rules

Rules in a `--rules` JSON file are tried before the built-in ones. Each rule has these keys:

- `pattern`: a regex matched against the part's name and description.
- `ifc`: the IFC class to assign.
- `type`: optional predefined type.
- `objectType`: optional, used with `USERDEFINED`.

```json
[
  {"pattern": "\\bHANDRAIL\\b", "ifc": "IfcRailing", "type": "HANDRAIL"},
  {"pattern": "\\bGUIDE RAIL\\b", "ifc": "IfcMember", "type": "USERDEFINED", "objectType": "GUIDE RAIL"}
]
```

`rules.example.json` is a complete example.

## Code layout

| File | Role |
| --- | --- |
| `cad_to_ifc.py` | Command line |
| `cad2ifc/discover.py` | Groups input files into models, finds top assemblies and Creo versions |
| `cad2ifc/sdkload.py` | SDK import, tessellation, and reading the tree, meshes, colours and metadata |
| `cad2ifc/classify.py` | Name and standard-number rules that pick the IFC class |
| `cad2ifc/ifcwrite.py` | IfcOpenShell writer: spatial structure, mapped geometry, property sets |
| `cad2ifc/job.py` | Runs one conversion end to end and writes `report.json` |

## Limitations

- **Geometry is tessellated.** The IFC stores meshes, not exact B-rep solids.
- **Missing components:** a component whose file was not supplied is kept as an element without geometry and reported as a warning.
- **What has been checked**, on the SkidLoader SolidWorks assembly in `shared_models`:
  - `ifcopenshell.validate` finds no schema issues.
  - The IFC's world bounding box matches the SDK's bounding box for the same scene.
  - [web-ifc](https://github.com/ThatOpen/engine_web-ifc) 0.0.81, a reader that shares no code with IfcOpenShell, opens it as IFC4 and finds the same bounding box (2.063 × 1.906 × 4.637 m) and 333 parts with geometry, from both the folder and the top `.SLDASM` as `--input`. Its triangle count is higher than the report's because it counts every placed copy of a shared mesh, and the report counts each shared mesh once.
  - Importing the IFC back into the Asset Transformer SDK 2026.6 gives the same bounding box, all 339 parts and the same triangle count as web-ifc (903,649).
  - It has not been checked in a BIM authoring tool. Do that before relying on the output.
