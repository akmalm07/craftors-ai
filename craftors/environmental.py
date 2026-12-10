"""Environmental verification: static stress, ingress, thermal, temperature rating, vibration, UV and power.

Every test is a first-order engineering estimate with its method in the result's evidence. They screen designs
before physical qualification. They do not replace FEA, an accredited IP test (IEC 60529), thermal chamber
cycling, or a shaker table. All lengths are millimeters unless a formula notes SI units.
"""
import math

from .catalog import CATALOG
from .electronics import BOARD_CATEGORIES, power_report, world_ports
from .verification import MATERIALS

ENVIRONMENTAL_KINDS = {"static_stress", "ingress_protection", "thermal_rise", "temperature_rating",
                       "vibration_resonance", "uv_resistance", "power_budget"}
ENCLOSURES = {"pi", "sensor", "enclosure"}
# Natural convection plus radiation from a plastic box surface, W/m²K. Vented boxes gain chimney flow.
H_SEALED, H_VENTED = 5.0, 8.0
SOLAR_GAIN_C = 15.0  # Surface temperature rise of a light-colored box in direct sun.
FDM_STRENGTH = 0.8  # In-plane strength of FDM parts relative to bulk material.
FR4 = {"modulus": 18.6e9, "poisson": 0.136, "density": 1850.0, "thickness": 1.6e-3}
MAIN_RAIL = {"Microcontrollers", "Single-board computers", "Switches", "Motors", "Servos"}
UV_RANK = {"poor": 0, "moderate": 1, "good": 2}
IP_LIMITS = {  # Largest permitted aperture by the first digit, and whether the second digit requires sealing.
    "IP20": (12.5, False), "IP44": (1.0, True), "IP54": (0.0, True), "IP65": (0.0, True), "IP67": (0.0, True)}


def interpolate(ratio, table):
    ratio = max(1.0, ratio)
    points = sorted(table.items())
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if ratio <= x1:
            return y0 + (y1 - y0) * (ratio - x0) / (x1 - x0)
    return points[-1][1]


# Timoshenko & Woinowsky-Krieger, central load on a simply supported rectangular plate, b the shorter side.
BETA = {1.0: 0.435, 1.2: 0.650, 1.4: 0.789, 1.6: 0.875, 1.8: 0.927, 2.0: 0.958, 10.0: 1.0}
ALPHA = {1.0: 0.01160, 1.2: 0.01353, 1.4: 0.01484, 1.6: 0.01570, 1.8: 0.01620, 2.0: 0.01651, 10.0: 0.01695}


def plate_under_point_load(a, b, t, load, material, process, contact_radius=7.5):
    """Peak stress (MPa) and deflection (mm) of a simply supported plate a×b×t under a central load (N)."""
    a, b = max(a, b), min(a, b)
    poisson = 0.33 if material in {"Aluminum", "Stainless Steel"} else 0.3 if material == "Carbon Fiber" else 0.35
    radius = contact_radius if contact_radius >= 0.5 * t else math.sqrt(1.6 * contact_radius ** 2 + t ** 2) - 0.675 * t
    stress = 3 * load / (2 * math.pi * t ** 2) * ((1 + poisson) * math.log(2 * b / (math.pi * radius))
                                                   + interpolate(a / b, BETA))
    rigidity = MATERIALS[material]["modulus"] * (t / 1000) ** 3 / (12 * (1 - poisson ** 2))
    deflection = interpolate(a / b, ALPHA) * load * (b / 1000) ** 2 / rigidity * 1000
    allowed = MATERIALS[material]["yield_mpa"] * (FDM_STRENGTH if process == "fdm" and material not in {
        "Aluminum", "Stainless Steel", "Carbon Fiber"} else 1.0)
    return stress, deflection, allowed


def size(spec):
    values = {p.key: p.value for p in spec.parameters}
    return values.get("width"), values.get("depth"), values.get("height"), values.get("wall")


def housing(spec):
    return next((part for part in spec.graph.components if part.shape == "base"), None)


def openings(spec):
    """Apertures of an enclosure through its walls and lid joint: (label, smallest dimension mm, sealable)."""
    rows = []
    w, d, h, t = size(spec)
    if spec.ventilation:
        rows.append(("lid vent slots", 2.4, False))
    if spec.connector_side != "none":
        rows.append((f"{spec.connector_side} connector cutout", 8.0, False))
    margin = 2 * (1.0 + spec.fabrication.xy_tolerance)
    for port in world_ports(spec):
        if port["direction"]:
            rows.append((f"{port['part']} {port['kind']} opening", min(port["size"]) + margin, spec.sealed_ports))
    # The lid's locating ring has 0.3 mm radial clearance to the wall unless a gasket seals the joint.
    rows.append(("lid joint", 0.3, spec.gasket))
    return rows


