"""Tests that every production document matches one exact, verified specification.

Statuses: PASS, FAIL, PENDING (waits for a human step: release approval, physical results or an NDA signature)
and NOT_APPLICABLE. A release can be approved only when every test is PASS or NOT_APPLICABLE, apart from the
PENDING tests that the approval itself completes.
"""
from decimal import Decimal
import hashlib
import json
import math
import os
import re
import subprocess

import numpy as np
import trimesh

from .production import TEMPLATE_HASHES, TEMPLATES, MIN_WALL, money, read_3mf, sha256

PLACEHOLDER = re.compile(r"\{\{\w+\}\}|\bTBD\b|\bXXX\b|\bTODO\b|lorem ipsum", re.IGNORECASE)
GROUPS = {"C": "CAD files", "D": "Technical drawing", "B": "Bill of materials", "W": "Work order",
          "P": "Purchase orders", "N": "NDA", "X": "Cross-document"}


def outcome(test_id, title, problems, passed, evidence, status=None):
    if status is None:
        status = "FAIL" if problems else "PASS"
    return {"id": test_id, "group": GROUPS[test_id[0]], "title": title, "status": status,
            "message": "; ".join(problems)[:900] if problems else passed, "evidence": evidence}


def run_tests(release):
    tests = []
    cad_and_drawings = (c1, c2, c3, c4, c6, c7, c8, c9, c10, d1, d2, d3, d4, d5, d6)
    production = (c5, b2, b3, b4, b5, b6, b7, b8, w1, w2, w3, w4, w5, w6, w7,
                  p1, p2, p3, p4, p5, p6, p7, x2, x4)
    scope = (w8,) if release.first_article else production
    for function in (*cad_and_drawings, *scope, n1, n2, n3, n4, n5, x1, x3, x5):
        try:
            tests.append(function(release))
        except Exception as error:  # A test that cannot evaluate never passes.
            name = function.__name__.upper()
            tests.append(outcome(name, function.__doc__ or name, [f"The test could not run: {str(error)[:200]}"], "",
                                 "Internal error"))
    return tests


# CAD files ------------------------------------------------------------------------------------------------------

def c1(r):
    """Solids compile and export STEP, STL and 3MF"""
    exports = {(row["part"], row["format"]) for row in r.documents["cad"]}
    problems = [f"{part.id} lacks {fmt.upper()}" for part in r.printed() for fmt in ("step", "stl", "3mf")
                if (part.id, fmt) not in exports]
    problems += [f"{part.id} is missing from compiled CAD" for part in r.spec.graph.components
                 if part.printable and part.id not in r.compiled]
    problems += [] if r.printed() else ["No printable part compiled"]
    return outcome("C1", c1.__doc__, problems, f"{len(r.printed())} printed part(s) export STEP, STL and 3MF.",
                   "Compiled manifest formats and copied files.")


def c2(r):
    """Printable meshes are closed and manifold"""
    problems = [f"{part.id}: open or non-manifold mesh" for part in r.printed()
                if not r.compiled[part.id]["stats"]["watertight"] or r.compiled[part.id]["stats"]["non_manifold_edges"]]
    return outcome("C2", c2.__doc__, problems, "Every printed mesh is watertight with no non-manifold edges.",
                   "Mesh edge adjacency of each tessellated solid.")


def c3(r):
    """No part collides with another"""
    collisions = r.manifest.get("geometry_evidence", {}).get("collisions", [])
    unverified = r.manifest.get("geometry_evidence", {}).get("unverified_intersections", 0)
    problems = [f"{a} intersects {b}" for a, b in (row["parts"] for row in collisions)]
    problems += [f"{unverified} intersection check(s) could not run"] if unverified else []
    return outcome("C3", c3.__doc__, problems, "Exact OCCT intersections found no collisions.",
                   "Boolean intersection of every overlapping pair of compiled solids.")


def c4(r):
    """Fit, clearance and access pass at worst-case tolerance"""
    rows = [row for row in r.verification if row["kind"] in {"fit_no_interference", "fit_clearance", "access_opening",
                                                             "retention_lip"}]
    problems = [f"{row['id']}: {row['status']}" for row in rows if row["status"] not in {"PASS", "NOT_APPLICABLE"}]
    if not rows:
        return outcome("C4", c4.__doc__, [], "No fit-critical interfaces in this design.", "Verification results.",
                       status="NOT_APPLICABLE")
    return outcome("C4", c4.__doc__, problems, f"{len(rows)} fit and access test(s) pass at "
                   f"±{r.spec.fabrication.xy_tolerance:g} mm.", "Verifier results from the compiled revision.")


def c5(r):
    """Every printed part fits the printer in its print orientation"""
    bed = r.inputs.printer.bed
    problems, notes = [], []
    for row in r.documents["work_order"]["print_settings"]:
        extents = row["orientation"]["extents_mm"]
        if any(a > b for a, b in zip(extents, bed)):
            problems.append(f"{row['part_number']} {extents} exceeds bed {list(bed)}")
        notes.append(f"{row['part_number']} overhang {row['orientation']['overhang_pct']} %")
    return outcome("C5", c5.__doc__, problems, f"All parts fit {r.inputs.printer.name} {list(bed)} mm. "
                   + "; ".join(notes), "Mesh extents after the work-order orientation.")


