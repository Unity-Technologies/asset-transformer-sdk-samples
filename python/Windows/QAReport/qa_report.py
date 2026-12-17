"""QA report: optimise a model and write a before/after report with pictures.

The script imports a model, prepares it (repair and tessellate), takes
statistics and screenshots, optimises it, takes them again, exports it, and
writes:
  - report.md   Markdown, with the screenshots next to it in images/
  - report.html the same report in one file, images included
  - report.pdf  with --pdf (uses PySide6, already in requirements.txt)
  - report.json the numbers, for a build system or a spreadsheet

The checks at the end compare the two states. They are examples: change the
limits in CHECKS to match what your project accepts.

  python qa_report.py
  python qa_report.py --input D:/models/pump.stp --output-dir D:/qa/pump --pdf
"""
import argparse
import base64
import datetime
import html
import json
import math
import os
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))  # python/Windows
from shared.shared_utils.pixyz_utils import pixyz_init, pixyz_utils
from shared.shared_utils.pixyz_utils.pixyz_utils import Orientation
from ImportOptimiseExport import import_optimise_export as base
from pxz import algo, core, io, scene

DEFAULT_MODEL = os.path.join(here, "..", "shared", "shared_models", "SkidLoaderSolidworks",
                             "Skid Loader ASSM 11-4-21.SLDASM")

# Views in the report: (title, orientation, show edges). The edges view shows
# how dense the mesh is, which is what the optimisation changes.
VIEWS = [
    ("Three-quarter", Orientation.THREE_FOUR_PERSP, False),
    ("Left", Orientation.LEFT, False),
    ("Mesh density", Orientation.THREE_FOUR_PERSP, True),
]

# Each check: name, how it is measured, and the limit that passes.
CHECKS = {
    "max_size_change_percent": 1.0,      # the bounding box must not move or shrink by more than 1 % of its diagonal
    "min_triangle_reduction_percent": 20.0,  # the optimisation should remove at least 20 % of the triangles
    "parts_kept": True,                  # no part may disappear
}


def measure(root):
    aabb = scene.getAABB([root])
    low = (aabb.low.x, aabb.low.y, aabb.low.z)
    high = (aabb.high.x, aabb.high.y, aabb.high.z)
    return {
        "triangles": scene.getPolygonCount([root], asTriangleCount=True),
        "vertices": scene.getVertexCount([root]),
        "parts": len(scene.getPartOccurrences(root)),
        "materials": len(scene.getMaterialsFromSubtree(root)),
        "size_mm": [round(h - l, 1) for l, h in zip(low, high)],
        "aabb": [low, high],
    }


def screenshots(root, folder, prefix):
    os.makedirs(folder, exist_ok=True)
    files = []
    for title, orientation, edges in VIEWS:
        name = f"{prefix}_{title.lower().replace(' ', '_').replace('-', '_')}.png"
        pixyz_utils.saveScreenshot(root, os.path.join(folder, name), orientation, resolution=800, showEdges=edges)
        files.append((title, name))
    return files


def run_checks(before, after):
    diagonal = math.dist(*before["aabb"])
    moved = max(math.dist(b, a) for b, a in zip(before["aabb"], after["aabb"]))
    size_change = 100 * moved / diagonal if diagonal else 0.0
    reduction = 100 * (before["triangles"] - after["triangles"]) / max(before["triangles"], 1)
    return [
        ("Bounding box unchanged", f"{size_change:.2f} % of the diagonal",
         size_change <= CHECKS["max_size_change_percent"]),
        ("Triangles reduced", f"{reduction:.1f} % fewer",
         reduction >= CHECKS["min_triangle_reduction_percent"]),
        ("All parts kept", f"{before['parts']} -> {after['parts']}",
         after["parts"] >= before["parts"] or not CHECKS["parts_kept"]),
    ]