def execute(test, spec, parts, stats, result):
    kind = test.kind
    env = spec.environment
    if kind == "power_budget":
        return power_test(test, spec, result)
    printable = [part for part in spec.graph.components if part.printable]
    subject = parts.get(test.component_id) if test.component_id else (housing(spec) or (printable[0] if printable else None))
    if kind == "temperature_rating":
        targets = [subject] if test.component_id else printable
        if not targets:
            return result(test, "NOT_APPLICABLE", "The design has no printed parts.")
        hottest = env.ambient_max_c + (SOLAR_GAIN_C if env.uv_exposure else 0) + internal_rise(spec)
        failures = []
        for part in targets:
            data = MATERIALS.get(part.material)
            if not data:
                return result(test, "UNKNOWN", f"No temperature rating is recorded for {part.material}.")
            if data["service_c"] < hottest:
                failures.append(f"{part.name} ({part.material}) is rated to {data['service_c']} °C")
            if data["min_c"] > env.ambient_min_c:
                failures.append(f"{part.name} ({part.material}) embrittles below {data['min_c']} °C")
        return result(test, "FAIL" if failures else "PASS",
                      ("; ".join(failures) + f". The part may reach {hottest:.0f} °C and {env.ambient_min_c:g} °C.")
                      if failures else f"Materials are rated for {env.ambient_min_c:g} to {hottest:.0f} °C service.",
                      round(hottest, 1), f"service range {env.ambient_min_c:g} to {hottest:.0f} °C", "°C",
                      "Ambient range from the service environment, plus solar gain and internal heating. Typical "
                      "material service limits; confirm with the filament or resin datasheet.")
    if kind == "uv_resistance":
        if not env.uv_exposure:
            return result(test, "NOT_APPLICABLE", "The service environment has no sunlight exposure.")
        weak = [f"{part.name} ({part.material})" for part in ([subject] if test.component_id else printable)
                if UV_RANK.get(MATERIALS.get(part.material, {}).get("uv"), 0) < 1]
        return result(test, "FAIL" if weak else "PASS",
                      f"Not UV stable outdoors: {', '.join(weak)}." if weak else
                      "Printed materials have at least moderate UV stability. A UV-stable coating extends life.",
                      len(weak), 0, "parts", "Material weathering class. Confirm with xenon-arc (ISO 4892-2) data.")
    if kind == "static_stress":
        return stress_test(test, spec, subject, stats, result)
    if kind == "ingress_protection":
        return ingress_test(test, spec, result)
    if kind == "thermal_rise":
        return thermal_test(test, spec, result)
    if kind == "vibration_resonance":
        return vibration_test(test, spec, result)
    return result(test, "UNKNOWN", "Unsupported environmental test.")


def stress_test(test, spec, subject, stats, result):
    load = test.load_n if test.load_n is not None else spec.environment.load_n
    factor = test.safety_factor or 2.0
    if subject is None or subject.shape in {"device_case", "device"}:
        return result(test, "NOT_APPLICABLE", "A fitted case panel is backed by the device, so it carries no "
                                              "free-span bending load.")
    w, d, h, t = size(spec)
    if subject.shape not in {"lid", "base"} or None in (w, d, h, t):
        return result(test, "NOT_APPLICABLE", f"{subject.name} has no plate model. Run an FEA study for this shape.")
    material = subject.material
    if material not in MATERIALS:
        return result(test, "UNKNOWN", f"No strength data is recorded for {material}.")
    span_a, span_b = w - 2 * t, d - 2 * t
    stress, deflection, allowed = plate_under_point_load(span_a, span_b, t, load, material, spec.fabrication.process)
    # The lid must not touch the electronics below it. The default deflection limit is the measured headroom.
    tops = [part.position[2] + part.dimensions[2] for part in spec.graph.components
            if part.shape == "hardware" and part.catalog_id != "m3-screw"]
    headroom = (h - 2.2 - max(tops)) if tops else None
    limit = test.maximum if test.maximum is not None else (max(0.5, headroom - spec.fabrication.xy_tolerance)
                                                           if headroom is not None else span_b / 100)
    safety = allowed / stress if stress > 0 else math.inf
    ok = safety >= factor and deflection <= limit
    return result(test, "PASS" if ok else "FAIL",
                  f"A {load:g} N press on the {span_a:.0f} × {span_b:.0f} × {t:g} mm {material} panel gives about "
                  f"{stress:.1f} MPa (safety factor {safety:.1f}, required {factor:g}) and {deflection:.2f} mm "
                  f"deflection (limit {limit:.2f} mm).",
                  round(safety, 2), f"safety >= {factor:g}, deflection <= {limit:.2f} mm", "×",
                  "Timoshenko plate solution for a central 15 mm contact on a simply supported rectangular plate. "
                  f"FDM strength taken as {FDM_STRENGTH:.0%} of bulk yield. Verify with FEA or a load test.",
                  stress_mpa=round(stress, 2), deflection_mm=round(deflection, 3), required=factor, load_n=load)


