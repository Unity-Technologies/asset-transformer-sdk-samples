# Changelog

## Unreleased
### Changed
- Renamed to Asset Transformer SDK samples (formerly Pixyz SDK samples). Updated documentation links and the Backstage catalog entry.
- Tested with Asset Transformer SDK (`pxz`) 2026.6.0.0, Python 3.12 and Unity Cloud SDK 0.10.11. Versions are now pinned in `requirements.txt`.
- Licence server and Unity Cloud service-account settings now come from environment variables or a `.env` file (see `.env.example`) instead of being edited into the scripts.
- The licence server type is explicit (`FLEXLM` by default, `AT_LICENSE_SERVER_TYPE=unity` for a Unity licensing server).
- Sample scripts run from any folder; Folder Watcher resolves its folders relative to `config.json`.
- Import Optimize Export writes screenshots, hierarchy JSON and the GLB to `ImportOptimiseExport/_output` instead of the shared models folder.

### Fixed
- Folder Watcher no longer uses 100% of a CPU core while waiting for files.
- Folder Watcher `"optimization": "False"` was treated as true. `config.json` now uses JSON booleans (the old strings still work).
- The SDK is initialised once per process instead of once per file in Folder Watcher.
- C# samples: occurrence lists were created empty (`new OccurrenceList(root)` makes a list of that size), so stats, screenshots and optimisation ran on nothing. The vector cross product returned a wrong z component.
- Folder Watcher (Python): each file's export included every file processed before it. The scene is now cleared after each file, also when the conversion fails.
- C# Folder Watcher: files were processed before they finished copying, only files matching the output extensions were picked up, the config path assumed a fixed working directory, and each file's export included every file processed before it.

### Added
- `AGENTS.md` for coding agents, with links to Industry AI Workflows and the upcoming Unity Transform CLI.
- `Exporters/CadToIfc`: an experimental custom-exporter sample that converts CAD to IFC with IfcOpenShell. Opens in web-ifc with the same size as the source.
- `Exporters/CadToDatasmith`: an experimental custom-exporter sample that writes an Unreal Datasmith scene in plain Python. Imports in Unreal Engine 5.8.4.
- `Exporters/CadToStep`: an experimental custom-exporter sample that writes a faceted STEP file (AP214) in plain Python. Opens in FreeCAD 26.3 (OpenCascade).
- `Importers/OpenFlightImporter`: an experimental custom-importer sample that reads OpenFlight (`.flt`) files in plain Python and builds the SDK scene through the API.
- `BillOfMaterials`: writes a multi-level BOM and a flat parts list (CSV and JSON) from the product tree and CAD metadata, with quantities, triangle counts, sizes and materials.
- `QAReport`: optimises a model and writes a before/after QA report as Markdown, HTML and PDF, with checks, numbers, timings and screenshots.
- `PipelineAutomation`: runs an SDK script in Unity Pipeline Automation ("Execute custom script"), with a pipeline template, a builder that fills in action IDs, and step-by-step REST instructions.
- `tools/sdk-watch`: checks new SDK releases against the samples.
- `csharp/`: C# versions of Import Optimise Export and Folder Watcher, updated to `PiXYZCSharpAPI` 2026.6.0.0 and .NET 8. `csharp/NuGet.config` adds the Pixyz NuGet feed, and the licence comes from the same environment variables or `.env` as the Python samples.
