"""Named openings on host parts, and caps fitted to them.

An opening is the top of an open cavity, such as one compartment of a divided tray, in assembly millimeters
(Z-up). The design agent refers to an opening by ID instead of computing coordinates, and fit_lid derives the
cap's size, position, locating lip and coin slot from it. Caps are re-derived after every edit, so a resized
host keeps its caps seated.

Approximations, documented here beside the output:
- Openings are found on unrotated hosts only: the divided tray template and custom parts whose first feature is a
  box with a later box cut open through its top (optionally split by full-span divider boxes along one axis).
- The cap's locating lip is a rectangular ring. Its clearance grows near rounded cavity corners so the square lip
  corner clears the corner fillet. Coin sizes are US Mint nominal specifications.
"""
import math

from .schema import CapSpec, Component, Feature

# US Mint specifications: diameter and thickness in mm.
COINS = {"quarter": (24.26, 1.75), "dime": (17.91, 1.35), "nickel": (21.21, 1.95), "penny": (19.05, 1.52),
         "half_dollar": (30.61, 2.15), "dollar": (26.49, 2.00)}
COIN_LENGTH_MARGIN, COIN_WIDTH_MARGIN = 1.5, 1.0
LIP_WALL, LIP_MAX = 1.2, 3.0
TRAY_RADIUS = 6.0
SIDE_NAMES = ("left", "middle", "right")


def values(spec):
    return {p.key: p.value for p in spec.parameters}


def opening(id, host, name, x0, x1, y0, y1, top, floor, rims, inner_radius=0.0, outer_radius=0.0):
    return {"id": id, "host_id": host.id, "name": name, "center": [round((x0 + x1) / 2, 4), round((y0 + y1) / 2, 4)],
            "size": [round(x1 - x0, 4), round(y1 - y0, 4)], "top": round(top, 4), "depth": round(top - floor, 4),
            "rim": {key: round(value, 4) for key, value in rims.items()},
            "inner_radius": inner_radius, "outer_radius": outer_radius}


def tray_openings(spec, part):
    p = values(spec)
    w, d, h = (p.get("width", part.dimensions[0]), p.get("depth", part.dimensions[1]), p.get("height", part.dimensions[2]))
    t = p.get("wall", 3)
    ox, oy, oz = part.position
    # Mirrors geometry.compile_solid: inner cavity w-2t by d-2t from z=t, dividers t wide centered at x = ±w/6.
    edges = [-w / 2 + t, -w / 6 - t / 2, -w / 6 + t / 2, w / 6 - t / 2, w / 6 + t / 2, w / 2 - t]
    shared = max(0.2, t / 2 - 0.2)
    result = []
    for index in range(3):
        x0, x1 = edges[2 * index], edges[2 * index + 1]
        rims = {"-x": t if index == 0 else shared, "+x": t if index == 2 else shared, "-y": t, "+y": t}
        result.append(opening(f"{part.id}.compartment-{index + 1}", part,
                              f"{part.name}: compartment {index + 1} ({SIDE_NAMES[index]}) top opening",
                              ox + x0, ox + x1, oy - d / 2 + t, oy + d / 2 - t, oz + h, oz + t, rims,
                              inner_radius=max(1, TRAY_RADIUS - t) if index != 1 else 0.0, outer_radius=TRAY_RADIUS))
    return result


def box_bounds(feature):
    (ax, ay, az), (w, d, h) = feature.at, feature.dimensions
    return ax - w / 2, ax + w / 2, ay - d / 2, ay + d / 2, az, az + h


