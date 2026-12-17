"""Bill of materials from a CAD assembly.

Reads the product tree and its CAD metadata, groups identical components by part
number, and writes:

* bom_tree.csv    - multi-level BOM: one row per component per parent, with quantity
* parts_list.csv  - flat parts list: one row per part number, with the total quantity
* bom.json        - the same tree as JSON

Each row has the triangle count, the size, the materials and the component's
CAD metadata. Experimental learning sample: adapt the rules below to your CAD data.
"""
import argparse
import csv
import json
import os
import re
import sys
from collections import Counter

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, ".."))

from pxz import core, scene

from shared.shared_utils.pixyz_utils import pixyz_init
import ImportOptimiseExport.import_optimise_export as base

DEFAULT_MODEL = os.path.join(here, "..", "shared", "shared_models", "SkidLoaderSolidworks",
                             "Skid Loader ASSM 11-4-21.SLDASM")

# Metadata names that hold a part number. Matched without case, spaces, dashes or underscores,
# so "Part Number", "PART_NUMBER" and SolidWorks' "SW-BOM Part Number(BOM Part Number)" all match.
PART_NUMBER_HINTS = ("partnumber", "partno", "itemnumber")

# Metadata left out of the CSVs unless you pass --all-metadata. Some of it is noise (IDs),
# and some can be personal or internal (who saved the file, where it was on disk).
SKIPPED_METADATA = ("UniqueID", "FilePath", "Last Saved By", "Folder Name")

# "Rim-2", "Bolt <3>", "Tooth.7": the instance number CAD tools add to a component name.
INSTANCE_SUFFIX = re.compile(r"\s*(?:[-_.:]\d+|<\d+>)$")


def own_metadata(occurrence):
    """The metadata on this occurrence itself, not inherited from its prototype."""
    if not scene.hasComponent(occurrence, scene.ComponentType.Metadata, False):
        return {}
    component = scene.getComponent(occurrence, scene.ComponentType.Metadata, False)
    return {p.name: p.value for p in scene.getMetadatasDefinitions([component])[0]}


def find_part_number_key(names, wanted=None):
    if wanted:
        return wanted
    for name in names:
        squashed = re.sub(r"[\s_\-]", "", name).lower()
        if any(hint in squashed for hint in PART_NUMBER_HINTS):
            return name
    return None


def material_names(occurrence):
    names = {core.getProperty(m, "Name") for m in scene.getMaterialsFromSubtree(occurrence)}
    return sorted(n for n in names if n)


def size_mm(occurrence):
    """World-space bounding box size. It changes with orientation, so instances can differ."""
    box = scene.getAABB([occurrence])
    if box.low.x > box.high.x:
        return ["", "", ""]  # nothing to measure (a sketch or an empty component): the box is inverted
    return [round(box.high.x - box.low.x, 1), round(box.high.y - box.low.y, 1), round(box.high.z - box.low.z, 1)]


def build_tree(root, part_number_key):
    """Turn the scene into BOM items.

    With a part number key, a BOM item is an occurrence that has that metadata: in most CAD
    formats that is a component (part or sub-assembly), and the bodies under it are its geometry.
    Without one, every named occurrence is an item, identified by its name without the
    instance number. Other occurrences (configuration nodes, wrappers) are skipped but their
    children are kept.
    """
    def is_item(occurrence, metadata):
        if part_number_key:
            return part_number_key in metadata
        return occurrence != root and bool(scene.getOccurrenceName(occurrence))

    def items_under(occurrence):
        found = []
        for child in scene.getChildren(occurrence):
            metadata = own_metadata(child)
            if is_item(child, metadata):
                found.append(make_item(child, metadata))
            else:
                found.extend(items_under(child))
        return found

    def make_item(occurrence, metadata):
        name = scene.getOccurrenceName(occurrence)
        number = metadata.get(part_number_key) if part_number_key else None
        return {
            "occurrence": occurrence,
            "name": name,
            "partNumber": number or INSTANCE_SUFFIX.sub("", name),
            "metadata": metadata,
            "children": items_under(occurrence),
        }

    metadata = own_metadata(root)
    if is_item(root, metadata):
        return [make_item(root, metadata)]
    return items_under(root)


def describe(item):
    """Numbers for one instance of an item. Identical instances give the same numbers."""
    occurrence = item["occurrence"]
    return {
        "type": "Assembly" if item["children"] else "Part",
        "triangles": scene.getPolygonCount([occurrence], True),
        "size_mm": size_mm(occurrence),
        "materials": material_names(occurrence),
    }


def group_siblings(items):
    """Collapse identical siblings ("Lug Nut-1" .. "Lug Nut-8") into one row with a quantity."""
    groups = {}
    for item in items:
        groups.setdefault(item["partNumber"], []).append(item)
    return [(instances[0], len(instances)) for instances in groups.values()]