def ingress_test(test, spec, result):
    code = test.ip_code or (spec.environment.ip_target if spec.environment.ip_target != "none" else None)
    if not code:
        return result(test, "NOT_APPLICABLE", "No ingress rating is required.")
    if any(part.shape == "device_case" for part in spec.graph.components):
        return result(test, "NOT_APPLICABLE", "An open-front case does not seal. The device's own rating governs.")
    if not housing(spec):
        return result(test, "NOT_APPLICABLE", "Ingress ratings are checked for enclosures.")
    largest, sealed = IP_LIMITS[code]
    problems = []
    for label, smallest, closed in openings(spec):
        if closed:
            continue
        if smallest > largest or sealed:
            problems.append(f"{label} ({smallest:g} mm)")
    w, d, h, t = size(spec)
    screws = sum(1 for part in spec.graph.components if part.catalog_id == "m3-screw")
    if code in {"IP65", "IP67"} and screws < 4:
        problems.append(f"only {screws} lid screws (4 or more needed to compress the gasket)")
    if code == "IP67" and t is not None and t < 2.0:
        problems.append(f"{t:g} mm walls (2 mm or more for 1 m immersion)")
    return result(test, "FAIL" if problems else "PASS",
                  f"{code} is not met: {'; '.join(problems)}." if problems else
                  f"No unsealed aperture exceeds the {code} limits. The lid joint is gasketed.",
                  len(problems), 0, "unsealed apertures",
                  "Aperture and seal rules derived from IEC 60529 probe sizes. This is a design-rule check, not a "
                  "certified test. Gasket compression and plug fit require a physical immersion or jet test.",
                  ip_code=code)


def internal_rise(spec):
    if spec.family not in ENCLOSURES or not housing(spec):
        return 0.0
    w, d, h, t = size(spec)
    if None in (w, d, h):
        return 0.0
    area = 2 * (w * d + w * h + d * h) / 1e6
    heat = power_report(spec)["dissipation_w"]
    return heat / ((H_VENTED if spec.ventilation else H_SEALED) * area)


def thermal_test(test, spec, result):
    if spec.family not in ENCLOSURES or not housing(spec):
        return result(test, "NOT_APPLICABLE", "Internal heating is checked for electronics enclosures.")
    heat = power_report(spec)["dissipation_w"]
    if heat <= 0:
        return result(test, "NOT_APPLICABLE", "No catalog module in the enclosure dissipates heat.")
    env = spec.environment
    rise = internal_rise(spec)
    inside = env.ambient_max_c + rise + (SOLAR_GAIN_C if env.uv_exposure else 0)
    limits = [(CATALOG[part.catalog_id]["max_temp_c"], part.name) for part in spec.graph.components
              if part.catalog_id and CATALOG.get(part.catalog_id, {}).get("max_temp_c")]
    shell = housing(spec)
    limits.append((MATERIALS.get(shell.material, {}).get("service_c", 50), f"{shell.material} housing"))
    limit, name = min(limits)
    if test.maximum is not None:
        limit, name = min((limit, name), (test.maximum, "the test limit"))
    ok = inside <= limit
    return result(test, "PASS" if ok else "FAIL",
                  f"{heat:.2f} W inside the {'vented' if spec.ventilation else 'sealed'} enclosure raises the air "
                  f"about {rise:.1f} °C, to {inside:.0f} °C at {env.ambient_max_c:g} °C ambient"
                  f"{' in sun' if env.uv_exposure else ''}. Limit {limit:g} °C ({name}).",
                  round(inside, 1), f"<= {limit:g}", "°C",
                  f"Lumped model ΔT = P/(hA), h = {H_VENTED if spec.ventilation else H_SEALED:g} W/m²K over the outer "
                  f"surface, plus {SOLAR_GAIN_C:g} °C solar gain when exposed. Verify with a thermocouple at full load.",
                  rise_c=round(rise, 2), dissipation_w=heat)


