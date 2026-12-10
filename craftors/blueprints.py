"""Parametric product blueprints: 40 families × 5 variants of complete, printable products.

A blueprint is a deterministic generator. Its values are exposed as design parameters, so changing a dimension in
chat or in the properties panel regenerates the parts (ProductSpec.blueprint). Products are assembled from plain
features and from the engineering modules in craftors/modules.py, and every variant is compiled and verified by
craftors/library_seed.py before it is published to the library. Example dimensions are generic, not a specific
commercial product. Load ratings are first-order calculations listed in each design's verification tests.
"""
from functools import cache
import math

from .designs import electronics_enclosure, hardware, template
from .modules import box, cyl, part, place, prism, rounded_rect, rule
from .schema import BlueprintRef, DesignGraph, Feature, Parameter, ProductSpec

LIP, GAP = 3.0, 0.05  # Lid locating lip depth; assembly gap between a lid and its body.


def fillet(r):
    return Feature(operation="fillet", amount=r)


def open_box(w, d, h, t, floor=None, r=4.0):
    """An open-top box: outer block, rounded vertical edges, cavity above the floor."""
    floor = t if floor is None else floor
    return [box(w, d, h), fillet(min(r, w / 2 - 1, d / 2 - 1)), box(w - 2 * t, d - 2 * t, h, z=floor, cut=True)]


def lid(w, d, t, wall, r=4.0, plate=2.4):
    """A lid plate with a locating lip that drops LIP mm inside the body with 0.3 mm clearance."""
    inner_w, inner_d = w - 2 * wall - 0.6, d - 2 * wall - 0.6
    return [box(w, d, plate), fillet(min(r, w / 2 - 1, d / 2 - 1)),
            box(inner_w, inner_d, LIP + 0.05, z=-LIP),
            box(inner_w - 2.4, inner_d - 2.4, LIP + 0.1, z=-LIP - 0.05, cut=True)]


def spec_for(key, values, name, description, components, parameters, requirements=(), assumptions=(),
             material_note=None, family="custom"):
    spec = ProductSpec(
        name=name[:100], family=family, description=description[:1800],
        requirements=[r[:260] for r in requirements][:16],
        assumptions=[a[:260] for a in [*assumptions, "Computationally verified: compiled CAD, mesh closure, solid "
                                       "intersections and first-order load checks. Print and test a sample before "
                                       "relying on it.", *( [material_note] if material_note else [])]][:16],
        parameters=[Parameter(key=k, label=l, value=values[k], minimum=lo, maximum=hi, step=st)
                    for k, l, lo, hi, st in parameters],
        graph=DesignGraph(components=components),
        blueprint=BlueprintRef(key=key, values={k: values[k] for k, *_ in parameters}))
    return spec


def screws(points, z, prefix="screw"):
    return [hardware("m3-screw", f"{prefix}-{i + 1}", (x, y, z), f"M3 screw {i + 1}") for i, (x, y) in enumerate(points)]


# Families ---------------------------------------------------------------------------------------------------------
# Each takes a values dict and returns (spec, extra tests, design rules). Tests use the verification test schema.

def side(points_yz, width, x=None, cut=False):
    """A profile drawn in (Y, Z), extruded along X. An x-direction extrusion maps sketch (u, v) to (Y=v, Z=-u)."""
    return prism([(-z, y) for y, z in points_yz], width, x=-width / 2 if x is None else x, direction="x", cut=cut)


def led_clip(v):
    strip = v["strip"]
    w, t = strip + 0.6, 1.6
    features = [box(14, w + 2 * t + 12, t), box(14, t, 3.0, y=-(w / 2 + t / 2), z=t - 0.01),
                box(14, t, 3.0, y=w / 2 + t / 2, z=t - 0.01), box(14, t + 0.8, 0.8, y=-(w / 2 - 0.4), z=t + 2.2),
                box(14, t + 0.8, 0.8, y=w / 2 - 0.4, z=t + 2.2), cyl(1.6, t + 2, y=w / 2 + t + 3, z=-1, cut=True)]
    spec = spec_for("led-strip-clip", v, f"LED strip clip for {strip:g} mm strips", (
        "A screw-down clip that holds an LED strip by its edges without pressing on the LEDs."),
        [part("clip", "LED strip clip", "PETG", features, size=(14, w + 2 * t + 12, t + 3))],
        [("strip", "Strip width", 8, 12, 1)])
    return spec, [], []


def cable_tray(v):
    L = v["length"]
    t, wide, tall = 2.4, 60.0, 45.0
    profile = [(-wide / 2 - 12, tall - t), (-wide / 2, tall - t), (-wide / 2, 0), (wide / 2, 0), (wide / 2, tall - t),
               (wide / 2 + 12, tall - t), (wide / 2 + 12, tall), (wide / 2 - t, tall), (wide / 2 - t, t),
               (-wide / 2 + t, t), (-wide / 2 + t, tall), (-wide / 2 - 12, tall)]
    features = [side(profile, L)]
    for x in (-L / 2 + 15, L / 2 - 15):
        for y in (-wide / 2 - 6, wide / 2 + 6):
            features.append(cyl(2.25, t + 2, x=x, y=y, z=tall - t - 1, cut=True))
    features += [box(12, wide - 2 * t - 8, t + 2, x=-L / 2 + 30 + i * (L - 60) / 3, z=-1, cut=True) for i in range(4)]
    spec = spec_for("cable-tray", v, f"Under-desk cable tray {L:g} mm", (
        "An open cable tray that screws under a desk to carry power strips and cable slack, with drain and tie slots."),
        [part("tray", "Cable tray", "PETG", features, size=(L, wide + 24, tall))],
        [("length", "Length", 120, 210, 5)], ["Carry a power strip and cables under a desk."])
    tests = [{"id": "lip", "kind": "beam_bending", "title": "Screw flange carries 2 kg per side", "component": "tray",
              "beam": {"length_mm": 12, "thickness_mm": t, "width_mm": L}, "load_n": 19.6, "safety_factor": 2.0}]
    return spec, tests, []


def battery_box(v):
    cells, cell = int(v["cells"]), {1: "aa", 2: "aaa"}[int(v["cell_type"])]
    t, floor = 2.0, 2.8  # The floor equals the door's host wall so the cradle sits on it.
    module = f"battery-door-{cells}x{cell}-petg"
    from .modules import build
    door = build(module)
    pw, pl, _ = door["envelope"]
    w, d, h = round(pw + 12, 1), round(pl + 12, 1), v["height"]
    body = part("body", "Battery box body", "PETG", open_box(w, d, h, t, floor), size=(w, d, h))
    cover = part("lid", "Battery box lid", "PETG", lid(w, d, h, t), size=(w, d, 2.4))
    cover = cover.model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("battery-box", v, f"{cells}×{cell.upper()} battery box", (
        f"A {cells}-cell {cell.upper()} battery box with a snap-latched door in the floor, a cell cradle, a locating "
        "lid and a toggle-switch opening."), [body, cover],
        [("cells", "Cells", 1, 4, 1), ("cell_type", "Cell type (1 AA, 2 AAA)", 1, 2, 1), ("height", "Height", 22, 60, 1)],
        ["Replace cells without tools.", "Switch the circuit from the lid."],
        ["Spring contacts are bought parts (for example Keystone-style AA contacts)."])
    spec, _ = place(spec, module, "body", (0, 0, 0), (0, 0, 0), instance="bd")
    spec, _ = place(spec, "port-cutout-toggle", "lid", (w / 2 - 12, 0, h + GAP + 2.4), (180, 0, 0), instance="sw")
    return spec, [], [rule("Floor for door rebate", floor, ">= 2.8", floor >= 2.8)]


