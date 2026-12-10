"""Fitted device cases and the geometric test executor. Runs only in the CAD subprocess.

Case-local frame: millimeters, Z-up. The device lies display-up (+Z) with its back on the case floor, its
top edge (camera end) toward +Y. Engineering approximations are documented beside each computation.
"""
import math

import cadquery as cq

from .devices import device
from .verification import MATERIALS

VERTICAL_GAP_MIN = 0.1
WALLS = {"wall", "back", "lip_thickness", "bumper"}  # Case dimensions a wall_minimum test may name.
MIN_BRIDGE = 2.0  # Openings closer than this are merged. Thinner wall bridges tear and print poorly.


def rrect(width, length, radius, z_bottom, z_top):
    """A rounded rectangle prism centered in XY between two Z levels."""
    radius = max(0.2, min(radius, width / 2 - 0.05, length / 2 - 0.05))
    body = cq.Workplane("XY").box(width, length, z_top - z_bottom, centered=(True, True, False))
    return body.edges("|Z").fillet(radius).translate((0, 0, z_bottom))


def layout(case):
    """Named Z levels and outline offsets shared by the CAD builder, the tests and the reports."""
    profile = device(case.device_id)
    gap = max(VERTICAL_GAP_MIN, case.clearance / 2)
    z0 = case.back + gap
    top_of_device = z0 + profile["depth"]
    lip_bottom = top_of_device + gap
    inner = (profile["width"] / 2 + case.clearance, profile["length"] / 2 + case.clearance,
             profile["corner_radius"] + case.clearance)
    outer = (inner[0] + case.wall, inner[1] + case.wall, inner[2] + case.wall)
    camera = profile["camera"]
    camera_bottom = z0 - camera["protrusion"]
    return {
        "profile": profile, "gap": gap, "z0": z0, "device_top": top_of_device, "lip_bottom": lip_bottom,
        "top": lip_bottom + case.lip_thickness, "inner": inner, "outer": outer, "camera_bottom": camera_bottom,
        "guard_bottom": min(0.0, camera_bottom - case.camera_guard),
    }


def margin_for(feature, case):
    """Buttons use opening_margin. Ports and grilles use port_margin when it is set."""
    if feature["kind"] != "button" and case.port_margin is not None:
        return case.port_margin
    return case.opening_margin


def openings(geometry, case):
    """Wall openings per side as (side, start, end, height), merging spans separated by thin bridges."""
    spans = {}
    for feature in geometry["profile"]["features"]:
        margin = margin_for(feature, case)
        half = feature["length"] / 2 + margin
        height = feature["height"] + 2 * margin
        spans.setdefault(feature["side"], []).append([feature["center"] - half, feature["center"] + half, height])
    merged = []
    for side, rows in spans.items():
        rows.sort()
        current = rows[0]
        for row in rows[1:]:
            if row[0] - current[1] < MIN_BRIDGE:
                current = [current[0], max(current[1], row[1]), max(current[2], row[2])]
            else:
                merged.append((side, *current))
                current = row
        merged.append((side, *current))
    return merged


def side_cut(opening, geometry, case):
    """A rounded slot through the side or bottom wall."""
    side, start, end, height = opening
    length = max(end - start, height + 0.2)
    center = (start + end) / 2
    # Tunnel through the wall and any corner bumper bulge in front of the opening.
    depth = 2 * (case.wall + case.bumper + case.clearance + 4)
    z = geometry["z0"] + geometry["profile"]["depth"] / 2
    # Rounded rectangles keep the full opening margin at feature corners. Full obround ends would not.
    radius = min(1.2, case.opening_margin, case.port_margin or case.opening_margin, height / 2 - 0.05)
    if side in {"left", "right"}:
        sign = -1 if side == "left" else 1
        slot = cq.Workplane("XY").box(depth, length, height).edges("|X").fillet(radius)
        return slot.translate((sign * geometry["inner"][0], center, z))
    slot = cq.Workplane("XY").box(length, depth, height).edges("|Y").fillet(radius)
    return slot.translate((center, -geometry["inner"][1], z))