def vibration_test(test, spec, result):
    excitation = test.minimum / 2 if test.minimum is not None else spec.environment.vibration_hz
    if not excitation:
        return result(test, "NOT_APPLICABLE", "The service environment has no vibration source.")
    required = 2 * excitation  # Steinberg's octave rule keeps the first mode clear of the input.
    boards = [part for part in spec.graph.components if part.shape == "hardware"
              and CATALOG.get(part.catalog_id, {}).get("category") in BOARD_CATEGORIES]
    if not boards:
        return result(test, "NOT_APPLICABLE", "No circuit board is mounted in the design.")
    lowest, unmounted = None, []
    for part in boards:
        points = CATALOG[part.catalog_id].get("mounting_points") or ()
        if len(points) < 4:
            unmounted.append(part.name)
            continue
        xs, ys = sorted({x for x, _ in points}), sorted({y for _, y in points})
        a, b = (xs[-1] - xs[0]) / 1000, (ys[-1] - ys[0]) / 1000
        rigidity = FR4["modulus"] * FR4["thickness"] ** 3 / (12 * (1 - FR4["poisson"] ** 2))
        # Components roughly double the bare board's areal mass. Corner-point supports give about 60 % of the
        # simply supported edge frequency.
        areal = 2 * FR4["density"] * FR4["thickness"]
        frequency = 0.6 * math.pi / 2 * (1 / a ** 2 + 1 / b ** 2) * math.sqrt(rigidity / areal)
        if lowest is None or frequency < lowest[0]:
            lowest = (frequency, part.name)
    if unmounted:
        return result(test, "FAIL", f"Not screw-mounted, so it can move under vibration: {', '.join(unmounted)}. "
                                    "Add a clip, strap or potting before vehicle or machine use.",
                      lowest[0] if lowest else None, f">= {required:g}", "Hz",
                      "Boards without four mounting holes have no defined support for a modal estimate.")
    frequency, name = lowest
    ok = frequency >= required
    return result(test, "PASS" if ok else "FAIL",
                  f"The lowest board mode is about {frequency:,.0f} Hz ({name}), against {required:g} Hz required "
                  f"for {excitation:g} Hz excitation.", round(frequency, 1), f">= {required:g}", "Hz",
                  "Rectangular FR-4 plate on four corner supports with doubled areal mass for components. "
                  "Confirm with a sine sweep on a shaker table.")


def supply_mismatches(spec):
    """Loads whose input range the available rail cannot reach. A regulator is assumed to be set correctly."""
    parts = [part for part in spec.graph.components if part.shape == "hardware"]
    data = [CATALOG.get(part.catalog_id or "", {}) for part in parts]
    if any(row.get("efficiency") for row in data):
        return []
    cells = [row for row in data if row.get("capacity_mah")]
    if not cells:
        return []
    # On battery the rail is the cell itself: 3.0–4.2 V for Li-ion. USB, when present, only feeds the charger.
    low = 3.0
    problems = []
    for part, row in zip(parts, data):
        supply = row.get("supply_v")
        # Only modules that take the main rail are checked. Sensors and displays normally run from the MCU's 3.3 V.
        if supply and supply[0] > low and row.get("category") in MAIN_RAIL:
            problems.append(f"{part.name} needs {supply[0]:g}–{supply[1]:g} V but the cell falls to {low:g} V; add a "
                            "boost converter or feed its 3.3 V regulator input")
    return problems


def power_test(test, spec, result):
    report = power_report(spec)
    if not report["loads"]:
        return result(test, "NOT_APPLICABLE", "The design has no electrical loads in the catalog.")
    available = report["available_ma"]
    problems = []
    if available is None and spec.connector_side != "none":
        return result(test, "NOT_APPLICABLE", f"Powered externally through the {spec.connector_side} connector. "
                      f"The supply must deliver at least {report['peak_ma']:g} mA peak.",
                      report["peak_ma"], None, "mA", report["method"], average_ma=report["average_ma"])
    if available is None:
        return result(test, "UNKNOWN", "No power source is in the design. Add a battery, regulator or USB input.",
                      report["peak_ma"], None, "mA", report["method"])
    for problem in supply_mismatches(spec):
        problems.append(problem)
    if report["peak_ma"] > available:
        problems.append(f"peak load {report['peak_ma']:g} mA exceeds the {available:g} mA source")
    if test.minimum is not None:
        if report["runtime_h"] is None:
            problems.append("no battery for the required runtime")
        elif report["runtime_h"] < test.minimum:
            problems.append(f"battery runtime {report['runtime_h']:g} h is below {test.minimum:g} h")
    runtime = f" Battery runtime about {report['runtime_h']:g} h." if report["runtime_h"] else ""
    return result(test, "FAIL" if problems else "PASS",
                  ("; ".join(problems)[:1].upper() + "; ".join(problems)[1:] + ".") if problems else
                  f"Peak load {report['peak_ma']:g} mA is within the {available:g} mA source.{runtime}",
                  report["peak_ma"], f"<= {available:g}", "mA", report["method"],
                  average_ma=report["average_ma"], runtime_h=report["runtime_h"])