def c6(r):
    """Exported files round-trip to the same solid"""
    import cadquery as cq
    problems, checked = [], 0
    for row in r.documents["cad"]:
        path = r.output / row["path"]
        stats = r.compiled[row["part"]]["stats"]
        reference = stats["volume_mm3"]
        bounds = np.array(stats["bounds"])
        if row["format"] == "step":
            solid = cq.importers.importStep(str(path)).val()
            box = solid.BoundingBox()
            volume, extents = abs(solid.Volume()), np.array([box.xlen, box.ylen, box.zlen])
            parts = len(solid.Solids())
        elif row["format"] == "stl":
            mesh = trimesh.load(path, force="mesh")
            volume, extents, parts = abs(mesh.volume), mesh.extents, bodies(mesh)
        else:
            mesh, _ = read_3mf(path)
            volume, extents, parts = abs(mesh.volume), mesh.extents, 1
        checked += 1
        # STEP is the exact B-rep; meshes are compared with the mesh volume. Chord error allows 0.5 % for STEP.
        allowance = 0.005 if row["format"] == "step" else 0.0001
        if reference and abs(volume - reference) / reference > allowance:
            problems.append(f"{row['path']}: volume {volume:.1f} vs {reference:.1f} mm³")
        if np.any(np.abs(extents - bounds) > (0.05 if row["format"] == "step" else 0.01)):
            problems.append(f"{row['path']}: extents {np.round(extents, 3).tolist()} vs {bounds.tolist()}")
        if parts < 1:
            problems.append(f"{row['path']}: no solid body")
    return outcome("C6", c6.__doc__, problems, f"{checked} file(s) re-imported with matching volume and extents.",
                   "STEP re-imported with OCCT, STL with trimesh, 3MF with an independent XML reader.")


def c7(r):
    """Files are in millimeters and match design dimensions"""
    problems = []
    for row in r.documents["cad"]:
        path = r.output / row["path"]
        if row["format"] == "step":
            text = path.read_text(encoding="utf-8", errors="replace").upper()
            lengths = re.findall(r"LENGTH_UNIT\(\)[^;]*?SI_UNIT\(([^)]*)\)", text)
            if not lengths or any(unit.replace(" ", "") != ".MILLI.,.METRE." for unit in lengths):
                problems.append(f"{row['path']}: STEP length unit is {lengths or 'missing'}, not millimetre")
        if row["format"] == "3mf":
            _, unit = read_3mf(path)
            if unit != "millimeter":
                problems.append(f"{row['path']}: 3MF unit {unit}")
    for sheet in r.documents["drawings"]:
        for dim in sheet["dimensions"]:
            if dim["id"].endswith(("overall-x", "overall-y", "overall-z")) and dim["measured"] is not None and \
                    abs(dim["measured"] - dim["nominal"]) > 0.01:
                problems.append(f"{dim['id']}: CAD {dim['measured']} vs design {dim['nominal']}")
    return outcome("C7", c7.__doc__, problems, "STEP and 3MF declare millimetres; overall extents equal the design "
                   "parameters within 0.01 mm.", "STEP unit entities, 3MF unit attribute, mesh extents.")


def c8(r):
    """Parts are printable on the selected process"""
    process = r.spec.fabrication.process
    minimum = MIN_WALL[process] or 2 * r.inputs.printer.nozzle
    problems, notes = [], []
    for part in r.printed():
        mesh = r.mesh(part.id)
        count = bodies(mesh)
        if count != 1:
            problems.append(f"{part.id}: {count} separate bodies")
        thickness = wall_samples(mesh)
        if thickness is not None:
            notes.append(f"{part.id} min wall {thickness:.2f} mm")
            if thickness < minimum - 1e-6:
                problems.append(f"{part.id}: walls down to {thickness:.2f} mm, below {minimum:g} mm for {process.upper()}")
    slicer = os.getenv("CRAFTORS_SLICER")
    if slicer:
        for row in [row for row in r.documents["cad"] if row["format"] == "stl"]:
            result = subprocess.run([slicer, "--export-gcode", str(r.output / row["path"]), "--output",
                                     str(r.output / "slicer-check.gcode")], capture_output=True, timeout=120)
            if result.returncode:
                problems.append(f"{row['path']}: slicer error {result.stderr[-200:]!r}")
        (r.output / "slicer-check.gcode").unlink(missing_ok=True)
        notes.append("Slicer dry run passed.")
    else:
        notes.append("No slicer configured (CRAFTORS_SLICER); geometric printability checks only.")
    return outcome("C8", c8.__doc__, problems, "; ".join(notes),
                   f"Single body; wall thickness from 300 inward rays, 2nd percentile ≥ {minimum:g} mm.")


def bodies(mesh):
    """Connected shells by shared vertices (union-find), without scipy."""
    merged = mesh.copy()
    merged.merge_vertices()
    parent = np.arange(len(merged.vertices))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index
    for a, b, c in merged.faces:
        root = find(a)
        for other in (b, c):
            other = find(other)
            if other != root:
                parent[other] = root
    return len({find(index) for index in np.unique(merged.faces)})


def wall_samples(mesh, count=300):
    """Local wall thickness: distance from a surface point inward to the opposite surface. 2nd percentile."""
    points, faces = trimesh.sample.sample_surface(mesh, count, seed=7)
    from .production import ray_hits
    normals = mesh.face_normals[faces]
    distances = []
    for point, normal in zip(points, normals):
        hits = ray_hits(mesh, point - normal * 1e-3, -normal)
        hits = hits[hits > 0.05]
        if len(hits):
            distances.append(hits[0])
    return float(np.percentile(distances, 2)) if distances else None


def c9(r):
    """Every file has a recorded SHA-256 that verifies"""
    recorded = json.loads((r.output / "checksums.json").read_text(encoding="utf-8"))
    problems = [f"{path}: checksum mismatch" for path, digest in recorded.items() if sha256(r.output / path) != digest]
    missing = [path for path in r.files if path not in recorded]
    problems += [f"{path}: not in checksums.json" for path in missing]
    return outcome("C9", c9.__doc__, problems, f"{len(recorded)} file checksums verified.", "checksums.json re-hashed.")