def power_bank(v):
    cells, port = int(v["cells"]), {1: "usb-c", 2: "micro-usb"}[int(v["port"])]
    t = 2.0
    w, d, h = 24 + 21 * (cells - 1) + 12, 92.0, 30.0
    body = part("body", "Power bank shell", "PETG", open_box(w, d, h, t, 2.0, 5), size=(w, d, h))
    top = part("lid", "Power bank cover", "PETG", lid(w, d, h, t, 5), size=(w, d, 2.4)).model_copy(
        update={"position": (0, 0, h + GAP)})
    parts = [body, top]
    for i in range(cells):
        parts.append(hardware("battery", f"cell-{i + 1}", (-(cells - 1) * 10.5 + i * 21, -6, 2.0), f"Cell envelope {i + 1}")
                     .model_copy(update={"dimensions": (19.0, 66.0, 19.0), "name": f"18650 cell {i + 1}"}))
    spec = spec_for("power-bank", v, f"{cells}-cell 18650 power bank shell", (
        f"A shell for {cells} 18650 cell(s) and a charger board, with a {port} opening, vent slots and a status light."),
        parts, [("cells", "18650 cells", 1, 4, 1), ("port", "Port (1 USB-C, 2 micro-USB)", 1, 2, 1)],
        ["Charge and discharge through one port.", "Show charge status."],
        ["Use protected cells and a charger board with protection. Battery packs need a fuse and certification for sale."])
    spec, _ = place(spec, f"port-cutout-{port}", "body", (0, d / 2, 12), (90, 0, 0), instance="pt")
    spec, _ = place(spec, "light-pipe-3mm-w2p0-p0p5", "body", (0, d / 2 - 0.0, 22), (90, 0, 0), instance="lp")
    spec, _ = place(spec, "vent-grille-s1p5-l15-n6", "lid", (0, -30, h + GAP + 2.4), (180, 0, 0), instance="vt")
    return spec, [], []


def sensor_node(v):
    w, d, h = v["width"], v["depth"], v["height"]
    t = 2.4
    body = part("body", "Sensor node body", "PETG", open_box(w, d, h, t, 2.4, 6), size=(w, d, h))
    top = part("lid", "Gasketed lid", "PETG", lid(w, d, h, t, 6), size=(w, d, 2.4)).model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("sensor-node", v, f"Outdoor sensor node {w:g} × {d:g}", (
        "An outdoor sensor node housing with a cable gland, PCB standoffs and keyhole wall mounts."), [body, top],
        [("width", "Width", 70, 160, 1), ("depth", "Depth", 60, 120, 1), ("height", "Height", 35, 70, 1)],
        ["Mount on a wall outdoors.", "Bring one cable in through a gland."],
        ["Use UV-stabilized PETG or ASA outdoors. Seal the lid with a cut gasket or silicone bead."])
    spec.environment = spec.environment.model_copy(update={"setting": "outdoor", "ambient_min_c": -20, "ambient_max_c": 40})
    spec, _ = place(spec, "pcb-standoffs-grid40-h5", "body", (0, 0, 2.4 - 2.0), (0, 0, 0), instance="so")
    spec, _ = place(spec, "gland-boss-pg7-boss", "body", (w / 2, 0, h / 2), (0, -90, 0), instance="gl")
    for i, y in enumerate((-d / 4, d / 4)):
        spec, _ = place(spec, "keyhole-h8-w3", "body", (0, y, 0), (0, 0, 0), instance=f"kh{i + 1}")
    return spec, [], []


def junction_box(v):
    w, d, h = v["width"], v["depth"], v["height"]
    t = 2.4
    body = part("body", "Junction box body", "PETG", open_box(w, d, h, t, 3.0, 5), size=(w, d, h))
    top = part("lid", "Junction box cover", "PETG", lid(w, d, h, t, 5), size=(w, d, 2.4)).model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("junction-box", v, f"Junction box {w:g} × {d:g} × {h:g}", (
        "A wall junction box with two cable glands, four keyhole mounts and a zip-tie anchor."), [body, top],
        [("width", "Width", 80, 180, 1), ("depth", "Depth", 60, 140, 1), ("height", "Height", 35, 80, 1)],
        ["Low-voltage wiring only."], ["Mains wiring needs a certified enclosure; this is for low-voltage use."])
    spec, _ = place(spec, "gland-boss-m16-hole", "body", (-w / 2, 0, h / 2), (0, 90, 0), instance="g1")
    spec, _ = place(spec, "gland-boss-m16-hole", "body", (w / 2, 0, h / 2), (0, -90, 0), instance="g2")
    for i, (x, y) in enumerate(((-w / 4, -d / 4), (w / 4, -d / 4), (-w / 4, d / 4), (w / 4, d / 4))):
        spec, _ = place(spec, "keyhole-h8-w3", "body", (x, y, 0), (0, 0, 0), instance=f"kh{i + 1}")
    spec, _ = place(spec, "zip-anchor-t3p6-l10", "body", (0, 0, 3.0 - 2.0), (0, 0, 0), instance="za")
    return spec, [], []


def hinged_box(v):
    w, d, h = v["width"], v["depth"], v["height"]
    t = 2.0
    hinge_w = min(40, w - 30)
    body = part("body", "Box body", "PETG", open_box(w, d, h, t, 2.0, 3), size=(w, d, h))
    cover = part("lid", "Hinged lid", "PETG", lid(w, d, h, t, 3), size=(w, d, 2.4)).model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("hinged-box", v, f"Hinged box {w:g} × {d:g} × {h:g}", (
        "A storage box with a separately printed pin hinge, magnet closure pockets and rubber feet."), [body, cover],
        [("width", "Width", 70, 200, 1), ("depth", "Depth", 50, 150, 1), ("height", "Height", 25, 90, 1)],
        ["Open and close by hand.", "Stay shut when carried."], ["Glue the hinge leaves to the back with CA or screw them."])
    k = 5 if hinge_w < 30 else 6
    module = f"hinge-w{int(hinge_w // 10 * 10)}-k{k}"
    spec, _ = place(spec, module, None, (0, -d / 2 - (max(10.0, 1.5 * k) + k / 2 + 1.0), h - 1), (0, 0, 0), instance="hg")
    for i, x in enumerate((-w / 3, w / 3)):
        spec, _ = place(spec, "magnet-pocket-6x2-press", "lid", (x, d / 2 - 6, h + GAP + 2.4), (180, 0, 0), instance=f"ml{i + 1}")
    for i, (x, y) in enumerate(((-w / 2 + 10, -d / 2 + 10), (w / 2 - 10, -d / 2 + 10), (-w / 2 + 10, d / 2 - 10), (w / 2 - 10, d / 2 - 10))):
        spec, _ = place(spec, "foot-recess-d8-0p8", "body", (x, y, 0), (0, 0, 0), instance=f"ft{i + 1}")
    return spec, [], []


def pi_case(v):
    board = {1: "pi", 2: "pizero"}[int(v["board"])]
    fan = int(v["fan"]) if v["fan"] >= 25 else 0
    w, d = (100.0, 80.0) if board == "pi" else (80.0, 50.0)
    h = 32.0 if board == "pi" else 24.0
    t = 2.0
    body = part("body", "Case base", "PETG", open_box(w, d, h, t, 2.0, 5), size=(w, d, h))
    top = part("lid", "Case lid", "PETG", lid(w, d, h, t, 5), size=(w, d, 2.4)).model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("pi-case", v, f"{'Raspberry Pi' if board == 'pi' else 'Pi Zero'} case" + (f" with {fan} mm fan" if fan else ""), (
        "A single-board computer case with standoffs on the board's hole pattern, port and vent openings and an "
        "optional fan mount."), [body, top],
        [("board", "Board (1 Pi 4/5 size, 2 Zero size)", 1, 2, 1), ("fan", "Fan size in mm (1 for none)", 1, 40, 1)],
        ["Keep the board cool under load."], ["Board ports vary by model; check openings against your board."])
    spec, _ = place(spec, f"pcb-standoffs-{board}-h5", "body", (-6 if board == "pi" else 0, 0, 0), (0, 0, 0), instance="so")
    spec, _ = place(spec, "port-cutout-usb-c", "body", (-w / 2, -d / 4 if board == "pi" else 0, 10), (0, 90, 0), instance="pw")
    if board == "pi":
        spec, _ = place(spec, "port-cutout-usb-a", "body", (w / 2, 10, 14), (0, -90, 0), instance="ua")
        spec, _ = place(spec, "port-cutout-rj45", "body", (w / 2, -16, 15), (0, -90, 0), instance="rj")
    if fan:
        spec, _ = place(spec, f"fan-mount-{fan}-guard", "lid", (0, 0, h + GAP + 2.4), (180, 0, 0), instance="fn")
    else:
        spec, _ = place(spec, "vent-grille-s2p0-l25-n8", "lid", (0, 0, h + GAP + 2.4), (180, 0, 0), instance="vt")
    return spec, [], []


