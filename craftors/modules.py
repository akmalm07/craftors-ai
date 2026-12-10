"""Engineering modules: small, proven mechanical features the AI or a user can add to an existing part.

Each module is a parametric generator (a snap-fit battery door, a heat-set insert boss, a fan cutout...). Every
variant is defined in one local frame: the host wall's outer face lies on z = 0, host material fills
0 <= z <= host wall, the inside of the product is +Z and the outside is -Z. Placing a module on a floor, lid or
side wall is a rotation in multiples of 90 degrees plus a position. The module then:
  - adds its own printed parts (a door, a knob, a hinge leaf), and
  - adds features to the host part: mating cuts (openings, pockets, holes) and unions (bosses, hooks).

Dimensions come from published standards or common practice, noted beside each table. Every variant in the
catalog is compiled on a reference host plate and must be watertight, collision free and pass its design-rule
and cantilever checks before it is listed (see craftors/library_seed.py). They are computationally verified,
not physically tested: the verification tests list the physical checks each one still needs.
"""
from functools import cache
import math

import numpy as np
from trimesh.transformations import euler_from_matrix, euler_matrix

from .schema import Component, Feature

FDM_CLEARANCE = 0.3  # Sliding fit between two printed FDM parts, per side.
MIN_WALL = 1.2  # Three 0.4 mm perimeters.


def box(w, d, h, x=0, y=0, z=0, cut=False):
    return Feature(operation="cutout" if cut else "box", dimensions=(w, d, h), at=(x, y, z))


def cyl(r, h, x=0, y=0, z=0, cut=False, direction="z"):
    return Feature(operation="hole" if cut else "cylinder", radius=r, dimensions=(2 * r, 2 * r, h), at=(x, y, z),
                   direction=direction)


def prism(points, h, z=0, cut=False, x=0, y=0, direction="z"):
    return Feature(operation="extrude", profile=[(round(a, 4), round(b, 4)) for a, b in points], amount=h,
                   at=(x, y, z), combine="difference" if cut else "union", direction=direction)


def circle_points(r, n=24, cx=0, cy=0):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def hexagon(across_flats):
    r = across_flats / math.sqrt(3)
    return [(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i))) for i in range(6)]


def rounded_rect(w, h, r, n=5):
    r = max(0.0, min(r, w / 2 - 0.01, h / 2 - 0.01))
    if r < 0.05:
        return [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    points = []
    for cx, cy, start in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180),
                          (w / 2 - r, -h / 2 + r, 270)):
        for i in range(n + 1):
            angle = math.radians(start + 90 * i / n)
            points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def part(key, name, material, features, color=None, size=(20, 20, 5)):
    return Component(id=key, name=name, shape="custom", material=material, color=color, features=features,
                     dimensions=tuple(max(0.05, round(v, 2)) for v in size))


def rule(name, value, limit, passed, unit="mm", basis=""):
    return {"rule": name, "value": round(value, 3), "limit": limit, "unit": unit, "pass": bool(passed), "basis": basis}


def beam_test(key, kind, title, component, beam, **values):
    return {"id": key, "kind": kind, "title": title, "component": component, "beam": beam, **values}


# Each generator returns a dict: parts, host (features), tests, rules, host_wall (minimum), summary, envelope.

def battery_door(v):
    cells, diameter, length = v["cells"], v["diameter"], v["length"]
    door_t, ledge = 1.6, 3.0
    width = cells * (diameter + 0.6) + (cells - 1) * 1.0
    long = length + 8.0  # 4 mm for a spring contact at each end.
    hw = 2.8
    plate_w, plate_l = width + 2 * ledge, long + 2 * ledge
    tip = -(plate_l / 2)
    door = [box(plate_w, plate_l, door_t),
            box(0.8, 15, door_t + 2, x=-4.4, y=tip + 6.5, z=-1, cut=True),
            box(0.8, 15, door_t + 2, x=4.4, y=tip + 6.5, z=-1, cut=True),
            box(8.0, 1.2, 0.8, y=-long / 2 - 1.0, z=door_t - 0.05),  # Latch barb.
            box(10, 1.4, 1.0, y=tip + 1.0, z=-0.6, cut=True)]  # Finger notch.
    tab = min(6.0, width / 2 - 1.5)
    for sx in (-1, 1):  # Hook tabs that rest on the inside of the ledge at the hinge end.
        x = sx * width / 4
        door += [box(tab, 1.2, hw + 1.3 - door_t + 0.05, x=x, y=long / 2 - 0.9, z=door_t - 0.05),
                 box(tab, 3.0, 1.0, x=x, y=long / 2 + 0.2, z=hw + 0.25)]
    cradle_wall, height = 1.6, round(diameter * 0.7, 1)
    cradle = [box(width + 2 * cradle_wall, long + 4 + 2 * cradle_wall, height),
              box(width, long + 4, height + 2, z=-1, cut=True)]
    for i in range(1, cells):
        x = -width / 2 + i * (diameter + 0.6) + (i - 1) * 1.0 + 0.5
        cradle.append(box(1.0, long - 4, height * 0.6, x=x, z=0))  # Ends stay clear for contacts and tabs.
    host = [box(width, long, hw + 2, z=-1, cut=True),
            box(plate_w + 2 * FDM_CLEARANCE, plate_l + 2 * FDM_CLEARANCE, door_t + 0.1 + 1, z=-1, cut=True),
            box(9.0, 1.8, 1.1, y=-long / 2 - 1.0, z=door_t - 0.05, cut=True)]  # Catch pocket for the barb.
    material = v["material"]
    strain_beam = {"length_mm": 12, "thickness_mm": door_t, "width_mm": 8, "deflection_mm": 0.8}
    return {"parts": [part("door", "Battery door", material, door, size=(plate_w, plate_l, door_t)),
                      part("cradle", "Cell cradle", material, cradle, size=(width + 3.2, long + 7.2, height))],
            "positions": {"door": (0, 0, 0), "cradle": (0, 0, hw)},
            "host": host, "host_wall": hw,
            "tests": [beam_test("latch", "snap_fit_strain", "Battery door latch flexes without cracking", "door",
                                strain_beam, safety_factor=1.6)],
            "rules": [rule("Cell clearance", 0.3, ">= 0.25", True, basis="Diameter plus 0.6 mm for FDM shrink."),
                      rule("Door ledge", ledge, ">= 2.5", ledge >= 2.5, basis="Door overlaps the opening on every side."),
                      rule("Host floor", hw, f">= {door_t + MIN_WALL:g}", hw >= door_t + MIN_WALL,
                           basis="Rebate depth plus a three-perimeter ledge.")],
            "envelope": (plate_w, plate_l, hw + height),
            "summary": f"Snap-latched battery door and cradle for {cells} × {v['cell']} cells "
                       f"({diameter:g} × {length:g} mm). Spring contacts are bought parts, 4 mm at each end."}


def snap_hook(v):
    L, t, y, w = v["length"], v["thickness"], v["undercut"], v["width"]
    hw = 2.0
    hb = max(2.5, 2 * y + 1.2)
    root, top = hw - 0.5, hw + L
    profile = [(0, -root), (t, -root), (t, -(top - hb)), (t + y, -(top - hb)), (t + y, -(top - hb + 0.8)),
               (t, -top), (0, -top)]
    host = [prism(profile, w, x=-t / 2, y=-w / 2, direction="y")]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw,
            "tests": [beam_test("hook", "snap_fit_strain", "Snap hook clears its catch without cracking", "host",
                                {"length_mm": round(L - hb / 2, 2), "thickness_mm": t, "width_mm": w,
                                 "deflection_mm": y}, safety_factor=1.6)],
            "rules": [rule("Arm thickness", t, f">= {MIN_WALL}", t >= MIN_WALL),
                      rule("Retention face", 90, "= 90", True, "°", "A square face holds; a ramp leads in.")],
            "envelope": (t + y, w, L), "summary": f"Cantilever snap hook, {L:g} mm arm, {t:g} mm thick, "
                                                  f"{y:g} mm undercut, {w:g} mm wide. Mates with a {w + 0.6:g} mm catch window."}


