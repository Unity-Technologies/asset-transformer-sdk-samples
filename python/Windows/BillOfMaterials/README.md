# Bill of materials

Read a CAD assembly's product tree and metadata and write a bill of materials (BOM): what the model is made of, how many of each part it uses, and each part's triangle count, size, materials and CAD properties. Use it to check a conversion against the engineering BOM, to plan which parts to optimise, or to feed a spreadsheet or a database.

This is an experimental learning sample. CAD tools store part numbers and properties differently, so expect to adapt the rules for your data.

## Run it

From the repository root, with the environment set up as in the main README:

```powershell
python python/Windows/BillOfMaterials/bill_of_materials.py
```

| Option | Default | What it does |
|---|---|---|
| `--input` | the Skid Loader sample assembly | CAD assembly to read |
| `--output-dir` | `BillOfMaterials/_output` | Where the files go |
| `--part-number-key` | found automatically | Metadata name that holds the part number |
| `--all-metadata` | off | Also write the metadata that is left out by default (see below) |

## Output

| File | What it is |
|---|---|
| `bom_tree.csv` | Multi-level BOM. One row per component per parent, with an item number (`1.2.5`), level, indented name and quantity. Identical siblings are one row: the wheel assembly has one "Lug Nut" row with quantity 32. |
| `parts_list.csv` | Flat parts list. One row per part number with the total quantity in the whole model, multiplied through the levels (8 per wheel x 4 wheels = 32). Sorted by quantity. |
| `bom.json` | The same tree as JSON, with each item's metadata. |

Both CSVs have the same columns after the quantity: type (assembly or part), triangles for one instance, size X/Y/Z in mm, materials, then one column per metadata name. They are written as UTF-8 with a byte order mark, so Excel opens them with the right characters.

On the Skid Loader the BOM has 206 components and 149 unique part numbers, four levels deep. The most used part is the lug nut (32). The run takes about 35 seconds, most of it repairing and tessellating the CAD.

## How it works

1. Import the model and prepare it with `prepareModel` from `ImportOptimiseExport` (repair and tessellate), so triangle counts and sizes mean something.
2. Find the metadata that holds the part number: the first name that contains "part number", "part no" or "item number", ignoring case, spaces, dashes and underscores. For SolidWorks that is `SW-BOM Part Number(BOM Part Number)`. Pass `--part-number-key` to choose it yourself.
3. Walk the product tree with `scene.getChildren`. An occurrence with a part number is a BOM item. The bodies under it are its geometry, and occurrences without a part number (configuration nodes, wrappers) are skipped but their children are kept. If the model has no part numbers at all, every named occurrence is an item, identified by its name without the instance number (`Rim-2` becomes `Rim`).
4. For each item, read its own metadata (`scene.getComponent(occurrence, ComponentType.Metadata, False)` and `scene.getMetadatasDefinitions`), its triangle count (`scene.getPolygonCount`), its bounding box (`scene.getAABB`) and its materials (`scene.getMaterialsFromSubtree`).
5. Group siblings with the same part number and count them, then multiply the counts down the tree for the parts list.

## Things to know

- **Metadata left out by default.** `UniqueID`, `FilePath`, `Last Saved By` and `Folder Name` are not written: IDs are noise, and the others can show people's names and internal folder paths. Change `SKIPPED_METADATA` or pass `--all-metadata`.
- **Sizes are world-space bounding boxes.** They depend on how the part is turned in the assembly, so the same part can show different X, Y and Z in different places. Components with no geometry (sketches, empty parts) have empty size cells and 0 triangles.
- **Grouping is by part number only.** Two configurations of a part with the same part number are counted together. Add the configuration to the key in `make_item` if you need them apart.
- **Mirrored or renamed parts** keep the part number the CAD tool gave them. In the Skid Loader the mirrored track parts are called `Part1` to `Part5`, because that is what the file says.