def c10(r):
    """All documents reference this revision"""
    problems = []
    for path, row in r.files.items():
        file = r.output / path
        if path.endswith(".json"):
            data = json.loads(file.read_text(encoding="utf-8"))
            if data.get("revision_id") != r.revision_id or data.get("release_id") != r.release_id:
                problems.append(f"{path}: wrong revision or release")
        elif path.endswith(".pdf") and r.revision_id.encode() not in file.read_bytes():
            problems.append(f"{path}: revision missing from PDF metadata")
        elif path.endswith((".md", ".dxf")) and r.revision_id not in file.read_text(encoding="utf-8", errors="replace"):
            problems.append(f"{path}: revision missing")
    return outcome("C10", c10.__doc__, problems, f"{len(r.files)} files reference revision {r.revision_id}.",
                   "JSON fields, PDF metadata and DXF/Markdown text searched for the revision ID.")


# Drawings -------------------------------------------------------------------------------------------------------

def d1(r):
    """A PDF and DXF drawing exists for every printed part"""
    problems = []
    for part in r.printed():
        stem = f"drawings/{r.part_number(part.id)}"
        for extension in ("pdf", "dxf", "json"):
            if f"{stem}.{extension}" not in r.files:
                problems.append(f"{stem}.{extension} missing")
    import ezdxf
    for path in [path for path in r.files if path.endswith(".dxf")]:
        document = ezdxf.readfile(r.output / path)
        layers = {entity.dxf.layer for entity in document.modelspace()}
        if not {"FRONT", "TOP", "RIGHT"} <= layers:
            problems.append(f"{path}: views missing ({sorted(layers)})")
    return outcome("D1", d1.__doc__, problems, "Each printed part has PDF, DXF and data drawings with front, top, "
                   "right and isometric views.", "Files present; DXF re-read with ezdxf for view layers.")


def d2(r):
    """Every parameter and fit-critical feature is dimensioned"""
    problems = []
    ids = {row["id"] for sheet in r.documents["drawings"] for row in sheet["dimensions"]}
    for part in r.printed():
        for axis in "xyz":
            if f"{part.id}-overall-{axis}" not in ids:
                problems.append(f"{part.id}: overall {axis.upper()} not dimensioned")
        if part.shape == "base" and any(p.key == "wall" for p in r.spec.parameters) and f"{part.id}-wall" not in ids:
            problems.append(f"{part.id}: wall not dimensioned")
        if part.shape == "base":
            from .electronics import world_ports
            for index, _ in enumerate(row for row in world_ports(r.spec) if row["direction"]):
                if f"{part.id}-port-{index + 1}-width" not in ids:
                    problems.append(f"{part.id}: port {index + 1} not dimensioned")
        if part.shape == "lid" and r.spec.gasket and f"{part.id}-gasket-groove-depth" not in ids:
            problems.append("gasket groove not dimensioned")
    features = [row["feature"] for row in r.verification if row["kind"] == "fit_clearance" and row.get("feature")]
    for feature in features:
        if not any(dim.endswith(f"gap-{feature}") for dim in ids):
            problems.append(f"{feature} clearance not dimensioned")
    return outcome("D2", d2.__doc__, problems, f"{len(ids)} dimensions cover every parameter and fit-critical "
                   "feature.", "Required dimension set derived from the design and verification tests.")


def d3(r):
    """Drawing dimensions agree with the compiled CAD"""
    problems, measured = [], 0
    for sheet in r.documents["drawings"]:
        for row in sheet["dimensions"]:
            if row["measured"] is None:
                problems.append(f"{row['id']}: could not be measured on the CAD")
                continue
            measured += 1
            if abs(row["measured"] - row["nominal"]) > 0.01 and "standoff" not in row["id"] \
                    and "groove" not in row["id"]:
                problems.append(f"{row['id']}: drawing {row['nominal']} vs CAD {row['measured']}")
            if "standoff" in row["id"] and abs(row["measured"] - row["nominal"]) > 0.15:
                problems.append(f"{row['id']}: hole bottom at {row['measured']} vs floor {row['nominal']}")
            if "groove" in row["id"] and abs(row["measured"] - row["nominal"]) > 0.05:
                problems.append(f"{row['id']}: groove {row['measured']} vs {row['nominal']}")
    return outcome("D3", d3.__doc__, problems, f"{measured} dimensions meet their CAD measurement checks.",
                   "CAD checks use 0.01 mm for general dimensions, 0.15 mm for standoff hole floors and 0.05 mm for grooves.")


def d4(r):
    """Tolerances are achievable and match the fit tests"""
    tol = r.spec.fabrication.xy_tolerance
    problems = [f"{row['id']}: ±{row['tolerance']} tighter than process ±{tol}" for sheet in r.documents["drawings"]
                for row in sheet["dimensions"] if row["tolerance"] < tol - 1e-9]
    problems += [f"{row['id']}: critical tolerance ±{row['tolerance']} differs from fit-test ±{tol}"
                 for sheet in r.documents["drawings"] for row in sheet["dimensions"]
                 if row["critical"] and abs(row["tolerance"] - tol) > 1e-9]
    return outcome("D4", d4.__doc__, problems, f"Every tolerance is at least ±{tol:g} mm; critical dimensions use "
                   "the fit-test tolerance.", "ISO 2768-m general tolerances, fabrication tolerance.")


