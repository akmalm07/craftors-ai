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
    # yield_mpa: tensile yield; service_c: highest continuous use temperature (about HDT at 0.45 MPa less a
    # margin); min_c: lowest use temperature before embrittlement; uv: outdoor weathering class.
    "TPU": {"density": 1.21, "modulus": 26e6, "strain": 0.5, "yield_mpa": 8, "service_c": 60, "min_c": -30, "uv": "moderate"},
    "PETG": {"density": 1.27, "modulus": 2.1e9, "strain": 0.04, "yield_mpa": 45, "service_c": 65, "min_c": -20, "uv": "moderate"},
    "ABS": {"density": 1.04, "modulus": 2.2e9, "strain": 0.035, "yield_mpa": 40, "service_c": 85, "min_c": -20, "uv": "poor"},
    "PLA": {"density": 1.24, "modulus": 3.5e9, "strain": 0.02, "yield_mpa": 50, "service_c": 50, "min_c": -10, "uv": "poor"},
    "PA12": {"density": 1.01, "modulus": 1.7e9, "strain": 0.04, "yield_mpa": 45, "service_c": 95, "min_c": -40, "uv": "moderate"},
    "Resin": {"density": 1.18, "modulus": 2.5e9, "strain": 0.015, "yield_mpa": 45, "service_c": 50, "min_c": 0, "uv": "poor"},
    "Aluminum": {"density": 2.70, "modulus": 69e9, "strain": 0.002, "yield_mpa": 240, "service_c": 150, "min_c": -80, "uv": "good"},
    # Quasi-isotropic woven carbon/epoxy plate, in-plane values. Strength is a conservative design allowable well
    # below laminate ultimate; out-of-plane loads, drilled edges and impact need their own checks.
    "Carbon Fiber": {"density": 1.55, "modulus": 50e9, "strain": 0.008, "yield_mpa": 350, "service_c": 120, "min_c": -50, "uv": "moderate"},
    "Stainless Steel": {"density": 8.0, "modulus": 193e9, "strain": 0.001, "yield_mpa": 205, "service_c": 400, "min_c": -100, "uv": "good"},
}
DROP_HEIGHT_MM = 1220  # 4 ft, a common transit drop height in MIL-STD-810 style procedures.
PHYSICAL_KINDS = {"drop_energy": "Drop-test production samples from the rated height onto each corner and face.",
                  "insertion_strain": "Install and remove the device repeatedly and check for whitening or cracking.",
                  "fit_clearance": "Check the fit on a physical device. Printer tolerance changes real clearance.",
                  "access_opening": "Press every button and connect a cable through the printed case.",
                  "static_stress": "Load the printed part to the rated force and check for cracking or contact.",
                  "ingress_protection": "Run the IEC 60529 spray or immersion test on an assembled, gasketed unit.",
                  "thermal_rise": "Log internal temperature with a thermocouple at full load and maximum ambient.",
                  "temperature_rating": "Cycle a sample between the minimum and maximum service temperatures.",
                  "vibration_resonance": "Sine-sweep the assembly on a shaker table across the service range.",
                  "uv_resistance": "Expose a sample in a xenon-arc chamber (ISO 4892-2) or outdoors.",
                  "snap_fit_strain": "Assemble and release each snap joint 20 times and check for whitening or cracks.",
                  "beam_bending": "Hang the rated load on a printed sample for 24 h and measure creep and cracking."}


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
    rows += environmental_defaults(spec, case.id if case else None)
    from .modules import module_tests
    from .blueprints import blueprint_tests
    rows += module_tests(spec) + blueprint_tests(spec)
    return rows