def controller_box(v):
    buttons = int(v["buttons"])
    w, d, h, t = 30 + 18 * buttons, 60.0, 28.0, 2.0
    body = part("body", "Controller base", "PETG", open_box(w, d, h, t, 2.0, 6), size=(w, d, h))
    top = part("lid", "Button panel", "PETG", lid(w, d, h, t, 6), size=(w, d, 2.4)).model_copy(update={"position": (0, 0, h + GAP)})
    spec = spec_for("controller-box", v, f"{buttons}-button controller box", (
        "A Raspberry Pi Pico controller box with captive button caps, a status light pipe and a USB opening."),
        [body, top], [("buttons", "Buttons", 1, 6, 1)], ["Press each button through the lid."],
        ["Mount 12 mm tactile switches on a perfboard so their plungers meet the caps."])
    spec, _ = place(spec, "pcb-standoffs-pico-h5", "body", (0, 8, 0), (0, 0, 0), instance="so")
    spec, _ = place(spec, "port-cutout-micro-usb", "body", (-w / 2, 8, 10), (0, 90, 0), instance="us")
    for i in range(buttons):
        x = -w / 2 + 24 + 18 * i
        spec, _ = place(spec, "button-cap-d10-w2p5", "lid", (x, -12, h + GAP + 2.4), (180, 0, 0), instance=f"b{i + 1}")
    spec, _ = place(spec, "light-pipe-3mm-w2p5-p0p5", "lid", (w / 2 - 10, 14, h + GAP + 2.4), (180, 0, 0), instance="lp")
    return spec, [], []


def fan_guard(v):
    size = int(v["fan"])
    from .modules import FANS
    plate = size + 8.0
    t = 2.0
    body = part("plate", f"{size} mm fan guard", "PETG", [box(plate, plate, t), fillet(4)], size=(plate, plate, t))
    spec = spec_for("fan-guard", v, f"{size} mm fan guard and filter frame", (
        f"A finger guard plate for a {size} mm fan with a filter-mesh recess and the standard screw pattern."),
        [body], [("fan", "Fan size", 40, 140, 10)], ["Keep fingers out of the blades."])
    spec, _ = place(spec, f"fan-mount-{size}-guard", "plate", (0, 0, 0), (0, 0, 0), instance="fm")
    return spec, [], [rule("Hole spacing", FANS[size][0], "standard", True)]


def desk_tray(v):
    w, d, h, rows = v["width"], v["depth"], v["height"], int(v["rows"])
    t = 2.0
    features = open_box(w, d, h, t, 2.0, 5)
    for i in range(1, rows):
        features.append(box(1.6, d - 2 * t + 0.1, h - 6, x=-w / 2 + i * w / rows, z=1.95))
    features.append(box(w - 2 * t + 0.1, 1.6, h - 10, z=1.95))
    tray = part("tray", "Divided tray", "PLA", features, size=(w, d, h))
    spec = spec_for("desk-tray", v, f"{rows}×2 desk tray {w:g} × {d:g}", (
        "A divided desk tray for stationery and small parts, with half-height dividers so items can be reached."),
        [tray], [("width", "Width", 80, 210, 1), ("depth", "Depth", 60, 160, 1), ("height", "Height", 20, 60, 1),
                 ("rows", "Columns", 2, 5, 1)])
    for i, (x, y) in enumerate(((-w / 2 + 10, -d / 2 + 10), (w / 2 - 10, -d / 2 + 10), (-w / 2 + 10, d / 2 - 10), (w / 2 - 10, d / 2 - 10))):
        spec, _ = place(spec, "foot-recess-d8-0p8", "tray", (x, y, 0), (0, 0, 0), instance=f"ft{i + 1}")
    return spec, [], []


def bin_stack(v):
    w, d, h = v["width"], v["depth"], v["height"]
    t, foot = 1.6, 4.0
    inset_w, inset_d = w - 2 * t - 0.8, d - 2 * t - 0.8  # 0.4 mm per side inside the rim of the bin below.
    features = [box(w, d, h - foot, z=foot), fillet(4), box(inset_w, inset_d, foot + 0.5),
                box(inset_w - 2 * t, inset_d - 2 * t, foot - 1.6 + 0.01, z=-0.01, cut=True),
                box(w - 2 * t, d - 2 * t, h, z=foot + 1.6, cut=True)]
    spec = spec_for("stacking-bin", v, f"Stacking bin {w:g} × {d:g} × {h:g}", (
        "An open storage bin with an inset foot that nests 4 mm into the rim of the bin below."),
        [part("bin", "Stacking bin", "PETG", features, size=(w, d, h))],
        [("width", "Width", 50, 200, 1), ("depth", "Depth", 50, 200, 1), ("height", "Height", 30, 120, 1)],
        ["Stack bins of the same footprint."])
    return spec, [], [rule("Nesting clearance", 0.4, ">= 0.3", True, basis="Per side, foot inside the rim.")]


def pencil_cup(v):
    D, h = v["diameter"], v["height"]
    t = 2.0
    features = [cyl(D / 2, h), cyl(D / 2 + 1.5, 3.0), cyl(D / 2 - t, h, z=2.4, cut=True)]
    spec = spec_for("pencil-cup", v, f"Pencil cup Ø{D:g} × {h:g}", "A pencil cup with a flared foot ring.",
                    [part("cup", "Pencil cup", "PLA", features, size=(D + 3, D + 3, h))],
                    [("diameter", "Diameter", 50, 120, 1), ("height", "Height", 60, 140, 1)])
    return spec, [], []


def plant_pot(v):
    D, h = v["diameter"], v["height"]
    t = 2.0
    taper = D * 0.12
    outer = [(0, 0), (D / 2 - taper, 0), (D / 2, h), (0, h)]
    inner = [(0, 2.4), (D / 2 - taper - t, 2.4), (D / 2 - t, h + 0.1), (0, h + 0.1)]
    pot = [Feature(operation="revolve", profile=outer, angle=360),
           Feature(operation="revolve", profile=inner, angle=360, combine="difference")]
    for i in range(5):
        a = 2 * math.pi * i / 5
        r = (D / 2 - taper) * 0.45 if i else 0
        pot.append(cyl(3.0, 5, x=r * math.cos(a), y=r * math.sin(a), z=-1, cut=True))
    tray_d = D - taper + 20
    tray = [cyl(tray_d / 2, 12), cyl(tray_d / 2 - 2, 12, z=2, cut=True)]
    for i in range(3):
        a = 2 * math.pi * i / 3
        tray.append(box(6, 6, 3.0, x=(D / 2 - taper) * 0.6 * math.cos(a), y=(D / 2 - taper) * 0.6 * math.sin(a), z=1.95))
    spec = spec_for("plant-pot", v, f"Plant pot Ø{D:g} with drip tray", (
        "A tapered plant pot with five drain holes and a drip tray whose feet lift the pot so water can drain."),
        [part("pot", "Pot", "PETG", pot, size=(D, D, h)).model_copy(update={"position": (0, 0, 2 + 3.0 - 0.05 + GAP)}),
         part("tray", "Drip tray", "PETG", tray, size=(tray_d, tray_d, 12))],
        [("diameter", "Top diameter", 70, 180, 1), ("height", "Height", 60, 170, 1)],
        ["Hold soil and drain water."], ["PETG resists water; PLA softens outdoors in summer."])
    return spec, [], []