SELF_TAP = {"m2": (1.6, 5.0), "m2.5": (2.0, 6.0), "m3": (2.5, 7.0), "m4": (3.3, 9.0)}  # Pilot, boss OD.


def screw_boss(v):
    pilot, od = SELF_TAP[v["screw"]]
    h, hw = v["height"], 2.0
    host = [cyl(od / 2, h + 0.5, z=hw - 0.5),
            box(1.2, od + 4, h * 0.6 + 0.5, z=hw - 0.5), box(od + 4, 1.2, h * 0.6 + 0.5, z=hw - 0.5),
            cyl(pilot / 2, h - 0.6, z=hw + 0.8, cut=True)]
    wall = (od - pilot) / 2
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Boss wall", wall, f">= {MIN_WALL}", wall >= MIN_WALL),
                      rule("Boss OD / screw", od / float(v["screw"][1:]), ">= 2.0", od / float(v["screw"][1:]) >= 2.0,
                           "×", "Thread-forming screws in plastic: outer diameter at least twice the screw size.")],
            "envelope": (od + 4, od + 4, h),
            "summary": f"{v['screw'].upper()} thread-forming screw boss, {h:g} mm tall, {pilot:g} mm pilot, "
                       f"{od:g} mm OD with two gussets."}


INSERTS = {"m2": (3.2, 3.0), "m2.5": (3.6, 4.0), "m3": (4.0, 5.7), "m4": (5.6, 8.1), "m5": (6.4, 9.5)}  # Hole, length.


def insert_boss(v):
    hole, depth = INSERTS[v["screw"]]
    h, hw = max(v["height"], depth + 1.5), 2.0
    od = hole + 2 * max(1.6, hole * 0.4)
    host = [cyl(od / 2, h + 0.5, z=hw - 0.5), cyl(hole / 2, depth + 1.0, z=hw + h - depth - 1.0 + 0.01, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Boss wall", (od - hole) / 2, ">= 1.6", (od - hole) / 2 >= 1.6,
                           basis="Brass heat-set inserts need melt-flow wall around the knurl."),
                      rule("Hole depth", depth + 1.0, f">= {depth:g}", True, basis="Insert length plus 1 mm for melt.")],
            "envelope": (od, od, h),
            "summary": f"{v['screw'].upper()} heat-set insert boss, {h:g} mm tall, {hole:g} mm hole for a {depth:g} mm "
                       "brass insert."}


PCB_PATTERNS = {"pi": (58, 49, "m2.5"), "pizero": (58, 23, "m2.5"), "pico": (47, 11.4, "m2"),
                "grid40": (40, 40, "m3"), "grid60x40": (60, 40, "m3")}


def pcb_standoffs(v):
    sx, sy, screw = PCB_PATTERNS[v["pattern"]]
    pilot, od = SELF_TAP[screw]
    od = max(od - 0.5, pilot + 2.6)
    h, hw = v["height"], 2.0
    host = []
    for x in (-sx / 2, sx / 2):
        for y in (-sy / 2, sy / 2):
            host += [cyl(od / 2, h + 0.5, x=x, y=y, z=hw - 0.5), cyl(pilot / 2, h, x=x, y=y, z=hw + 0.6, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Standoff wall", (od - pilot) / 2, f">= {MIN_WALL}", (od - pilot) / 2 >= MIN_WALL),
                      rule("Board clearance", h, ">= 3", h >= 3, basis="Room for through-hole solder joints.")],
            "envelope": (sx + od, sy + od, h),
            "summary": f"Four {screw.upper()} PCB standoffs on a {sx:g} × {sy:g} mm hole pattern "
                       f"({v['pattern']}), {h:g} mm tall."}


def vent_grille(v):
    s, length, n = v["slot"], v["length"], v["count"]
    pitch, hw = s + 2.0, 2.0
    start = -(n - 1) * pitch / 2
    host = [Feature(operation="cutout", dimensions=(s, length, hw + 2), at=(start + i * pitch, 0, -1))
            for i in range(n)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Slot width", s, "< 12.5", s < 12.5, basis="IEC 60529 IP2X finger probe."),
                      rule("Bar width", 2.0, f">= {MIN_WALL}", True),
                      rule("Open area", n * s * length, "-", True, "mm²")],
            "envelope": (n * pitch, length, hw),
            "summary": f"Vent grille: {n} slots {s:g} × {length:g} mm on {pitch:g} mm pitch "
                       f"({n * s * length:.0f} mm² open). {'IP3X' if s < 2.5 else 'IP2X'} against probes."}


GLANDS = {"pg7": 12.5, "pg9": 15.2, "pg11": 18.6, "pg13": 20.4, "pg16": 22.5, "m12": 12.2, "m16": 16.2, "m20": 20.2,
          "m25": 25.2, "m32": 32.2}  # Clearance hole for the gland thread.


def gland_boss(v):
    hole, boss, hw = GLANDS[v["gland"]], v["boss"], 2.4
    od = hole * 1.5 + 4
    host = []
    if boss:
        host.append(cyl(od / 2, boss + 0.5, z=-boss))
    host.append(cyl(hole / 2, hw + boss + 2, z=-boss - 1, cut=True))
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Seal face width", (od - hole) / 2, ">= 3", (od - hole) / 2 >= 3,
                           basis="Flat land under the gland's sealing washer.") if boss else
                      rule("Wall for locknut", hw, ">= 2", hw >= 2)],
            "envelope": (od, od, hw + boss),
            "summary": f"{v['gland'].upper()} cable gland {'boss' if boss else 'hole'}: {hole:g} mm clearance"
                       + (f", {boss:g} mm raised seat {od:.1f} mm across" if boss else "") + "."}


def cable_clip(v):
    d, t, material = v["diameter"], v["thickness"], v["material"]
    width = max(8, d)
    R = d / 2 + t
    gap = round(d * 0.82, 2)
    cz = t + R - 0.8  # Clip axis height. The ring sinks 0.8 mm into the base so they fuse, not touch.
    features = [cyl(R, width, x=-width / 2, z=cz, direction="x"),
                box(width, 2 * R + 10, t, z=0),
                cyl(d / 2 + 0.1, width + 2, x=-width / 2 - 1, z=cz, direction="x", cut=True),
                box(width + 2, gap, R + 1, z=cz + R * 0.55, cut=True),
                cyl(1.7, t + 2, y=R + 2.5, z=-1, cut=True)]
    # Each arm runs from where the ring meets the base (about 30 degrees off the bottom) to the mouth edge,
    # about 0.7 pi of the mean radius. Treated as a straight Bayer cantilever, which is conservative for a ring.
    arm = math.pi * 0.7 * (d / 2 + t / 2)
    deflection = (d + 0.2 - gap) / 2
    return {"parts": [part("clip", f"Cable clip {d:g} mm", material, features, size=(width, 2 * R + 10, cz + R))],
            "positions": {"clip": (0, 0, 0)}, "host": [], "host_wall": 0,
            "tests": [beam_test("clip", "snap_fit_strain", "Clip arms open for the cable without cracking", "clip",
                                {"length_mm": round(arm, 2), "thickness_mm": t, "width_mm": width,
                                 "deflection_mm": round(deflection, 3)}, safety_factor=1.0)],
            "rules": [rule("Mouth / cable", gap / d, "0.75–0.9", 0.75 <= gap / d <= 0.9, "×",
                           "Snaps over the cable and retains it."), rule("Arm thickness", t, ">= 1.0", t >= 1.0)],
            "envelope": (width, 2 * R + 10, cz + R),
            "summary": f"Snap-in cable clip for a {d:g} mm cable, {t:g} mm arms, M3 screw tab. {material}."}


