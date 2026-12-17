# AGENTS Guide for Asset Transformer SDK Samples

## Big Picture
- Public samples for the Unity Asset Transformer SDK (Python package `pxz`, formerly Pixyz SDK). Each sample is a small, readable script that a customer copies and adapts. Clarity beats cleverness: prefer flat, commented code over abstractions.
- Layout (all Python lives in `python/Windows/`, which is the import root):
  - `ImportOptimiseExport/` -> the base pipeline: `importModel` -> `prepareModel` (repair CAD, repair mesh, tessellate) -> optional `optimiseModel` -> `exportModel`. Other samples reuse these functions.
  - `FolderWatcher/` -> polls `_input/`, runs the base pipeline per file, writes to `_output/`, optionally publishes to Asset Manager. Settings in `config.json`.
  - `ParallelProcessing/` -> PySide6 UI that starts one `pixyz_process.py` subprocess per file (one licence seat each).
  - `Exporters/` -> custom exporters for formats the SDK doesn't write. Each one reads the SDK scene and writes the format with a third-party library (`CadToIfc/` uses IfcOpenShell, `CadToDatasmith/` and `CadToStep/` write the format in plain Python). They are experimental learning samples, not supported exporters, and have their own `requirements.txt`. A part's world matrix is `scene.getGlobalMatrix(occurrence)` times `scene.getPartsTransforms([part])[0]`, because the part transform can carry the CAD unit scale.
  - `Importers/` -> custom importers for formats the SDK can't read. `OpenFlightImporter/` parses `.flt` in plain Python and builds the scene with `scene.createOccurrence`, `polygonal.createMeshFromDefinition`, `scene.createPartsFromMeshes`, PBR materials and `scene.addMetadataBlock`. Experimental learning sample, with its own `requirements.txt`. Check `io.getImportFormats()` before writing an importer: the SDK may already read the format.
  - `BillOfMaterials/` -> reads the product tree and CAD metadata and writes `bom_tree.csv` (multi-level, quantity per parent), `parts_list.csv` (total quantity per part number) and `bom.json`. Items are occurrences with their own part-number metadata (`scene.getComponent(occ, ComponentType.Metadata, False)`; the `False` stops it reading the prototype's). Skips personal/internal metadata (`SKIPPED_METADATA`).
  - `QAReport/` -> optimises a model with the `ImportOptimiseExport` functions and writes a before/after report (`report.md`, `report.html` with embedded images, `report.json`, `report.pdf` with `--pdf` via PySide6 `QTextDocument` + `QPdfWriter`). Checks are in `CHECKS`; exits 1 if one fails.
  - `PipelineAutomation/` -> a script for UPA "Execute custom script" (`upa_optimise.py`: no SDK init, argparse only, `/workspace/input` -> `/workspace/output`), a local runner that initialises the SDK first, a pipeline template and `build_pipeline.py`, which fills in action IDs and embeds the script. Action IDs differ per deployment; look them up rather than hardcoding them.
  - `shared/shared_utils/` -> `env.py` (env vars + optional `.env`), `pixyz_utils/` (SDK init and licence, stats, screenshots, hierarchy JSON, math helpers), `unity_cloud_utils/` (service-account init, Asset Manager upload).
  - `shared/shared_models/SkidLoaderSolidworks/` -> the sample CAD assembly, stored in Git LFS.
- `csharp/Windows/` -> C# versions of ImportOptimiseExport and FolderWatcher (net8.0, `PiXYZCSharpAPI` from Unity's Pixyz NuGet feed, set in `csharp/NuGet.config`). Shared code is in `csharp/Windows/shared/shared_utils/` (`Env.cs` mirrors `env.py`). Build with `dotnet build <project>`. In C#, build an `OccurrenceList` from handles with `new OccurrenceList(new uint[] { root })`: `new OccurrenceList(n)` is an empty list of size n.
- `tools/sdk-watch/` -> checks new `pxz` releases against these samples (static API diff, plus an optional licensed smoke test). See its README.

## Running
- Python 3.12 exactly (the SDK wheels are built for it). `pip install -r python/Windows/requirements.txt`; `pxz` installs from Unity's Pixyz package index listed in that file.
- Entry scripts add `python/Windows` to `sys.path` themselves, so run them directly: `python python/Windows/ImportOptimiseExport/import_optimise_export.py`.
- Local execution needs a licence: a node-locked licence, or a floating server from `AT_LICENSE_SERVER_HOST` / `AT_LICENSE_SERVER_PORT` (see `.env.example`). Without one, you can still write and syntax-check scripts, and run them in the cloud through the Pipeline Automation "Execute custom script" action.
- Check an edit against the SDK without a licence: `python tools/sdk-watch/sdk_watch.py --repo . --no-install` (needs a `pxz` venv, see the tool README). It flags calls to functions that don't exist, too many positional arguments and unknown keywords. It does not check the C# samples: after bumping `PiXYZCSharpAPI`, run `dotnet build` on both projects.

## SDK Conventions
- Initialise once per process: `pixyz_init.initPixyz()` (guarded) -> `pxz.initialize()` -> licence -> `needToken` for each token. Release with `pxz.release()` in long-lived tools.
- The scene is integer handles. Occurrence functions take lists: `algo.tessellate([root], maxSag, -1, -1)`, not `algo.tessellate(root, ...)`.
- `io.importScene(path)` returns the root occurrence. `io.exportScene(path, root)` picks the format from the extension.
- Scale tolerances to the model (`prepareModel` uses the AABB diagonal / 1000, capped at 0.1). CAD units are millimetres.
- Formats the SDK can export: `io.getExportFormats()`. In 2026.6 there is no IFC, STEP or Datasmith exporter, so those need a custom exporter (see `Exporters/`). There is no OpenFlight import, so that needs a custom importer (see `Importers/`).
- Use the current API names from the stubs in the installed `pxz` package (`site-packages/pxz/*.pyi`) or the [Python API docs](https://docs.unity.com/en-us/asset-transformer-sdk/2026.6/api/python/pxz_functions). Don't rely on memory of older Pixyz versions: signatures change between releases.

## Secrets and Data
- Never commit licence server hostnames, service-account keys, org or project IDs, or `.env`. Settings come from environment variables through `shared/shared_utils/env.py`; `.env.example` lists them. `config.json` keeps placeholder IDs (`ORG_ID`, `PROJ_ID`).
- This repository is planned to be public. Don't add customer models, names or screenshots of customer data. Use the SkidLoader model or freely licensed models.
- Sample output goes to `_output/` folders, which are git-ignored.

## Adding a Sample
- One folder per sample under `python/Windows/`, with a script that runs on its own and a section in `README.md` (what it shows, how to use it, licence warnings if it uses several seats).
- Reuse `pixyz_init.initPixyz()` and the `ImportOptimiseExport` functions rather than copying them.
- Run `tools/sdk-watch/sdk_watch.py` before committing, and run the sample once with a licence if you have one.
- Add a line to `CHANGELOG.md`.

## Related
- [Industry AI Workflows](https://github.com/Unity-Technologies/industry-ai-workflows): Claude Code plugins (`uat-mcp` for Asset Transformer, `uam-mcp` for Asset Manager, `upa-mcp` for Pipeline Automation). With `uat-mcp` installed, an agent can run `pxz` interactively (`run_python`, `import_file`, `take_screenshot`) to try a change before editing a sample. Its `at-scripting` skill has the full `pxz` API reference and optimisation recipes; `at-upa-scripting` covers the cloud custom-script variant.
- Unity Transform CLI (beta, coming soon): Asset Transformer operations from the [Unity CLI](https://docs.unity.com/en-us/unity-cli). Don't add samples that depend on it until it is public.
- [Pixyz Scheduler](https://github.com/Unity-Technologies/pixyz-scheduler): distributed job scheduling for the SDK.