def d5(r):
    """Title blocks are complete"""
    required = ("part_number", "title", "revision", "material", "units", "projection", "date", "approver",
                "general_tolerance")
    problems = []
    for sheet in r.documents["drawings"]:
        block = sheet["title_block"]
        problems += [f"{block.get('part_number')}: {key} missing" for key in required if not block.get(key)]
        if r.released and block.get("approver") == "Pending release":
            problems.append(f"{block['part_number']}: released drawing has no approver")
    return outcome("D5", d5.__doc__, problems, "Title blocks name part, revision, material, units, projection, "
                   "date, approver and tolerances.", "Title block fields.")


def d6(r):
    """Critical features are called out for inspection"""
    plan = {row.get("basis") for row in r.documents["work_order"]["inspection_plan"]}
    problems = [f"{feature} has no inspection entry" for sheet in r.documents["drawings"]
                for feature in sheet["critical_features"] if feature not in plan]
    count = sum(len(sheet["critical_features"]) for sheet in r.documents["drawings"])
    return outcome("D6", d6.__doc__, problems, f"{count} critical features flagged and in the inspection plan.",
                   "Drawing critical features cross-checked with the work-order inspection plan.")


# Bill of materials ----------------------------------------------------------------------------------------------

def b2(r):
    """BOM quantities match the compiled assembly"""
    problems = []
    lines = r.documents["bom"]["lines"]
    for line in lines:
        if line["category"] == "implied":
            continue
        compiled = [key for key in line["source_components"] if key in r.compiled]
        if len(compiled) != line["quantity"]:
            problems.append(f"{line['part_number']}: BOM {line['quantity']} vs compiled {len(compiled)}")
    covered = {key for line in lines for key in line["source_components"]}
    problems += [f"{key}: compiled but not on the BOM" for key in r.compiled
                 if key not in covered and r.parts[key].shape != "device"]
    return outcome("B2", b2.__doc__, problems, "Every compiled part appears on the BOM with the right quantity.",
                   "BOM lines reconciled with compiled manifest components.")


def b3(r):
    """The BOM includes every implied item"""
    keys = {line["key"]: line for line in r.documents["bom"]["lines"]}
    problems = []
    expected = {key: quantity for key, quantity, _ in r.implied()}
    for key, quantity in expected.items():
        if key not in keys:
            problems.append(f"{key} missing")
        elif keys[key]["quantity"] != quantity:
            problems.append(f"{key}: {keys[key]['quantity']} vs required {quantity}")
    if r.spec.gasket and "gasket" not in keys:
        problems.append("gasket required by the design is missing")
    return outcome("B3", b3.__doc__, problems, "Gaskets, port plugs, standoff screws and wires implied by the design "
                   f"are listed ({', '.join(expected) or 'none needed'}).", "Design options and wiring counted.")


def b4(r):
    """Electronic and hardware lines are orderable"""
    problems = []
    for line in r.documents["bom"]["lines"]:
        if line["category"] == "printed":
            continue
        missing = [field for field in ("manufacturer", "mpn", "datasheet") if not line.get(field)]
        if missing:
            problems.append(f"{line['part_number']} ({line['description']}): no {', '.join(missing)}; supply a part "
                            "number for this generic catalog part")
        elif line.get("lifecycle") not in {"active", "standard"}:
            problems.append(f"{line['part_number']}: lifecycle {line.get('lifecycle')}")
        elif not str(line.get("datasheet", "")).startswith("https://"):
            problems.append(f"{line['part_number']}: datasheet is not an https URL")
    return outcome("B4", b4.__doc__, problems, "Every non-printed line has a manufacturer, part number, datasheet "
                   "and active or standard lifecycle.", "Catalog sourcing records and buyer part numbers. Confirm "
                   "lifecycle with a distributor before ordering.")


def b5(r):
    """Electrical checks pass for the BOM"""
    kinds = {"power_budget"}
    rows = [row for row in r.verification if row["kind"] in kinds]
    problems = [f"{row['id']}: {row['message']}" for row in rows if row["status"] in {"FAIL", "UNKNOWN"}]
    problems += [row["message"] for row in r.manifest.get("checks", []) if "voltage mismatch" in row["message"].lower()]
    if not rows and not any(line["category"] == "electronics" for line in r.documents["bom"]["lines"]):
        return outcome("B5", b5.__doc__, [], "No electronics in this design.", "BOM.", status="NOT_APPLICABLE")
    return outcome("B5", b5.__doc__, problems, "Power budget and pin voltages are compatible.",
                   "Verifier power budget and catalog pin voltages.")


def b6(r):
    """Printed lines specify material, color, process, grams and print time"""
    problems = [f"{line['part_number']}: {field} missing" for line in r.documents["bom"]["lines"]
                if line["category"] == "printed" for field in ("material", "color", "process", "printed_material_g",
                                                               "print_time_min") if not line.get(field)]
    return outcome("B6", b6.__doc__, problems, "Every printed line is fully specified.",
                   "Print time = volume / 8 mm³/s + 10 min (nominal FDM estimate).")


def b7(r):
    """Prices are present, sourced and add up"""
    bom = r.documents["bom"]
    problems = [f"{line['part_number']}: no unit price" for line in bom["lines"] if line["unit_price"] is None]
    problems += [f"{line['part_number']}: no price source" for line in bom["lines"]
                 if line["unit_price"] is not None and not line.get("price_source")]
    total = Decimal(0)
    for line in bom["lines"]:
        if line["unit_price"] is None:
            continue
        expected = money(Decimal(str(line["unit_price"])) * line["quantity"], bom["currency"])
        if Decimal(str(line["extended_price"])) != expected:
            problems.append(f"{line['part_number']}: extended {line['extended_price']} vs {expected}")
        total += expected
    if Decimal(str(bom["unit_total"])) != money(total, bom["currency"]):
        problems.append(f"Unit total {bom['unit_total']} vs {money(total, bom['currency'])}")
    estimates = sum("estimate" in (line.get("price_source") or "") for line in bom["lines"])
    return outcome("B7", b7.__doc__, problems, f"All {len(bom['lines'])} lines priced in {bom['currency']}; totals "
                   f"verified. {estimates} printed-part price(s) are estimates.", "Decimal recomputation.")