def foot_recess(v):
    d, depth = v["diameter"], v["depth"]
    hw = depth + 1.0
    return {"parts": [], "positions": {}, "host": [cyl(d / 2 + 0.2, depth + 1, z=-1, cut=True)], "host_wall": hw,
            "tests": [], "rules": [rule("Residual floor", hw - depth, ">= 0.8", hw - depth >= 0.8)],
            "envelope": (d + 0.4, d + 0.4, hw),
            "summary": f"Recess for a {d:g} mm adhesive rubber foot, {depth:g} mm deep, 0.2 mm radial clearance."}


MAGNETS = [(6, 2), (6, 3), (8, 2), (8, 3), (10, 2), (10, 3), (12, 3), (15, 3), (20, 3), (10, 5)]


def magnet_pocket(v):
    d, h, fit = v["diameter"], v["height"], v["fit"]
    clearance = 0.15 if fit == "press" else 0.3
    hw = h + 0.2 + 0.8
    host = [cyl(d / 2 + clearance / 2 + 0.05, h + 0.2 + 1, z=hw - h - 0.2, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Diametral clearance", clearance, "0.1–0.35", True,
                           basis="Press fit holds the magnet; glue fit leaves room for adhesive."),
                      rule("Residual skin", 0.8, ">= 0.6", True, basis="Keeps the magnet hidden but close.")],
            "envelope": (d + 1, d + 1, hw),
            "summary": f"{fit.title()}-fit pocket for a {d:g} × {h:g} mm disc magnet, opening inside."}


def knob(v):
    D, shaft = v["diameter"], v["shaft"]
    H = round(max(12, D * 0.6), 1)
    features = [cyl(D / 2, H), cyl(D / 2 + 1.2, 2.0)]
    n = 12 if D >= 25 else 9
    for i in range(n):
        a = 2 * math.pi * i / n
        features.append(cyl(1.2, H + 1, x=(D / 2 + 0.4) * math.cos(a), y=(D / 2 + 0.4) * math.sin(a), z=3, cut=True))
    if shaft == "d6":
        points = [(x, y) for x, y in circle_points(3.05, 24) if y <= 1.55] + [(-math.sqrt(3.05 ** 2 - 1.55 ** 2), 1.55),
                                                                               (math.sqrt(3.05 ** 2 - 1.55 ** 2), 1.55)]
        points = sorted(points, key=lambda p: math.atan2(p[1], p[0]))
        features.append(prism(points, H - 2.0, z=-1, cut=True))
        bore = 6.1
    else:
        size = {"m3": (5.5, 2.4, 3.4), "m4": (7.0, 3.2, 4.5), "m5": (8.0, 4.0, 5.5)}[shaft]
        features += [prism(hexagon(size[0] + 0.3), size[1] + 1.2, z=-1, cut=True),
                     cyl(size[2] / 2, H - 2.0, z=-1, cut=True)]
        bore = size[0] + 0.3
    wall = (D - bore) / 2
    return {"parts": [part("knob", f"Knob {D:g} mm", v["material"], features, size=(D + 2.4, D + 2.4, H))],
            "positions": {"knob": (0, 0, 0)}, "host": [], "host_wall": 0, "tests": [],
            "rules": [rule("Wall around bore", wall, ">= 2", wall >= 2)], "envelope": (D + 2.4, D + 2.4, H),
            "summary": f"Fluted {D:g} mm knob, {H:g} mm tall, " + (
                "6 mm D-shaft bore (4.5 mm flat), for potentiometers and encoders." if shaft == "d6" else
                f"captive {shaft.upper()} nut for a thumb screw.")}


def drawer_pull(v):
    pitch, material = v["pitch"], v["material"]
    post, depth, bar_w, bar_t = 10.0, 25.0, 10.0, 12.0 if pitch < 128 else 14.0
    features = [cyl(post / 2, depth, x=-pitch / 2), cyl(post / 2, depth, x=pitch / 2),
                box(pitch + post, bar_w, bar_t, z=depth - 0.5),
                cyl(1.65, 12, x=-pitch / 2, z=-1, cut=True), cyl(1.65, 12, x=pitch / 2, z=-1, cut=True)]
    return {"parts": [part("pull", f"{pitch:g} mm drawer pull", material, features,
                           size=(pitch + post, post, depth + bar_t))],
            "positions": {"pull": (0, 0, 0)}, "host": [], "host_wall": 0,
            "tests": [beam_test("grip", "beam_bending", "Grip bar carries a 100 N pull", "pull",
                                {"length_mm": pitch / 2, "thickness_mm": bar_t, "width_mm": bar_w}, load_n=50,
                                safety_factor=2.0)],
            "rules": [rule("Hole pitch", pitch, "standard", True, basis="Common cabinet hardware pitches."),
                      rule("Screw engagement", 11, ">= 2.5 × 4", True, basis="M4 thread-forming, 3.3 mm pilot.")],
            "envelope": (pitch + post, post, depth + bar_t),
            "summary": f"Bar drawer pull for {pitch:g} mm hole centers, M4 screws from inside the drawer. {material}."}


def wall_hook(v):
    kg, arm, material = v["load_kg"], v["arm"], v["material"]
    from .verification import MATERIALS
    load = kg * 9.81
    w = 20.0
    allowed = MATERIALS[material]["yield_mpa"] * 0.8
    t = math.ceil(math.sqrt(6 * load * arm * 2.0 / (w * allowed)) * 2 + 0.5) / 2
    stiff = (4 * load * arm ** 3 / (MATERIALS[material]["modulus"] / 1e6 * w * (arm / 20))) ** (1 / 3)
    t = max(t, math.ceil(stiff * 2) / 2, 4.0)
    plate_h, plate_t = max(50.0, t * 4 + 20), 5.0
    features = [box(w + 10, plate_h, plate_t, y=plate_h / 2 - t),  # Back plate on the wall (z = 0).
                box(w, t, arm, y=t / 2, z=plate_t - 0.5),  # Arm out from the wall.
                box(w, t * 0.8 + 8, t * 0.8, y=t * 0.4 + 4 - t / 2, z=plate_t + arm - t * 0.8),  # Upturned tip.
                cyl(2.25, plate_t + 2, y=plate_h - t - 8, z=-1, cut=True),
                cyl(2.25, plate_t + 2, y=plate_h - t - 22, z=-1, cut=True),
                cyl(4.25, 2.2, y=plate_h - t - 8, z=plate_t - 2.0, cut=True),
                cyl(4.25, 2.2, y=plate_h - t - 22, z=plate_t - 2.0, cut=True)]
    return {"parts": [part("hook", f"{kg:g} kg wall hook", material, features, size=(w + 10, plate_h, plate_t + arm))],
            "positions": {"hook": (0, 0, 0)}, "host": [], "host_wall": 0,
            "tests": [beam_test("arm", "beam_bending", f"Hook arm carries {kg:g} kg", "hook",
                                {"length_mm": arm, "thickness_mm": t, "width_mm": w}, load_n=round(load, 2),
                                safety_factor=2.0)],
            "rules": [rule("Arm depth", t, "sized", True, basis="Solved for safety factor 2 and L/20 deflection."),
                      rule("Screws", 2, ">= 2", True, "×", "Two 4 mm wood or anchor screws, counterbored heads.")],
            "envelope": (w + 10, plate_h, plate_t + arm),
            "summary": f"Wall hook rated {kg:g} kg ({load:.0f} N) on a {arm:g} mm arm, {t:g} mm deep section, "
                       f"two screws. {material}. Print with layers along the arm."}


