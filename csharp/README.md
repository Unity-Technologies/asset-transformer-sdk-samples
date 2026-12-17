# C# samples

C# versions of two of the Python samples, built on the Asset Transformer SDK .NET API (`PiXYZCSharpAPI`). They follow the same steps as the Python versions, so you can compare the two APIs side by side.

| Sample | What it does |
|---|---|
| [ImportOptimiseExport](Windows/ImportOptimiseExport/ImportOptimiseExport) | Imports a CAD model, repairs and tessellates it, optimises it, then writes before/after screenshots, a hierarchy JSON and a GLB. |
| [FolderWatcher](Windows/FolderWatcher/FolderWatcher) | Watches an input folder and converts each file it finds to the formats listed in `config.json`. |

Code shared by both samples (SDK initialisation, licence, stats, screenshots) is in [`Windows/shared/shared_utils`](Windows/shared/shared_utils).

## Requirements

* Windows x64
* [.NET 8 SDK](https://dotnet.microsoft.com/download/dotnet/8.0) or later
* An Asset Transformer licence: a floating licence server, or a node-locked licence on the machine
* [Git LFS](https://git-lfs.github.com/), for the sample CAD model

| Samples | `PiXYZCSharpAPI` | .NET |
|---|---|---|
| current `main` | 2026.6.0.0-win64 | net8.0 |

`PiXYZCSharpAPI` is not on nuget.org. It comes from Unity's Pixyz NuGet feed, which [`NuGet.config`](NuGet.config) in this folder adds for you, so `dotnet build` and Visual Studio restore it without extra setup.

## Licence

The C# samples read the same settings as the Python samples: environment variables, or a `.env` file in the repository root (copy [`.env.example`](../.env.example)).

| Variable | Default | Meaning |
|---|---|---|
| `AT_LICENSE_SERVER_HOST` | none | Floating licence server. Leave it unset to use a node-locked licence. |
| `AT_LICENSE_SERVER_PORT` | `27000` | Licence server port. |
| `AT_LICENSE_SERVER_TYPE` | `flexlm` | `flexlm`, or `unity` for a Unity licensing server. |

## Import Optimise Export

```powershell
dotnet run --project csharp/Windows/ImportOptimiseExport/ImportOptimiseExport
```

With no arguments it processes the SkidLoader sample model and writes to `ImportOptimiseExport/_output/`. To process your own file, pass the input file and an output folder:

```powershell
dotnet run --project csharp/Windows/ImportOptimiseExport/ImportOptimiseExport -- C:\models\part.step C:\models\out
```

## Folder Watcher

```powershell
dotnet run --project csharp/Windows/FolderWatcher/FolderWatcher/FolderWatcher
```

The watcher reads `config.json` next to the project (or the path you pass as the first argument):

```json
{
  "input_folder": "_input/",
  "output_folder": "_output/",
  "extensions": [".pxz", ".fbx", ".glb", ".obj", ".3dxml"],
  "optimization": true
}
```

* `input_folder` and `output_folder` are relative to `config.json`. They are created if they don't exist.
* `extensions` are the **output** formats. Each input file is exported once per extension.
* `optimization` turns on the decimation and hidden-geometry removal step.

Copy files into `_input/`. The watcher waits until each file has finished copying, converts it, then deletes it. A file that fails to convert is moved to `_output/failed/`. Stop the watcher with Ctrl+C.

Publishing the results to Unity Cloud Asset Manager is only in the Python Folder Watcher.

## Notes for developers

* Occurrence functions take an `OccurrenceList`. Build one from handles with `new OccurrenceList(new uint[] { root })`. `new OccurrenceList(n)` creates an empty list of size `n`, not a list holding `n`.
* `ConfigureLicenseServer` takes a `LicenseServerType` (`FLEXLM` or `UNITY`) as its third argument. Older samples passed a bool.
* `tools/sdk-watch` checks the Python samples only. When you bump `PiXYZCSharpAPI`, run `dotnet build` on both projects and run each sample once with a licence.
