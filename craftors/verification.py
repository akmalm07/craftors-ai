"""Verification test planning shared by the agent pipeline, the CAD subprocess and the report.

Tests are declarative records (see engineering_types.VerificationTest). The AI may propose additional tests,
but it cannot remove or weaken the default tests below, and every test is executed deterministically.
"""
import math

from .engineering_types import VerificationTest

# Nominal room-temperature values for first-order estimates only. They are typical datasheet ranges, not a
# specific grade: "strain" is a conservative recoverable working strain, "modulus" is Young's modulus in Pa,
# and "density" is g/cm³. Confirm against the selected filament or resin datasheet before production.
MATERIALS = {
    "TPU": {"density": 1.21, "modulus": 26e6, "strain": 0.5},
    "PETG": {"density": 1.27, "modulus": 2.1e9, "strain": 0.04},
    "ABS": {"density": 1.04, "modulus": 2.2e9, "strain": 0.035},
    "PLA": {"density": 1.24, "modulus": 3.5e9, "strain": 0.02},
    "PA12": {"density": 1.01, "modulus": 1.7e9, "strain": 0.04},
    "Resin": {"density": 1.18, "modulus": 2.5e9, "strain": 0.015},
    "Aluminum": {"density": 2.70, "modulus": 69e9, "strain": 0.002},
}
DROP_HEIGHT_MM = 1220  # 4 ft, a common transit drop height in MIL-STD-810 style procedures.
PHYSICAL_KINDS = {"drop_energy": "Drop-test production samples from the rated height onto each corner and face.",
                  "insertion_strain": "Install and remove the device repeatedly and check for whitening or cracking.",
                  "fit_clearance": "Check the fit on a physical device. Printer tolerance changes real clearance.",
                  "access_opening": "Press every button and connect a cable through the printed case."}


def test(id, kind, title, rationale, **values):
    return VerificationTest(id=id, kind=kind, title=title, rationale=rationale, origin="default", **values)


def default_tests(spec):
    """Product-type defaults that always run, independent of the AI test plan."""
    rows = []
    case = next((part for part in spec.graph.components if part.shape == "device_case"), None)
    reference = next((part for part in spec.graph.components if part.shape == "device"), None)
    if case and reference:
        common = {"component_id": case.id, "reference_id": reference.id}
        rows += [
            test("fit-interference", "fit_no_interference", "Device fits without interference",
                 "The device envelope must not intersect any case material.", maximum=0.001, **common),
            test("fit-clearance", "fit_clearance", "Fit clearance stays snug",
                 "Positive gaps avoid scraping, and limited lateral clearance prevents rattle.",
                 minimum=0.05, maximum=0.6, **common),
            test("access-openings", "access_opening", "Camera, buttons and ports are reachable",
                 "Every device control, lens and port needs an unobstructed opening.", **common),
            test("screen-retention", "retention_lip", "Screen lip retains the device",
                 "An overhang on every display edge holds the device in place.", minimum=0.5, **common),
            test("insertion-strain", "insertion_strain", "Installation stays within material strain",
                 "The wall must flex over the lip without permanent deformation.", **common),
            test("drop-corner", "drop_energy", "Corner drop energy is absorbed",
                 "The corner bumper should absorb a 1.22 m drop of the device and case.",
                 drop_height_mm=DROP_HEIGHT_MM, safety_factor=1.0, **common),
            test("case-mass", "mass_limit", "Case mass stays pocketable",
                 "A protective phone case should stay light.", maximum=60, component_id=case.id),
            test("case-wall", "wall_minimum", "Walls meet the FDM minimum",
                 "Thin flexible walls tear and print poorly.", minimum=1.0, component_id=case.id),
        ]
    return rows