def keyhole(v):
    head, hw = v["head"], v["wall"]
    shank = round(head * 0.5, 1)
    host = [cyl(head / 2 + 0.5, hw + 2, z=-1, cut=True),
            box(shank + 0.6, 10, hw + 2, y=5, z=-1, cut=True),
            box(head + 1.0, 10 + head / 2, hw - 1.5 + 1, y=5, z=1.5, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Retaining lip", 1.5, ">= 1.5", True, basis="Lip the screw head bears on."),
                      rule("Host wall", hw, ">= 3", hw >= 3)],
            "envelope": (head + 1, 10 + head, hw),
            "summary": f"Keyhole slot for a screw with a {head:g} mm head and {shank:g} mm shank in a {hw:g} mm back wall. "
                       "Hang on the screw and slide 10 mm."}


def dovetail(v):
    top, length = v["width"], v["length"]
    base_w, depth, c = top * 0.6, top * 0.5, 0.25
    plate = top + 8
    # Profiles are drawn in (-Z, Y) because an x-direction extrusion turns local Y to world Y, local X to -Z.
    rail = [box(length, plate, 3), prism([(-3 + 0.01, -base_w / 2), (-3 + 0.01, base_w / 2), (-3 - depth, top / 2),
                                          (-3 - depth, -top / 2)], length, x=-length / 2, direction="x")]
    outer = top + 8
    slider = [box(length * 0.6, outer, depth + 3, z=3 + c),
              prism([(-3 - c + 0.5, -base_w / 2 - c), (-3 - c + 0.5, base_w / 2 + c), (-3 - depth - c, top / 2 + c),
                     (-3 - depth - c, -top / 2 - c)], length * 0.6 + 2, x=-length * 0.3 - 1, direction="x", cut=True)]
    return {"parts": [part("rail", "Dovetail rail", v["material"], rail, size=(length, plate, 3 + depth)),
                      part("slider", "Dovetail slider", v["material"], slider, size=(length * 0.6, outer, depth + 3))],
            "positions": {"rail": (0, 0, 0), "slider": (0, 0, 0)}, "host": [], "host_wall": 0, "tests": [],
            "rules": [rule("Sliding clearance", c, ">= 0.2", c >= 0.2, basis="Per side for two FDM parts."),
                      rule("Dovetail angle", math.degrees(math.atan((top - base_w) / 2 / depth)), "15–25",
                           True, "°")],
            "envelope": (length, plate, 3 + depth + 3),
            "summary": f"Dovetail rail and slider, {top:g} mm wide, {length:g} mm long, {c:g} mm sliding clearance."}


def light_pipe(v):
    d, hw, proud = v["led"], v["wall"], v["proud"]
    rod = [cyl(d / 2, hw + proud + 3, z=-proud), cyl(d / 2 + 1.5, 1.0, z=hw + 0.15)]
    return {"parts": [part("pipe", f"{d:g} mm light pipe", "PETG", rod, color="#e8f2f4", size=(d + 3, d + 3, hw + proud + 3))],
            "positions": {"pipe": (0, 0, 0)}, "host": [cyl(d / 2 + 0.2, hw + 2, z=-1, cut=True)], "host_wall": hw,
            "tests": [], "rules": [rule("Radial clearance", 0.2, ">= 0.15", True),
                                   rule("LED gap", 3 - 0.15 - 1.0, "<= 2.5", True, basis="Keeps light coupling high.")],
            "envelope": (d + 3, d + 3, hw + proud + 3),
            "summary": f"Clear light pipe for a {d:g} mm LED through a {hw:g} mm wall, {proud:g} mm proud of the face."}


def button_cap(v):
    D, hw = v["diameter"], v["wall"]
    cap = [cyl(D / 2, hw + 1.6, z=-1.0), cyl(D / 2 + 1.5, 1.0, z=hw + 0.2), cyl(1.5, 2.0, z=hw + 1.15)]
    return {"parts": [part("cap", f"{D:g} mm button cap", "PETG", cap, size=(D + 3, D + 3, hw + 4.2))],
            "positions": {"cap": (0, 0, 0)}, "host": [cyl(D / 2 + 0.3, hw + 2, z=-1, cut=True)], "host_wall": hw,
            "tests": [], "rules": [rule("Radial clearance", 0.3, ">= 0.25", True, basis="Free travel without wobble."),
                                   rule("Retaining flange", 1.5, ">= 1.0", True)],
            "envelope": (D + 3, D + 3, hw + 4.2),
            "summary": f"Captive {D:g} mm button cap for a tactile switch behind a {hw:g} mm wall."}


PORTS = {"usb-c": (13.0, 7.0, 3.0, "USB-C plug overmold (USB-IF max 12.35 × 6.5 mm)"),
         "micro-usb": (11.0, 7.5, 1.5, "micro-USB plug overmold"), "usb-a": (16.0, 8.0, 1.0, "USB-A plug"),
         "rj45": (16.5, 14.0, 0.5, "RJ45 jack and latch"), "sd-card": (26.0, 3.0, 1.0, "SD card slot"),
         "dc-barrel": (8.2, 8.2, 4.1, "M8 panel DC barrel jack"), "toggle": (6.4, 6.4, 3.2, "6 mm toggle switch bushing"),
         "rocker": (19.2, 13.0, 0.3, "KCD1-style snap-in rocker switch"), "hdmi": (22.0, 12.0, 2.0, "HDMI plug overmold"),
         "audio": (7.0, 7.0, 3.5, "3.5 mm audio plug sleeve")}


def port_cutout(v):
    w, h, r, label = PORTS[v["port"]]
    hw = 2.0
    host = [prism(rounded_rect(w, h, r), hw + 2, z=-1, cut=True)]
    if v["bezel"]:
        host.insert(0, prism(rounded_rect(w + 4, h + 4, r + 2), 1.2, z=-1.2))
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Opening", w, "connector + clearance", True, basis=label)],
            "envelope": (w + 4, h + 4, hw + 1.2),
            "summary": f"{v['port']} opening {w:g} × {h:g} mm for the {label}" + (", with a raised bezel." if v["bezel"] else ".")}


def hinge(v):
    W, k = v["width"], v["knuckle"]
    t, gap, radial = 2.0, 0.4, 0.35
    pin = round(k * 0.45, 2)
    leaf = max(10.0, 1.5 * k)
    seg = (W - 4 * gap) / 5
    cz = k / 2
    a, b = [box(W, leaf, t, y=-(k / 2 + 0.5) - leaf / 2)], [box(W, leaf, t, y=(k / 2 + 0.5) + leaf / 2)]
    for i in range(5):
        x0 = -W / 2 + i * (seg + gap)
        knuckle = cyl(k / 2, seg, x=x0, z=cz, direction="x")
        if i % 2 == 0:
            a += [knuckle, box(seg, k / 2 + 0.5, t, x=x0 + seg / 2, y=-(k / 2 + 0.5) / 2)]
        else:
            b += [knuckle, box(seg, k / 2 + 0.5, t, x=x0 + seg / 2, y=(k / 2 + 0.5) / 2)]
    a.append(cyl(pin / 2, W - 0.2, x=-W / 2 + 0.1, z=cz, direction="x"))
    b.append(cyl(pin / 2 + radial, W + 2, x=-W / 2 - 1, z=cz, direction="x", cut=True))
    return {"parts": [part("leaf-a", "Hinge leaf with pin", v["material"], a, size=(W, leaf + k, k)),
                      part("leaf-b", "Hinge leaf", v["material"], b, size=(W, leaf + k, k))],
            "positions": {"leaf-a": (0, 0, 0), "leaf-b": (0, 0, 0)}, "host": [], "host_wall": 0, "tests": [],
            "rules": [rule("Pin clearance", radial, ">= 0.3", radial >= 0.3, basis="Print-in-place, FDM."),
                      rule("Knuckle gap", gap, ">= 0.3", gap >= 0.3), rule("Pin diameter", pin, ">= 2", pin >= 2)],
            "envelope": (W, 2 * leaf + k + 1, k),
            "summary": f"Print-in-place pin hinge, {W:g} mm wide, {k:g} mm knuckles, 5 segments, {radial:g} mm pin clearance."}