def environmental_defaults(spec, case_id=None):
    """Service-environment tests chosen from the item type and its environment."""
    from .electronics import power_report, world_ports
    env = spec.environment
    printable = [part for part in spec.graph.components if part.printable]
    if not printable:
        return []
    rows = [test("temperature-rating", "temperature_rating", "Materials survive the service temperatures",
                 f"The {env.setting} environment spans {env.ambient_min_c:g} to {env.ambient_max_c:g} °C ambient.")]
    if env.uv_exposure:
        rows.append(test("uv-resistance", "uv_resistance", "Materials resist sunlight",
                         "Outdoor UV exposure embrittles and discolors unstabilized plastics."))
    base = next((part for part in spec.graph.components if part.shape == "base"), None)
    lid = next((part for part in spec.graph.components if part.shape == "lid"), None)
    if spec.family in {"pi", "sensor", "enclosure"} and base:
        report = power_report(spec)
        if lid:
            rows.append(test("lid-stress", "static_stress", "Lid withstands a static press",
                             f"A {env.load_n:g} N press must not yield the lid or push it onto the electronics.",
                             component_id=lid.id, load_n=env.load_n, safety_factor=2.0))
        rows.append(test("enclosure-wall", "wall_minimum", "Enclosure walls meet the printing minimum",
                         "Walls below 1.2 mm print unreliably and crack at screw bosses.", minimum=1.2,
                         component_id=base.id))
        if any(row["direction"] for row in world_ports(spec)):
            rows.append(test("port-access", "access_opening", "Module ports are reachable",
                             "Every connector that faces a wall needs an opening a cable plug can pass.",
                             component_id=base.id))
        if report["dissipation_w"] > 0:
            rows.append(test("thermal-rise", "thermal_rise", "Internal temperature stays within ratings",
                             "Heat from the electronics raises the enclosed air temperature.", component_id=base.id))
        if report["loads"]:
            rows.append(test("power-budget", "power_budget", "Power source covers the load",
                             "The supply must deliver the combined peak current of every module."))
        if env.ip_target != "none":
            rows.append(test("ingress", "ingress_protection", f"Enclosure meets {env.ip_target}",
                             "Apertures and the lid joint must be sealed to the required ingress rating.",
                             component_id=base.id, ip_code=env.ip_target))
        if env.vibration_hz > 0:
            rows.append(test("vibration", "vibration_resonance", "Boards stay clear of resonance",
                             f"The {env.setting} environment excites up to {env.vibration_hz:g} Hz."))
    return rows


def merge(spec, proposed):
    """Defaults first, then valid AI tests with new IDs that reference existing components."""
    ids = {part.id for part in spec.graph.components}
    tests = default_tests(spec)
    seen = {row.id for row in tests}
    for row in proposed:
        row = VerificationTest.model_validate({**row.model_dump(), "origin": "ai"})
        tol = spec.fabrication.xy_tolerance
        if (row.kind == "fit_clearance" and row.minimum is not None and row.maximum is not None
                and row.maximum - row.minimum < 2 * tol + 0.1):
            # No print can hold a window narrower than the tolerance band. Widen it and say so.
            widened = round(row.minimum + 2 * tol + 0.1, 3)
            row = row.model_copy(update={"maximum": widened, "rationale": (
                f"{row.rationale} Upper bound widened from {row.maximum:g} to {widened:g} mm to fit the "
                f"±{tol:g} mm printer tolerance.").strip()[:300]})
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
    limits["port_margin"] = (0.3, 4.0)  # Optional fields keep their bounds inside the union type.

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
        elif kind == "drop_energy" and material != part.material:
            notes.append("The drop capacity will be re-measured with the new material before resizing bumpers.")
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
            for name in ("opening_margin", "port_margin", "camera_margin"):
                solved = solve_margin(results, name, part.case, values[name])
                if solved:
                    values[name], note = bounded(name, solved[0]), solved[1]
                    notes.append(note.format(value=values[name]))
        elif kind == "fit_clearance":
            tol = row.get("tolerance") or 0.0
            worst = row.get("worst", row["actual"])
            if worst is not None and worst < (row.get("minimum") or 0.05):
                values["clearance"] = bounded("clearance", values["clearance"] + 0.15)
            else:
                values["clearance"] = bounded("clearance", min(values["clearance"], (row.get("maximum") or 0.6) - tol - 0.05))
            notes.append(f"Set fit clearance to {values['clearance']:g} mm.")
        elif kind == "fit_no_interference":
            values["clearance"] = bounded("clearance", values["clearance"] + 0.15)
            values["opening_margin"] = bounded("opening_margin", values["opening_margin"] + 0.4)
            if values.get("port_margin") is not None:
                values["port_margin"] = bounded("port_margin", values["port_margin"] + 0.4)
            values["camera_margin"] = bounded("camera_margin", values["camera_margin"] + 0.4)
            notes.append("Enlarged clearance and openings to remove interference.")
        elif kind == "access_opening":
            values["opening_margin"] = bounded("opening_margin", values["opening_margin"] + 0.5)
            if values.get("port_margin") is not None:
                values["port_margin"] = bounded("port_margin", values["port_margin"] + 0.5)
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