def cut(shell, tool):
    return shell.cut(tool)


def case_body(case):
    """The fitted case solid. Tangent bumper arcs can defeat OCCT booleans at exact sizes, so a failed or invalid
    build is retried with the bumper 0.01 mm smaller, below any print resolution."""
    for nudge in (0.0, -0.01, 0.01):
        attempt = case.model_copy(update={"bumper": max(0.0, case.bumper + nudge)}) if nudge else case
        try:
            body = build_case(attempt)
        except ValueError:
            continue
        if body.val().isValid():
            return body
    raise ValueError("The CAD kernel could not build this case. Adjust the bumper or wall slightly.")


def build_case(case):
    geometry = layout(case)
    profile = geometry["profile"]
    ow, ol, orad = geometry["outer"]
    iw, il, irad = geometry["inner"]
    top = geometry["top"]
    shell = rrect(2 * ow, 2 * ol, orad, 0, top)
    try:
        shell = shell.faces("<Z or >Z").edges().fillet(min(case.wall, case.back, case.lip_thickness) * 0.45)
    except Exception:
        pass
    if case.bumper > 0:
        # Corner bumpers: cylinders concentric with the corner arcs add material where drops usually land.
        cx, cy = profile["width"] / 2 - profile["corner_radius"], profile["length"] / 2 - profile["corner_radius"]
        for sx in (-1, 1):
            for sy in (-1, 1):
                bumper = cq.Workplane("XY").circle(orad + case.bumper).extrude(top)
                try:
                    bumper = bumper.edges().fillet(min(1.0, top / 4))
                except Exception:
                    pass
                shell = shell.union(bumper.translate((sx * cx, sy * cy, 0)))
    camera = profile["camera"]
    margin = case.camera_margin
    opening = (camera["size"][0] + 2 * margin, camera["size"][1] + 2 * margin, camera["corner_radius"] + margin)
    if geometry["guard_bottom"] < 0:
        rim = 1.2
        ring = rrect(opening[0] + 2 * rim, opening[1] + 2 * rim, opening[2] + rim, geometry["guard_bottom"], case.back)
        footprint = rrect(2 * ow, 2 * ol, orad, geometry["guard_bottom"] - 1, case.back + 0.01)
        shell = shell.union(ring.translate((*camera["center"], 0)).intersect(footprint))
    shell = cut(shell, rrect(2 * iw, 2 * il, irad, case.back, geometry["lip_bottom"]))
    lip = case.lip
    shell = cut(shell, rrect(profile["width"] - 2 * lip, profile["length"] - 2 * lip,
                            max(1.0, profile["corner_radius"] - lip), geometry["lip_bottom"] - 0.01, top + 1))
    shell = cut(shell, rrect(*opening, geometry["guard_bottom"] - 1, case.back + 0.02).translate((*camera["center"], 0)))
    for opening in openings(geometry, case):
        shell = cut(shell, side_cut(opening, geometry, case))
    return shell


def device_body(case):
    """Reference device envelope including camera and button protrusions."""
    geometry = layout(case)
    profile = geometry["profile"]
    z0 = geometry["z0"]
    body = rrect(profile["width"], profile["length"], profile["corner_radius"], z0, z0 + profile["depth"])
    try:
        body = body.faces("<Z or >Z").edges().fillet(profile["edge_radius"])
    except Exception:
        pass
    camera = profile["camera"]
    plateau = rrect(*camera["size"], camera["corner_radius"], geometry["camera_bottom"], z0 + 0.5)
    body = body.union(plateau.translate((*camera["center"], 0)))
    for feature in profile["features"]:
        if feature["side"] in {"left", "right"} and feature["protrusion"] > 0:
            sign = -1 if feature["side"] == "left" else 1
            depth = feature["protrusion"] + 0.5
            button = cq.Workplane("XY").box(depth, feature["length"], feature["height"])
            x = sign * (profile["width"] / 2 + feature["protrusion"] - depth / 2)
            body = body.union(button.translate((x, feature["center"], z0 + profile["depth"] / 2)))
    return body