def tube_clamp(v):
    D, material = v["diameter"], v["material"]
    t, L, g = max(3.0, D * 0.15), 14.0, 1.0
    ear = 9.0
    width = D + 2 * t + 2 * ear
    half = D / 2 + t - g / 2
    screw = 3.4 if D < 20 else 4.5
    nut = 5.5 if D < 20 else 7.0
    ex = D / 2 + t + ear / 2
    lower = [box(L, width, half), cyl(D / 2, L + 2, x=-L / 2 - 1, z=D / 2 + t, direction="x", cut=True),
             cyl(screw / 2, half + 2, y=-ex, z=-1, cut=True), cyl(screw / 2, half + 2, y=ex, z=-1, cut=True),
             prism(hexagon(nut + 0.3), 3.0, y=-ex, z=-1, cut=True), prism(hexagon(nut + 0.3), 3.0, y=ex, z=-1, cut=True)]
    upper = [box(L, width, half, z=half + g), cyl(D / 2, L + 2, x=-L / 2 - 1, z=D / 2 + t, direction="x", cut=True),
             cyl(screw / 2, half + 2, y=-ex, z=half + g - 1, cut=True), cyl(screw / 2, half + 2, y=ex, z=half + g - 1, cut=True)]
    return {"parts": [part("lower", "Clamp base", material, lower, size=(L, width, half)),
                      part("upper", "Clamp cap", material, upper, size=(L, width, half))],
            "positions": {"lower": (0, 0, 0), "upper": (0, 0, 0)}, "host": [], "host_wall": 0, "tests": [],
            "rules": [rule("Clamping gap", g, "0.5–1.5", True, basis="Halves close on the tube as screws tighten."),
                      rule("Wall under tube", t, ">= 3", t >= 3)],
            "envelope": (L, width, 2 * half + g),
            "summary": f"Two-piece clamp for a {D:g} mm tube, {'M3' if D < 20 else 'M4'} screws with captive nuts. {material}."}


NUTS = {"m2": (4.0, 1.6, 2.4), "m2.5": (5.0, 2.0, 2.9), "m3": (5.5, 2.4, 3.4), "m4": (7.0, 3.2, 4.5), "m5": (8.0, 4.0, 5.5),
        "m6": (10.0, 5.0, 6.6), "m8": (13.0, 6.5, 8.8)}  # ISO 4032 across flats, height; clearance hole.


def nut_trap(v):
    af, m, hole = NUTS[v["screw"]]
    if v["shape"] == "square":
        af, m = {"m3": (5.5, 1.8), "m4": (7.0, 2.2), "m5": (8.0, 2.7)}[v["screw"]]
    hw = round(m + 0.2 + 1.2, 2)
    z = hw - m - 0.2 if v["side"] == "inner" else -1
    pocket = (prism(hexagon(af + 0.3), m + 0.2 + 1, z=z, cut=True) if v["shape"] == "hex"
              else box(af + 0.3, af + 0.3, m + 0.2 + 1, z=z, cut=True))
    host = [pocket, cyl(hole / 2, hw + 2, z=-1, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Nut clearance", 0.3, ">= 0.2", True, basis="Across flats plus 0.3 mm for FDM."),
                      rule("Floor under nut", 1.2, f">= {MIN_WALL}", True)],
            "envelope": (af + 1, af + 1, hw),
            "summary": f"{v['shape'].title()} nut trap for {v['screw'].upper()}, opening on the {v['side']} face, "
                       f"{hole:g} mm screw clearance."}


def strain_relief(v):
    d, material = v["diameter"], v["material"]
    od = d + 3.0
    hw = 2.0
    sleeve = [cyl(od / 2, hw + 12, z=-10), cyl(od / 2 + 3, 1.5, z=-1.55),
              box(10, od + 2, 2.0, y=0, z=hw + 0.15), cyl(d / 2 + 0.15, hw + 16, z=-12, cut=True),
              box(4.2, 2.2, 3, x=0, y=od / 2 + 0.2, z=hw - 0.4, cut=True)]
    return {"parts": [part("sleeve", f"{d:g} mm strain relief", material, sleeve, size=(od + 6, od + 6, hw + 12))],
            "positions": {"sleeve": (0, 0, 0)}, "host": [cyl(od / 2 + 0.2, hw + 2, z=-1, cut=True)], "host_wall": hw,
            "tests": [], "rules": [rule("Cable clearance", 0.15, "0.1–0.3", True, basis="Slip fit; a zip tie clamps.")],
            "envelope": (od + 6, od + 6, hw + 12),
            "summary": f"Cable strain relief sleeve for a {d:g} mm cable, flanged outside, zip-tie anchor inside. {material}."}


def corner_bumper(v):
    S, t = v["size"], v["thickness"]
    features = [box(S + t, S + t, S + t, x=(S + t) / 2 - t, y=(S + t) / 2 - t, z=-t),
                box(S + 1, S + 1, S + 1, x=(S + 1) / 2, y=(S + 1) / 2, z=0, cut=True)]
    return {"parts": [part("bumper", f"{S:g} mm corner bumper", "TPU", features, size=(S + t, S + t, S + t))],
            "positions": {"bumper": (0, 0, 0)}, "host": [], "host_wall": 0, "tests": [],
            "rules": [rule("Shell", t, ">= 1.6", t >= 1.6, basis="TPU 95A prints reliably at this wall.")],
            "envelope": (S + t, S + t, S + t),
            "summary": f"TPU corner bumper for a box corner, {S:g} mm legs, {t:g} mm shell. Stretch-fit or glue."}


def zip_anchor(v):
    tie, length = v["tie"], v["length"]
    hw = 2.0
    tunnel_w, tunnel_h = tie + 0.6, 1.6 + 0.6
    block_h = tunnel_h + 2.4
    host = [box(length, tunnel_w + 4, block_h + 0.5, z=hw - 0.5),
            box(length + 2, tunnel_w, tunnel_h, z=hw + 1.0, cut=True)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Tunnel", tunnel_w, f"> {tie:g}", True, basis="Tie width plus 0.6 mm."),
                      rule("Bridge", block_h - tunnel_h - 1.0, f">= {MIN_WALL}", block_h - tunnel_h - 1.0 >= MIN_WALL)],
            "envelope": (length, tunnel_w + 4, block_h),
            "summary": f"Zip-tie anchor for {tie:g} mm ties, {length:g} mm long, molded into the floor or wall."}


FANS = {25: (20.0, 3.4), 30: (24.0, 3.4), 40: (32.0, 3.4), 50: (40.0, 3.4), 60: (50.0, 3.4), 80: (71.5, 4.4),
        92: (82.5, 4.4), 120: (105.0, 4.4), 140: (124.5, 4.4)}  # Hole spacing, screw clearance.


