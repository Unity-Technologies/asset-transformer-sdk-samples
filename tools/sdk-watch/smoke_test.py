"""Runtime smoke test for a pxz release. Needs a licence seat (AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT).

Run with the venv python of the version under test:
  venvs/pxz-<ver>/Scripts/python.exe smoke_test.py --repo <samples clone> --out <dir>

Licence server comes from AT_LICENSE_SERVER_HOST / AT_LICENSE_SERVER_PORT.
Imports the repo's SkidLoader assembly, tessellates, decimates, exports GLB, then
releases the seat. Prints one JSON line; exit 0 pass, 2 no licence, 1 failure.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True, type=Path)
ap.add_argument("--out", required=True, type=Path)
args = ap.parse_args()
args.out.mkdir(parents=True, exist_ok=True)

result = {"stage": "init"}
try:
    import pxz
    from pxz import algo, core, io, scene

    pxz.initialize()
    result["version"] = core.getVersion()
    host = os.environ.get("AT_LICENSE_SERVER_HOST")
    port = int(os.environ.get("AT_LICENSE_SERVER_PORT", "27000"))
    result["stage"] = "license"
    if not core.checkLicense():
        if not host:
            raise SystemExit(print(json.dumps({**result, "ok": False, "error": "AT_LICENSE_SERVER_HOST not set"})) or 2)
        core.configureLicenseServer(host, port)
    for token in core.listTokens(True):
        try:
            core.needToken(token)
        except Exception:
            pass
    if not core.checkLicense():
        raise SystemExit(print(json.dumps({**result, "ok": False, "error": "no licence seat (VPN?)"})) or 2)

    model = next(args.repo.rglob("SkidLoaderSolidworks/*Skid*Loader*.SLDASM"), None) \
        or next(args.repo.rglob("SkidLoaderSolidworks/*.SLDASM"))
    t = time.time()
    result["stage"] = "import"
    root = io.importScene(str(model))
    result["stage"] = "tessellate"
    algo.tessellate([root], 0.2, -1, -1)
    tris_before = scene.getPolygonCount([root], True)
    result["stage"] = "decimate"
    algo.decimateTarget([root], ["ratio", 50.0])
    tris_after = scene.getPolygonCount([root], True)
    result["stage"] = "export"
    out = args.out / f"smoke_{result['version']}.glb"
    io.exportScene(str(out))
    result.update(ok=out.exists() and out.stat().st_size > 0, model=model.name,
                  tris_before=tris_before, tris_after=tris_after,
                  glb_bytes=out.stat().st_size, seconds=round(time.time() - t, 1))
    print(json.dumps(result))
    code = 0 if result["ok"] else 1
except SystemExit:
    raise
except Exception as e:  # noqa: BLE001
    print(json.dumps({**result, "ok": False, "error": f"{type(e).__name__}: {e}"}))
    code = 1
finally:
    try:
        pxz.release()
    except Exception:
        pass
sys.exit(code)