def feature_solid(name, geometry):
    """The envelope of one device feature: the camera plateau, or a button or port face on the body edge."""
    profile = geometry["profile"]
    if name == "camera":
        camera = profile["camera"]
        return rrect(*camera["size"], camera["corner_radius"], geometry["camera_bottom"],
                     geometry["z0"]).translate((*camera["center"], 0)).val()
    feature = next((row for row in profile["features"] if row["id"] == name), None)
    if not feature:
        return None
    depth = max(feature["protrusion"], 0.05)
    z = geometry["z0"] + profile["depth"] / 2
    if feature["side"] in {"left", "right"}:
        sign = -1 if feature["side"] == "left" else 1
        box = cq.Workplane("XY").box(depth, feature["length"], feature["height"])
        return box.translate((sign * (profile["width"] / 2 + depth / 2), feature["center"], z)).val()
    box = cq.Workplane("XY").box(feature["length"], depth, feature["height"])
    return box.translate((feature["center"], -(profile["length"] / 2 + depth / 2), z)).val()


def probe_volume(solid, probe):
    try:
        return sum(abs(item.Volume()) for item in solid.intersect(probe).Solids())
    except Exception:
        return None


def column(x, y, sx, sy, z_bottom, z_top):
    return cq.Workplane("XY").box(sx, sy, z_top - z_bottom, centered=(True, True, False)).translate((x, y, z_bottom)).val()


def access_probe(feature, geometry, tolerance=0.0):
    """A prism swept outward from a device feature's footprint. Any case material inside blocks access.

    The footprint is inset 0.2 mm, then grown by the printer tolerance so an undersized print still clears."""
    profile = geometry["profile"]
    reach = geometry["outer"][0] + 8
    z = geometry["z0"] + profile["depth"] / 2
    inset = 0.2 - tolerance
    length, height = feature["length"] - 2 * inset, feature["height"] - 2 * inset
    if feature["side"] in {"left", "right"}:
        sign = -1 if feature["side"] == "left" else 1
        start = profile["width"] / 2
        probe = cq.Workplane("XY").box(reach - start, length, height, centered=(False, True, True))
        probe = probe.translate((start, feature["center"], z))
        return probe.mirror("YZ").val() if sign < 0 else probe.val()
    start = profile["length"] / 2
    reach = geometry["outer"][1] + 8
    probe = cq.Workplane("XY").box(length, reach - start, height, centered=(True, False, True))
    return probe.translate((feature["center"], -reach, z)).val()


def camera_probe(geometry, tolerance=0.0):
    """The lens plateau footprint, inset 0.3 mm less the printer tolerance, swept from below the guard."""
    camera = geometry["profile"]["camera"]
    inset = 0.3 - tolerance
    probe = rrect(camera["size"][0] - 2 * inset, camera["size"][1] - 2 * inset, camera["corner_radius"] - inset,
                  geometry["guard_bottom"] - 6, geometry["z0"] - 0.02)
    return probe.translate((*camera["center"], 0)).val()


def result(test, status, message, actual=None, expected=None, unit=None, evidence=None, **extra):
    return {"id": test.id, "kind": test.kind, "title": test.title, "origin": test.origin, "rationale": test.rationale,
            "feature": test.feature, "minimum": test.minimum, "maximum": test.maximum,
            "component_id": test.component_id, "status": status, "message": message, "actual": actual,
            "expected": expected, "unit": unit, "evidence": evidence, **extra}