def repair_operations(spec, results, lock_material=False):
    """Deterministic repairs as design operations. Returns (operations, notes, replaced tools) or None."""
    from .schema import CaseUpdate, Operation
    ops, notes = [], []
    fixed = auto_repair(spec, results, lock_material)
    if fixed:
        case, material, case_notes = fixed
        ops.append(Operation(tool="set_case_parameters", case=CaseUpdate(**case.model_dump()), material=material))
        notes += case_notes
    failed = {row["kind"]: row for row in results if row["status"] == "FAIL"}
    parameters = {p.key: p for p in spec.parameters}
    enclosure = spec.family in {"pi", "sensor", "enclosure"}
    options = {}
    if "static_stress" in failed and "wall" in parameters:
        row = failed["static_stress"]
        wall = parameters["wall"]
        # Plate stress scales with 1/t² and deflection with 1/t³.
        required = row.get("required") or 2.0
        ratio = max(math.sqrt(required / max(row["actual"] or 0.01, 0.01)),
                    ((row.get("deflection_mm") or 0) / max(float(str(row["expected"]).split("<=")[-1].split()[0]), 0.1))
                    ** (1 / 3), 1.1)
        value = round(min(wall.maximum, wall.value * ratio + 0.1), 1)
        if value > wall.value:
            ops.append(Operation(tool="set_dimensions", parameters={"wall": value}))
            notes.append(f"Thickened the enclosure walls and lid to {value:g} mm for the static load.")
        else:
            notes.append("The lid is at its maximum thickness. Add a rib or a center support for this load.")
    if "ingress_protection" in failed and enclosure:
        if spec.ventilation:
            options["ventilation"] = False
        if not spec.gasket:
            options["gasket"] = True
        if options:
            notes.append("Closed the vents and added a lid gasket to meet the ingress rating.")
        if not spec.sealed_ports and "opening" in failed["ingress_protection"]["message"]:
            options["sealed_ports"] = True
            notes.append("Specified IP-rated port plugs or panel connectors for every wall opening (add to the BOM).")
    if "thermal_rise" in failed and enclosure:
        if spec.environment.ip_target in {"none", "IP20"} and not spec.ventilation:
            options["ventilation"] = True
            notes.append("Added lid vents to lower the internal temperature.")
        else:
            notes.append("The sealed enclosure runs hot. Lower the dissipation, add a heat-spreading metal lid, "
                         "or shade the enclosure. The thermal test is left failing.")
    material = None
    printable_material = next((part.material for part in spec.graph.components if part.printable), None)
    if "uv_resistance" in failed or "temperature_rating" in failed:
        hottest = failed.get("temperature_rating", {}).get("actual") or 0
        candidates = [name for name in ("PETG", "ABS", "PA12") if MATERIALS[name]["uv"] != "poor" or
                      not spec.environment.uv_exposure]
        choice = next((name for name in candidates if MATERIALS[name]["service_c"] >= hottest
                       and MATERIALS[name]["min_c"] <= spec.environment.ambient_min_c), None)
        if lock_material:
            notes.append(f"The requested {printable_material} does not meet the service environment. "
                         f"{choice or 'An engineering polymer'} would. The material was kept as requested.")
        elif choice and choice != printable_material:
            material = choice
            ops.append(Operation(tool="assign_material", material=choice))
            notes.append(f"Changed the printed material to {choice} for the service temperature and UV exposure.")
    if options:
        ops.append(Operation(tool="set_enclosure_options", **options))
    if not ops:
        return None
    replaced = {op.tool for op in ops}
    return ops, list(dict.fromkeys(notes)), replaced


