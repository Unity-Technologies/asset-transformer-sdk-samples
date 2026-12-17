# Asset Transformer SDK Samples

Samples to help you get started with the **Unity Asset Transformer SDK** (formerly Pixyz SDK): import CAD and 3D data, prepare and optimise it, and export it, from a single script up to folder watchers and parallel processing.

- **[Import Optimize Export](#import-optimize-export)**
- **[Folder Watcher](#folder-watcher)**
- **[Parallel Processing](#parallel-processing)**
- **[Pixyz Scheduler](#pixyz-scheduler)**
- **[C# samples](#c-samples)**
- **[Working with AI agents](#working-with-ai-agents)**

## Documentation
* [Asset Transformer SDK manual](https://docs.unity.com/en-us/asset-transformer-sdk) (always the latest version)
* [Asset Transformer SDK Python API](https://docs.unity.com/en-us/asset-transformer-sdk/2026.6/api/python/pxz_functions)
* [Unity Cloud Asset Manager Python SDK](https://docs.unity.com/cloud/en-us/asset-manager/python-sdk)

## Compatibility

| Samples | Asset Transformer SDK (`pxz`) | Python | Unity Cloud SDK |
|---|---|---|---|
| current `main` | 2026.6.0.0 | 3.12 | 0.10.11 |

`tools/sdk-watch` checks each new SDK release against these samples (see [tools/sdk-watch/README.md](tools/sdk-watch/README.md)). The version in `requirements.txt` is the last one tested.

## Python Setup
### Prerequisites
* Python **3.12** (the SDK is built for 3.12)
* [Git LFS](https://git-lfs.github.com/), for the sample CAD models
* An Asset Transformer licence: a floating licence server, or a node-locked licence on the machine

### Setup Instructions

1. Clone the repository with Git LFS installed. The example below uses GitHub Desktop by pasting the repository URL.

   <img src="documentation/img/git_clone_1.png" alt="git clone https link" width="350">
   <img src="documentation/img/git_clone_2.png" alt="git client gui" width="350">

2. Create a virtual environment and install the requirements:
   ```powershell
   cd python/Windows
   py -3.12 -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Configure your licence. Copy `.env.example` at the root of the repository to `.env` and fill it in, or set the same names as environment variables:
   ```
   AT_LICENSE_SERVER_HOST=your-license-server
   AT_LICENSE_SERVER_PORT=27000
   ```
   No settings or secrets are stored in the scripts, and `.env` is git-ignored.
4. Run a sample script directly, from any folder, for example `python ImportOptimiseExport/import_optimise_export.py`. Each script adds `python/Windows` to its import path so it can find the `shared` package.

---

## Samples

### Import Optimize Export
This sample is the basis of all the other samples. It shows how to initialise the Asset Transformer SDK, import a model, tessellate it and export it.
It also shows how to take screenshots and extract metadata from your model hierarchy.
#### How to use
1. Open `ImportOptimiseExport/import_optimise_export.py`.
2. Check its content. It contains the main functions used by the other samples.
3. Run it. It will:
   1. Initialise the SDK
   2. Get a licence (local, or from the server in your `.env`)
   3. Import the SkidLoader model in the shared models folder of this repository
   4. Save a screenshot before tessellation to `ImportOptimiseExport/_output`
   5. Repair and tessellate the model using the `prepareModel` function in this script
   6. Save a screenshot after tessellation
   7. Extract the model's object names, transforms and metadata to a JSON file
   8. Export the tessellated model as a GLB file. Change the extension passed to `exportModel` to export another format

### Folder Watcher
This sample watches a folder for new models, then imports and processes them using the functions from the previous sample.
It also shows how to read settings from a `config.json` file and upload exported files to Unity Cloud Asset Manager.
It is based on the old Pixyz Scenario Processor sample and is a good way to see the differences between the SDK and the legacy Scenario Processor.

#### How to use

1. Open `FolderWatcher/config.json`.
2. Set your input and output folders. In this sample they are two local folders in the sample directory.
3. List the file extensions you want to export for each processed file. They are exported to the output folder.
4. `optimization` runs an extra step after tessellation that decimates and removes hidden geometry.
5. If you aren't going to upload to Unity Cloud, keep `"publish_to_assetmanager": false` and skip to step 13.
6. Set `"publish_to_assetmanager": true`.
7. Replace `ORG_ID` with the ID of the organization your files should go to. It is in the browser address bar after `organizations/`.
8. Replace `PROJ_ID` with the ID of the project your files should go to. It is in the browser address bar after `projects/`. To create a project, go to cloud.unity.com > your organization > Asset Manager > Manage Projects > Create Project.
9. Replace `COLLECTION_PATH` with the collection to create or update in your project. Leave it empty to not use a collection.
10. Replace or add to `TAG` with the tags to add to your asset when it is created in Asset Manager.
11. To upload to Asset Manager without signing in, use a service account. Go to cloud.unity.com > your organization > Administration > Service Accounts.
<img src="documentation/img/asset_manager_service_account.png" alt="asset manager service account setup" width="800">

12. Add a key and put its details in your `.env` as `UNITY_SERVICE_ACCOUNT_KEY_ID` and `UNITY_SERVICE_ACCOUNT_SECRET_KEY`. Then assign the **Asset Manager Admin** organization role under Manage Organization Roles, and the **Asset Manager Contributor** and **Unity Environments Admin** project roles for the project from step 8.
13. Run `FolderWatcher/watcher.py`. Relative folders in `config.json` are resolved from the `FolderWatcher` folder.
14. The console prints the settings from the config file and shows that it is waiting for files.
15. Copy a single file into the input folder.
16. Exported files appear in the output folder and, if you enabled it, in your Asset Manager project.

### Parallel Processing

This sample shows how to use the Asset Transformer SDK across multiple processes: start, stop and monitor processes in parallel from a simple Qt (PySide6) UI.
Running separate short processes, rather than one long-running process, makes failures easy to isolate and lets you use every licence you have.
#### How to use

> [!WARNING]
> This sample uses several licences at the same time, one for each process running in parallel.

1. Open the `ParallelProcessing` folder. It has two scripts: the main script runs the UI and starts the second script once for each file.
1. Run the main script. In the window that opens, add files with the + button at the bottom.
1. Each file starts a new process, which uses one licence.
1. The processes run in parallel until they finish or you stop them.
1. All running and finished processes are listed in the main window.
1. Anything a process prints to the console is shown in its row.

### Custom exporters

The SDK exports glTF/GLB, FBX, USD, JT, OBJ, STL, 3D PDF, PRC, 3DXML, DAE, VRML and its own `.pxz` format. To get any other format, walk the SDK scene (product tree, meshes, materials and metadata) and write the target format with a third-party library. The samples in `Exporters/` show how to do that. They are **experimental learning samples, not supported exporters**: check their output in the target tool before relying on it.

* **[CAD to IFC](python/Windows/Exporters/CadToIfc/README.md)**: CAD assemblies to IFC4 or IFC4X3 for BIM tools, written with IfcOpenShell. The product tree becomes assemblies, parts are classified (fasteners, brackets, plates, members), meshes are reused through mapped items, and CAD metadata becomes property sets.
* **[CAD to Datasmith](python/Windows/Exporters/CadToDatasmith/README.md)**: CAD assemblies to an Unreal Datasmith scene, written in plain Python with no Epic code. Shows how to read triangle data, world matrices, materials and metadata from the SDK scene. Tested by importing into Unreal Engine 5.8.4.
* **[CAD to faceted STEP](python/Windows/Exporters/CadToStep/README.md)**: CAD assemblies to a faceted STEP file (AP214), written in plain Python. Shows how to read each part's triangles and world placement, and how to turn closed triangle meshes into solids.

### Custom importers

The SDK imports most CAD, mesh and point-cloud formats. For a format it can't read, parse the file yourself and build the SDK scene through the API: occurrences, meshes from a `MeshDefinition`, materials and metadata. Then optimise and export it like any other model. The sample in `Importers/` shows how. It is an **experimental learning sample, not a supported importer**.

* **[OpenFlight importer](python/Windows/Importers/OpenFlightImporter/README.md)**: OpenFlight (`.flt`) simulation databases to glTF, USD, FBX or any other format the SDK exports, parsed in plain Python. Covers the node tree, triangle meshes with normals and UVs, materials and SGI textures, LOD and switch selection, DOF frames, units and up axis, and metadata.

### Bill of materials

**[Bill of materials](python/Windows/BillOfMaterials/README.md)** reads a CAD assembly's product tree and metadata and writes a multi-level BOM and a flat parts list as CSV (and JSON): part numbers, quantities, triangle counts, sizes, materials and CAD properties. It finds the part-number metadata itself and groups identical components, so the Skid Loader's 32 lug nuts are one row.

### QA report

**[QA report](python/Windows/QAReport/README.md)** optimises a model and writes a before/after report as Markdown, a self-contained HTML file and, optionally, a PDF: triangle, vertex, part and material counts, size, step timings, pass/fail checks and before/after screenshots. It exits with code 1 when a check fails, so it can gate a pipeline.

### Pipeline Automation (UPA) custom script

**[Pipeline Automation](python/Windows/PipelineAutomation/README.md)** shows how to run the SDK in Unity Pipeline Automation with the "Execute custom script" action, step by step by hand: test the script locally, look up the action IDs, build the pipeline JSON, then create, publish and trigger it through the REST API. The pipeline downloads a CAD asset from Asset Manager, optimises it to GLB and publishes the result as a new asset that references the source. If you get stuck, the Industry AI Workflows plugins can write and debug pipelines for you.

### Pixyz Scheduler
> [!WARNING]
> This sample *may* use several licences at the same time, as it starts SDK processes in parallel.

Pixyz Scheduler is a distributed task scheduling system for 3D workflows, built on the Asset Transformer SDK (Python). It triggers tasks through a REST API and automates processing on local or cloud infrastructure.
* Robust, scalable, low-latency 3D task manager
* Lower cost through smart task placement
* Simpler path from development to production
* Supports DAG-based processing

[The Pixyz Scheduler repository](https://github.com/Unity-Technologies/pixyz-scheduler)

---

## C# samples

[`csharp/`](csharp/README.md) has C# versions of **Import Optimise Export** and **Folder Watcher**, built on the SDK .NET API (`PiXYZCSharpAPI` 2026.6, .NET 8). They use the same licence settings as the Python samples. See [csharp/README.md](csharp/README.md) to build and run them.

---

## Working with AI agents

This repository includes an [AGENTS.md](AGENTS.md) that tells coding agents (Claude Code, Copilot, Cursor and others) how the samples are laid out, how to run them and what not to commit.

* **[Industry AI Workflows](https://github.com/Unity-Technologies/industry-ai-workflows)**: Claude Code plugins for Asset Transformer, Asset Manager and Pipeline Automation. They let an agent import, optimise and export CAD interactively, write and test `pxz` scripts, publish to Asset Manager and build cloud pipelines. Its `at-scripting` skill is a good companion to these samples.
* **Unity Transform CLI (beta, coming soon)**: run Asset Transformer operations from the command line through the [Unity CLI](https://docs.unity.com/en-us/unity-cli), without writing a script. We'll add samples once the beta is public.
* **No licence seat?** Run your `pxz` script in the cloud with the Pipeline Automation *Execute custom script* action. The `at-upa-scripting` skill in Industry AI Workflows covers how to adapt a script for it.
