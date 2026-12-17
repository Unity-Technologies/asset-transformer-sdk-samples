"""Weekly Asset Transformer SDK (pxz) release check for asset-transformer-sdk-samples.

Mechanical part only; a scheduled Claude task reads the report and fixes the samples.

  1. Ask the Pixyz package index for the newest pxz release.
  2. Make sure a venv with that release exists (venvs/pxz-<version>), install it if not.
  3. Parse the release's .pyi stubs into an API table, cache it in stubs/<version>.json,
     and diff it against the last tested version (state.json) when there is one.
  4. Scan every sample .py for pxz.<module>.<name> calls and check each against the new API:
     missing symbol, too many positional args, unknown keyword.
  5. Byte-compile every sample.

Writes report.json and report.md next to this script. No licence seat needed.
Exit code: 0 nothing to do, 10 new version and clean, 20 problems found, 1 tool error.

Usage: py -3.12 sdk_watch.py --repo <samples clone> [--version X] [--no-install]
"""
from __future__ import annotations

import argparse
import os
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# venvs, stub caches, state and reports live here; keep it outside the samples repo
WORK = Path(os.environ.get("SDK_WATCH_HOME", HERE))
PIXYZ_INDEX = "https://unity3ddist.jfrog.io/artifactory/api/pypi/pixyz-pypi-prod-local/simple"
PY312 = ["py", "-3.12"]
MODULES = ["algo", "cad", "core", "geom", "io", "material", "polygonal",
           "raytrace", "scene", "unity", "view"]


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def latest_version() -> str:
    p = run(PY312 + ["-m", "pip", "index", "versions", "pxz", "--extra-index-url", PIXYZ_INDEX])
    m = re.search(r"^pxz \(([^)]+)\)", p.stdout, re.M)
    if not m:
        raise RuntimeError(f"could not read pxz versions from index:\n{p.stdout}\n{p.stderr}")
    return m.group(1)


def vkey(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v))


def venv_python(version: str) -> Path:
    return WORK / "venvs" / f"pxz-{version}" / "Scripts" / "python.exe"


def ensure_venv(version: str, install: bool) -> Path:
    py = venv_python(version)
    if py.exists():
        return py
    if not install:
        raise RuntimeError(f"no venv for pxz {version} and --no-install given")
    vdir = py.parent.parent
    vdir.parent.mkdir(parents=True, exist_ok=True)
    for cmd in (PY312 + ["-m", "venv", str(vdir)],
                [str(py), "-m", "pip", "install", "-q", "--upgrade", "pip"],
                [str(py), "-m", "pip", "install", "-q", f"pxz=={version}",
                 "--extra-index-url", PIXYZ_INDEX]):
        p = run(cmd)
        if p.returncode:
            raise RuntimeError(f"{' '.join(cmd)} failed:\n{p.stdout}\n{p.stderr}")
    # keep only the two newest venvs: each one is several GB
    olds = sorted((d for d in (WORK / "venvs").iterdir() if d.name.startswith("pxz-")),
                  key=lambda d: vkey(d.name))
    for d in olds[:-2]:
        run(["cmd", "/c", "rmdir", "/s", "/q", str(d)])
    return py


def stub_dir(py: Path) -> Path:
    p = run([str(py), "-c", "import importlib.util as u;print(u.find_spec('pxz').submodule_search_locations[0])"])
    if p.returncode:
        raise RuntimeError(p.stderr)
    return Path(p.stdout.strip())


def parse_params(fn: ast.FunctionDef) -> dict:
    a = fn.args
    names = [x.arg for x in a.posonlyargs + a.args]
    if names and names[0] == "self":
        names = names[1:]
    n_def = len(a.defaults)
    return {
        "params": names,
        "required": len(names) - n_def,
        "kwonly": [x.arg for x in a.kwonlyargs],
        "varargs": a.vararg is not None or a.kwarg is not None,
        "annotations": {x.arg: ast.unparse(x.annotation) if x.annotation else "" for x in a.args},
        "returns": ast.unparse(fn.returns) if fn.returns else "",
    }