def merge(spec, proposed):
    """Defaults first, then valid AI tests with new IDs that reference existing components."""
    ids = {part.id for part in spec.graph.components}
    tests = default_tests(spec)
    seen = {row.id for row in tests}
    for row in proposed:
        row = VerificationTest.model_validate({**row.model_dump(), "origin": "ai"})
        if row.id in seen or (row.component_id and row.component_id not in ids) or (
                row.reference_id and row.reference_id not in ids):
            continue
        seen.add(row.id)
        tests.append(row)
    return tests[:40]


def auto_repair(spec, results, lock_material=False):
    """Deterministic engineering corrections for failed case tests. Returns (case, material, notes) or None.

    With lock_material, an explicitly requested material is never substituted. Conflicts are left failing."""
    from .devices import device
    from .schema import CaseSpec
    part = next((row for row in spec.graph.components if row.shape == "device_case"), None)
    if not part:
        return None
    values = part.case.model_dump()
    material = part.material
    notes = []
    limits = {name: (next((m.ge for m in field.metadata if hasattr(m, "ge")), None),
                     next((m.le for m in field.metadata if hasattr(m, "le")), None))
              for name, field in CaseSpec.model_fields.items()}

    def bounded(name, value):
        low, high = limits.get(name, (None, None))
        return round(min(high if high is not None else value, max(low if low is not None else value, value)), 3)

    handled = set()
    for row in results:
        key = (row["kind"], row.get("feature") if row["kind"] == "wall_minimum" else
               row["kind"] == "fit_clearance" and bool(row.get("feature")))
        if row["status"] != "FAIL" or key in handled:
            continue
        kind = row["kind"]
        handled.add(key)
        if kind == "drop_energy" and MATERIALS.get(material, {}).get("strain", 0) < 0.1 and not lock_material:
            material = "TPU"
            notes.append("Switched to TPU because rigid plastics cannot absorb the drop energy elastically.")
        elif kind == "drop_energy":
            profile = device(values["device_id"])
            inner = profile["corner_radius"] + values["clearance"]
            outer = inner + values["wall"] + values["bumper"]
            required = float(str(row["expected"]).lstrip(">= ")) * 1.1
            ratio = required / max(row["actual"], 1e-6)
            target = math.sqrt(inner ** 2 + (outer ** 2 - inner ** 2) * ratio)
            values["bumper"] = bounded("bumper", target - inner - values["wall"] + 0.1)
            notes.append(f"Increased corner bumpers to {values['bumper']:g} mm for drop energy.")
            if MATERIALS.get(material, {}).get("strain", 0) < 0.1:
                notes.append(f"The requested {material} is rigid and absorbs little drop energy. TPU, or a TPU "
                             "bumper over a rigid shell, would meet the drop test. The material was kept as requested.")
        elif kind == "insertion_strain":
            if MATERIALS.get(material, {}).get("strain", 0) < 0.1 and not lock_material:
                material = "TPU"
                notes.append("Switched to TPU so the one-piece case can flex over the screen lip.")
            else:
                values["lip"] = bounded("lip", values["lip"] * 0.7)
                notes.append(f"Reduced the screen lip to {values['lip']:g} mm to lower installation strain.")
        elif kind == "fit_clearance" and row.get("feature"):
            for name in ("opening_margin", "camera_margin"):
                solved = solve_margin(results, name, part.case, values[name])
                if solved:
                    values[name], note = bounded(name, solved[0]), solved[1]
                    notes.append(note.format(value=values[name]))
        elif kind == "fit_clearance":
            if row["actual"] is not None and row["actual"] < 0.05:
                values["clearance"] = bounded("clearance", values["clearance"] + 0.15)
            else:
                values["clearance"] = bounded("clearance", min(values["clearance"], 0.5))
            notes.append(f"Set fit clearance to {values['clearance']:g} mm.")
        elif kind == "fit_no_interference":
            values["clearance"] = bounded("clearance", values["clearance"] + 0.15)
            values["opening_margin"] = bounded("opening_margin", values["opening_margin"] + 0.4)
            values["camera_margin"] = bounded("camera_margin", values["camera_margin"] + 0.4)
            notes.append("Enlarged clearance and openings to remove interference.")
        elif kind == "access_opening":
            values["opening_margin"] = bounded("opening_margin", values["opening_margin"] + 0.5)
            values["camera_margin"] = bounded("camera_margin", values["camera_margin"] + 0.5)
            notes.append("Enlarged button, port and camera openings.")
        elif kind == "retention_lip":
            values["lip"] = bounded("lip", max(values["lip"], 0.8))
            notes.append(f"Set the screen lip to {values['lip']:g} mm.")
        elif kind == "wall_minimum":
            minimum = max(row.get("minimum") or 1.0, 1.0)
            names = [row["feature"]] if row.get("feature") in {"wall", "back", "lip_thickness", "bumper"} else [
                "wall", "back", "lip_thickness"]
            for name in names:
                values[name] = bounded(name, max(values[name], minimum + 0.05))
            notes.append(f"Raised the {', '.join(n.replace('_', ' ') for n in names)} to at least {minimum:g} mm.")
        elif kind == "mass_limit":
            values["bumper"] = bounded("bumper", values["bumper"] * 0.8)
            values["wall"] = bounded("wall", max(1.2, values["wall"] * 0.9))
            notes.append("Thinned the bumpers and walls to reduce mass.")
    notes = list(dict.fromkeys(notes))
    case = CaseSpec.model_validate(values)
    if case == part.case and material == part.material:
        return None
    return case, material, notes


