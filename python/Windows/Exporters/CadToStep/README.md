# CAD to faceted STEP (experimental)

> **Experimental learning sample.** This shows how to build a custom exporter on the Asset Transformer SDK: how to read each part's triangles and world placement from the SDK scene and write them in another format. It is not a supported STEP exporter.

This sample converts a CAD model into a faceted STEP file (`.stp`, ISO 10303-21, AP214).

"Faceted" means the solids are made of flat triangles, not exact curved surfaces. The file suits a tool that needs STEP solids for a model that is already tessellated. It is not a way to exchange exact CAD geometry.

The SDK version these samples target (2026.6) has no STEP exporter, so the sample writes the format itself in plain Python.

## Requirements

- The Python environment set up in the [top-level README](../../../../README.md): Python 3.12 with `pxz`, and a licence server set in `.env`.
- numpy:

```powershell
pip install -r python\Windows\Exporters\CadToStep\requirements.txt
```

## Usage

Run the command from the `python/Windows` folder.

```powershell
python Exporters\CadToStep\cad_to_step.py --input "shared\shared_models\SkidLoaderSolidworks\Skid Loader ASSM 11-4-21.SLDASM" --output _out\step\SkidLoader.stp
```

| Option | Default | What it does |
| --- | --- | --- |
| `--input` | | A CAD file. For an assembly, give its top assembly file. |
| `--output` | | The `.stp` file to write |
| `--name` | input file name | Name of the root assembly |
| `--up` | `y` | The CAD's up axis. STEP readers take +Z as up, so a Y-up model is turned to Z-up. |
| `--optimise` | | Also run the reduction steps from the Import Optimize Export sample. The file gets smaller, but decimation opens most bodies, so they become open shells instead of solids. |
| `--weld-tolerance` | `0.001` | Vertices closer than this (in mm) are merged |
| `--keep-hidden` | | Keep hidden CAD nodes |

## How it works

| File | Role |
| --- | --- |
| `cad_to_step.py` | Reads the SDK scene: import and tessellation, each part's triangles and world matrix |
| `step_writer.py` | Turns triangles into STEP solids and writes the file. It has no SDK dependency. |

### Reading the SDK scene

`cad_to_step.py` is the part to read if you are building your own exporter.

- **Import and tessellation:** the sample reuses `importModel` and `prepareModel` from the Import Optimize Export sample. `prepareModel` sews the CAD with `algo.repairCAD` before it tessellates. Sewing is what lets each body come out watertight, so it can become a solid.
- **Triangle data:**
  - `polygonal.getMeshDefinition(mesh)` gives the vertices, triangles and quads.
  - The SDK keeps planar four-sided faces as quads, so read `quadrangles` as well as `triangles`, and split each quad into two triangles.
- **Placement:**
  - A part's world matrix is `scene.getGlobalMatrix(occurrence)` times `scene.getPartsTransforms([part])[0]`.
  - The part transform can carry the CAD unit scale: inches to millimetres for the SkidLoader model. If you leave it out, the geometry ends up in the wrong place.
  - The sample writes the vertices in world coordinates (millimetres).
- **Up axis:** most CAD in the SDK scene is Y-up, but STEP readers, the SDK's own STEP import included, take +Z as up. For `--up y` the sample turns the model by +90° about X: `(x, y, z)` becomes `(x, -z, y)`. That is a rotation, not a mirror, so the triangle order is unchanged.

### From triangles to STEP solids

`step_writer.py` does this for each part:

1. **Weld:** vertices in the same `--weld-tolerance` grid cell are merged. Tessellators duplicate vertices along CAD face edges, and triangles must share edges before a closed body can be recognised.
2. **Split into bodies:** triangles that share edges are grouped into bodies.
3. **Orient:** triangles are flipped so that neighbours cross each shared edge in opposite directions.
4. **Check:** a body with no boundary, non-manifold or misoriented edges is closed. If its signed volume is negative, it is turned the right way out.
5. **Write:**
   - A closed body becomes a `MANIFOLD_SOLID_BREP` with one planar `ADVANCED_FACE` per triangle.
   - Any other body becomes an `OPEN_SHELL` in a `SHELL_BASED_SURFACE_MODEL`.

The file has one root assembly with one `PRODUCT` per part, placed at the identity transform.

## Status and limitations

What has been checked, on the SkidLoader model:

- **Without `--optimise`:**
  - 333 parts, 686,268 faces and a 555 MB file.
  - 434 bodies became closed solids and 13 open shells.
- **With `--optimise`:** about 214,000 faces and a 176 MB file. Decimation opens most bodies, so only 24 became solids.
- **File structure:** a separate reader checked the header and found that every `#` reference points to an entity in the file.
- **Round trip:**
  - The SDK re-imported the `--optimise` file and tessellated it.
  - It got back the same 308 parts and the same face count.
  - The bounding box matched the source scene's to 0.1 mm.

- **Another CAD tool:** FreeCAD 26.3, whose STEP reader is OpenCascade, opened the file without `--optimise`.
  - It read the 434 solids and 686,268 faces, with the same bounding box.
  - Every solid has a closed shell and a positive volume.
  - It flags 10 solids as invalid: "Self-intersecting wire" and "Unorientable shape". The cause is zero-area sliver triangles, whose three corners lie on one line (see Limitations). FreeCAD's shape repair (`Shape.fix`) makes all 10 valid.
  - Loading the 555 MB file took about 10 minutes.

Please also check the output in the tool you plan to use.

Limitations:

- **No exact geometry.** Every face is a flat triangle, and the file is large: each triangle takes about 17 STEP entities.
- **No colours or layers.** Materials and metadata are not written.
- **Flat product tree.** Every part sits directly under the root assembly, and parts used more than once are written once per occurrence.
- **Open bodies.** Sheet bodies, and any body that did not tessellate watertight, are written as open shells, not solids.
- **Slow for large models.** The topology steps are plain Python.
- **Sliver triangles are kept.** A zero-area triangle stays in the shell, because removing it would leave a hole and turn the solid into an open shell. Strict checkers such as OpenCascade's report these solids as invalid, and their own repair fixes them. Removing slivers properly means collapsing the short edge and joining the neighbouring triangles, which this sample does not do.