def shell_openings(part):
    """Open-top cavities of a custom box shell: a box, then box cuts reaching its top, split by full-span dividers."""
    features = part.features
    if not features or features[0].operation != "box" or features[0].combine != "union" or features[0].direction != "z":
        return []
    X0, X1, Y0, Y1, Z0, Z1 = box_bounds(features[0])
    result = []
    for number, cut in enumerate(features[1:], 1):
        if cut.operation not in {"box", "cutout"} or cut.direction != "z" or (
                cut.operation == "box" and cut.combine != "difference"):
            continue
        x0, x1, y0, y1, z0, z1 = box_bounds(cut)
        if z1 < Z1 - 1e-6 or z0 <= Z0 + 0.4 or not (X0 < x0 < x1 < X1 and Y0 < y0 < y1 < Y1):
            continue
        dividers = []
        for wall in features[number + 1:]:
            if wall.operation != "box" or wall.combine != "union" or wall.direction != "z":
                continue
            a0, a1, b0, b1, c0, c1 = box_bounds(wall)
            if a1 <= x0 or a0 >= x1 or b1 <= y0 or b0 >= y1 or c1 <= z0:
                continue
            spans_y = b0 <= y0 + 0.5 and b1 >= y1 - 0.5
            spans_x = a0 <= x0 + 0.5 and a1 >= x1 - 0.5
            if spans_y and not spans_x:
                dividers.append(("x", a0, a1))
            elif spans_x and not spans_y:
                dividers.append(("y", b0, b1))
            else:
                dividers = None
                break
        if dividers is None or len({axis for axis, _, _ in dividers}) > 1:
            continue  # Not a simple cavity. Leave it unnamed rather than guess.
        axis = dividers[0][0] if dividers else "x"
        lo, hi = (x0, x1) if axis == "x" else (y0, y1)
        cuts = sorted((max(lo, a), min(hi, b)) for _, a, b in dividers)
        bounds, start, gaps = [], lo, []
        for a, b in cuts:
            if a - start > 2:
                bounds.append((start, a))
                gaps.append(b - a)
            start = max(start, b)
        if hi - start > 2:
            bounds.append((start, hi))
        px, py, pz = part.position
        for index, (a, b) in enumerate(bounds):
            sx0, sx1, sy0, sy1 = (a, b, y0, y1) if axis == "x" else (x0, x1, a, b)
            low_shared, high_shared = index > 0, index < len(bounds) - 1
            rims = {"-x": sx0 - X0, "+x": X1 - sx1, "-y": sy0 - Y0, "+y": Y1 - sy1}
            if low_shared:
                rims["-x" if axis == "x" else "-y"] = max(0.2, gaps[index - 1] / 2 - 0.2)
            if high_shared:
                rims["+x" if axis == "x" else "+y"] = max(0.2, gaps[index] / 2 - 0.2)
            suffix = f"cavity-{number}" if len(bounds) == 1 else f"cavity-{number}-{index + 1}"
            result.append(opening(f"{part.id}.{suffix}", part, f"{part.name}: {suffix.replace('-', ' ')} top opening",
                                  px + sx0, px + sx1, py + sy0, py + sy1, pz + Z1, pz + z0, rims))
    return result


def openings(spec):
    """Every named opening in the design, in assembly millimeters."""
    result = []
    for part in spec.graph.components:
        if any(part.rotation) or part.cap:
            continue
        if part.shape == "tray" and not part.features:
            result.extend(tray_openings(spec, part))
        elif part.shape == "custom":
            result.extend(shell_openings(part))
    return result


def slot_size(cap):
    if cap.coin:
        diameter, thickness = COINS[cap.coin]
        return diameter + COIN_LENGTH_MARGIN, thickness + COIN_WIDTH_MARGIN
    return tuple(cap.slot) if cap.slot else None


def cap_geometry(spec, cap):
    """Features and position for a cap that covers the opening, sits on its rim and locates with a lip."""
    found = {row["id"]: row for row in openings(spec)}
    target = found.get(cap.opening_id)
    if not target:
        available = ", ".join(found) or "none"
        raise ValueError(f"Opening '{cap.opening_id}' does not exist. Available openings: {available}.")
    ow, od = target["size"]
    rim = target["rim"]
    plate_w, plate_d = ow + rim["-x"] + rim["+x"], od + rim["-y"] + rim["+y"]
    shift = ((rim["+x"] - rim["-x"]) / 2, (rim["+y"] - rim["-y"]) / 2)
    features = [Feature(operation="box", dimensions=(plate_w, plate_d, cap.thickness), at=(*shift, 0))]
    if target["outer_radius"]:
        radius = min(target["outer_radius"], min(plate_w, plate_d) / 2 - 0.5)
        if radius >= 0.5:
            features.append(Feature(operation="fillet", amount=round(radius, 3)))
    clearance = 0.3 + spec.fabrication.xy_tolerance
    if target["inner_radius"]:
        # A square lip corner clears a cavity corner fillet of radius r when inset by r(1 - 1/√2) per side.
        clearance = max(clearance, target["inner_radius"] * (1 - 1 / math.sqrt(2)) + 0.15)
    lip_h = min(LIP_MAX, target["depth"] - 1)
    lip_w, lip_d = ow - 2 * clearance, od - 2 * clearance
    inner_w, inner_d = lip_w - 2 * LIP_WALL, lip_d - 2 * LIP_WALL
    has_lip = lip_h >= 1 and inner_w >= 4 and inner_d >= 4
    if has_lip:
        features += [Feature(operation="box", dimensions=(lip_w, lip_d, lip_h), at=(0, 0, -lip_h)),
                     Feature(operation="cutout", dimensions=(inner_w, inner_d, lip_h), at=(0, 0, -lip_h - 0.01))]
    slot = slot_size(cap)
    if slot:
        length, width = slot
        span_w, span_d = (inner_w, inner_d) if has_lip else (ow - 2 * clearance, od - 2 * clearance)
        along_x = span_w >= span_d
        room = (span_w, span_d) if along_x else (span_d, span_w)
        if length > room[0] - 1 or width > room[1] - 1:
            what = f"a {cap.coin} ({COINS[cap.coin][0]:g} mm)" if cap.coin else f"a {length:g} × {width:g} mm slot"
            raise ValueError(f"{target['name']} is too small for {what}: the cap has {room[0] - 1:.1f} × "
                             f"{room[1] - 1:.1f} mm inside its lip. Widen the host or choose a larger opening.")
        size = (length, width) if along_x else (width, length)
        depth = cap.thickness + (lip_h if has_lip else 0) + 2
        features.append(Feature(operation="cutout", dimensions=(*size, depth), at=(0, 0, -depth + cap.thickness + 1)))
    position = (target["center"][0], target["center"][1], target["top"])
    return target, position, features