def fan_mount(v):
    size, style = v["fan"], v["style"]
    spacing, screw = FANS[size]
    hw = 2.0
    host = []
    if style == "filter":
        host.append(box(size + 0.6, size + 0.6, 1.0 + 1, z=-1, cut=True))
    host.append(cyl(size / 2 - 1.5, hw + 2, z=-1, cut=True))
    for x in (-spacing / 2, spacing / 2):
        for y in (-spacing / 2, spacing / 2):
            host.append(cyl(screw / 2, hw + 2, x=x, y=y, z=-1, cut=True))
    if style in {"guard", "filter"}:
        bar = max(2.0, size * 0.04)
        host += [box(size - 2, bar, hw, z=0.0), box(bar, size - 2, hw, z=0.0), cyl(size * 0.16, hw, z=0.0)]
    return {"parts": [], "positions": {}, "host": host, "host_wall": hw, "tests": [],
            "rules": [rule("Hole spacing", spacing, "standard", True, basis=f"{size} mm axial fan."),
                      rule("Guard", 1 if style != "open" else 0, "-", True, "", "Finger guard bars." if style != "open" else "")],
            "envelope": (size + 4, size + 4, hw),
            "summary": f"Mount for a {size} mm fan: {size - 3:g} mm opening, four {screw:g} mm holes on {spacing:g} mm"
                       + {"open": ".", "guard": ", with a finger guard.", "filter": ", finger guard and a 1 mm filter-mesh recess."}[style]}


KINDS = {
    "battery-door": (battery_door, "Battery door", ["battery", "cover", "door", "snap", "latch", "aa", "aaa", "18650", "compartment"]),
    "snap-hook": (snap_hook, "Snap-fit hook", ["snap", "clip", "latch", "cantilever", "lid", "toolless"]),
    "screw-boss": (screw_boss, "Screw boss", ["screw", "boss", "self-tapping", "mount", "fastener"]),
    "insert-boss": (insert_boss, "Heat-set insert boss", ["heat-set", "insert", "brass", "threaded", "boss"]),
    "pcb-standoffs": (pcb_standoffs, "PCB standoffs", ["pcb", "standoff", "raspberry", "pico", "board", "mount"]),
    "vent-grille": (vent_grille, "Vent grille", ["vent", "ventilation", "airflow", "slots", "grille", "cooling"]),
    "gland-boss": (gland_boss, "Cable gland boss", ["gland", "cable", "waterproof", "ip65", "sealed", "entry"]),
    "cable-clip": (cable_clip, "Cable clip", ["cable", "clip", "wire", "holder", "management"]),
    "foot-recess": (foot_recess, "Rubber foot recess", ["feet", "foot", "rubber", "bumper", "non-slip"]),
    "magnet-pocket": (magnet_pocket, "Magnet pocket", ["magnet", "magnetic", "neodymium", "closure", "pocket"]),
    "knob": (knob, "Knob", ["knob", "potentiometer", "encoder", "dial", "thumb screw", "handle"]),
    "drawer-pull": (drawer_pull, "Drawer pull", ["handle", "pull", "drawer", "cabinet", "grip"]),
    "wall-hook": (wall_hook, "Wall hook", ["hook", "hanger", "wall", "coat", "load"]),
    "keyhole": (keyhole, "Keyhole slot", ["keyhole", "wall mount", "hang", "screw", "mounting"]),
    "dovetail": (dovetail, "Dovetail slide", ["dovetail", "slide", "rail", "joint", "sliding"]),
    "light-pipe": (light_pipe, "Light pipe", ["led", "light pipe", "indicator", "status light"]),
    "button-cap": (button_cap, "Button cap", ["button", "switch", "tactile", "push", "plunger"]),
    "port-cutout": (port_cutout, "Port cutout", ["usb", "usb-c", "port", "connector", "hdmi", "rj45", "switch", "jack"]),
    "hinge": (hinge, "Pin hinge", ["hinge", "print-in-place", "lid", "door", "pivot"]),
    "tube-clamp": (tube_clamp, "Tube clamp", ["clamp", "tube", "pipe", "handlebar", "rod", "mount"]),
    "nut-trap": (nut_trap, "Nut trap", ["nut", "captive", "trap", "hex", "fastener"]),
    "strain-relief": (strain_relief, "Cable strain relief", ["strain relief", "cable", "grommet", "exit"]),
    "corner-bumper": (corner_bumper, "Corner bumper", ["corner", "bumper", "tpu", "protection", "drop"]),
    "zip-anchor": (zip_anchor, "Zip-tie anchor", ["zip tie", "cable tie", "anchor", "harness"]),
    "fan-mount": (fan_mount, "Fan mount", ["fan", "cooling", "airflow", "guard", "filter"]),
}