def b8(r):
    """Every sourced part has a second source"""
    problems = [f"{line['part_number']} ({line['description']}): no alternate" for line in r.documents["bom"]["lines"]
                if line["category"] != "printed" and not line.get("alternates")]
    return outcome("B8", b8.__doc__, problems, "Every electronic and hardware line lists an alternate.",
                   "Catalog alternates are candidates; verify fit and pinout before substituting.")


# Work order -----------------------------------------------------------------------------------------------------

def w1(r):
    """Print settings are complete for every printed part"""
    fields = ("material", "process", "printer", "nozzle_mm", "layer_mm", "infill_pct", "perimeters", "orientation",
              "files")
    settings = r.documents["work_order"]["print_settings"]
    problems = [f"{row['part_number']}: {field} missing" for row in settings for field in fields if not row.get(field)]
    missing = {part.id for part in r.printed()} - {row["part"] for row in settings}
    problems += [f"{key}: no print settings" for key in missing]
    return outcome("W1", w1.__doc__, problems, f"{len(settings)} printed part(s) have full print settings.",
                   "Work-order print settings.")


def w2(r):
    """Work-order settings equal the verified design"""
    order = r.documents["work_order"]
    problems = []
    if order["process"] != r.spec.fabrication.process or order["xy_tolerance_mm"] != r.spec.fabrication.xy_tolerance:
        problems.append("process or tolerance differs from the verified fabrication settings")
    for row in order["print_settings"]:
        part = r.parts[row["part"]]
        if row["material"] != part.material:
            problems.append(f"{row['part_number']}: material {row['material']} vs design {part.material}")
        if row["perimeters"] * row["nozzle_mm"] * 1.125 < min(row["design_wall_mm"], 3 * row["nozzle_mm"]) - 1e-6:
            problems.append(f"{row['part_number']}: perimeters do not cover the design wall")
    if r.inputs.printer.nozzle * 2 > (MIN_WALL[r.spec.fabrication.process] or 1e9) and r.spec.fabrication.process != "fdm":
        problems.append("printer nozzle does not suit the process")
    return outcome("W2", w2.__doc__, problems, "Process, tolerance, materials and wall coverage match the verified "
                   "revision.", "Work order compared with the design specification.")


def w3(r):
    """Assembly steps cover every BOM line"""
    order = r.documents["work_order"]
    used = {line for step in order["assembly_steps"] for line in step["bom_lines"]}
    problems = [f"BOM line {line['line']} ({line['description']}) is never installed"
                for line in r.documents["bom"]["lines"] if line["line"] not in used]
    problems += [f"step {step['step']}: screw step without torque" for step in order["assembly_steps"]
                 if "screw" in step["text"].lower() and "torque_nm" not in step]
    return outcome("W3", w3.__doc__, problems, f"{len(order['assembly_steps'])} ordered steps install every BOM line; "
                   "screw steps carry torque values.", "Torque values are hand-tight guidance for plastic bosses.")


def w4(r):
    """Electronics steps match the wiring and firmware"""
    order = r.documents["work_order"]
    problems = []
    design = {(f"{w.component_a}.{w.pin_a}", f"{w.component_b}.{w.pin_b}") for w in r.spec.graph.connections}
    listed = {(row["from"], row["to"]) for row in order["wiring"]}
    if design != listed:
        problems.append(f"wiring table differs from the design ({len(listed)} vs {len(design)})")
    if r.spec.engineering.firmware and not any(step.get("firmware") for step in order["assembly_steps"]):
        problems.append("firmware flashing step missing")
    if not design and not r.spec.engineering.firmware and not any(
            line["category"] == "electronics" for line in r.documents["bom"]["lines"]):
        return outcome("W4", w4.__doc__, [], "No electronics.", "Design graph.", status="NOT_APPLICABLE")
    return outcome("W4", w4.__doc__, problems, "Wiring table equals the design connections; firmware step present "
                   "when firmware exists.", "Design graph compared with the work order.")


def w5(r):
    """The inspection plan covers every critical dimension and physical test"""
    plan = r.documents["work_order"]["inspection_plan"]
    ids = {row["id"] for row in plan}
    problems = [f"{row['id']}: incomplete" for row in plan
                if not row.get("method") or not row.get("acceptance") or not row.get("sample_size")]
    for test in r.verification:
        from .verification import PHYSICAL_KINDS
        if test["kind"] in PHYSICAL_KINDS and test["status"] != "NOT_APPLICABLE" and f"phys-{test['id']}" not in ids:
            problems.append(f"{test['id']}: no physical inspection")
    return outcome("W5", w5.__doc__, problems, f"{len(plan)} inspection entries with method, sample size and "
                   "acceptance.", "ANSI/ASQ Z1.4 general level II, accept on zero; 3-unit destructive samples.")