def build_api(stubs: Path) -> dict:
    """{module: {name: {kind, ...}}}, module '' is the pxz package itself."""
    api: dict[str, dict] = {}
    for f in sorted(stubs.glob("*.pyi")):
        mod = "" if f.stem == "__init__" else f.stem
        table: dict[str, dict] = {}
        src = f.read_text(encoding="utf-8")
        # core.InheritableBool has members named False/True (invalid Python, seen in 2026.5 and 2026.6)
        src = re.sub(r"^(\s+)(True|False|None)(\s*[:=])", r"\1\2_\3", src, flags=re.M)
        for node in ast.parse(src).body:
            if isinstance(node, ast.FunctionDef):
                table[node.name] = {"kind": "function", **parse_params(node)}
            elif isinstance(node, ast.ClassDef):
                members = sorted(
                    t.id for s in node.body if isinstance(s, (ast.Assign, ast.AnnAssign))
                    for t in ([s.target] if isinstance(s, ast.AnnAssign) else s.targets)
                    if isinstance(t, ast.Name))
                table[node.name] = {"kind": "class", "members": members}
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                table[node.target.id] = {"kind": "constant"}
        api[mod] = table
    return api


def api_for(version: str, install: bool) -> dict:
    cache = WORK / "stubs" / f"{version}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    api = build_api(stub_dir(ensure_venv(version, install)))
    cache.parent.mkdir(exist_ok=True)
    cache.write_text(json.dumps(api, indent=1))
    return api


def diff_api(old: dict, new: dict) -> list[dict]:
    out = []
    for mod in sorted(set(old) | set(new)):
        o, n = old.get(mod, {}), new.get(mod, {})
        q = lambda name: f"pxz.{mod}.{name}" if mod else f"pxz.{name}"
        for name in sorted(set(o) - set(n)):
            out.append({"change": "removed", "symbol": q(name)})
        for name in sorted(set(n) - set(o)):
            out.append({"change": "added", "symbol": q(name)})
        for name in sorted(set(o) & set(n)):
            a, b = o[name], n[name]
            if a["kind"] != b["kind"]:
                out.append({"change": "kind", "symbol": q(name), "old": a["kind"], "new": b["kind"]})
            elif a["kind"] == "function" and (a["params"], a["required"], a["annotations"]) != \
                    (b["params"], b["required"], b["annotations"]):
                out.append({"change": "signature", "symbol": q(name),
                            "old": a["params"], "new": b["params"],
                            "old_types": a["annotations"], "new_types": b["annotations"]})
            elif a["kind"] == "class" and a["members"] != b["members"]:
                out.append({"change": "members", "symbol": q(name),
                            "removed": sorted(set(a["members"]) - set(b["members"])),
                            "added": sorted(set(b["members"]) - set(a["members"]))})
    return out


class Usages(ast.NodeVisitor):
    """Finds pxz.<mod>.<name>(...) and, after `from pxz import core`, core.<name>(...)."""

    def __init__(self) -> None:
        self.alias: dict[str, str] = {}  # local name -> module ('' = pxz package)
        self.found: list[dict] = []

    def visit_Import(self, node):
        for a in node.names:
            if a.name == "pxz":
                self.alias[a.asname or "pxz"] = ""
            elif a.name.startswith("pxz.") and a.asname:
                self.alias[a.asname] = a.name.split(".", 1)[1]

    def visit_ImportFrom(self, node):
        if node.module == "pxz":
            for a in node.names:
                self.alias[a.asname or a.name] = a.name if a.name in MODULES else f"={a.name}"

    def resolve(self, expr) -> tuple[str, str] | None:
        """attribute chain -> (module, name)"""
        parts = []
        while isinstance(expr, ast.Attribute):
            parts.append(expr.attr)
            expr = expr.value
        if not isinstance(expr, ast.Name) or expr.id not in self.alias:
            return None
        parts.append(expr.id)
        parts.reverse()
        base = self.alias[parts[0]]
        rest = parts[1:]
        if base == "" and rest and rest[0] in MODULES:
            base, rest = rest[0], rest[1:]
        if not rest or base.startswith("="):
            return None
        return base, rest[0]

    def visit_Call(self, node):
        r = self.resolve(node.func)
        if r:
            self.found.append({"module": r[0], "name": r[1], "line": node.lineno,
                               "npos": len(node.args), "star": any(isinstance(a, ast.Starred) for a in node.args),
                               "kw": [k.arg for k in node.keywords if k.arg]})
        self.generic_visit(node)

    def visit_Attribute(self, node):
        r = self.resolve(node)
        if r and not any(u["line"] == node.lineno and u["name"] == r[1] for u in self.found):
            self.found.append({"module": r[0], "name": r[1], "line": node.lineno, "npos": None, "kw": []})
        self.generic_visit(node)