def solve_margin(results, name, case, current):
    """Choose one opening margin that satisfies every feature clearance test that depends on it.

    Each feature's gap is the margin plus a measured offset (for example a flush port sits behind the wall
    line), so every test bounds the margin. The middle of the intersection is chosen. Returns (value, note)."""
    from .devices import device
    kinds = {row["id"]: row["kind"] for row in device(case.device_id)["features"]}

    def group(feature):
        if feature == "camera":
            return "camera_margin"
        return "opening_margin" if kinds.get(feature) == "button" else "port_margin"

    margin = getattr(case, name)
    if margin is None:
        margin = case.opening_margin  # An unset port margin follows the button margin.
    low, high = 0.3, 5.0
    rows = [row for row in results if row["kind"] == "fit_clearance" and row.get("feature")
            and group(row["feature"]) == name and isinstance(row.get("actual"), (int, float))]
    if not rows or all(row["status"] == "PASS" for row in rows):
        return None
    for row in rows:
        offset = row["actual"] - margin
        tol = row.get("tolerance") or 0.0  # Both tolerance extremes must stay inside the requested range.
        if row.get("minimum") is not None:
            low = max(low, row["minimum"] - offset + tol + 0.02)
        if row.get("maximum") is not None:
            high = min(high, row["maximum"] - offset - tol - 0.02)
    label = {"camera_margin": "camera", "opening_margin": "button", "port_margin": "port"}[name]
    if low <= high:
        target = (low + high) / 2 if high < 5 else low + 0.25
        return target, f"Set the {label} opening margin to {{value:g}} mm so every {label} clearance test passes."
    target = (low + high) / 2
    return target, (f"Set the {label} opening margin to {{value:g}} mm. The {label} clearance tests request "
                    "incompatible ranges and cannot all pass with one opening margin.")


def failing(report):
    """Findings the design loop should repair: failed tests and geometry defects."""
    codes = {"CAD_COMPONENT_COLLISION", "CAD_INVALID_GEOMETRY", "CAD_FLOATING_PART", "CAD_CAP_SEATED", "CAD_COIN_SLOT",
             "CAD_ITEM_PASSAGE", "CAD_ITEM_SLOT", "CAD_BEAM_PATH", "CAD_DISPLAY_WINDOW", "CAD_PORT_ACCESS", "SYS_REQUIREMENT_TRACE", "SYS_REQUEST_MATCH", "SYS_PIN_CONNECTED", "SYS_WIRE_VOLTAGE",
             "SYS_PIN_ASSIGNMENT", "SYS_POWER_BUDGET", "FW_LOGIC_TESTS", "FW_SOURCE_CHECK", "FW_PIN_AGREEMENT"}
    return [row for row in report.get("findings", [])
            if row["status"] == "FAIL" and (row["code"].startswith("TEST_") or row["code"] in codes)]


def readiness(results):
    """Summarize executed tests. Computation can pass; physical testing is always listed separately."""
    passed = [row for row in results if row["status"] == "PASS"]
    failed = [row for row in results if row["status"] == "FAIL"]
    unknown = [row for row in results if row["status"] not in {"PASS", "FAIL", "NOT_APPLICABLE"}]
    physical = sorted({PHYSICAL_KINDS[row["kind"]] for row in results
                       if row["kind"] in PHYSICAL_KINDS and row["status"] != "NOT_APPLICABLE"})
    return {"tests": len(results), "passed": len(passed), "failed": len(failed), "unverified": len(unknown),
            "not_applicable": sum(row["status"] == "NOT_APPLICABLE" for row in results),
            "ai_generated": sum(row["origin"] == "ai" for row in results),
            "computational_checks_passed": bool(results) and not failed and not unknown,
            "physical_tests_required": physical}
