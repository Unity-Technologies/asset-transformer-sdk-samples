# sdk-watch

Checks a new Asset Transformer SDK (`pxz`) release against the samples in this repository, so the samples can be updated when the API changes instead of breaking silently.

## What it does

`sdk_watch.py` (no licence needed):
1. Finds the newest `pxz` on Unity's package index (or uses `--version`).
2. Installs it into its own venv under the work folder (keeps the two newest).
3. Reads the `.pyi` stubs shipped in the package and builds an API map.
4. Diffs the API against the last tested version: removed functions, changed signatures, changed enum members.
5. Parses every `.py` file in the repository and checks each `pxz` call: the function exists, not too many positional arguments, no unknown keywords. It also reports syntax errors.
6. Writes `report.md` and `report.json`.

Exit codes: `0` no new release and clean, `10` new release and clean, `20` problems found, `1` tool error.

`smoke_test.py` (needs a licence): runs a real import -> tessellate -> decimate -> GLB export of the SkidLoader model with a given `pxz` venv and prints one JSON line. Exit codes: `0` pass, `2` no licence, `1` fail.

## Usage

Requires `py -3.12` (the Windows Python launcher) to create the venvs.

```powershell
$env:SDK_WATCH_HOME = "$HOME\.sdk-watch"   # venvs (several GB), stub cache, state, reports
python tools/sdk-watch/sdk_watch.py --repo .
```

```powershell
$env:AT_LICENSE_SERVER_HOST = "your-license-server"
& "$env:SDK_WATCH_HOME\venvs\pxz-2026.6.0.0\Scripts\python.exe" tools/sdk-watch/smoke_test.py --repo . --out "$env:SDK_WATCH_HOME\out"
```

Keep the work folder outside the repository. If you run it inside, the `.gitignore` here keeps its contents out of git.

## Running it every week

Run it on a schedule (Windows Task Scheduler, a Claude Code scheduled task, or CI with a licence). When it reports a new release with problems, fix the samples on a branch, re-run it until it is clean, run the smoke test, then update the `pxz==` pin in `python/Windows/requirements.txt` and the compatibility table in the main README.

A stub file that fails to parse is usually an SDK packaging bug (for example, an enum member named `True`). The tool works around known cases. Report new ones to the SDK team.