def to_json(items, level=0):
    rows = []
    for item, quantity in group_siblings(items):
        rows.append({
            "level": level,
            "partNumber": item["partNumber"],
            "name": item["name"],
            "quantity": quantity,
            **describe(item),
            "metadata": item["metadata"],
            "children": to_json(item["children"], level + 1),
        })
    return rows


def flatten(rows, prefix=""):
    """Rows in tree order with an item number such as 1.3.2, for the multi-level CSV."""
    for index, row in enumerate(rows, 1):
        number = f"{prefix}{index}"
        yield number, row
        yield from flatten(row["children"], number + ".")


def total_quantities(rows, multiplier=1, totals=None, first=None):
    """How many of each part number the whole model uses: 8 lug nuts per wheel x 4 wheels = 32."""
    totals = Counter() if totals is None else totals
    first = {} if first is None else first
    for row in rows:
        count = row["quantity"] * multiplier
        totals[row["partNumber"]] += count
        first.setdefault(row["partNumber"], row)
        total_quantities(row["children"], count, totals, first)
    return totals, first


def drop_skipped_metadata(rows):
    """Remove SKIPPED_METADATA from every row, so it is in neither the CSVs nor the JSON."""
    for _, row in flatten(rows):
        row["metadata"] = {k: v for k, v in row["metadata"].items()
                           if not any(s.lower() in k.lower() for s in SKIPPED_METADATA)}


def metadata_columns(rows):
    names = Counter()
    for _, row in flatten(rows):
        names.update(row["metadata"].keys())
    return sorted(names)


def common_cells(row, columns):
    return [row["type"], row["triangles"], *row["size_mm"], "; ".join(row["materials"]),
            *[row["metadata"].get(c, "") for c in columns]]


def write_csvs(output_dir, rows, columns):
    shared_header = ["Type", "Triangles (each)", "Size X (mm)", "Size Y (mm)", "Size Z (mm)", "Materials", *columns]
    # utf-8-sig so Excel reads accented names correctly
    with open(os.path.join(output_dir, "bom_tree.csv"), "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["Item", "Level", "Part number", "Name", "Quantity", *shared_header])
        for number, row in flatten(rows):
            writer.writerow([number, row["level"], row["partNumber"], "  " * row["level"] + row["name"],
                             row["quantity"], *common_cells(row, columns)])

    totals, first = total_quantities(rows)
    with open(os.path.join(output_dir, "parts_list.csv"), "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["Part number", "Total quantity", *shared_header])
        for number, count in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0].lower())):
            writer.writerow([number, count, *common_cells(first[number], columns)])
    return totals, first


def main():
    parser = argparse.ArgumentParser(description="Write a bill of materials (CSV and JSON) from a CAD assembly.")
    parser.add_argument("--input", default=DEFAULT_MODEL, help="CAD assembly to read")
    parser.add_argument("--output-dir", default=os.path.join(here, "_output"))
    parser.add_argument("--part-number-key", help="Metadata name that holds the part number (found automatically if left out)")
    parser.add_argument("--all-metadata", action="store_true", help=f"Also write {', '.join(SKIPPED_METADATA)}")
    args = parser.parse_args()

    pixyz_init.initPixyz()
    os.makedirs(args.output_dir, exist_ok=True)

    root = base.importModel(args.input)
    base.prepareModel(root)  # tessellate, so the triangle counts and sizes mean something

    all_names = {name for occurrence in [root, *scene.getChildren(root)] for name in own_metadata(occurrence)}
    if not args.part_number_key:
        # look deeper than the top: the root of many CAD files has no metadata
        for occurrence in scene.getPartOccurrences(root)[:50]:
            for ancestor in [occurrence, *scene.getAncestors(occurrence)]:
                all_names.update(own_metadata(ancestor))
    key = find_part_number_key(sorted(all_names), args.part_number_key)
    print(f"Part number metadata: {key or 'none found, using component names'}")

    rows = to_json(build_tree(root, key))
    if not args.all_metadata:
        drop_skipped_metadata(rows)
    columns = metadata_columns(rows)
    totals, first = write_csvs(args.output_dir, rows, columns)
    with open(os.path.join(args.output_dir, "bom.json"), "w", encoding="utf-8") as f:
        json.dump({"model": os.path.basename(args.input), "sdkVersion": core.getVersion(),
                   "partNumberKey": key, "items": rows}, f, indent=2)

    print(f"{sum(totals.values())} components, {len(totals)} unique part numbers")
    for number, count in totals.most_common(5):
        print(f"  {count:>4} x {number}")
    print(f"BOM written to {os.path.abspath(args.output_dir)}")


if __name__ == "__main__":
    main()