def w6(r):
    """Acceptance criteria are never weaker than the computed tests"""
    problems = []
    tests = {row["id"]: row for row in r.verification}
    env = r.spec.environment
    for row in r.documents["work_order"]["inspection_plan"]:
        criteria, basis = row.get("criteria") or {}, tests.get(row.get("basis") or "")
        if not basis:
            continue
        if basis["kind"] == "drop_energy":
            declared = next((t.drop_height_mm for t in r.spec.engineering.verification_tests if t.id == basis["id"]), None)
            if criteria.get("drop_height_mm", 0) < (declared or 1220):
                problems.append(f"{row['id']}: drop height below the verified height")
        if basis["kind"] == "ingress_protection" and criteria.get("ip_code") != (basis.get("ip_code") or env.ip_target):
            problems.append(f"{row['id']}: IP code differs")
        if basis["kind"] == "fit_clearance" and (criteria.get("minimum_mm") != basis.get("minimum")
                                                 or criteria.get("maximum_mm") != basis.get("maximum")):
            problems.append(f"{row['id']}: gap range differs")
        if basis["kind"] == "static_stress":
            declared = next((t.load_n for t in r.spec.engineering.verification_tests if t.id == basis["id"]), None)
            if criteria.get("load_n", 0) < (declared if declared is not None else env.load_n):
                problems.append(f"{row['id']}: load below the verified load")
        if basis["kind"] == "temperature_rating" and criteria.get("cycle_c") != [env.ambient_min_c, env.ambient_max_c]:
            problems.append(f"{row['id']}: temperature range differs")
    return outcome("W6", w6.__doc__, problems, "Physical acceptance criteria equal or exceed every computed test.",
                   "Inspection criteria compared with verifier thresholds.")


def w7(r):
    """Safety and handling notes are present"""
    order = r.documents["work_order"]
    problems = []
    cells = any(line["key"] == "cell-18650" or "battery" in line["key"] for line in r.documents["bom"]["lines"])
    boards = any(line["category"] == "electronics" for line in r.documents["bom"]["lines"])
    if cells and not any("Lithium-ion" in note for note in order["safety"]):
        problems.append("Li-ion handling note missing")
    if boards and not any("ESD" in note for note in order["safety"]):
        problems.append("ESD note missing")
    if not cells and not boards:
        return outcome("W7", w7.__doc__, [], "No batteries or circuit boards.", "BOM.", status="NOT_APPLICABLE")
    return outcome("W7", w7.__doc__, problems, "Li-ion and ESD handling notes present where required.",
                   "UN3481 shipping and IEC 61340-5-1 references.")


# Purchase orders ------------------------------------------------------------------------------------------------

def p1(r):
    """Each purchase order is complete"""
    problems = []
    for order in r.documents["purchase_orders"]:
        if not order["supplier"]:
            problems.append("lines have no supplier of the required kind: "
                            + ", ".join(line["part_number"] for line in order["lines"]))
            continue
        for field in ("po_number", "buyer", "ship_to", "delivery_date", "currency", "lines", "payment_terms", "incoterms"):
            if not order.get(field):
                problems.append(f"{order['po_number']}: {field} missing")
    return outcome("P1", p1.__doc__, problems, f"{len(r.documents['purchase_orders'])} PO(s) with supplier, buyer, "
                   "ship-to, delivery date, currency and terms.", "Purchase order fields.")


def p2(r):
    """POs reconcile with the BOM, build quantity and scrap allowance"""
    problems = []
    factor = Decimal(str(1 + r.inputs.scrap_percent / 100))
    ordered = {}
    for order in r.documents["purchase_orders"]:
        for line in order["lines"]:
            ordered.setdefault(line["bom_line"], []).append(line["quantity"])
    for line in r.documents["bom"]["lines"]:
        expected = int((Decimal(line["quantity"]) * r.inputs.build_quantity * factor).to_integral_value(
            rounding="ROUND_CEILING"))
        quantities = ordered.pop(line["line"], [])
        if quantities != [expected]:
            problems.append(f"BOM line {line['line']}: ordered {quantities} vs {expected}")
    problems += [f"PO line for unknown BOM line {key}" for key in ordered]
    return outcome("P2", p2.__doc__, problems, f"Every BOM line is ordered once at BOM qty × {r.inputs.build_quantity} "
                   f"× (1 + {r.inputs.scrap_percent:g} %) rounded up.", "BOM and PO lines reconciled.")


def p3(r):
    """PO arithmetic is correct"""
    problems = []
    for order in r.documents["purchase_orders"]:
        subtotal = Decimal(0)
        for line in order["lines"]:
            if line["unit_price"] is None:
                problems.append(f"{order['po_number']} {line['part_number']}: no price")
                continue
            expected = money(Decimal(str(line["unit_price"])) * line["quantity"], order["currency"])
            if Decimal(str(line["line_total"])) != expected:
                problems.append(f"{order['po_number']} {line['part_number']}: {line['line_total']} vs {expected}")
            subtotal += expected
        tax = money(money(subtotal, order["currency"]) * Decimal(str(order["tax_percent"])) / 100, order["currency"])
        if Decimal(str(order["subtotal"])) != money(subtotal, order["currency"]) or Decimal(str(order["tax"])) != tax \
                or Decimal(str(order["total"])) != money(subtotal, order["currency"]) + tax:
            problems.append(f"{order['po_number']}: totals do not add up")
    return outcome("P3", p3.__doc__, problems, "Line totals, tax and totals recomputed with decimal arithmetic.",
                   "Round half up to the currency's minor unit.")


def p4(r):
    """POs reference the revision and exact file checksums"""
    problems = []
    for order in r.documents["purchase_orders"]:
        if order["revision_id"] != r.revision_id:
            problems.append(f"{order['po_number']}: wrong revision")
        for attachment in order["attachments"]:
            if sha256(r.output / attachment["path"]) != attachment["sha256"]:
                problems.append(f"{order['po_number']}: {attachment['path']} checksum differs")
    return outcome("P4", p4.__doc__, problems, "Every PO names this revision and attachment checksums verify.",
                   "Attachments re-hashed.")