def run_tests(spec, solids, stats):
    """Execute declarative verification tests against compiled solids. Returns one result per test."""
    parts = {part.id: part for part in spec.graph.components}
    case_part = next((part for part in spec.graph.components if part.shape == "device_case"), None)
    device_part = next((part for part in spec.graph.components if part.shape == "device"), None)
    results = []
    for test in spec.engineering.verification_tests:
        try:
            results.append(execute(test, spec, parts, solids, stats, case_part, device_part))
        except Exception as error:  # A failed measurement is never a pass.
            results.append(result(test, "UNKNOWN", f"The verifier could not evaluate this test: {str(error)[:160]}"))
    return results


def execute(test, spec, parts, solids, stats, case_part, device_part):
    from .environmental import ENVIRONMENTAL_KINDS, execute as environmental
    kind = test.kind
    tol = spec.fabrication.xy_tolerance
    if kind in ENVIRONMENTAL_KINDS:
        return environmental(test, spec, parts, stats, result)
    if kind == "access_opening" and not case_part:
        return port_access(test, spec, solids, tol)
    if kind in {"snap_fit_strain", "beam_bending"}:
        return beam_test(test, spec, parts)
    subject = parts.get(test.component_id) if test.component_id else case_part
    if kind in {"fit_no_interference", "fit_clearance", "access_opening", "retention_lip", "insertion_strain",
                "drop_energy"} and (not case_part or not device_part):
        if kind in {"fit_no_interference", "fit_clearance"} and test.component_id and test.reference_id:
            return generic_fit(test, solids)
        return result(test, "NOT_APPLICABLE", "This test needs a fitted case and its reference device.")
    case = case_part.case if case_part else None
    geometry = layout(case) if case else None
    case_solid = solids.get(case_part.id) if case_part else None
    device_solid = solids.get(device_part.id) if device_part else None
    if kind == "fit_no_interference":
        overlap = probe_volume(case_solid, device_solid)
        limit = test.maximum if test.maximum is not None else 0.001
        if overlap is None:
            return result(test, "UNKNOWN", "The interference volume could not be measured.")
        if overlap > limit:
            return result(test, "FAIL", "The reference device intersects the case body.", round(overlap, 4),
                          f"<= {limit:g}", "mm³", "OCCT Boolean intersection of the compiled case and device envelope.")
        gap = case_solid.distance(device_solid)
        ok = gap >= tol - 1e-6
        return result(test, "PASS" if ok else "FAIL",
                      "The reference device does not intersect the case, including the printer tolerance." if ok else
                      f"The {gap:.3f} mm nominal gap closes at the {tol:g} mm printer tolerance, so the print would "
                      "interfere.", round(overlap, 4), f"<= {limit:g}, gap >= {tol:g} mm", "mm³",
                      "OCCT Boolean intersection plus BRepExtrema gap against the fabrication tolerance.",
                      worst=round(gap - tol, 4), tolerance=tol)
    if kind == "fit_clearance" and test.feature:
        solid = feature_solid(test.feature, geometry)
        if solid is None:
            return result(test, "UNKNOWN", f"The device has no feature named {test.feature}.")
        gap = case_solid.distance(solid)
        minimum = test.minimum if test.minimum is not None else 0.05
        ok = gap - tol >= minimum - 1e-6 and (test.maximum is None or gap + tol <= test.maximum + 1e-6)
        return result(test, "PASS" if ok else "FAIL",
                      f"The {test.feature.replace('_', ' ')} has {gap:.3f} mm nominal clearance to the case, "
                      f"{gap - tol:.3f}–{gap + tol:.3f} mm across the {tol:g} mm printer tolerance.", round(gap, 4),
                      f">= {minimum:g}" + (f", <= {test.maximum:g}" if test.maximum is not None else "") + " worst case",
                      "mm", "BRepExtrema minimum distance between the feature envelope and the compiled case, "
                      "evaluated at both tolerance extremes.", worst=round(gap - tol, 4), tolerance=tol)
    if kind == "fit_clearance":
        gap = case_solid.distance(device_solid)
        minimum = test.minimum if test.minimum is not None else 0.05
        maximum = test.maximum if test.maximum is not None else 1.0
        lateral = case.clearance
        ok = gap - tol >= minimum - 1e-6 and lateral + tol <= maximum + 1e-6
        return result(test, "PASS" if ok else "FAIL",
                      f"Minimum measured gap {gap:.3f} mm ({gap - tol:.3f} mm at the {tol:g} mm printer tolerance). "
                      f"Lateral clearance {lateral:g} mm, up to {lateral + tol:g} mm.",
                      round(gap, 4), f"gap - tol >= {minimum:g}, lateral + tol <= {maximum:g}", "mm",
                      "BRepExtrema minimum distance between the compiled case and reference device solids, "
                      "evaluated at both tolerance extremes.", worst=round(gap - tol, 4), tolerance=tol)
    if kind == "access_opening":
        profile = geometry["profile"]
        targets = [row for row in profile["features"] if not test.feature or row["id"] == test.feature]
        if test.feature == "camera":
            targets = []
        if test.feature and test.feature != "camera" and not targets:
            return result(test, "UNKNOWN", f"The device has no feature named {test.feature}.")
        probes = [("camera", camera_probe(geometry, tol))] if test.feature in {None, "camera"} else []
        probes += [(row["id"], access_probe(row, geometry, tol)) for row in targets]
        blocked = []
        for name, probe in probes:
            volume = probe_volume(case_solid, probe)
            if volume is None:
                return result(test, "UNKNOWN", f"The {name} access probe could not be evaluated.")
            if volume > 0.001:
                blocked.append(f"{name} ({volume:.2f} mm³)")
        return result(test, "FAIL" if blocked else "PASS",
                      f"Blocked: {', '.join(blocked)}." if blocked else f"{len(probes)} opening(s) are unobstructed.",
                      len(probes) - len(blocked), len(probes), "openings",
                      f"Prisms swept outward from each device feature footprint, grown by the {tol:g} mm printer "
                      "tolerance, intersected with the case solid.", tolerance=tol)
    if kind == "retention_lip":
        profile = geometry["profile"]
        inset = 0.3
        size = 0.3
        points = [(0, profile["length"] / 2 - inset), (0, -profile["length"] / 2 + inset),
                  (profile["width"] / 2 - inset, 0), (-profile["width"] / 2 + inset, 0)]
        covered = sum((probe_volume(case_solid, column(x, y, size, size, geometry["device_top"] + 0.01,
                                                        geometry["top"] + 3)) or 0) > 1e-4 for x, y in points)
        minimum = test.minimum if test.minimum is not None else 0.5
        ok = covered == len(points) and case.lip >= minimum - 1e-6
        return result(test, "PASS" if ok else "FAIL",
                      f"The lip covers {covered} of {len(points)} screen edges with a {case.lip:g} mm overhang.",
                      case.lip, f">= {minimum:g} and all edges covered", "mm",
                      "Vertical probes 0.3 mm inside each display edge intersected with the case solid.")
    if kind == "insertion_strain":
        # Approximation: the side wall is a cantilever of height h that must deflect by the lip overhang.
        # Peak bending strain ε = 3·t·δ / (2·h²). Long-side twisting and lip rounding are not modeled.
        height = geometry["top"] - case.back
        strain = 3 * case.wall * case.lip / (2 * height ** 2)
        material = MATERIALS.get(case_part.material)
        if not material:
            return result(test, "UNKNOWN", f"No strain allowance is recorded for {case_part.material}.")
        allowed = test.maximum if test.maximum is not None else material["strain"]
        allowed = min(allowed, material["strain"])
        return result(test, "PASS" if strain <= allowed else "FAIL",
                      f"Installing the device bends the wall to about {100 * strain:.2f}% strain "
                      f"({case_part.material} allowance {100 * allowed:.1f}%).",
                      round(strain, 5), f"<= {allowed:g}", "strain",
                      "Cantilever estimate ε = 3tδ/(2h²) from nominal wall, lip and wall height. Bench-test installation.")
    if kind == "drop_energy":
        # Approximation: one corner absorbs the impact. Energy capacity is the quarter-annulus corner volume
        # times the material's elastic energy density ½·E·ε². Floor, device and rebound losses are ignored.
        material = MATERIALS.get(case_part.material)
        if not material:
            return result(test, "UNKNOWN", f"No impact properties are recorded for {case_part.material}.")
        profile = geometry["profile"]
        height_m = (test.drop_height_mm or 1220) / 1000
        factor = test.safety_factor or 1.0
        case_mass = (stats.get(case_part.id, {}).get("volume_mm3") or 0) * material["density"] / 1000
        mass = (profile["weight_g"] + case_mass) / 1000
        energy = mass * 9.81 * height_m
        outer = geometry["outer"][2] + case.bumper
        inner = geometry["inner"][2]
        volume = math.pi / 4 * (outer ** 2 - inner ** 2) * geometry["top"] * 1e-9
        capacity = 0.5 * material["modulus"] * material["strain"] ** 2 * volume
        thickness = (outer - inner) / 1000
        decel = energy / (mass * material["strain"] * thickness) / 9.81
        ok = capacity >= energy * factor
        return result(test, "PASS" if ok else "FAIL",
                      f"A {height_m:.2f} m corner drop carries {energy:.2f} J. The {case_part.material} corner can "
                      f"absorb about {capacity:.2f} J (mean deceleration about {decel:,.0f} g).",
                      round(capacity, 3), f">= {energy * factor:.3f}", "J",
                      "Lumped corner energy estimate. Requires a physical drop test before production.",
                      drop_height_mm=round(height_m * 1000), energy_j=round(energy, 3))
    if kind == "mass_limit":
        part = subject
        if not part or part.id not in stats or stats[part.id].get("volume_mm3") is None:
            return result(test, "UNKNOWN", "No closed volume is available to estimate mass.")
        density = MATERIALS.get(part.material, {}).get("density")
        if not density:
            return result(test, "UNKNOWN", f"No density is recorded for {part.material}.")
        mass = stats[part.id]["volume_mm3"] * density / 1000
        limit = test.maximum if test.maximum is not None else 60
        ok = mass <= limit and (test.minimum is None or mass >= test.minimum)
        return result(test, "PASS" if ok else "FAIL", f"{part.name} solid mass is about {mass:.1f} g.",
                      round(mass, 2), f"<= {limit:g}", "g", "Compiled solid volume times nominal material density.")
    if kind == "extent_limit":
        part = subject
        if not part or part.id not in stats:
            return result(test, "UNKNOWN", "The component has no compiled bounds.")
        bounds = stats[part.id]["bounds"]
        axes = {"x": 0, "y": 1, "z": 2}
        values = [bounds[axes[test.axis]]] if test.axis else bounds
        ok = all((test.maximum is None or v <= test.maximum + 1e-6) and (test.minimum is None or v >= test.minimum - 1e-6)
                 for v in values)
        return result(test, "PASS" if ok else "FAIL", f"{part.name} extents are {', '.join(f'{v:g}' for v in bounds)} mm.",
                      values[0] if len(values) == 1 else values,
                      f"[{test.minimum if test.minimum is not None else '-'}, {test.maximum if test.maximum is not None else '-'}]",
                      "mm", "Axis-aligned extents of the compiled mesh.")
    if kind == "wall_minimum":
        part = subject
        minimum = test.minimum if test.minimum is not None else 1.0
        if part and part.shape == "device_case" and test.feature in WALLS:
            nominal = getattr(part.case, test.feature)
        elif part and part.shape == "device_case":
            nominal = min(part.case.wall, part.case.back, part.case.lip_thickness)
        else:
            nominal = next((p.value for p in spec.parameters if p.key == "wall"), None)
        if nominal is None:
            return result(test, "UNKNOWN", "No nominal wall parameter is available for this part.")
        return result(test, "PASS" if nominal >= minimum - 1e-6 else "FAIL",
                      (f"Nominal {test.feature.replace('_', ' ')} is {nominal:g} mm." if test.feature in WALLS
                       else f"Thinnest nominal wall is {nominal:g} mm."), nominal, f">= {minimum:g}", "mm",
                      "Nominal design parameters. Local thinning at fillets and cutouts is not measured.")
    if kind == "watertight":
        part = subject
        if not part or part.id not in stats:
            return result(test, "UNKNOWN", "The component has no compiled mesh.")
        row = stats[part.id]
        ok = row["watertight"] and not row["non_manifold_edges"]
        return result(test, "PASS" if ok else "FAIL", "The printable mesh is closed and manifold." if ok else
                      "The printable mesh has open or non-manifold edges.", row["non_manifold_edges"], 0, "edges",
                      "Mesh edge adjacency of the tessellated solid.")
    return result(test, "UNKNOWN", "Unsupported test kind.")