def check_samples(repo: Path, api: dict) -> tuple[list[dict], list[dict], int]:
    problems, compile_errors, calls = [], [], 0
    files = [p for p in repo.rglob("*.py") if ".git" not in p.parts and "venv" not in str(p).lower()]
    for f in files:
        rel = f.relative_to(repo).as_posix()
        src = f.read_text(encoding="utf-8", errors="replace")
        try:
            compile(src, str(f), "exec")
            tree = ast.parse(src)
        except SyntaxError as e:
            compile_errors.append({"file": rel, "line": e.lineno, "error": e.msg})
            continue
        v = Usages()
        v.visit(tree)
        seen = set()
        for u in v.found:
            key = (u["module"], u["name"], u["line"])
            if key in seen:
                continue
            seen.add(key)
            calls += 1
            sym = f"pxz.{u['module']}.{u['name']}" if u["module"] else f"pxz.{u['name']}"
            entry = api.get(u["module"], {}).get(u["name"])
            where = {"file": rel, "line": u["line"], "symbol": sym}
            if entry is None:
                problems.append({**where, "issue": "symbol not in this SDK version"})
            elif entry["kind"] == "function" and u["npos"] is not None and not entry["varargs"]:
                if not u.get("star") and u["npos"] > len(entry["params"]):
                    problems.append({**where, "issue": f"{u['npos']} positional args, API takes {len(entry['params'])}: {entry['params']}"})
                bad = [k for k in u["kw"] if k not in entry["params"] + entry["kwonly"]]
                if bad:
                    problems.append({**where, "issue": f"unknown keyword(s) {bad}; API params {entry['params']}"})
    return problems, compile_errors, calls


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--version", help="check this pxz version instead of the newest")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--work-dir", type=Path, help="where venvs, stubs, state and reports go (default: $SDK_WATCH_HOME or this folder)")
    args = ap.parse_args()
    global WORK
    if args.work_dir:
        WORK = args.work_dir.resolve()
    WORK.mkdir(parents=True, exist_ok=True)

    state_file = WORK / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    tested = state.get("last_tested")
    newest = args.version or latest_version()
    is_new = tested is None or vkey(newest) > vkey(tested)

    api = api_for(newest, not args.no_install)
    changes = diff_api(api_for(tested, False), api) if tested and (WORK / "stubs" / f"{tested}.json").exists() else []
    problems, compile_errors, ncalls = check_samples(args.repo.resolve(), api)

    report = {
        "newest": newest, "last_tested": tested, "new_release": is_new,
        "venv_python": str(venv_python(newest)),
        "pxz_calls_checked": ncalls,
        "problems": problems, "compile_errors": compile_errors,
        "api_changes": [c for c in changes if c["change"] != "added"],
        "api_added_count": sum(c["change"] == "added" for c in changes),
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2))

    md = [f"# pxz check: {newest} (last tested: {tested or 'none'})", "",
          f"- New release: {'yes' if is_new else 'no'}",
          f"- pxz calls checked: {ncalls}",
          f"- Problems: {len(problems)}, compile errors: {len(compile_errors)}",
          f"- API changes vs last tested: {len(report['api_changes'])} breaking-or-changed, "
          f"{report['api_added_count']} added", ""]
    if problems:
        md += ["## Sample calls that do not match the API", ""]
        md += [f"- `{p['file']}:{p['line']}` `{p['symbol']}`: {p['issue']}" for p in problems]
        md.append("")
    if compile_errors:
        md += ["## Compile errors", ""] + [f"- `{c['file']}:{c['line']}` {c['error']}" for c in compile_errors] + [""]
    if report["api_changes"]:
        md += ["## Removed or changed API", ""]
        md += [f"- {c['change']}: `{c['symbol']}`" + (f" {c.get('old')} -> {c.get('new')}" if "old" in c else "")
               for c in report["api_changes"][:200]]
    (WORK / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[:8]))

    if problems or compile_errors:
        return 20
    return 10 if is_new else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print(f"sdk_watch error: {e}", file=sys.stderr)
        sys.exit(1)