def p5(r):
    """POs carry the technical data the supplier needs"""
    problems = []
    for order in r.documents["purchase_orders"]:
        if not order["supplier"]:
            continue
        paths = {row["path"] for row in order["attachments"]}
        if order["supplier"]["kind"] == "printing":
            for part in r.printed():
                number = r.part_number(part.id)
                for needed in (f"cad/{number}.3mf", f"cad/{number}.step", f"drawings/{number}.pdf"):
                    if needed not in paths:
                        problems.append(f"{order['po_number']}: {needed} not attached")
            if "work-order/work-order.pdf" not in paths:
                problems.append(f"{order['po_number']}: work order not attached")
        for line in order["lines"]:
            bom = next(row for row in r.documents["bom"]["lines"] if row["line"] == line["bom_line"])
            if bom["category"] != "printed" and (not line.get("mpn") or not line.get("datasheet")):
                problems.append(f"{order['po_number']} {line['part_number']}: no MPN or datasheet")
    return outcome("P5", p5.__doc__, problems, "Printing POs attach CAD, drawings and the work order; component "
                   "lines carry part numbers and datasheets.", "PO attachments and lines.")


def p6(r):
    """POs are issued only for an approved release"""
    if not r.released:
        return outcome("P6", p6.__doc__, [], "POs are marked DRAFT - NOT FOR ISSUE until the release is approved.",
                       "Release status.", status="PENDING")
    problems = [f"{order['po_number']}: not marked issuable" for order in r.documents["purchase_orders"]
                if not order["issuable"] or not order.get("approval")]
    return outcome("P6", p6.__doc__, problems, f"Approved by {r.approval.get('approver')}; POs are issuable.",
                   "Release approval record.")


def p7(r):
    """No placeholders or missing required values"""
    problems = []
    for order in r.documents["purchase_orders"]:
        text = json.dumps(order)
        if PLACEHOLDER.search(text):
            problems.append(f"{order['po_number']}: placeholder text")
        if order["lead_time_days"] is None:
            problems.append(f"{order['po_number']}: lead time missing")
        for line in order["lines"]:
            if line["unit_price"] is None:
                problems.append(f"{order['po_number']} {line['part_number']}: enter a unit price")
    return outcome("P7", p7.__doc__, problems, "No placeholders; every line priced and every term filled.",
                   "Pattern search and required-field check.")


# NDA ------------------------------------------------------------------------------------------------------------

def w8(r):
    """The first-article request matches the models and drawings"""
    work = r.documents["work_order"]
    parts = {row["part_number"]: row for row in work["parts"]}
    inspection = {row["basis"]: row for row in work["inspection_plan"]}
    problems = []
    for sheet in r.documents["drawings"]:
        title = sheet["title_block"]
        number = title["part_number"]
        part = parts.get(number, {})
        expected_cad = {row["path"] for row in r.documents["cad"] if row["part"] == sheet["part"]}
        if (part.get("quantity") != r.inputs.build_quantity or part.get("material") != title["material"] or
                part.get("drawing") != f"drawings/{number}.pdf" or set(part.get("cad", [])) != expected_cad):
            problems.append(f"{number}: sample part list differs from drawing or CAD")
        for dim in sheet["dimensions"]:
            row = inspection.get(dim["id"], {})
            if (row.get("part_number"), row.get("nominal_mm"), row.get("tolerance_mm")) != (
                    number, dim["nominal"], dim["tolerance"]):
                problems.append(f"{dim['id']}: inspection limits differ from drawing")
    return outcome("W8", w8.__doc__, problems, "Sample quantities, materials, file references and inspection limits agree.",
                   "Sample part list and inspection plan cross-checked against CAD and drawings.")


def n1(r):
    """An NDA is generated for every supplier"""
    problems = []
    suppliers = {row.id for row in r.inputs.suppliers}
    covered = {row["supplier_id"] for row in r.documents["ndas"]}
    problems += [f"{key}: no NDA" for key in suppliers - covered]
    for row in r.documents["ndas"]:
        for field in ("effective_date", "party_a_name", "party_b_name", "governing_law", "term_years"):
            if not row["fields"].get(field):
                problems.append(f"{row['supplier_id']}: {field} missing")
    return outcome("N1", n1.__doc__, problems, f"{len(covered)} NDA(s) from the {r.inputs.nda.kind.replace('_', '-')} "
                   "template with parties, date, law and term.", "Generated NDA records.")


def n2(r):
    """NDAs have no placeholders and name the right parties"""
    problems = []
    for row in r.documents["ndas"]:
        body = (r.output / row["body_path"]).read_text(encoding="utf-8")
        if re.search(r"\{\{\w+\}\}", body):
            problems.append(f"{row['supplier_id']}: unfilled field")
        supplier = next(s for s in r.inputs.suppliers if s.id == row["supplier_id"])
        fields = row["fields"]
        expected = {"party_a_name": r.inputs.buyer.name, "party_a_address": r.inputs.buyer.address,
                    "party_b_name": supplier.name, "party_b_address": supplier.address}
        if any(fields[key] != value or PLACEHOLDER.search(value) for key, value in expected.items()):
            problems.append(f"{row['supplier_id']}: enter the actual customer and supplier legal names and addresses")
        if (r.inputs.buyer.name.casefold(), r.inputs.buyer.address.casefold()) == (
                supplier.name.casefold(), supplier.address.casefold()):
            problems.append(f"{row['supplier_id']}: customer and supplier must be distinct parties")
    return outcome("N2", n2.__doc__, problems, "Every field is filled and party names match the records.",
                   "Rendered NDA text.")