def variants():
    """Every catalog variant as (kind, values). 25 kinds × 20 variants."""
    rows = []
    packs = [("aa", 14.5, 50.5), ("aaa", 10.5, 44.5), ("18650", 18.6, 65.2)]
    battery = [(n, c) for c in packs[:2] for n in (1, 2, 3, 4)] + [(1, packs[2]), (2, packs[2])]
    rows += [("battery-door", {"cells": n, "cell": c[0], "diameter": c[1], "length": c[2], "material": m,
                               "slug": f"{n}x{c[0]}-{m.lower()}"}) for n, c in battery for m in ("PETG", "ABS")]
    hooks = [(L, t, y, w) for L in (8, 10, 12, 15, 18) for t in (1.2, 1.6, 2.0) for y in (0.6, 0.8, 1.0) for w in (6, 10)
             if 1.5 * t * y / (L - max(2.5, 2 * y + 1.2) / 2) ** 2 <= 0.0175]
    step = max(1, len(hooks) // 20)
    rows += [("snap-hook", {"length": L, "thickness": t, "undercut": y, "width": w,
                            "slug": f"l{L}-t{str(t).replace('.', 'p')}-u{str(y).replace('.', 'p')}-w{w}"})
             for L, t, y, w in hooks[::step][:20]]
    rows += [("screw-boss", {"screw": s, "height": h, "slug": f"{s.replace('.', 'p')}-h{h}"})
             for s in SELF_TAP for h in (5, 8, 12, 16, 20)]
    rows += [("insert-boss", {"screw": s, "height": h, "slug": f"{s.replace('.', 'p')}-h{h}"})
             for s in INSERTS for h in (6, 8, 10, 14)]
    rows += [("pcb-standoffs", {"pattern": p, "height": h, "slug": f"{p}-h{h}"}) for p in PCB_PATTERNS for h in (3, 5, 8, 12)]
    rows += [("vent-grille", {"slot": s, "length": L, "count": n,
                              "slug": f"s{str(s).replace('.', 'p')}-l{L}-n{n}"})
             for s in (1.5, 2.0, 3.0, 4.0) for L, n in ((15, 6), (25, 8), (40, 10), (60, 12), (25, 12))]
    rows += [("gland-boss", {"gland": g, "boss": b, "slug": f"{g}-{'boss' if b else 'hole'}"}) for g in GLANDS for b in (0, 4)]
    rows += [("cable-clip", {"diameter": d, "thickness": 1.0 if d <= 4 else 1.2, "material": "PETG",
                             "slug": f"d{d}-petg"}) for d in (3, 4, 5, 6, 8, 10, 12)]
    rows += [("cable-clip", {"diameter": d, "thickness": 1.2, "material": "ABS", "slug": f"d{d}-abs"})
             for d in (5, 6, 8, 10, 12)]
    rows += [("cable-clip", {"diameter": d, "thickness": 1.6, "material": "TPU", "slug": f"d{d}-tpu"})
             for d in (3, 4, 5, 6, 8, 10, 12, 16)]
    rows += [("foot-recess", {"diameter": d, "depth": p, "slug": f"d{str(d).replace('.', 'p')}-{str(p).replace('.', 'p')}"})
             for d in (8, 10, 12.7, 16, 20) for p in (0.8, 1.2, 1.6, 2.0)]
    rows += [("magnet-pocket", {"diameter": d, "height": h, "fit": f, "slug": f"{d}x{h}-{f}"})
             for d, h in MAGNETS for f in ("press", "glue")]
    rows += [("knob", {"diameter": D, "shaft": s, "material": "PLA", "slug": f"d{D}-{s}"})
             for D in (15, 20, 25, 30, 40) for s in ("d6", "m3", "m4", "m5")]
    rows += [("drawer-pull", {"pitch": p, "material": m, "slug": f"{p}-{m.lower()}"})
             for p in (64, 76, 96, 128, 160) for m in ("PLA", "PETG", "ABS", "PA12")]
    rows += [("wall-hook", {"load_kg": kg, "arm": a, "material": m, "slug": f"{kg}kg-a{a}-{m.lower()}"})
             for kg in (2, 5, 10, 15, 20) for a in (25, 40) for m in ("PETG", "PA12")]
    rows += [("keyhole", {"head": h, "wall": w, "slug": f"h{h}-w{w}"}) for h in (6, 7, 8, 9, 10) for w in (3, 4, 5, 6)]
    rows += [("dovetail", {"width": w, "length": L, "material": "PETG", "slug": f"w{w}-l{L}"})
             for w in (6, 8, 10, 12, 16) for L in (30, 50, 80, 120)]
    rows += [("light-pipe", {"led": d, "wall": w, "proud": p,
                             "slug": f"{d}mm-w{str(w).replace('.', 'p')}-p{str(p).replace('.', 'p')}"})
             for d in (3, 5) for w in (1.6, 2.0, 2.5, 3.0, 4.0) for p in (0.5, 1.5)]
    rows += [("button-cap", {"diameter": D, "wall": w, "slug": f"d{D}-w{str(w).replace('.', 'p')}"})
             for D in (6, 8, 10, 12, 14) for w in (1.6, 2.0, 2.5, 3.0)]
    rows += [("port-cutout", {"port": p, "bezel": b, "slug": f"{p}{'-bezel' if b else ''}"}) for p in PORTS for b in (False, True)]
    rows += [("hinge", {"width": W, "knuckle": k, "material": "PETG", "slug": f"w{W}-k{k}"})
             for W in (20, 30, 40, 50, 60) for k in (5, 6, 8, 10)]
    rows += [("tube-clamp", {"diameter": D, "material": m, "slug": f"d{str(D).replace('.', 'p')}-{m.lower()}"})
             for D in (8, 10, 12, 16, 20, 22.2, 25.4, 28, 31.8, 35) for m in ("PETG", "PA12")]
    rows += [("nut-trap", {"screw": s, "shape": "hex", "side": side, "slug": f"{s.replace('.', 'p')}-hex-{side}"})
             for s in NUTS for side in ("inner", "outer")]
    rows += [("nut-trap", {"screw": s, "shape": "square", "side": side, "slug": f"{s}-square-{side}"})
             for s in ("m3", "m4", "m5") for side in ("inner", "outer")]
    rows += [("strain-relief", {"diameter": d, "material": m, "slug": f"d{str(d).replace('.', 'p')}-{m.lower()}"})
             for d in (2.5, 3, 4, 5, 6, 7, 8, 10, 12, 14) for m in ("TPU", "PETG")]
    rows += [("corner-bumper", {"size": S, "thickness": t, "slug": f"s{S}-t{str(t).replace('.', 'p')}"})
             for S in (15, 20, 25, 30, 40) for t in (1.6, 2.0, 2.5, 3.0)]
    rows += [("zip-anchor", {"tie": tie, "length": L, "slug": f"t{str(tie).replace('.', 'p')}-l{L}"})
             for tie in (2.5, 3.6, 4.8, 7.6) for L in (6, 8, 10, 12, 15)]
    rows += [("fan-mount", {"fan": f, "style": s, "slug": f"{f}-{s}"}) for f in FANS for s in ("open", "guard")]
    rows += [("fan-mount", {"fan": f, "style": "filter", "slug": f"{f}-filter"}) for f in (80, 120)]
    return rows


@cache
def catalog():
    """{module id: entry}. Entries hold the generator output summary, never executable content."""
    entries = {}
    for kind, values in variants():
        make, title, keywords = KINDS[kind]
        built = make(values)
        key = f"{kind}-{values['slug']}"
        entries[key] = {"id": key, "kind": kind, "title": f"{title} · {values['slug'].replace('-', ' ')}",
                        "summary": built["summary"], "keywords": keywords, "values": values,
                        "host_wall": built["host_wall"], "envelope": [round(x, 2) for x in built["envelope"]],
                        "parts": [p.name for p in built["parts"]], "host_features": len(built["host"]),
                        "rules": built["rules"],
                        "tests": [{k: row[k] for k in ("id", "kind", "title")} for row in built["tests"]]}
    return entries


def build(module_id):
    entry = catalog().get(module_id)
    if not entry:
        raise ValueError(f"Module '{module_id}' is not in the module library.")
    return KINDS[entry["kind"]][0](entry["values"])


# Placement --------------------------------------------------------------------------------------------------------

def rotation_matrix(rotation):
    return np.round(euler_matrix(*np.radians(rotation), axes="sxyz")[:3, :3], 9)


def quarter_turns(matrix):
    return np.allclose(matrix, np.round(matrix), atol=1e-6)


AXES = {"x": np.array([1.0, 0, 0]), "y": np.array([0, 1.0, 0]), "z": np.array([0, 0, 1.0])}
BUILD = {"z": np.eye(3), "x": rotation_matrix((0, 90, 0)), "y": rotation_matrix((-90, 0, 0))}


def axis_name(vector):
    index = int(np.argmax(np.abs(vector)))
    return "xyz"[index], float(np.sign(vector[index]))


def transform_feature(feature, matrix, offset):
    """The feature placed by a quarter-turn rotation and an offset, expressed with the same operations."""
    offset = np.asarray(offset, dtype=float)
    at = matrix @ np.asarray(feature.at) + offset
    op = feature.operation
    if op in {"fillet", "chamfer", "shell"}:
        raise ValueError("Edge features cannot be placed by a module.")
    if op in {"box", "cutout"}:
        w, d, h = feature.dimensions
        corners = np.array([[x, y, z] for x in (-w / 2, w / 2) for y in (-d / 2, d / 2) for z in (0, h)])
        built = (BUILD[feature.direction] @ corners.T).T + np.asarray(feature.at)
        world = (matrix @ built.T).T + offset
        low, high = world.min(axis=0), world.max(axis=0)
        size = high - low
        return feature.model_copy(update={"dimensions": tuple(round(float(v), 4) for v in size), "direction": "z",
                                          "at": (round(float((low[0] + high[0]) / 2), 4),
                                                 round(float((low[1] + high[1]) / 2), 4), round(float(low[2]), 4))})
    if op == "sphere":
        return feature.model_copy(update={"at": tuple(round(float(v), 4) for v in at)})
    direction = matrix @ BUILD[feature.direction] @ AXES["z"]
    name, sign = axis_name(direction)
    length = feature.amount if op == "extrude" else feature.dimensions[2]
    update = {"direction": name}
    if op in {"cylinder", "hole", "boss", "pattern", "revolve", "cone"}:
        if sign < 0:
            if op == "cone" or (op == "revolve" and feature.angle < 360):
                raise ValueError("This feature cannot be flipped by a module placement.")
            at = at + direction * length
        if op == "pattern":
            copy = matrix @ AXES[feature.axis]
            copy_name, copy_sign = axis_name(copy)
            if copy_name == "z":
                raise ValueError("A patterned feature cannot repeat along Z.")
            update["axis"] = copy_name
            if copy_sign < 0:
                at = at - AXES[copy_name] * feature.pitch * (feature.copies - 1)
    elif op == "extrude":
        # The sketch plane turns with the part. A build axis that ends up reversed starts from the far end, and
        # its sketch is mirrored, which is still a valid closed profile.
        local = BUILD[name].T @ matrix @ BUILD[feature.direction]
        if sign < 0:
            at = at + direction * length
        planar = local[:2, :2]
        update["profile"] = [tuple(round(float(v), 4) for v in planar @ np.array(point)) for point in feature.profile]
    update["at"] = tuple(round(float(v), 4) for v in at)
    return feature.model_copy(update=update)


def compose_rotation(matrix, rotation):
    combined = matrix @ rotation_matrix(rotation)
    full = np.eye(4)
    full[:3, :3] = combined
    return tuple(round(float(np.degrees(v)), 6) + 0.0 for v in euler_from_matrix(full, axes="sxyz"))


def instance_prefix(spec, kind):
    short = "".join(word[0] for word in kind.split("-"))[:3]
    taken = {part.id for part in spec.graph.components}
    used = {use.instance for use in spec.module_uses}
    for index in range(1, 100):
        prefix = f"{short}{index}"
        if not any(key.startswith(prefix + "-") for key in taken) and prefix not in used:
            return prefix
    raise ValueError("Too many modules of this kind on one design.")


def place(spec, module_id, host_id=None, position=(0, 0, 0), rotation=(0, 0, 0), instance=None):
    """Add a module to a copy of the design. Returns (design, instance). The caller revalidates the graph."""
    from .schema import ModuleUse
    built = build(module_id)
    entry = catalog()[module_id]
    matrix = rotation_matrix(rotation)
    product = spec.model_copy(deep=True)
    parts = product.graph.components
    host = next((part for part in parts if part.id == host_id), None) if host_id else None
    if built["host"]:
        if not host:
            raise ValueError(f"{entry['title']} cuts or adds to a host part. Choose the host component_id.")
        if host.shape in {"import", "device_case", "device", "hardware"}:
            raise ValueError("Modules attach to modeled printed parts, not imported meshes, fitted cases or hardware.")
        if not quarter_turns(matrix):
            raise ValueError("A module that changes its host is placed in 90 degree steps.")
        wall = next((p.value for p in product.parameters if p.key == "wall"), None)
        if wall is not None and host.shape in {"base", "lid", "tray"} and wall + 1e-6 < built["host_wall"]:
            raise ValueError(f"{entry['title']} needs a host wall of at least {built['host_wall']:g} mm; "
                             f"this design's wall is {wall:g} mm.")
        if len(host.features) + len(built["host"]) > 24:
            raise ValueError(f"{host.name} cannot take {len(built['host'])} more features (24 at most).")
        # Host features are in the host's own frame: undo the host's placement.
        host_matrix = rotation_matrix(host.rotation)
        local = host_matrix.T @ matrix
        if not quarter_turns(host_matrix):
            raise ValueError("The host part must be rotated in 90 degree steps to take a module.")
        from .geometry import placement
        origin = host_matrix.T @ (np.asarray(position, dtype=float) - np.asarray(placement(product, host)))
        host.features.extend(transform_feature(feature, local, origin) for feature in built["host"])
    prefix = instance or instance_prefix(product, entry["kind"])
    if len(parts) + len(built["parts"]) > 32:
        raise ValueError("A design holds at most 32 components.")
    for item in built["parts"]:
        local = np.asarray(built["positions"].get(item.id, (0, 0, 0)), dtype=float)
        world = matrix @ local + np.asarray(position, dtype=float)
        parts.append(item.model_copy(update={
            "id": f"{prefix}-{item.id}", "name": item.name,
            "position": tuple(round(float(v), 4) for v in world),
            "rotation": compose_rotation(matrix, item.rotation), "dependencies": [host.id] if host else []}))
    product.module_uses.append(ModuleUse(module_id=module_id, instance=prefix, host_id=host.id if host else None,
                                         position=tuple(position), rotation=tuple(rotation)))
    return product, prefix


def module_tests(spec):
    """Verification tests owed by the modules placed in a design, rebuilt from the catalog every time."""
    from .engineering_types import VerificationTest
    rows = []
    ids = {part.id for part in spec.graph.components}
    for use in spec.module_uses:
        if use.module_id not in catalog():
            continue
        for row in build(use.module_id)["tests"]:
            component = use.host_id if row["component"] == "host" else f"{use.instance}-{row['component']}"
            if component not in ids:
                continue
            values = {k: v for k, v in row.items() if k not in {"id", "title", "component"}}
            rows.append(VerificationTest(id=f"{use.instance}-{row['id']}"[:48], title=row["title"][:160],
                                         origin="default", component_id=component,
                                         rationale=f"Module {use.module_id}."[:300], **values))
    return rows


@cache
def evidence():
    """Verification evidence written by craftors.library_seed, keyed by module ID."""
    import json
    from pathlib import Path
    path = Path(__file__).parent / "module_evidence.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key: row for key, row in data.get("results", {}).items()} | {"_engine": data.get("engine")}


def summary(entry):
    """A compact, model- and UI-facing module record with its verification evidence."""
    proof = evidence().get(entry["id"]) or {}
    return {"id": entry["id"], "kind": entry["kind"], "title": entry["title"], "summary": entry["summary"],
            "host_wall_min_mm": entry["host_wall"], "envelope_mm": entry["envelope"], "parts": entry["parts"],
            "cuts_host": entry["host_features"] > 0, "rules": entry["rules"], "tests": entry["tests"],
            "verified": bool(proof.get("ok")), "evidence": {k: proof.get(k) for k in (
                "mass_g", "tests", "physical_tests_required", "intersection_checks") if k in proof}}


@cache
def _index():
    from collections import Counter
    from .library import tokens
    rows = []
    for entry in catalog().values():
        text = " ".join([entry["title"], entry["title"], entry["kind"].replace("-", " "), entry["summary"],
                         " ".join(entry["keywords"]) * 2, " ".join(str(v) for v in entry["values"].values())])
        terms = Counter(tokens(text))
        rows.append((entry["id"], terms, sum(terms.values())))
    return rows


def search(query, limit=8, kind=None):
    """BM25 over the module catalog. Small and static, so it is scored in memory."""
    from collections import Counter
    from .library import K1, B, tokens
    import re
    words = tokens(re.sub(r"(\d)(mm|kg|x)\b", r"\1 \2", (query or "").casefold()))
    rows = [row for row in _index() if not kind or catalog()[row[0]]["kind"] == kind]
    if not rows:
        return []
    if not words:
        return [summary(catalog()[row[0]]) for row in rows[:limit]]
    count = len(rows)
    average = sum(row[2] for row in rows) / count
    frequency = Counter(term for row in rows for term in set(row[1]) & set(words))
    scored = []
    for key, terms, length in rows:
        score = 0.0
        for term in words:
            tf = terms.get(term, 0)
            if tf:
                idf = math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / average))
        if score > 0:
            scored.append((score, key))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [summary(catalog()[key]) | {"score": round(score, 3)} for score, key in scored[:limit]]