def beam_test(test, spec, parts):
    """Closed-form cantilever checks for snap arms, hooks, clips and bracket arms (Bayer snap-fit guide and
    Euler-Bernoulli beam theory). FDM parts use 80 % of bulk strain and strength. Verify with a physical sample."""
    from .environmental import FDM_STRENGTH
    from .verification import MATERIALS
    part = parts.get(test.component_id)
    beam = test.beam
    if not part or not beam:
        return result(test, "UNKNOWN", "This test needs a component and its cantilever geometry.")
    data = MATERIALS.get(part.material)
    if not data:
        return result(test, "UNKNOWN", f"No strength data is recorded for {part.material}.")
    knockdown = FDM_STRENGTH if spec.fabrication.process == "fdm" and part.material not in {
        "Aluminum", "Stainless Steel", "Carbon Fiber"} else 1.0
    factor = test.safety_factor or 1.0
    L, t, w = beam.length_mm, beam.thickness_mm, beam.width_mm
    if test.kind == "snap_fit_strain":
        if beam.deflection_mm is None:
            return result(test, "UNKNOWN", "A snap-fit check needs the undercut deflection.")
        # Bayer: epsilon = c * t * y / L^2, c = 1.5 for constant section, 1.09 when the tip is half the root.
        c = 1.09 + (1.5 - 1.09) * (beam.taper - 0.5) / 0.5
        strain = c * t * beam.deflection_mm / L ** 2
        allowed = test.maximum if test.maximum is not None else data["strain"] * knockdown / factor
        force = w * t ** 2 * data["modulus"] / 1e6 * strain / (6 * L)  # N, modulus in MPa
        ok = strain <= allowed + 1e-9
        return result(test, "PASS" if ok else "FAIL",
                      f"The {L:g} mm {part.material} arm ({t:g} mm thick, tip/root {beam.taper:g}) deflects "
                      f"{beam.deflection_mm:g} mm at {strain * 100:.2f} % strain, allowed {allowed * 100:.2f} %. "
                      f"Deflection force about {force:.1f} N.",
                      round(strain * 100, 3), f"<= {allowed * 100:.2f}", "%",
                      "Bayer snap-fit cantilever formula. Allowable strain is the material's permissible short-term "
                      f"strain, times {knockdown:g} for FDM, divided by {factor:g} for repeated use.",
                      deflection_force_n=round(force, 2))
    load = test.load_n if test.load_n is not None else 0
    stress = 6 * load * L / (w * t ** 2)
    deflection = 4 * load * L ** 3 / (data["modulus"] / 1e6 * w * t ** 3)
    allowed = data["yield_mpa"] * knockdown
    safety = allowed / stress if stress > 0 else math.inf
    required = test.safety_factor or 2.0
    limit = test.maximum if test.maximum is not None else L / 20
    ok = safety >= required and deflection <= limit
    return result(test, "PASS" if ok else "FAIL",
                  f"A {load:g} N tip load on the {L:g} × {w:g} × {t:g} mm {part.material} arm gives {stress:.1f} MPa "
                  f"(safety factor {safety:.1f}, required {required:g}) and {deflection:.2f} mm tip deflection "
                  f"(limit {limit:.2f} mm).",
                  round(safety, 2), f"safety >= {required:g}, deflection <= {limit:.2f} mm", "×",
                  "Euler-Bernoulli cantilever with a tip load, rectangular section. FDM strength taken as "
                  f"{knockdown:.0%} of bulk yield. Layer orientation and stress risers at the root are not modeled.",
                  stress_mpa=round(stress, 2), deflection_mm=round(deflection, 3), load_n=load)