def solve_margin(results, name, case, current):
    """Choose one opening margin that satisfies every feature clearance test that depends on it.

    Each feature's gap is the margin plus a measured offset (for example a flush port sits behind the wall
    line), so every test bounds the margin. The middle of the intersection is chosen. Returns (value, note)."""
    camera = name == "camera_margin"
    margin = getattr(case, name)
    low, high = 0.3, 5.0
    rows = [row for row in results if row["kind"] == "fit_clearance" and row.get("feature")
            and (row["feature"] == "camera") == camera and isinstance(row.get("actual"), (int, float))]
    if not rows or all(row["status"] == "PASS" for row in rows):
        return None
    for row in rows:
        offset = row["actual"] - margin
        if row.get("minimum") is not None:
            low = max(low, row["minimum"] - offset + 0.02)
        if row.get("maximum") is not None:
            high = min(high, row["maximum"] - offset - 0.02)
    label = "camera" if camera else "feature"
    if low <= high:
        target = (low + high) / 2 if high < 5 else low + 0.25
        return target, f"Set the {label} opening margin to {{value:g}} mm so every {label} clearance test passes."
    target = (low + high) / 2
    return target, (f"Set the {label} opening margin to {{value:g}} mm. The {label} clearance tests request "
                    "incompatible ranges and cannot all pass with one opening margin.")


def failing(report):
    """Findings the design loop should repair: failed tests and geometry defects."""
    codes = {"CAD_COMPONENT_COLLISION", "CAD_INVALID_GEOMETRY"}
    return [row for row in report.get("findings", [])
            if row["status"] == "FAIL" and (row["code"].startswith("TEST_") or row["code"] in codes)]


def readiness(results):
    """Summarize executed tests. Computation can pass; physical testing is always listed separately."""
    passed = [row for row in results if row["status"] == "PASS"]
    failed = [row for row in results if row["status"] == "FAIL"]
    unknown = [row for row in results if row["status"] not in {"PASS", "FAIL", "NOT_APPLICABLE"}]
    physical = sorted({PHYSICAL_KINDS[row["kind"]] for row in results if row["kind"] in PHYSICAL_KINDS})
    return {"tests": len(results), "passed": len(passed), "failed": len(failed), "unverified": len(unknown),
            "ai_generated": sum(row["origin"] == "ai" for row in results),
            "computational_checks_passed": bool(results) and not failed and not unknown,
            "physical_tests_required": physical}