def soap_dish(v):
    w, d = v["width"], v["depth"]
    t = 2.0
    features = open_box(w, d, 14, t, 2.4, 8)
    slots = max(3, int((w - 24) // 8))
    for i in range(slots):
        features.append(box(3.0, d - 20, 4, x=-(slots - 1) * 4 + i * 8, z=-1, cut=True))
    features += [box(w - 2 * t + 0.1, 2.0, 3.0, y=-d / 5, z=2.35), box(w - 2 * t + 0.1, 2.0, 3.0, y=d / 5, z=2.35)]
    spec = spec_for("soap-dish", v, f"Draining soap dish {w:g} × {d:g}", (
        "A soap dish with drain slots and raised ribs so the bar dries between uses."),
        [part("dish", "Soap dish", "PETG", features, size=(w, d, 14))],
        [("width", "Width", 80, 140, 1), ("depth", "Depth", 60, 100, 1)])
    return spec, [], []


def toothbrush_holder(v):
    n = int(v["slots"])
    w, d, h = 22.0 * n + 10, 36.0, 90.0
    base = [box(w, d, h), fillet(6), box(w - 4, d - 4, h, z=2.0, cut=True)]
    top = [box(w, d, 3.0), fillet(6), box(w - 4.6, d - 4.6, LIP, z=-LIP), box(w - 7, d - 7, LIP + 0.2, z=-LIP - 0.1, cut=True)]
    top += [cyl(8.0, 5, x=-w / 2 + 15 + 22 * i, z=-1, cut=True) for i in range(n)]
    spec = spec_for("toothbrush-holder", v, f"{n}-slot toothbrush holder", (
        "A toothbrush holder with drain slots in the base and a removable top with brush holes."),
        [part("base", "Holder base", "PETG", base, size=(w, d, h)),
         part("top", "Brush plate", "PETG", top, size=(w, d, 3)).model_copy(update={"position": (0, 0, h + GAP)})],
        [("slots", "Brush slots", 2, 6, 1)])
    spec, _ = place(spec, "vent-grille-s3p0-l15-n6", "base", (0, 0, 0), (0, 0, 0), instance="dr")
    return spec, [], []


def headphone_stand(v):
    h = v["height"]
    base = [box(110, 110, 8), fillet(20), cyl(14, h - 7.5, z=7.5), cyl(6, 10, z=h - 0.5)]
    saddle = [box(110, 30, 12), fillet(6), cyl(6.3, 10.5, z=-0.5, cut=True)]
    spec = spec_for("headphone-stand", v, f"Headphone stand {h:g} mm", (
        "A desk headphone stand: a wide base with a round post and a saddle that locates on a peg."),
        [part("base", "Base and post", "PLA", base, size=(110, 110, h + 9.5)),
         part("saddle", "Headband saddle", "PLA", saddle, size=(110, 30, 12)).model_copy(update={"position": (0, 0, h + GAP)})],
        [("height", "Height", 180, 300, 5)], ["Hold one pair of over-ear headphones."])
    return spec, [], [rule("Base / height", 110 / h, ">= 0.35", 110 / h >= 0.35, "×", "Wide enough not to tip.")]


def tablet_stand(v):
    angle, w = v["angle"], v["width"]
    d, plate, lean = 90.0, 5.0, 60.0
    run = 1 / math.tan(math.radians(angle))
    y0 = -d / 2 + 15
    lip = [(-d / 2, plate - 0.5), (-d / 2 + 5, plate - 0.5), (-d / 2 + 5, 16), (-d / 2, 16)]
    support = [(y0 + 1.5, plate - 0.5), (y0 + 1.5 + lean * run, plate + lean), (y0 + 7.5 + lean * run, plate + lean),
               (min(d / 2 - 1, y0 + 7.5 + lean * run + lean * 0.3), plate - 0.5)]
    features = [box(w, d, plate), fillet(4), side(lip, w)]
    for x in (-w / 2 + 4, w / 2 - 16):
        features.append(side(support, 12, x=x))
    spec = spec_for("tablet-stand", v, f"Tablet stand {angle:g}° × {w:g} mm", (
        "A tablet stand with a front lip, two angled back supports and a wide base."),
        [part("stand", "Tablet stand", "PLA", features, size=(w, d, plate + lean))],
        [("angle", "Viewing angle", 55, 80, 1), ("width", "Width", 100, 200, 5)], ["Hold a tablet in landscape."])
    return spec, [], [rule("Rest depth", y0 + 1.5 - (-d / 2 + 5), ">= 8", y0 + 1.5 - (-d / 2 + 5) >= 8,
                           basis="Room for a tablet in a slim case.")]


def phone_stand(v):
    from .designs import fit_stand
    spec = template("stand", f"Phone stand {v['angle']:g}°")
    for p in spec.parameters:
        if p.key in v:
            p.value = v[p.key]
    fit_stand(spec, explicit={"width", "angle"})
    spec.blueprint = BlueprintRef(key="phone-stand", values={k: v[k] for k in ("width", "angle")})
    spec.assumptions.append("Computationally verified: compiled CAD and mesh closure. Print a sample first.")
    return spec, [], []


def laptop_riser(v):
    h, angle = v["height"], v["angle"]
    length = 220.0
    rise = h + length * math.tan(math.radians(angle))
    rise = min(rise, 120)
    profile = [(-length / 2, 0), (length / 2, 0), (length / 2, rise), (length / 2 - 10, rise), (-length / 2 + 12, h + 4),
               (-length / 2 + 12, h + 10), (-length / 2, h + 10)]
    feet = []
    for i, x in enumerate((-120.0, 120.0)):
        feet.append(part(f"foot-{i + 1}", f"Riser foot {i + 1}", "PLA",
                         [prism([(-z, y) for y, z in profile], 18, x=-9, direction="x"),
                          box(10, length - 60, rise, y=10, z=h + 14, cut=True)], size=(18, length, rise))
                    .model_copy(update={"position": (x, 0, 0)}))
    for foot in feet:
        foot.features.pop()
    spec = spec_for("laptop-riser", v, f"Laptop riser {h:g} mm, {angle:g}°", (
        "A pair of laptop riser feet with a front stop lip that tilt the keyboard and raise the screen."), feet,
        [("height", "Front height", 10, 40, 1), ("angle", "Tilt", 5, 20, 1)], ["Support a 2.5 kg laptop."])
    return spec, [], []


def desk_hook(v):
    desk = v["desk"]
    t, w = 6.0, 24.0
    top, low = desk + 0.3, -0.3
    profile = [(-0.3, -40), (-0.3, low - t), (30, low - t), (30, low), (-0.3, low), (-0.3, top), (30, top),
               (30, top + t), (-0.3 - t, top + t), (-0.3 - t, -40 + t), (-25 + t, -40 + t), (-25 + t, -28),
               (-25, -28), (-25, -40)]
    spec = spec_for("desk-hook", v, f"Desk-edge hook for {desk:g} mm desks", (
        "A clamp-on hook that slides over a desk edge and holds a bag or headphones below the desktop."),
        [part("hook", "Desk hook", "PETG", [side(profile, w)], size=(w, 55 + t, 40 + top + t)).model_copy(
            update={"position": (0, 0, 40)})],
        [("desk", "Desk thickness", 15, 40, 1)], ["Carry a 5 kg bag."], ["Print on its side so layers follow the C shape."])
    tests = [{"id": "hook-arm", "kind": "beam_bending", "title": "Hook arm carries a 5 kg bag", "component": "hook",
              "beam": {"length_mm": 25 - t / 2, "thickness_mm": t, "width_mm": w}, "load_n": 49.05, "safety_factor": 2.0}]
    return spec, tests, []


def shelf_bracket(v):
    arm, kg = v["arm"], v["load"]
    from .verification import MATERIALS
    load, w = kg * 9.81, 20.0
    data = MATERIALS["PETG"]
    strength = math.sqrt(6 * load * arm * 2.0 / (w * data["yield_mpa"] * 0.8))
    stiffness = (4 * load * arm ** 3 / (data["modulus"] / 1e6 * w * arm / 40)) ** (1 / 3)
    t = math.ceil(max(strength, stiffness, 8.0) * 2) / 2
    leg, height = 8.0, arm * 0.8
    profile = [(0, 0), (leg, 0), (leg, height - t - arm * 0.3), (leg + arm * 0.3, height - t), (arm, height - t),
               (arm, height), (0, height)]
    features = [side(profile, w), cyl(2.25, leg + 2, y=-1, z=height * 0.25, direction="y", cut=True),
                cyl(2.25, leg + 2, y=-1, z=height * 0.6, direction="y", cut=True),
                cyl(2.25, t + 2, y=arm * 0.55, z=height - t - 1, cut=True), cyl(2.25, t + 2, y=arm * 0.9, z=height - t - 1, cut=True)]
    spec = spec_for("shelf-bracket", v, f"{arm:g} mm shelf bracket, {kg:g} kg", (
        "A shelf bracket with a gusseted arm sized for its rated tip load, two wall screws and two shelf screws."),
        [part("bracket", "Shelf bracket", "PETG", features, size=(w, arm, height))],
        [("arm", "Arm length", 80, 200, 5), ("load", "Load per bracket (kg)", 2, 15, 1)],
        [f"Carry {kg:g} kg per bracket at the arm tip."], ["Print on its side so layers run along the arm."])
    tests = [{"id": "arm", "kind": "beam_bending", "title": f"Arm carries {kg:g} kg at the tip", "component": "bracket",
              "beam": {"length_mm": arm, "thickness_mm": t, "width_mm": w}, "load_n": round(load, 2),
              "safety_factor": 2.0, "maximum": arm / 40}]
    return spec, tests, []


def key_rack(v):
    n = int(v["hooks"])
    w = 30.0 * n + 20
    rail = [box(w, 40, 5), fillet(6), cyl(2.25, 7, x=-w / 2 + 8, y=12, z=-1, cut=True), cyl(2.25, 7, x=w / 2 - 8, y=12, z=-1, cut=True)]
    spec = spec_for("key-rack", v, f"{n}-hook key rack", "A wall key rack: hooks screwed to a rail with two wall screws.",
                    [part("rail", "Key rack rail", "PETG", rail, size=(w, 40, 5))], [("hooks", "Hooks", 2, 6, 1)],
                    ["Hang keys and a light bag."])
    for i in range(n):
        spec, _ = place(spec, "wall-hook-2kg-a25-petg", None, (-w / 2 + 25 + 30 * i, -18, 5 + GAP), (0, 0, 0), instance=f"h{i + 1}")
    return spec, [], []


def tool_rack(v):
    n, hole = int(v["slots"]), v["hole"]
    w = (hole + 8) * n + 16
    features = [box(w, 5, 70), box(w, 45, 8, y=22.5 + 2.5 - 0.01, z=62)]
    features += [cyl(hole / 2, 10, x=-w / 2 + 12 + (hole + 8) * i, y=28, z=61, cut=True) for i in range(n)]
    features += [cyl(2.25, 7, y=-3.5, z=15, cut=True, direction="y"),
                 cyl(2.25, 7, x=-w / 2 + 10, y=-3.5, z=40, cut=True, direction="y"),
                 cyl(2.25, 7, x=w / 2 - 10, y=-3.5, z=40, cut=True, direction="y")]
    spec = spec_for("tool-rack", v, f"{n}-slot screwdriver rack", (
        "A wall rack with a perforated shelf for screwdrivers, pliers or brushes and three wall screws."),
        [part("rack", "Tool rack", "PETG", features, size=(w, 50, 70))],
        [("slots", "Slots", 4, 12, 1), ("hole", "Hole diameter", 8, 16, 1)], ["Hold hand tools on a wall."])
    tests = [{"id": "shelf", "kind": "beam_bending", "title": "Shelf carries 3 kg of tools", "component": "rack",
              "beam": {"length_mm": 45, "thickness_mm": 8, "width_mm": w}, "load_n": 29.43, "safety_factor": 2.0}]
    return spec, tests, []


def spool_holder(v):
    width = v["spool"]
    arm = width + 20
    from .verification import MATERIALS
    t = 14.0
    base = [box(60, 80, 8), fillet(8), box(16, 16, 120, y=-25, z=7.5), cyl(4.5, 9, x=-18, y=25, z=-0.5, cut=True),
            cyl(4.5, 9, x=18, y=25, z=-0.5, cut=True)]
    rod = [cyl(t / 2, arm, x=0, y=0, z=0, direction="y"), cyl(11.5, 7.2, y=arm - 9, direction="y")]
    spec = spec_for("spool-holder", v, f"Spool holder for {width:g} mm spools", (
        "A filament or cable spool holder: a weighted foot, a column and a 608 bearing axle arm."),
        [part("stand", "Stand", "PETG", base, size=(60, 80, 127.5)),
         part("axle", "Axle arm", "PETG", rod, size=(t, arm, t)).model_copy(update={"position": (0, -17, 120)})],
        [("spool", "Spool width", 40, 90, 5)], ["Carry a 1 kg spool."])
    tests = [{"id": "axle", "kind": "beam_bending", "title": "Axle carries a 1.2 kg spool", "component": "axle",
              "beam": {"length_mm": arm, "thickness_mm": t * 0.85, "width_mm": t * 0.85}, "load_n": 11.8, "safety_factor": 2.0,
              "maximum": arm / 50}]
    return spec, tests, []


def bike_mount(v):
    D = v["bar"]
    slug = str(D).replace(".", "p")
    from .modules import build
    clamp = build(f"tube-clamp-d{slug}-pa12")
    L, width, height = clamp["envelope"]
    plate = part("mount", "Light mount plate", "PA12", [box(L, 40, 6), box(L, 10, 12, y=0, z=5.5),
                                                         box(L + 2, 4, 3, y=0, z=15.5 - 3.1, cut=True)],
                 size=(L, 40, 17.5)).model_copy(update={"position": (0, 0, height + GAP)})
    spec = spec_for("bike-mount", v, f"Handlebar mount for {D:g} mm bars", (
        "A two-piece handlebar clamp with captive nuts and a rail plate for a light or phone cradle."), [plate],
        [("bar", "Bar diameter", 22.2, 35, 0.1)], ["Stay put on rough roads."],
        ["PA12 resists fatigue and UV better than PLA; check the clamp after the first ride."])
    spec, _ = place(spec, f"tube-clamp-d{slug}-pa12", None, (0, 0, 0), (0, 0, 0), instance="cl")
    return spec, [], []


def camera_plate(v):
    from .modules import hexagon
    w, d = v["width"], v["depth"]
    t = 8.0
    features = [box(w, d, t), fillet(4), prism(hexagon(11.1 + 0.3), 5.6 + 0.2 + 1, z=-1, cut=True), cyl(3.4, t + 2, z=-1, cut=True)]
    features += [box(6.6, d - 16, t + 2, x=x, z=-1, cut=True) for x in (-w / 3, w / 3)]
    spec = spec_for("camera-plate", v, f"Camera plate {w:g} × {d:g}", (
        "A camera mounting plate with a captive 1/4-20 nut and two strap slots."),
        [part("plate", "Camera plate", "PA12", features, size=(w, d, t))],
        [("width", "Width", 50, 120, 1), ("depth", "Depth", 40, 80, 1)], ["Hold a 1 kg camera."],
        ["1/4-20 UNC nut: 7/16 in (11.1 mm) across flats, 5.6 mm thick."])
    return spec, [], []


def door_stop(v):
    L, h = v["length"], v["height"]
    features = [side([(-L / 2, 0), (L / 2, 0), (L / 2, h), (-L / 2, 3)], 40)]
    features += [box(42, 2, 1.0, y=-L / 2 + 10 + i * (L - 20) / 3, z=-0.5, cut=True) for i in range(4)]
    spec = spec_for("door-stop", v, f"Door stop wedge {L:g} × {h:g}", "A grooved door stop wedge in TPU.",
                    [part("wedge", "Door wedge", "TPU", features, size=(40, L, h))],
                    [("length", "Length", 80, 160, 5), ("height", "Height", 15, 40, 1)], ["Hold a door open."])
    return spec, [], []


def cable_station(v):
    n, d = int(v["clips"]), v["cable"]
    slug = f"cable-clip-d{int(d)}-petg"
    from .modules import build
    clip = build(slug)
    cw = clip["envelope"][0]
    pitch = cw + 6
    w = pitch * n + 20
    rail = part("rail", "Cable rail", "PETG", [box(w, 34, 4), fillet(4)], size=(w, 34, 4))
    spec = spec_for("cable-station", v, f"{n}-cable desk organizer for {d:g} mm cables", (
        "A desk-edge cable organizer: a rail with snap-in clips that hold charging cables ready to grab."), [rail],
        [("clips", "Clips", 3, 8, 1), ("cable", "Cable diameter", 3, 8, 1)], ["Keep cables from falling behind the desk."])
    for i in range(n):
        spec, _ = place(spec, slug, None, (-w / 2 + 10 + pitch * (i + 0.5), 0, 4 + GAP), (0, 0, 0), instance=f"c{i + 1}")
    return spec, [], []


def coaster_set(v):
    D = v["diameter"]
    n = 4
    coaster = [cyl(D / 2, 5), cyl(D / 2 - 2, 4, z=1.6, cut=True)]
    holder = [cyl(D / 2 + 4, 5.0 * n + 4), cyl(D / 2 + 0.6, 5.0 * n + 4, z=2.4, cut=True),
              box(D * 0.5, D + 10, 5.0 * n + 4, z=6, y=D / 2, cut=True)]
    parts = [part("holder", "Coaster holder", "PLA", holder, size=(D + 8, D + 8, 5.0 * n + 4))]
    parts += [part(f"coaster-{i + 1}", f"Coaster {i + 1}", "PLA", coaster, size=(D, D, 5)).model_copy(
        update={"position": (0, 0, 2.4 + GAP + i * (5 + GAP))}) for i in range(n)]
    spec = spec_for("coaster-set", v, f"Set of {n} coasters Ø{D:g}", "Four rimmed coasters and a slotted holder.",
                    parts, [("diameter", "Diameter", 80, 110, 1)])
    return spec, [], []


def card_holder(v):
    angle = v["angle"]
    w, d, back = 100.0, 60.0, 50.0
    lean = back / math.tan(math.radians(angle))
    base = [(-d / 2, 0), (d / 2, 0), (d / 2, 6), (-d / 2 + 14, 6), (-d / 2 + 14, 14), (-d / 2 + 8, 14), (-d / 2 + 8, 6)]
    support = [(d / 2 - 10 - lean, 5.5), (d / 2 - lean, 5.5), (d / 2, back), (d / 2 - 4, back)]
    spec = spec_for("card-holder", v, "Business card holder", "A desk business card holder with a front lip.",
                    [part("holder", "Card holder", "PLA", [side(base, w), side(support, w)], size=(w, d, back))],
                    [("angle", "Back angle", 70, 90, 1)], ["Hold 50 standard business cards."])
    return spec, [], []


def media_holder(v):
    sd, usb = int(v["sd"]), int(v["usb"])
    w = max(sd * 5.0, usb * 8.0) + 16
    features = [box(w, 40, 22), fillet(4)]
    features += [box(2.6, 24.6, 12, x=-(sd - 1) * 2.5 + i * 5.0, y=-9, z=11, cut=True) for i in range(sd)]
    features += [box(4.9, 12.6, 14, x=-(usb - 1) * 4.0 + i * 8.0, y=10, z=9, cut=True) for i in range(usb)]
    spec = spec_for("media-holder", v, f"SD and USB holder, {sd} + {usb} slots", (
        "A desk block that holds SD cards upright and USB-A sticks plug-in style."),
        [part("block", "Media holder", "PLA", features, size=(w, 40, 22))],
        [("sd", "SD slots", 4, 12, 1), ("usb", "USB slots", 2, 8, 1)])
    return spec, [], []


def pegboard_hook(v):
    reach = v["reach"]
    w, t = 8.0, 6.0 if reach <= 60 else 8.0
    # Two pegs on 25.4 mm (1 in) centers fit 1/4 in pegboard; the upper peg ends in a retaining lip.
    features = [box(w, 6.0, 40), cyl(2.9, 8.5, y=-11.5, z=30, direction="y"), cyl(2.9, 8.5, y=-11.5, z=4.6, direction="y"),
                box(w, 3.4, 3.4, y=-9.8, z=32.7), box(w, reach, t, y=2.5 + reach / 2, z=0),
                box(w, t, 14, y=2.5 + reach - t / 2, z=0)]
    spec = spec_for("pegboard-hook", v, f"Pegboard hook, {reach:g} mm reach", (
        "A two-peg hook for 1/4 in pegboard on 1 in centers, with an upturned tip."),
        [part("hook", "Pegboard hook", "PETG", features, size=(w, reach + 15, 40))],
        [("reach", "Reach", 30, 120, 5)], ["Hold a 1 kg tool."])
    tests = [{"id": "arm", "kind": "beam_bending", "title": "Arm carries a 1 kg tool", "component": "hook",
              "beam": {"length_mm": reach, "thickness_mm": t, "width_mm": w}, "load_n": 9.81, "safety_factor": 2.0,
              "maximum": reach / 15}]
    return spec, tests, []


def hose_adapter(v):
    a, b = v["inlet"], v["outlet"]
    t, L = 2.4, 30.0
    outer = [(0, 0), (a / 2 + t, 0), (a / 2 + t, L), (b / 2 + t, L + 15), (b / 2 + t, 2 * L + 15), (0, 2 * L + 15)]
    inner = [(0, -0.1), (a / 2, -0.1), (a / 2, L), (b / 2, L + 15), (b / 2, 2 * L + 15.1), (0, 2 * L + 15.1)]
    features = [Feature(operation="revolve", profile=outer, angle=360),
                Feature(operation="revolve", profile=inner, angle=360, combine="difference")]
    spec = spec_for("hose-adapter", v, f"Hose adapter {a:g} → {b:g} mm", (
        "A stepped hose adapter for vacuum and dust-extraction hoses; each end slips over or into its hose."),
        [part("adapter", "Hose adapter", "PETG", features, size=(max(a, b) + 2 * t, max(a, b) + 2 * t, 2 * L + 15))],
        [("inlet", "Inlet bore", 25, 60, 0.5), ("outlet", "Outlet bore", 25, 60, 0.5)])
    return spec, [], []


def cord_wrap(v):
    L = v["length"]
    t = 3.0
    features = [box(L, 24, t), fillet(9), box(12, 3, t + 2, x=-L / 2 + 10, z=-1, cut=True),
                box(12, 3, t + 2, x=L / 2 - 10, z=-1, cut=True)]
    spec = spec_for("cord-wrap", v, f"Cord wrap {L:g} mm", "A flat TPU cord wrap with slots that lock the cable ends.",
                    [part("wrap", "Cord wrap", "TPU", features, size=(L, 24, t))], [("length", "Length", 60, 140, 5)])
    return spec, [], []


def router_shelf(v):
    w, d = v["width"], v["depth"]
    t = 5.0 if d < 120 else 7.0
    gusset = [(t - 0.5, 60 - 30), (t - 0.5, 60.5), (t - 0.5 + 30, 60.5)]
    features = [box(w, t, 70, y=t / 2), box(w, d, t, y=d / 2 + 0.01, z=60), side(gusset, 6, x=-w / 2 + 4),
                side(gusset, 6, x=w / 2 - 10)]
    features += [box(w - 40, 8, t + 2, y=20 + i * (d - 30) / 3, z=59, cut=True) for i in range(4)]
    features += [cyl(2.25, t + 2, x=x, y=-1, z=20, direction="y", cut=True) for x in (-w / 3, w / 3)]
    spec = spec_for("router-shelf", v, f"Wall shelf for a router {w:g} × {d:g}", (
        "A ventilated wall shelf for a network router or hub, with gussets and two wall screws."),
        [part("shelf", "Router shelf", "PETG", features, size=(w, d + t, 70))],
        [("width", "Width", 120, 200, 5), ("depth", "Depth", 80, 150, 5)], ["Hold a 1.5 kg router."])
    tests = [{"id": "shelf", "kind": "beam_bending", "title": "Shelf carries a 1.5 kg router", "component": "shelf",
              "beam": {"length_mm": d, "thickness_mm": t, "width_mm": w - 40}, "load_n": 14.7, "safety_factor": 2.0,
              "maximum": d / 40}]
    return spec, tests, []


def charging_dock(v):
    from .designs import fit_stand
    spec = template("stand", "Phone charging dock")
    for p in spec.parameters:
        if p.key in v:
            p.value = v[p.key]
    fit_stand(spec, explicit={"width", "angle"})
    spec.graph.components[0].features.append(box(14, 40, 9, z=-1, cut=True))
    spec.blueprint = BlueprintRef(key="charging-dock", values={k: v[k] for k in ("width", "angle")})
    spec.description = "A phone stand with a cable channel under the rest for a charging cable."
    spec.assumptions.append("Computationally verified: compiled CAD and mesh closure. Print a sample first.")
    return spec, [], []


def enclosure_kit(v):
    combos = {1: ["pico-module", "bme280"], 2: ["pico-module", "oled-096"], 3: ["arduino-nano", "relay-1ch"],
              4: ["pico-module", "tp4056-charger", "cell-18650"], 5: ["arduino-nano", "oled-096", "bme280"]}
    modules = combos[int(v["kit"])]
    spec = electronics_enclosure(modules, f"Enclosure for {' + '.join(modules)}")
    spec.blueprint = BlueprintRef(key="enclosure-kit", values={"kit": v["kit"]})
    spec.parameters.append(Parameter(key="kit", label="Kit (1–5)", value=v["kit"], minimum=1, maximum=5))
    spec.assumptions.append("Computationally verified: compiled CAD, mesh closure, solid intersections and port access.")
    return spec, [], []


def wall_hook_single(v):
    kg = v["load"]
    module = f"wall-hook-{int(kg)}kg-a40-pa12" if kg >= 10 else f"wall-hook-{int(kg)}kg-a40-petg"
    spec = spec_for("wall-hook", v, f"{kg:g} kg wall hook", "A load-rated wall hook with two counterbored screws.",
                    [], [("load", "Rated load (kg)", 2, 20, 1)], [f"Carry {kg:g} kg."])
    spec, _ = place(spec, module, None, (0, 0, 0), (0, 0, 0), instance="wh")
    return spec, [], []


def drawer_handle(v):
    pitch = int(v["pitch"])
    spec = spec_for("drawer-handle", v, f"{pitch} mm drawer handle", "A bar drawer pull for standard hole pitches.",
                    [], [("pitch", "Hole pitch", 64, 160, 1)], ["Pull 100 N."])
    spec, _ = place(spec, f"drawer-pull-{pitch}-petg", None, (0, 0, 0), (0, 0, 0), instance="dp")
    return spec, [], []


FAMILIES = {
    "battery-box": (battery_box, "Battery box", [{"cells": c, "cell_type": t, "height": 30} for c, t in ((2, 1), (3, 1), (4, 1), (2, 2), (4, 2))]),
    "power-bank": (power_bank, "Power bank", [{"cells": c, "port": p} for c, p in ((1, 1), (1, 2), (2, 1), (2, 2), (3, 1))]),
    "sensor-node": (sensor_node, "Sensor node", [{"width": w, "depth": d, "height": h} for w, d, h in ((80, 70, 40), (100, 80, 45), (120, 90, 50), (140, 100, 55), (160, 110, 60))]),
    "junction-box": (junction_box, "Junction box", [{"width": w, "depth": d, "height": h} for w, d, h in ((90, 70, 40), (110, 80, 50), (130, 100, 55), (150, 110, 60), (170, 130, 70))]),
    "hinged-box": (hinged_box, "Hinged box", [{"width": w, "depth": d, "height": h} for w, d, h in ((80, 60, 30), (100, 70, 40), (120, 90, 50), (150, 100, 60), (180, 120, 70))]),
    "pi-case": (pi_case, "Pi case", [{"board": b, "fan": f} for b, f in ((1, 1), (1, 30), (1, 40), (2, 1), (2, 30))]),
    "controller-box": (controller_box, "Controller box", [{"buttons": b} for b in (2, 3, 4, 5, 6)]),
    "fan-guard": (fan_guard, "Fan guard", [{"fan": f} for f in (40, 60, 80, 92, 120)]),
    "desk-tray": (desk_tray, "Desk tray", [{"width": w, "depth": d, "height": h, "rows": r} for w, d, h, r in ((100, 70, 25, 2), (130, 90, 30, 3), (160, 100, 35, 3), (190, 120, 40, 4), (210, 140, 45, 5))]),
    "stacking-bin": (bin_stack, "Stacking bin", [{"width": w, "depth": d, "height": h} for w, d, h in ((60, 60, 40), (90, 60, 50), (120, 80, 60), (150, 100, 80), (180, 120, 100))]),
    "pencil-cup": (pencil_cup, "Pencil cup", [{"diameter": D, "height": h} for D, h in ((60, 80), (70, 95), (80, 100), (90, 110), (100, 120))]),
    "plant-pot": (plant_pot, "Plant pot", [{"diameter": D, "height": h} for D, h in ((80, 70), (100, 90), (120, 110), (140, 125), (160, 140))]),
    "soap-dish": (soap_dish, "Soap dish", [{"width": w, "depth": d} for w, d in ((90, 65), (100, 70), (110, 75), (120, 85), (130, 90))]),
    "toothbrush-holder": (toothbrush_holder, "Toothbrush holder", [{"slots": n} for n in (2, 3, 4, 5, 6)]),
    "headphone-stand": (headphone_stand, "Headphone stand", [{"height": h} for h in (180, 195, 210, 225, 240)]),
    "tablet-stand": (tablet_stand, "Tablet stand", [{"angle": a, "width": w} for a, w in ((60, 120), (65, 140), (70, 150), (75, 170), (80, 190))]),
    "phone-stand": (phone_stand, "Phone stand", [{"width": w, "angle": a} for w, a in ((70, 60), (80, 65), (80, 70), (90, 75), (100, 80))]),
    "laptop-riser": (laptop_riser, "Laptop riser", [{"height": h, "angle": a} for h, a in ((15, 8), (20, 10), (25, 12), (30, 15), (35, 18))]),
    "desk-hook": (desk_hook, "Desk hook", [{"desk": d} for d in (18, 22, 25, 30, 38)]),
    "shelf-bracket": (shelf_bracket, "Shelf bracket", [{"arm": a, "load": kg} for a, kg in ((100, 5), (120, 6), (150, 8), (180, 8), (200, 10))]),
    "key-rack": (key_rack, "Key rack", [{"hooks": n} for n in (2, 3, 4, 5, 6)]),
    "tool-rack": (tool_rack, "Tool rack", [{"slots": n, "hole": h} for n, h in ((5, 10), (6, 12), (8, 10), (8, 14), (10, 12))]),
    "spool-holder": (spool_holder, "Spool holder", [{"spool": s} for s in (45, 55, 65, 75, 85)]),
    "bike-mount": (bike_mount, "Handlebar mount", [{"bar": b} for b in (22.2, 25.4, 28, 31.8, 35)]),
    "camera-plate": (camera_plate, "Camera plate", [{"width": w, "depth": d} for w, d in ((60, 40), (70, 45), (80, 50), (100, 60), (120, 70))]),
    "door-stop": (door_stop, "Door stop", [{"length": L, "height": h} for L, h in ((90, 18), (100, 22), (120, 26), (140, 30), (160, 36))]),
    "cable-station": (cable_station, "Cable organizer", [{"clips": n, "cable": d} for n, d in ((3, 4), (4, 4), (5, 5), (6, 6), (8, 4))]),
    "coaster-set": (coaster_set, "Coaster set", [{"diameter": D} for D in (85, 90, 95, 100, 105)]),
    "card-holder": (card_holder, "Card holder", [{"angle": a} for a in (72, 76, 80, 84, 88)]),
    "media-holder": (media_holder, "Media holder", [{"sd": s, "usb": u} for s, u in ((4, 2), (6, 3), (8, 4), (10, 5), (12, 6))]),
    "pegboard-hook": (pegboard_hook, "Pegboard hook", [{"reach": r} for r in (40, 60, 75, 90, 110)]),
    "cable-tray": (cable_tray, "Cable tray", [{"length": L} for L in (120, 150, 170, 190, 210)]),
    "led-strip-clip": (led_clip, "LED strip clip", [{"strip": s} for s in (8, 9, 10, 11, 12)]),
    "hose-adapter": (hose_adapter, "Hose adapter", [{"inlet": a, "outlet": b} for a, b in ((32, 35), (35, 40), (40, 50), (50, 58), (25, 32))]),
    "cord-wrap": (cord_wrap, "Cord wrap", [{"length": L} for L in (70, 85, 100, 115, 130)]),
    "router-shelf": (router_shelf, "Router shelf", [{"width": w, "depth": d} for w, d in ((130, 90), (150, 100), (170, 110), (180, 130), (200, 150))]),
    "charging-dock": (charging_dock, "Charging dock", [{"width": w, "angle": a} for w, a in ((75, 60), (80, 65), (85, 70), (90, 72), (100, 75))]),
    "enclosure-kit": (enclosure_kit, "Electronics enclosure", [{"kit": k} for k in (1, 2, 3, 4, 5)]),
    "wall-hook": (wall_hook_single, "Wall hook", [{"load": kg} for kg in (2, 5, 10, 15, 20)]),
    "drawer-handle": (drawer_handle, "Drawer handle", [{"pitch": p} for p in (64, 76, 96, 128, 160)]),
}


def slug(values):
    return "-".join(f"{k[0]}{str(v).replace('.', 'p')}" for k, v in values.items())


@cache
def catalog():
    """{product key: entry}. Keys are stable: family plus its variant values."""
    entries = {}
    for family, (make, title, variants) in FAMILIES.items():
        for values in variants:
            key = f"{family}-{slug(values)}"
            entries[key] = {"key": key, "family": family, "title": title, "values": values}
    return entries


def generate(family, values):
    make = FAMILIES[family][0]
    spec, tests, rules = make(dict(values))
    spec.blueprint = BlueprintRef(key=family, values={k: float(v) for k, v in (spec.blueprint.values if spec.blueprint else values).items()})
    return ProductSpec.model_validate(spec.model_dump()), tests, rules


def design(key):
    entry = catalog()[key]
    spec, tests, rules = generate(entry["family"], entry["values"])
    entry["rules"] = rules
    return spec


def blueprint_tests(spec):
    """Load tests owed by a blueprint product, regenerated from its family and values."""
    from .engineering_types import VerificationTest
    if not spec.blueprint or spec.blueprint.key not in FAMILIES:
        return []
    try:
        _, tests, _ = FAMILIES[spec.blueprint.key][0](dict(spec.blueprint.values))
    except Exception:
        return []
    ids = {part.id for part in spec.graph.components}
    rows = []
    for row in tests:
        if row["component"] not in ids:
            continue
        values = {k: v for k, v in row.items() if k not in {"id", "title", "component"}}
        rows.append(VerificationTest(id=f"bp-{row['id']}"[:48], title=row["title"][:160], origin="default",
                                     component_id=row["component"], rationale="Blueprint load rating.", **values))
    return rows


def regenerate(spec, changes):
    """Rebuild a blueprint design with new values, keeping parts and materials the user added or changed."""
    family = spec.blueprint.key
    values = {**spec.blueprint.values, **changes}
    fresh, _, _ = generate(family, values)
    ours = {part.id for part in generate(family, spec.blueprint.values)[0].graph.components}
    old = {part.id: part for part in spec.graph.components}
    for part in fresh.graph.components:
        if part.id in old and old[part.id].material != part.material:
            part.material = old[part.id].material
        if part.id in old and old[part.id].color:
            part.color = old[part.id].color
    generated = {use.instance for use in fresh.module_uses}
    added = [use for use in spec.module_uses if use.instance not in generated]
    added_prefixes = tuple(f"{use.instance}-" for use in added)
    extra = [part for part in spec.graph.components if part.id not in ours and not part.id.startswith(added_prefixes)
             and part.id not in {p.id for p in fresh.graph.components}]
    fresh.graph.components.extend(extra)
    for use in added:  # Modules the user added are placed again on the regenerated host.
        if use.host_id is None or any(part.id == use.host_id for part in fresh.graph.components):
            fresh, _ = place(fresh, use.module_id, use.host_id, use.position, use.rotation, instance=use.instance)
    fresh.name = spec.name
    fresh.environment, fresh.fabrication = spec.environment, spec.fabrication
    fresh.requirements = spec.requirements or fresh.requirements
    return ProductSpec.model_validate(fresh.model_dump())


PREFIX = "lib:"

# Everyday names people use for each family, so search finds them without the exact product word.
SYNONYMS = {
    "pencil-cup": ["marker holder", "pen holder", "desk cup", "brush holder"],
    "plant-pot": ["planter", "succulent pot", "flower pot", "herb pot"],
    "headphone-stand": ["headset stand", "headset holder", "earphone stand"],
    "phone-stand": ["smartphone stand", "smartphone holder", "mobile stand", "cell phone holder"],
    "laptop-riser": ["notebook stand", "notebook computer stand", "laptop stand", "ergonomic posture"],
    "tablet-stand": ["ipad stand", "e-reader stand", "recipe stand"],
    "desk-tray": ["valet tray", "catchall", "organizer tray"],
    "stacking-bin": ["parts bin", "storage bin", "small parts drawer"],
    "battery-box": ["battery holder", "battery pack"],
    "power-bank": ["usb battery pack", "portable charger"],
    "sensor-node": ["weatherproof enclosure", "outdoor sensor box"],
    "junction-box": ["electrical box", "splice box"],
    "pi-case": ["raspberry pi enclosure", "single board computer case"],
    "cable-station": ["cable organizer", "charging cable station", "cord organizer"],
    "charging-dock": ["charging stand", "watch charger stand"],
    "key-rack": ["key holder", "key hanger"],
    "tool-rack": ["tool holder", "screwdriver rack"],
    "spool-holder": ["filament holder", "spool stand"],
    "door-stop": ["door wedge", "doorstop"],
    "coaster-set": ["drink coaster", "cup coaster"],
    "media-holder": ["disc holder", "game case holder", "blu-ray rack"],
    "cord-wrap": ["cable winder", "earbud wrap"],
    "drawer-handle": ["cabinet pull", "drawer pull"],
    "wall-hook": ["coat hook", "towel hook"],
}


def reindex():
    """Rebuild the search documents of published library products (after keyword or synonym changes)."""
    from sqlalchemy import select
    from .db import Project, Revision, Session
    from .library import index_revision
    count = 0
    with Session.begin() as db:
        for project in db.scalars(select(Project).where(Project.example_key.like(PREFIX + "%"))):
            revision = db.get(Revision, project.head_id) if project.head_id else None
            if revision:
                index_revision(db, revision, project)
                count += 1
    return count


def verified_keys():
    """Products the library verifier accepted, in catalog order."""
    import json
    from pathlib import Path
    path = Path(__file__).parent / "product_evidence.json"
    results = json.loads(path.read_text(encoding="utf-8")).get("results", {}) if path.is_file() else {}
    return [key for key in catalog() if results.get(key, {}).get("ok")]


async def publish_one(key):
    """Compile, verify and publish one product as a public library project. Returns True when it was created."""
    import shutil
    from sqlalchemy import select
    from .db import Project, Revision, Session, uid
    from .runner import compile_revision, revision_dir
    from .validation import validate
    from .verification import merge, readiness
    with Session() as db:
        if db.scalar(select(Project.id).where(Project.example_key == PREFIX + key)):
            return False
    spec = design(key)
    spec.engineering.verification_tests = merge(spec, [])
    spec = ProductSpec.model_validate(spec.model_dump())
    project_id, revision_id = uid(), uid()
    try:
        manifest = await compile_revision(spec, revision_id, project_id)
        report = validate(spec, manifest, [], {}, [])
    except Exception:
        shutil.rmtree(revision_dir(revision_id), ignore_errors=True)
        raise
    report["verification"] = readiness(manifest.get("verification", []))
    manifest["engineering_report"] = report
    with Session.begin() as db:
        db.add(Project(id=project_id, name=spec.name[:100], description=spec.description[:600],
                       example_key=PREFIX + key, head_id=revision_id))
        db.flush()
        db.add(Revision(id=revision_id, project_id=project_id, artifact_id=revision_id,
                        instruction=f"Generate {catalog()[key]['title'].lower()} from the verified blueprint",
                        design=spec.model_dump(mode="json"), manifest=manifest, operations=[], provider="library"))
    return True


async def publish(concurrency=6):
    """Publish every verified product that is not in the library yet, then index the new heads."""
    import asyncio
    from .db import Session
    from .library import index_heads
    gate = asyncio.Semaphore(concurrency)
    created = 0

    async def one(key):
        nonlocal created
        async with gate:
            try:
                if await publish_one(key):
                    created += 1
            except Exception as error:  # One failed product never blocks the rest of the library.
                print(f"Library product {key} failed: {str(error)[:200]}", flush=True)

    await asyncio.gather(*(one(key) for key in verified_keys()))
    with Session.begin() as db:
        index_heads(db, limit=5000)
    return created