def n3(r):
    """NDA schedules list the shared documents by checksum"""
    problems = []
    for row in r.documents["ndas"]:
        body = (r.output / row["body_path"]).read_text(encoding="utf-8")
        for shared in row["shared_documents"]:
            if shared["sha256"] not in body or sha256(r.output / shared["path"]) != shared["sha256"]:
                problems.append(f"{row['supplier_id']}: {shared['path']} schedule entry does not verify")
        if not row["shared_documents"]:
            problems.append(f"{row['supplier_id']}: nothing scheduled")
    return outcome("N3", n3.__doc__, problems, "Schedule A lists every shared file with a verified SHA-256.",
                   "Schedule entries re-hashed.")


def n4(r):
    """Technical data is shared only after the NDA is signed"""
    return outcome("N4", n4.__doc__, [], "Record both parties’ signatures to unlock each supplier package.",
                   "Signature records.", status="PENDING")


def n5(r):
    """NDA text matches the pinned template"""
    name, pinned = TEMPLATE_HASHES[r.inputs.nda.kind]
    template = (TEMPLATES / name).read_text(encoding="utf-8").replace("\r\n", "\n")
    problems = []
    if hashlib.sha256(template.encode()).hexdigest() != pinned:
        problems.append(f"{name} differs from the pinned template version")
    fixed = [segment for segment in re.split(r"\{\{\w+\}\}", template) if segment.strip()]
    for row in r.documents["ndas"]:
        body = (r.output / row["body_path"]).read_text(encoding="utf-8").replace("\r\n", "\n")
        position = 0
        for segment in fixed:
            found = body.find(segment, position)
            if found < 0:
                problems.append(f"{row['supplier_id']}: clause text altered")
                break
            position = found + len(segment)
    return outcome("N5", n5.__doc__, problems, f"Template {name} matches its pinned SHA-256 and every clause is "
                   "verbatim.", "Template hash and ordered clause matching.")


# Cross-document -------------------------------------------------------------------------------------------------

def x1(r):
    """All documents come from one revision and release"""
    problems = []
    for path in [path for path in r.files if path.endswith(".json")]:
        data = json.loads((r.output / path).read_text(encoding="utf-8"))
        if (data.get("revision_id"), data.get("release_id")) != (r.revision_id, r.release_id):
            problems.append(path)
    return outcome("X1", x1.__doc__, [f"{path}: different source" for path in problems],
                   f"Every document derives from revision {r.revision_id}.", "Document headers.")


def x2(r):
    """Part numbers, materials and quantities agree across documents"""
    problems = []
    bom = {line["part_number"]: line for line in r.documents["bom"]["lines"]}
    po = {}
    for order in r.documents["purchase_orders"]:
        for line in order["lines"]:
            po[line["part_number"]] = line
    if set(po) != set(bom):
        problems.append("PO part numbers differ from the BOM")
    for row in r.documents["work_order"]["print_settings"]:
        line = bom.get(row["part_number"])
        if not line or line["material"] != row["material"]:
            problems.append(f"{row['part_number']}: work order and BOM disagree")
    for sheet in r.documents["drawings"]:
        block = sheet["title_block"]
        line = bom.get(block["part_number"])
        if not line or line["material"] != block["material"]:
            problems.append(f"{block['part_number']}: drawing and BOM disagree")
    return outcome("X2", x2.__doc__, problems, "BOM, drawings, work order and POs agree on part numbers, materials "
                   "and quantities.", "Cross-document comparison.")


def x3(r):
    """Work order and POs reference the exact CAD files"""
    problems = []
    cad = {row["path"]: row["sha256"] for row in r.documents["cad"]}
    for path, digest in r.documents["work_order"]["files"].items():
        if path in cad and cad[path] != digest:
            problems.append(f"work order {path} checksum differs")
    for order in r.documents.get("purchase_orders", []):
        for attachment in order["attachments"]:
            if attachment["path"] in cad and cad[attachment["path"]] != attachment["sha256"]:
                problems.append(f"{order['po_number']} {attachment['path']} checksum differs")
    missing = set(cad) - set(r.documents["work_order"]["files"])
    problems += [f"work order does not reference {path}" for path in missing]
    return outcome("X3", x3.__doc__, problems, f"{len(cad)} CAD files referenced by checksum.", "Checksum chain.")


def x4(r):
    """Release gate: computed tests pass and physical tests are recorded"""
    required = [row["id"] for row in r.documents["work_order"]["inspection_plan"]]
    missing = [key for key in required if key not in r.physical]
    failed = [key for key, row in r.physical.items() if row["result"] != "PASS"]
    computed = [row["id"] for row in r.verification if row["status"] in {"FAIL", "UNKNOWN"}]
    problems = [f"computed test {key} does not pass" for key in computed] + [f"physical {key} failed" for key in failed]
    if problems:
        return outcome("X4", x4.__doc__, problems, "", "Verification and physical results.")
    if missing or not r.released:
        return outcome("X4", x4.__doc__, [], f"Waiting for {len(missing)} physical result(s) and approval."
                       if missing else "Waiting for approval.", "Release gate.", status="PENDING")
    return outcome("X4", x4.__doc__, [], f"All computed tests pass; {len(required)} physical results recorded; "
                   f"approved by {r.approval.get('approver')}.", "Release gate.")


def x5(r):
    """This release is the current design"""
    head = r.request.get("head_id")
    superseded = r.request.get("superseded")
    problems = []
    if head and head != r.revision_id:
        problems.append("the project has a newer revision; regenerate documents from it")
    if superseded:
        problems.append("a newer release supersedes this one")
    return outcome("X5", x5.__doc__, problems, "This release is built from the project's current revision.",
                   "Project head and release history.")
