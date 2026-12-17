# QA report

Optimise a model and write a before/after report: numbers, pass/fail checks, step timings and screenshots of the model before and after. Use it to show what an optimisation changed, or as a gate in a pipeline (the script exits with code 1 when a check fails).

This is an experimental learning sample. Change the checks and views to suit your models.

## Run it

From the repository root, with the environment set up as in the main README:

```powershell
python python/Windows/QAReport/qa_report.py --pdf
```

| Option | Default | What it does |
|---|---|---|
| `--input` | the Skid Loader sample assembly | Model to process |
| `--output-dir` | `QAReport/_output` | Where the report and images go |
| `--export` | `glb` | Format of the optimised model, or `none` to skip the export |
| `--pdf` | off | Also write `report.pdf` |

The script reuses `importModel`, `prepareModel`, `optimiseModel` and `exportModel` from `ImportOptimiseExport`, so the optimisation is the same as that sample's.

## Output

| File | What it is |
|---|---|
| `report.md` | Markdown report. Images are linked from `images/`, so keep the folder next to it. |
| `report.html` | One HTML file with the images embedded, so it can be sent on its own. |
| `report.pdf` | With `--pdf`. Printed from the same HTML with Qt (PySide6, already in `requirements.txt`). |
| `report.json` | The numbers, checks and timings, for a dashboard or a CI job. |
| `images/` | The screenshots, 800 px. |
| `<model>.glb` | The optimised model, unless `--export none`. |

## What it measures

Before and after the optimisation: triangles, vertices, parts, materials and the size of the bounding box. Screenshots are taken from the same angles before and after: a three-quarter view, a side view, and a mesh-density view with edges drawn.

## Checks

The checks are in the `CHECKS` dictionary at the top of `qa_report.py`:

| Check | Default | Fails when |
|---|---|---|
| Bounding box unchanged | 1 % | A corner of the bounding box moved by more than this share of its diagonal |
| Triangles reduced | 20 % | The triangle count dropped by less than this |
| All parts kept | on | The optimised model has fewer parts than the prepared one |

On the Skid Loader the optimisation removes about 69 % of the triangles (686,310 to about 214,000), keeps all 333 parts and 18 materials, and the bounding box does not move. The run takes about 35 seconds.

## Notes

- "Before" is the model after `prepareModel` (repair and tessellation), because a CAD model has no triangles before it is tessellated.
- On Linux the PDF writer runs Qt offscreen. On Windows it uses the normal platform, because offscreen Qt there has no fonts.