def write_markdown(path, data, images_dir):
    rel = os.path.relpath(images_dir, os.path.dirname(path)).replace("\\", "/")
    b, a = data["before"], data["after"]
    lines = [
        f"# QA report: {data['model']}",
        "",
        f"{data['date']} · Asset Transformer SDK {data['sdkVersion']} · "
        f"{'all checks passed' if data['passed'] else 'SOME CHECKS FAILED'}",
        "",
        "## Checks",
        "",
        "| Check | Result | |",
        "| --- | --- | --- |",
    ]
    lines += [f"| {n} | {r} | {'pass' if ok else '**FAIL**'} |" for n, r, ok in data["checks"]]
    lines += ["", "## Numbers", "", "| | Before | After | Change |", "| --- | ---: | ---: | ---: |"]
    for key in ("triangles", "vertices", "parts", "materials"):
        change = f"{100 * (a[key] - b[key]) / b[key]:+.1f} %" if b[key] else ""
        lines.append(f"| {key.capitalize()} | {b[key]:,} | {a[key]:,} | {change} |")
    lines.append(f"| Size (mm) | {' × '.join(map(str, b['size_mm']))} | {' × '.join(map(str, a['size_mm']))} | |")
    lines += ["", "## Steps", "", "| Step | Seconds |", "| --- | ---: |"]
    lines += [f"| {name} | {seconds} |" for name, seconds in data["timings"]]
    lines += ["", "## Views", ""]
    for (title, before_png), (_, after_png) in zip(data["images"]["before"], data["images"]["after"]):
        lines += [f"### {title}", "", "| Before | After |", "| --- | --- |",
                  f"| ![before]({rel}/{before_png}) | ![after]({rel}/{after_png}) |", ""]
    if data["output"]:
        lines += [f"Exported: `{data['output']}` ({data['outputBytes'] / 1e6:.1f} MB)", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def report_html(data, img, image_size=320):
    """The report as an HTML string. img(name) gives the src of a screenshot."""

    b, a = data["before"], data["after"]
    rows = "".join(
        f"<tr><td>{k.capitalize()}</td><td align=right>{b[k]:,}</td><td align=right>{a[k]:,}</td>"
        f"<td align=right>{(100 * (a[k] - b[k]) / b[k]) if b[k] else 0:+.1f} %</td></tr>"
        for k in ("triangles", "vertices", "parts", "materials"))
    checks = "".join(
        f"<tr><td>{html.escape(n)}</td><td>{html.escape(r)}</td>"
        f"<td style='color:{'#1a7f37' if ok else '#cf222e'}'><b>{'pass' if ok else 'FAIL'}</b></td></tr>"
        for n, r, ok in data["checks"])
    timings = "".join(f"<tr><td>{html.escape(n)}</td><td align=right>{s}</td></tr>" for n, s in data["timings"])
    size = f" width='{image_size}' height='{image_size}'" if image_size else ""
    views = "".join(
        f"<h3>{html.escape(t)}</h3><table><tr><th>Before</th><th>After</th></tr>"
        f"<tr><td><img src='{img(bp)}'{size}></td><td><img src='{img(ap)}'{size}></td></tr></table>"
        for (t, bp), (_, ap) in zip(data["images"]["before"], data["images"]["after"]))
    status = "all checks passed" if data["passed"] else "SOME CHECKS FAILED"
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>QA report: {html.escape(data['model'])}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:760px;margin:24px auto;color:#1f2328}}
table{{border-collapse:collapse;margin:8px 0}}td,th{{border:1px solid #d0d7de;padding:4px 8px}}</style></head><body>
<h1>QA report: {html.escape(data['model'])}</h1>
<p>{data['date']} · Asset Transformer SDK {data['sdkVersion']} · <b>{status}</b></p>
<h2>Checks</h2><table>{checks}</table>
<h2>Numbers</h2><table><tr><th></th><th>Before</th><th>After</th><th>Change</th></tr>{rows}
<tr><td>Size (mm)</td><td>{' × '.join(map(str, b['size_mm']))}</td><td>{' × '.join(map(str, a['size_mm']))}</td><td></td></tr></table>
<h2>Steps</h2><table><tr><th>Step</th><th>Seconds</th></tr>{timings}</table>
<h2>Views</h2>{views}
</body></html>"""
    return page


def write_html(path, data, images_dir):
    """One HTML file with the images inside it as base64, so it can be sent on its own."""
    def img(name):
        with open(os.path.join(images_dir, name), "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()

    with open(path, "w", encoding="utf-8") as f:
        f.write(report_html(data, img))


PDF_IMAGE_WIDTH = 280  # two to a row inside A4 with 15 mm margins (about 680 px)


def write_pdf(path, data, images_dir):
    """Print the HTML report to PDF with Qt (PySide6), so no extra dependency is needed."""
    if os.name != "nt":
        # no display needed on Linux; on Windows the default platform has the system fonts
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QMarginsF, Qt, QUrl
    from PySide6.QtGui import QGuiApplication, QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument

    app = QGuiApplication.instance() or QGuiApplication([])
    writer = QPdfWriter(path)
    writer.setResolution(96)  # match HTML pixels, so sizes below are in HTML pixels
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                     QPageLayout.Millimeter))
    document = QTextDocument()
    # Qt's HTML renderer draws images at their own size, so hand it scaled copies.
    for name in os.listdir(images_dir):
        image = QImage(os.path.join(images_dir, name)).scaledToWidth(PDF_IMAGE_WIDTH, Qt.SmoothTransformation)
        document.addResource(QTextDocument.ImageResource, QUrl(name), image)
    document.setHtml(report_html(data, lambda name: name, image_size=None))  # size comes from the scaled images
    document.setPageSize(writer.pageLayout().paintRectPixels(writer.resolution()).size().toSizeF())
    document.print_(writer)
    del app


def main():
    parser = argparse.ArgumentParser(description="Optimise a model and write a before/after QA report.")
    parser.add_argument("--input", default=DEFAULT_MODEL, help="Model to process")
    parser.add_argument("--output-dir", default=os.path.join(here, "_output"))
    parser.add_argument("--export", default="glb", help="Export format for the optimised model, or 'none'")
    parser.add_argument("--pdf", action="store_true", help="Also write report.pdf")
    args = parser.parse_args()

    pixyz_init.initPixyz()
    os.makedirs(args.output_dir, exist_ok=True)
    images_dir = os.path.join(args.output_dir, "images")
    model = os.path.basename(args.input)
    timings = []

    def step(name, function, *function_args):
        start = time.time()
        result = function(*function_args)
        timings.append((name, round(time.time() - start, 1)))
        return result

    root = step("Import", base.importModel, args.input)
    step("Prepare (repair, tessellate)", base.prepareModel, root)
    before = measure(root)
    before_images = screenshots(root, images_dir, "before")

    # The optimisation from ImportOptimiseExport: remove small holes, delete
    # patch borders, decimate, remove hidden triangles. Swap in your own.
    step("Optimise", base.optimiseModel, root, model)
    after = measure(root)
    after_images = screenshots(root, images_dir, "after")

    output = None
    if args.export.lower() != "none":
        output = os.path.join(args.output_dir, f"{os.path.splitext(model)[0]}.{args.export.lstrip('.')}")
        step("Export", io.exportScene, output, root)

    checks = run_checks(before, after)
    data = {
        "model": model,
        "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sdkVersion": core.getVersion(),
        "before": before,
        "after": after,
        "checks": checks,
        "passed": all(ok for _, _, ok in checks),
        "timings": timings,
        "images": {"before": before_images, "after": after_images},
        "output": os.path.basename(output) if output else None,
        "outputBytes": os.path.getsize(output) if output else 0,
    }

    write_markdown(os.path.join(args.output_dir, "report.md"), data, images_dir)
    write_html(os.path.join(args.output_dir, "report.html"), data, images_dir)
    with open(os.path.join(args.output_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    if args.pdf:
        write_pdf(os.path.join(args.output_dir, "report.pdf"), data, images_dir)

    print(f"{'All checks passed' if data['passed'] else 'Some checks failed'}. Report in {args.output_dir}")
    # A non-zero exit code lets a build system stop on a failed check.
    sys.exit(0 if data["passed"] else 1)


if __name__ == "__main__":
    main()
