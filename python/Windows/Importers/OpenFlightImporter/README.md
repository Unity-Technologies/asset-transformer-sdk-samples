# OpenFlight importer (experimental)

> **Experimental learning sample.** This shows how to build a custom importer on the Asset Transformer SDK: parse a format the SDK can't read, then build the SDK scene yourself (occurrences, meshes, materials and metadata) through the API. It is not a supported OpenFlight importer.

This sample reads an OpenFlight file (`.flt`), the format used for flight and driving simulator databases. It builds an SDK scene from it and exports that scene in any format the SDK writes: glTF/GLB, USD/USDZ, FBX, `.pxz` and others.

The SDK version these samples target (2026.6) has no OpenFlight reader. The sample parses the file in plain Python. It needs no OpenSceneGraph or other third-party converter.

## Requirements

- The Python environment set up in the [top-level README](../../../../README.md): Python 3.12 with `pxz`, and a licence server set in `.env`.
- numpy:

```powershell
pip install -r python\Windows\Importers\OpenFlightImporter\requirements.txt
```

## Usage

Run the command from the `python/Windows` folder.

```powershell
python Importers\OpenFlightImporter\import_openflight.py --input path\to\model.flt --output _out\flt\model.glb
```

| Option | Default | What it does |
| --- | --- | --- |
| `--input` | | The `.flt` file. Its textures are looked for next to it, and in `textures/` or `Textures/` beside it. |
| `--output` | | The file to export. The extension picks the format: `.glb`, `.usdz`, `.fbx`, `.pxz`, … |
| `--lod-distance` | `0` | The viewing distance, in file units, used to pick one child of each LOD node. `0` picks the most detailed. |
| `--keep-all` | | Keep every LOD child and every switch state, instead of picking one. They overlap in the output. |
| `--up` | `y` | The up axis of the output. OpenFlight is Z-up, and glTF and most game engines are Y-up. |
| `--single-sided` | | Don't add back faces for faces that OpenFlight draws from both sides |

Converted textures are written to a `<output name>_textures` folder next to the output file.

## How it works

| File | Role |
| --- | --- |
| `flt_reader.py` | Parses the OpenFlight records into plain Python data: a tree of nodes with their polygons, and the colour, texture and material palettes. It has no SDK dependency. |
| `sgi_image.py` | Converts SGI textures (`.rgb`, `.rgba`, `.bw`, `.int`, `.inta`, `.sgi`) to PNG, because the SDK can't read SGI images. Uses only the Python standard library. |
| `import_openflight.py` | Builds the SDK scene from the parsed file and exports it |

### Reading the file

OpenFlight is a binary, big-endian stream of records. Each record starts with an opcode and a length. Push and pop records open and close a level of the tree.

`flt_reader.py` reads:

- the header, including the file units;
- the vertex palette;
- faces and mesh records with their vertex lists, local vertex pools and mesh primitives (triangle strips, fans, quad strips and indexed polygons);
- group, object, LOD, switch and DOF nodes, with their matrices, comments and long names.

A few details of the format catch people out:

- **Flag bits:** they are numbered from the most significant bit, so "bit 0" is `0x80000000`.
- **Vertex references:** they are byte offsets into the vertex palette, not indices.
- **Matrices:** they are written for row vectors. The SDK uses column vectors, so they are transposed.

### Building the SDK scene

`import_openflight.py` is the part to read if you are building your own importer.

- **Occurrences:**
  - Each kept OpenFlight node becomes an occurrence made with `scene.createOccurrence`, with its local matrix set by `scene.setLocalMatrix`.
  - A DOF node gets the local frame defined by its origin and axis points. The model is imported at its rest pose.
- **Meshes:**
  - A node's polygons become one mesh, built from a `polygonal.MeshDefinition` with `polygonal.createMeshFromDefinition`.
  - Polygons are split into triangle fans. There is one submesh per material.
  - Normals come from the file when it has them. Otherwise each face gets a flat normal.
  - `scene.createPartsFromMeshes` attaches the mesh to the occurrence.
- **Materials:**
  - One PBR material is made per combination of texture, material palette entry, face colour and transparency.
  - Textures are loaded with `material.importImage`.
  - The face colour times the material's diffuse colour becomes the albedo when there is no texture.
- **LOD and switch nodes:**
  - Formats such as glTF have no LOD or switch, so by default one child of each is kept.
  - For an LOD, that is the child whose range contains `--lod-distance`. For a switch, it is the children its current mask shows.
  - `--keep-all` keeps them all.
- **Units and up axis:**
  - The SDK works in millimetres.
  - The root occurrence's matrix scales the file units (metres, feet, …) to millimetres, then turns Z-up into Y-up.
  - The turn is a rotation, not a mirror, so the triangle winding is unchanged.
- **Metadata:**
  - Each occurrence gets a Metadata component (`scene.addMetadataBlock`). It holds its node type, comments, LOD ranges, switch masks, DOF limits and external reference file names.
  - The root also holds the header values.
  - With `ExportMetadata` on, this metadata is written as glTF `extras` or USD `customData`.

## Status and limitations

What has been checked, on the T-72 tank model from the OpenSceneGraph NPS tutorials. The model is public domain and is not included in this repository.

- **Default import:**
  - The file has 967 face and mesh records, 13 LODs, 1 switch and 2 DOFs.
  - The import gave 22 nodes, 5 meshes, 484 triangles, 4 materials and 4 textures.
  - The bounding box is about 9.7 m × 2.5 m × 3.9 m, the size of a real tank. It is Y-up.
- **Rendering:** a screenshot from the SDK viewer showed the textures the right way round, and the alpha shadow decals blended.
- **`--keep-all` with `--up z` to `.usdz`:** 59 nodes and 1,712 triangles, with Z kept as up.
- **`--lod-distance 1000`:** the far LODs only, 35 triangles.
- **Metadata:** the GLB's node `extras` hold the `flt.*` keys.

It has been tested on this one model. Other OpenFlight files may use records it doesn't read.

Limitations:

- **Records that are skipped or only listed:**
  - Instances (opcodes 61 and 62) are not read.
  - External references are listed in metadata but not loaded.
  - Light points, sounds, text, curves, clip regions and morph vertices are not read.
- **Not used from the file:**
  - per-vertex colours;
  - texture attribute (`.attr`) files: wrap modes, filters and real-world sizes.
- **Simplified materials:** a textured face shows its texture alone, not the texture times the face colour.
- **Rest pose only:** DOF and switch nodes are kept in the metadata but not animated.
- **Wasteful geometry:** vertices are not shared between polygons, and the same geometry under two nodes is written twice.
- **Slow for large databases:** the reader is plain Python.