def port_access(test, spec, solids, tol):
    """Each module port that faces a wall needs an unobstructed opening through the enclosure base."""
    from .electronics import world_ports
    housing = next((part for part in spec.graph.components if part.shape == "base"), None)
    if not housing or housing.id not in solids:
        return result(test, "NOT_APPLICABLE", "This test needs a fitted case or an enclosure base.")
    ports = [row for row in world_ports(spec) if row["direction"] and (not test.feature or row["part"] == test.feature)]
    if not ports:
        return result(test, "NOT_APPLICABLE", "No module port faces an enclosure wall.")
    blocked = []
    for row in ports:
        dx, dy = row["direction"]
        x, y, z = row["at"]
        width, height = (dimension + 2 * tol for dimension in row["size"])
        reach = 30
        if dx:
            probe = cq.Workplane("XY").box(reach, width, height, centered=(False, True, True)).translate((x, y, z))
            probe = probe.mirror("YZ", basePointVector=(x, 0, 0)) if dx < 0 else probe
        else:
            probe = cq.Workplane("XY").box(width, reach, height, centered=(True, False, True)).translate((x, y, z))
            probe = probe.mirror("XZ", basePointVector=(0, y, 0)) if dy < 0 else probe
        volume = probe_volume(solids[housing.id], probe.val())
        if volume is None:
            return result(test, "UNKNOWN", f"The {row['part']} {row['kind']} probe could not be evaluated.")
        if volume > 0.001:
            blocked.append(f"{row['part']} {row['kind']} ({volume:.1f} mm³)")
    return result(test, "FAIL" if blocked else "PASS",
                  f"Blocked: {', '.join(blocked)}." if blocked else f"{len(ports)} module port(s) are reachable.",
                  len(ports) - len(blocked), len(ports), "ports",
                  f"Connector-face prisms, grown by the {tol:g} mm printer tolerance, swept 30 mm outward and "
                  "intersected with the compiled enclosure base.", tolerance=tol)


def generic_fit(test, solids):
    first, second = solids.get(test.component_id), solids.get(test.reference_id)
    if first is None or second is None:
        return result(test, "UNKNOWN", "Both referenced components need compiled solids.")
    if test.kind == "fit_no_interference":
        overlap = probe_volume(first, second)
        limit = test.maximum if test.maximum is not None else 0.001
        if overlap is None:
            return result(test, "UNKNOWN", "The interference volume could not be measured.")
        return result(test, "PASS" if overlap <= limit else "FAIL", f"Intersection volume is {overlap:.3f} mm³.",
                      round(overlap, 4), f"<= {limit:g}", "mm³", "OCCT Boolean intersection.")
    gap = first.distance(second)
    ok = (test.minimum is None or gap >= test.minimum - 1e-6) and (test.maximum is None or gap <= test.maximum + 1e-6)
    return result(test, "PASS" if ok else "FAIL", f"Minimum gap is {gap:.3f} mm.", round(gap, 4),
                  f"[{test.minimum}, {test.maximum}]", "mm", "BRepExtrema minimum distance.")