def fit_cap(spec, cap, part_id, name=None, material=None, color=None):
    target, position, features = cap_geometry(spec, cap)
    label = name or (f"{cap.coin.capitalize()} cap" if cap.coin else "Fitted cap")
    return Component(id=part_id, name=label, shape="custom", material=material or "PLA", color=color,
                     position=position, features=features, dependencies=[target["host_id"]], cap=cap,
                     dimensions=features[0].dimensions)


def refit_caps(spec):
    """Re-derive every cap from its opening. Raises when an opening no longer exists or no longer fits the cap."""
    for index, part in enumerate(spec.graph.components):
        if part.cap:
            fitted = fit_cap(spec, part.cap, part.id, part.name, part.material, part.color)
            spec.graph.components[index] = part.model_copy(update={
                "position": fitted.position, "features": fitted.features, "dimensions": fitted.dimensions,
                "rotation": (0, 0, 0), "dependencies": sorted({*part.dependencies, *fitted.dependencies})})
    return spec


def cap_checks(spec, solids):
    """Measure each compiled cap against its opening: it covers the opening, its plate rests on the rim, and a coin
    slot passes the coin. Uses the placed OCCT solid's bounding box and the cap's slot cut dimensions."""
    found = {row["id"]: row for row in openings(spec)}
    rows = []
    for part in spec.graph.components:
        if not part.cap:
            continue
        target, solid = found.get(part.cap.opening_id), solids.get(part.id)
        row = {"component_id": part.id, "opening_id": part.cap.opening_id}
        if not target or solid is None:
            rows.append({**row, "status": "FAIL", "message": "The cap's opening no longer exists or did not compile."})
            continue
        box = solid.BoundingBox()
        (cx, cy), (ow, od) = target["center"], target["size"]
        covers = (box.xmin <= cx - ow / 2 + 0.01 and box.xmax >= cx + ow / 2 - 0.01
                  and box.ymin <= cy - od / 2 + 0.01 and box.ymax >= cy + od / 2 - 0.01)
        plate_bottom = box.zmax - part.cap.thickness
        seated = abs(plate_bottom - target["top"]) <= 0.05
        row.update(covers=covers, seated=seated, gap_mm=round(plate_bottom - target["top"], 4),
                   status="PASS" if covers and seated else "FAIL",
                   message=("Covers the opening and rests on its rim." if covers and seated else
                            "Does not cover the opening." if not covers else
                            f"Plate is {plate_bottom - target['top']:+.2f} mm from the rim instead of resting on it."))
        if part.cap.coin:
            diameter, thickness = COINS[part.cap.coin]
            cut = part.features[-1].dimensions
            length, width = max(cut[0], cut[1]), min(cut[0], cut[1])
            row["coin"] = {"coin": part.cap.coin, "actual": [round(length, 3), round(width, 3)],
                           "expected": [diameter + 0.5, thickness + 0.4],
                           "status": "PASS" if length >= diameter + 0.5 and width >= thickness + 0.4 else "FAIL"}
        rows.append(row)
    return rows


def floating_parts(spec, solids, tolerance=1.05):
    """Printable parts that neither stand on the ground plane nor connect, through nearby parts, to one that does.

    The ground plane is the lowest point of the assembly. Separate pieces that stand on it, such as two riser feet,
    are supported. Parts connect when the OCCT minimum distance between their placed solids is within tolerance mm,
    which admits functional gaps such as hinge pin clearance and clamp gaps up to 1 mm. Mesh-only parts are skipped."""
    ids = [part.id for part in spec.graph.components if part.id in solids]
    if len(ids) < 2:
        return []
    boxes = {key: solids[key].BoundingBox() for key in ids}
    floor = min(box.zmin for box in boxes.values())
    linked = {key for key in ids if boxes[key].zmin <= floor + 0.3}
    frontier = list(linked)
    while frontier:
        current = frontier.pop()
        a = boxes[current]
        for other in ids:
            if other in linked:
                continue
            b = boxes[other]
            if (a.xmin - tolerance > b.xmax or b.xmin - tolerance > a.xmax or a.ymin - tolerance > b.ymax
                    or b.ymin - tolerance > a.ymax or a.zmin - tolerance > b.zmax or b.zmin - tolerance > a.zmax):
                continue
            try:
                touching = solids[current].distance(solids[other]) <= tolerance
            except Exception:
                touching = False
            if touching:
                linked.add(other)
                frontier.append(other)
    printable = {part.id for part in spec.graph.components if part.printable}
    return [key for key in ids if key not in linked and key in printable]
