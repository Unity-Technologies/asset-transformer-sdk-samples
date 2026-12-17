# CAD to Datasmith (experimental)

> **Experimental learning sample.** This shows how to build a custom exporter on the Asset Transformer SDK: how to read triangle data, world matrices, materials and metadata from the SDK scene. It is not a supported Datasmith exporter, and it has not yet been import-tested in Unreal Engine.

This sample converts a CAD model into an Unreal Datasmith scene (`.udatasmith`) that can be opened with Unreal's Datasmith importer.

The SDK has no Datasmith exporter, so the sample writes the format itself in plain Python. It uses no Epic code and no Unreal SDK.

## Requirements

- The Python environment set up in the [top-level README](../../../../README.md): Python 3.12 with `pxz`, and a licence server set in `.env`.
- numpy:

```powershell
pip install -r python\Windows\Exporters\CadToDatasmith\requirements.txt
```

## Usage

Run the command from the `python/Windows` folder.

```powershell
python Exporters\CadToDatasmith\cad_to_datasmith.py --input "shared\shared_models\SkidLoaderSolidworks\Skid Loader ASSM 11-4-21.SLDASM" --output _out\datasmith
```

The `--output` folder receives:

- `<name>.udatasmith`: the scene (XML).
- `<name>_Assets/`: one `.udsmesh` file per unique mesh.

| Option | Default | What it does |
| --- | --- | --- |
| `--input` | | A CAD file. For an assembly, give its top assembly file. |
| `--output` | | Output folder |
| `--name` | input file name | Scene name |
| `--up` | `y` | The CAD's up axis. It is turned into Unreal's Z-up. |
| `--optimise` | | Also run the reduction steps from the Import Optimize Export sample |
| `--keep-hidden` | | Keep hidden CAD nodes |

## How it works

| File | Role |
| --- | --- |
| `cad_to_datasmith.py` | Reads the SDK scene: import and tessellation, product tree, meshes, materials, metadata |
| `datasmith_writer.py` | Writes `.udatasmith` and `.udsmesh`. It has no SDK dependency. |

### Reading the SDK scene

`cad_to_datasmith.py` is the part to read if you are building your own exporter.

- **Import and tessellation:** the sample reuses `importModel` and `prepareModel` from the Import Optimize Export sample.
- **Triangle data:**
  - `polygonal.getMeshDefinition(mesh)` gives vertices, normals, triangles, quads, UV channels and submeshes.
  - Each submesh is a range of triangles and quads with its own material.
  - Quads are split into two triangles.
- **Placement:**
  - A part's world matrix is `scene.getGlobalMatrix(occurrence)` times `scene.getPartsTransforms([part])[0]`.
  - The part transform can carry the CAD unit scale: inches to millimetres for the SkidLoader model. If you leave it out, the geometry ends up in the wrong place.
- **Instancing:** a part mesh shared by several occurrences is written once, and each occurrence becomes an actor that points to it.
- **Materials:**
  - `material.getMaterialMainColor` gives a colour for every SDK material type.
  - A part without its own material uses `scene.getOccurrenceActiveMaterial`, which it inherits from the tree.
- **Metadata:** `scene.getMetadatasDefinitions` reads the CAD and PDM properties.
- **UVs:** Unreal needs texture coordinates. The sample keeps any UVs the CAD has and adds box-mapped ones with `algo.mapUvOnAABB` where there are none.

### Coordinate systems

| | Units | Handedness | Up axis |
| --- | --- | --- | --- |
| SDK scene | mm | right-handed | Y (most CAD) |
| Unreal | cm | left-handed | Z |

- **Points and normals** are mapped with a mirror that swaps the axes. For `--up y`, `(x, y, z)` becomes `(x, z, y)`.
- **Triangle order** stays as it is. This is the same convention other Datasmith writers use.
- **Actor transforms** become `C · M · C⁻¹`, where `C` is that axis mapping plus the mm-to-cm scale.

### The Datasmith files

The `.udatasmith` file is XML and holds the following:

- **Actor tree:**
  - An `ActorMesh` for each part and an `Actor` for each assembly, with world transforms.
  - Each `ActorMesh` points to a `StaticMesh` entry.
- **Materials:** one `UEPbrMaterial` per SDK material, with base colour, roughness and metallic constants. Transparent colours become translucent materials.
- **`MetaData` elements:** the CAD properties of each actor.

Each `.udsmesh` file is a small binary property stream that holds one `FRawMesh`:

- per-triangle material slots;
- vertex positions;
- wedge (triangle corner) indices, normals and UVs.

`datasmith_writer.py` documents the layout. It was written from public descriptions of the format, not from Epic code.

## Status and limitations

- **Imported in Unreal Engine 5.8.4.** The SkidLoader output imported without errors: 277 meshes and 536 actors, with materials, and the model assembled, upright and the right size. Before that, these checks were run without Unreal:
  - A separate reader parses every `.udsmesh` file against the layout, and its sizes add up.
  - All mesh, material and actor references resolve, and actor names are unique.
  - The world bounding box matches the SDK's bounding box for the same scene.
  - A rendering of the triangles placed by the actor transforms shows the assembled model.
- **Version warning is expected.** The file declares the Datasmith 4.24 schema (`SDK_VERSION` in `datasmith_writer.py`), the oldest one that has every element this sample writes, so that older Unreal versions can read it too. Newer Unreal versions warn about the old version and then import it normally.
- **No textures.** Materials carry constant colours only.
- **Metadata** is written as `MetaData` elements. Whether Unreal shows it on the actors still needs to be checked.
- **Lightmap UVs** are left for Unreal to generate.
- **Translucency** is a simple opacity constant.

### Checking it in Unreal

Use this to test your own output, and report what you find. The SkidLoader result above has not yet been checked for metadata on the actors.

1. Enable the **Datasmith Importer** plugin. It ships with Unreal Engine.
2. Choose **Import Datasmith** and pick the `.udatasmith` file.
3. Check the following:
   - **The import:** it finishes without errors in the Output Log.
   - **Assembly:** the model is assembled, upright and the right size. The SkidLoader is about 4.6 m long, 2.1 m wide and 1.9 m tall.
   - **Mirroring:** the model is not mirrored. Compare it with the CAD.
   - **Shading:** the colours are right and the shading is smooth. Black or inverted faces mean the normals or the triangle order are wrong.
   - **Product tree:** the outliner shows the CAD tree, and parts used more than once share one static mesh.
   - **Metadata:** select an actor and see whether its CAD properties are listed.

To script the same check from Unreal's Python console (also untested):

```python
import unreal
scene = unreal.DatasmithSceneElement.construct_datasmith_scene_from_file(r"C:\path\to\Skid_Loader_ASSM_11_4_21.udatasmith")
result = scene.import_scene("/Game/SkidLoader")
print("imported:", result.import_succeed, len(result.imported_actors), "actors,", len(result.imported_meshes), "meshes")
scene.destroy_scene()
```

### Licensing

The sample writes a file format and uses no Epic code. Opening the output needs Unreal Engine, which is covered by Epic's own licence terms.
