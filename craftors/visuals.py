"""Display-only models of catalog electronics, and the 3D anchor of every pin for drawing wires.

The engineering envelope (a plain solid at the stated size) stays the part's CAD body: collisions, fit checks, STEP
export and the BOM read it. These models are for the viewer only. Each is drawn in the envelope's local frame
(x and y centred, z from 0 up), so it sits exactly where the envelope sits.

Sizes come from the sources named per model. Small details (chip positions, button placement, connector bodies) are
illustrative where no drawing gives them, and are marked as such below. Colours are representative, not specified.
"""
import numpy as np
import trimesh

from .catalog import CATALOG

PITCH = 2.54
DEVKITC_DRAWING = "https://dl.espressif.com/dl/schematics/esp32_devkitc_v4_dimensions.dxf"
WROOM_DATASHEET = "https://documentation.espressif.com/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf"
DEVKITC_GUIDE = "https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html"

# Header pin order from the DevKitC user guide's J2 and J3 tables. The guide puts the flash pins (J2 16-18,
# J3 17-19) "near the USB connector", so pin 1 is at the module end. Which header is on which side is assumed.
J2 = ["v3v3", "en", "gpio36", "gpio39", "gpio34", "gpio35", "gpio32", "gpio33", "gpio25", "gpio26", "gpio27",
      "gpio14", "gpio12", "gnd", "gpio13", "gpio9", "gpio10", "gpio11", "vin"]
J3 = ["gnd", "gpio23", "gpio22", "gpio1", "gpio3", "gpio21", "gnd", "gpio19", "gpio18", "gpio5", "gpio17", "gpio16",
      "gpio4", "gpio0", "gpio2", "gpio15", "gpio8", "gpio7", "gpio6"]

# Measured from the drawing and the datasheet.
DEVKITC = {"pcb": (48.26, 27.94), "row_spacing": 25.40, "pins_per_row": 19, "module_overhang": 6.04,
           "module": (25.5, 18.0, 3.1), "antenna": 6.19,
           "sources": {"pcb, row spacing, pitch, module overhang": DEVKITC_DRAWING,
                       "module 18 x 25.5 x 3.1 mm, antenna area": WROOM_DATASHEET, "header pin order": DEVKITC_GUIDE},
           "assumed": ["PCB thickness 1.6 mm (not dimensioned).",
                       "The USB connector's overhang is not dimensioned; it is drawn 0.7 mm past the board edge.",
                       "J2 is drawn on the +y side and J3 on the -y side.",
                       "Buttons, the USB bridge, the regulator and the LED are placed for illustration."]}


class Model:
    """Meshes grouped by finish, label and colour. Each group becomes one glTF node named finish__label__rrggbb, which
    the viewer reads to choose its material (vertex colours are kept too, for other glTF viewers). The separator
    survives three.js, whose glTF loader strips "[ ] . : /" from node names and turns spaces into underscores."""

    def __init__(self):
        self.groups = {}
        self.anchors = {}

    def add(self, finish, label, color, mesh):
        mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=np.tile(rgba(color), (len(mesh.vertices), 1)))
        self.groups.setdefault((finish, label, color), []).append(mesh)

    def box(self, finish, label, color, size, center):
        self.add(finish, label, color, trimesh.creation.box(extents=size, transform=translation(center)))

    def cylinder(self, finish, label, color, radius, length, center, axis="z", sections=28):
        mesh = trimesh.creation.cylinder(radius=radius, height=length, sections=sections)
        mesh.apply_transform(AXES[axis])
        mesh.apply_translation(center)
        self.add(finish, label, color, mesh)

    def prism(self, finish, label, color, outline, z0, z1):
        """Extrude a convex outline, given counter-clockwise in x and y, from z0 to z1."""
        n = len(outline)
        vertices = [(x, y, z0) for x, y in outline] + [(x, y, z1) for x, y in outline]
        faces = [(0, i + 1, i) for i in range(1, n - 1)] + [(n, n + i, n + i + 1) for i in range(1, n - 1)]
        for i in range(n):
            j = (i + 1) % n
            faces += [(i, j, n + j), (i, n + j, n + i)]
        self.add(finish, label, color, trimesh.Trimesh(vertices=vertices, faces=faces, process=True))

    def pin(self, name, point, direction):
        self.anchors.setdefault(name, []).append({"p": [round(float(v), 3) for v in point],
                                                  "d": [float(v) for v in direction]})

    def meshes(self):
        out = []
        for (finish, label, color), parts in self.groups.items():
            mesh = trimesh.util.concatenate(parts) if len(parts) > 1 else parts[0]
            out.append((f"{finish}__{label.replace(' ', '-')}__{color.lstrip('#')}", mesh))
        return out


AXES = {"z": np.eye(4),
        "x": trimesh.transformations.rotation_matrix(np.pi / 2, (0, 1, 0)),
        "y": trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0))}


def translation(center):
    matrix = np.eye(4)
    matrix[:3, 3] = center
    return matrix


def rgba(hex_color):
    return [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)] + [255]


def header_pins(m, xs, y, z_board, down=True, label="header pins"):
    """Male 2.54 mm headers: a plastic strip under the board and square gold pins through it."""
    length = len(xs) * PITCH
    center = (min(xs) + max(xs)) / 2
    if down:
        m.box("plastic", "header body", "#141414", (length, 2.5, 2.5), (center, y, z_board - 1.25))
    # Pins run from 6 mm below the plastic to 1 mm above the 1.6 mm board (the soldered end).
    bottom, top = z_board - 2.5 - 6.0, z_board + 1.6 + 1.0
    for x in xs:
        m.box("gold", label, "#d4a641", (0.64, 0.64, top - bottom), (x, y, (top + bottom) / 2))


def esp32_devkit(m, dims):
    w, d, h = dims
    pcb_l, pcb_w = DEVKITC["pcb"]
    t = 1.6
    end = w / 2  # Antenna end of the module, flush with the envelope.
    pcb_max = end - DEVKITC["module_overhang"]
    pcb_min = pcb_max - pcb_l
    m.box("pcb", "board", "#1b1b1f", (pcb_l, pcb_w, t), ((pcb_min + pcb_max) / 2, 0, t / 2))
    ml, mw, mh = DEVKITC["module"]
    module_min = end - ml
    m.box("pcb", "module board", "#22252b", (ml, mw, 0.8), (end - ml / 2, 0, t + 0.4))
    shield = ml - DEVKITC["antenna"] - 1.4
    m.box("metal", "module shield", "#c9ccd1", (shield, mw - 2.0, mh - 0.8), (module_min + 0.7 + shield / 2, 0, t + 0.8 + (mh - 0.8) / 2))
    # PCB antenna meander in the keep-out area at the module's end.
    for i in range(6):
        m.box("gold", "antenna", "#c99a3c", (0.5, mw - 4.0, 0.06), (end - 1.0 - i * 0.95, 0, t + 0.83))
    row = DEVKITC["row_spacing"] / 2
    xs = [pcb_max - PITCH / 2 - i * PITCH for i in range(DEVKITC["pins_per_row"])]
    header_pins(m, xs, row, 0.0)
    header_pins(m, xs, -row, 0.0)
    tip = -2.5 - 6.0
    for names, y in ((J2, row), (J3, -row)):
        for name, x in zip(names, xs):
            m.pin(name, (x, y, tip), (0, 0, -1))
    # Illustrative component placement (no drawing gives it).
    m.box("metal", "usb connector", "#b9bec4", (5.9, 7.6, 2.8), (pcb_min - 0.7 + 2.95, 0, t + 1.4))
    for y in (7.4, -7.4):
        m.box("metal", "buttons", "#aeb3b8", (3.5, 4.2, 1.4), (pcb_min + 4.0, y, t + 0.7))
        m.cylinder("plastic", "button caps", "#111111", 0.9, 0.6, (pcb_min + 4.0, y, t + 1.7))
    m.box("plastic", "chips", "#101010", (5.0, 5.0, 0.9), (pcb_min + 13.0, 3.5, t + 0.45))
    m.box("plastic", "chips", "#101010", (6.5, 3.5, 1.6), (pcb_min + 20.0, -6.0, t + 0.8))
    m.box("glass", "power led", "#ff3b30", (1.6, 0.8, 0.6), (pcb_min + 9.0, -9.5, t + 0.3))


def oled(m, dims, screen):
    w, d, h = dims
    sw, sh = screen
    m.box("pcb", "board", "#11161d", (w, d, 1.6), (0, 0, h - 1.6 - 1.6 + 0.8))
    m.box("glass", "glass", "#05070a", (sw, sh, 1.6), (0, 0, h - 0.8))
    m.box("glass", "active area", "#0d2236", (sw - 2.4, sh - 4.0, 0.02), (0, 0.6, h + 0.01))
    m.box("plastic", "flex cable", "#b5651d", (12.0, 1.6, 0.3), (0, -sh / 2 - 0.8, h - 1.6))
    # STEMMA QT (JST SH 4-pin) sockets on the underside, placed for illustration.
    for x in (-w / 2 + 3.5, w / 2 - 3.5):
        m.box("plastic", "stemma qt", "#1a1a1a", (4.25, 6.0, 2.9), (x, 0, h - 3.2 - 1.45))
    for i, name in enumerate(("gnd", "vcc", "sda", "scl")):
        m.pin(name, (-w / 2 + 3.5, -1.5 + i, h - 3.2 - 2.9), (0, 0, -1))


def break_beam(m, dims, lens_side, wires):
    w, d, h = dims
    body = d - 6.0
    sign = 1 if lens_side == "+y" else -1
    m.box("plastic", "housing", "#1c1d20", (w, body, h), (0, 0, h / 2))  # Lens and wire exit take 3 mm each end.
    lens_y = sign * (d / 2 - 1.5)
    color = "#d8dde2" if wires == 2 else "#262a33"
    m.cylinder("glass", "lens", color, 1.5, 3.0, (0, lens_y, h / 2), axis="y")
    colors = {"gnd": "#111111", "vcc": "#d0312d", "out": "#eeeeee"}
    names = ["gnd", "vcc", "out"][:wires]
    back = -sign * (d / 2 - 1.5)
    for i, name in enumerate(names):
        x = (i - (len(names) - 1) / 2) * 1.6
        m.cylinder("plastic", f"{name} wire", colors[name], 0.55, 3.0, (x, back, h / 2), axis="y")
        m.pin(name, (x, -sign * d / 2, h / 2), (0, -sign, 0))


def bme280_board(m, dims):
    w, d, h = dims
    m.box("pcb", "board", "#1f2a44", (w, d, 1.6), (0, 0, 0.8))
    # Bosch BME280 package: 2.5 x 2.5 x 0.93 mm metal lid.
    m.box("metal", "sensor", "#c2c6cb", (2.5, 2.5, 0.93), (2.5, 1.5, 1.6 + 0.465))
    m.box("plastic", "chips", "#111111", (3.0, 3.0, 1.0), (-4.0, 1.5, 2.1))
    m.cylinder("plastic", "mounting holes", "#0b0b0b", 1.25, 1.7, (-w / 2 + 2.5, d / 2 - 2.5, 0.8))
    m.cylinder("plastic", "mounting holes", "#0b0b0b", 1.25, 1.7, (w / 2 - 2.5, d / 2 - 2.5, 0.8))
    names = ["vin", "3vo", "gnd", "scl", "sdo", "sda", "cs"]
    for i, name in enumerate(names):
        x = (i - 3) * PITCH
        m.cylinder("gold", "pads", "#d4a641", 0.85, 1.7, (x, -d / 2 + 1.8, 0.8), sections=16)
        m.pin(name, (x, -d / 2 + 1.8, 1.7), (0, 0, 1))


def soil_sensor(m, dims):
    w, d, h = dims
    t = 1.6
    tip = -w / 2
    neck = tip + 8.0
    m.prism("pcb", "probe", "#202020", [(tip, 0), (neck, -d / 2 + 1), (w / 2 - 20, -d / 2), (w / 2 - 20, d / 2),
                                        (neck, d / 2 - 1)], 0, t)
    m.box("pcb", "board", "#202020", (20.0, d, t), (w / 2 - 10.0, 0, t / 2))
    m.box("plastic", "chips", "#111111", (3.0, 3.0, 0.9), (w / 2 - 11.0, 2.5, t + 0.45))
    m.box("plastic", "jst ph", "#f2f2f2", (6.0, 9.9, 4.5), (w / 2 - 3.5, 0, t + 2.25))
    for i, name in enumerate(("gnd", "vin", "sda", "scl")):
        m.pin(name, (w / 2, (i - 1.5) * 2.0, t + 2.25), (1, 0, 0))


def pump(m, dims):
    length, dia, _ = dims
    r = dia / 2
    body = length - 6.0
    m.cylinder("plastic", "body", "#d8d8d8", r, body, (-length / 2 + body / 2, 0, r), axis="x", sections=40)
    m.cylinder("plastic", "inlet", "#8c8c8c", r * 0.7, 0.6, (-length / 2 - 0.2, 0, r), axis="x")
    m.cylinder("plastic", "outlet", "#d8d8d8", 3.0, 6.0, (length / 2 - 3.0, 0, r), axis="x")
    for name, y, color in (("positive", 1.2, "#d0312d"), ("negative", -1.2, "#111111")):
        m.cylinder("plastic", f"{name} wire", color, 0.6, 2.0, (-length / 2 - 1.0, y, r + 4), axis="x")
        m.pin(name, (-length / 2 - 2.0, y, r + 4), (-1, 0, 0))


def servo(m, dims):
    w, d, h = dims
    body = h - 6.5
    m.box("plastic", "case", "#2463b0", (w, d, body), (0, 0, body / 2))
    m.cylinder("plastic", "gear tower", "#2463b0", d / 2, 3.0, (w / 2 - d / 2, 0, body + 1.5))
    m.cylinder("metal", "output spline", "#e8e8e8", 2.4, 1.6, (w / 2 - d / 2, 0, body + 3.8))
    m.box("plastic", "horn", "#f4f4f4", (18.0, 4.0, 1.6), (w / 2 - d / 2 - 4.0, 0, body + 5.4))
    for i, (name, color) in enumerate((("gnd", "#6b3d22"), ("vcc", "#d0312d"), ("signal", "#f39c12"))):
        y = (i - 1) * 1.2
        m.cylinder("plastic", f"{name} wire", color, 0.5, 2.5, (-w / 2 - 1.25, y, 4.0), axis="x")
        m.pin(name, (-w / 2 - 2.5, y, 4.0), (-1, 0, 0))


def tact_switch(m, dims, plunger):
    w, d, h = dims
    m.box("plastic", "base", "#202020", (w, d, 2.6), (0, 0, 1.3))
    m.box("metal", "cover", "#b9bdc2", (w, d, 0.9), (0, 0, 3.05))
    m.cylinder("plastic", "plunger", "#151515", plunger / 2, h - 3.5, (0, 0, 3.5 + (h - 3.5) / 2))
    for i, (x, y) in enumerate(((-w / 2 + 0.5, 2.25), (w / 2 - 0.5, 2.25), (-w / 2 + 0.5, -2.25), (w / 2 - 0.5, -2.25))):
        m.box("metal", "legs", "#c8ccd0", (0.7, 0.4, 3.5), (x, y, -1.75))
    m.pin("a", (-w / 2 + 0.5, 2.25, -3.5), (0, 0, -1))
    m.pin("b", (w / 2 - 0.5, -2.25, -3.5), (0, 0, -1))


def power_bus(m, dims):
    """Stripboard with four copper strips. Five rails fit because the fourth strip is cut at its middle hole: SDA on one
    side of the cut and SCL on the other, so the two I2C lines are not joined."""
    w, d, h = dims
    m.box("pcb", "stripboard", "#c9a46b", (w, d, 1.6), (0, 0, 0.8))
    count = int(w // PITCH)
    xs = [(i - (count - 1) / 2) * PITCH for i in range(count)]
    cut = count // 2

    def header(rail, i, y):
        m.box("gold", "header pins", "#d4a641", (0.64, 0.64, h - 1.6), (xs[i], y, 1.6 + (h - 1.6) / 2))
        m.pin(rail, (xs[i], y, h), (0, 0, 1))

    for j, rail in enumerate(["v3v3", "vin", "gnd"]):
        y = (1.5 - j) * PITCH
        m.box("metal", "copper strips", "#c07a45", (w - 1.0, 1.8, 0.05), (0, y, 0.02))
        for i in range(count):
            header(rail, i, y)
    y = -1.5 * PITCH
    left, right = -w / 2 + 0.5, w / 2 - 0.5
    gap_left, gap_right = xs[cut] - 0.75, xs[cut] + 0.75
    m.box("metal", "copper strips", "#c07a45", (gap_left - left, 1.8, 0.05), ((left + gap_left) / 2, y, 0.02))
    m.box("metal", "copper strips", "#c07a45", (right - gap_right, 1.8, 0.05), ((gap_right + right) / 2, y, 0.02))
    for i in range(cut):
        header("sda", i, y)
    for i in range(cut + 1, count):
        header("scl", i, y)


def npn_driver(m, dims):
    w, d, h = dims
    m.box("pcb", "stripboard", "#c9a46b", (w, d, 1.6), (0, 0, 0.8))
    m.cylinder("plastic", "transistor", "#151515", 2.3, h - 1.6, (-3.0, 0, 1.6 + (h - 1.6) / 2))
    m.cylinder("plastic", "resistor", "#d9c39a", 0.9, 5.0, (2.5, 2.0, 2.6), axis="x")
    m.cylinder("plastic", "diode", "#111111", 1.0, 4.0, (2.5, -2.0, 2.6), axis="x")
    m.cylinder("metal", "diode band", "#c8ccd0", 1.02, 0.6, (4.0, -2.0, 2.6), axis="x")
    for name, x in (("in", -w / 2 + 1.0), ("gnd", 0.0), ("load_n", w / 2 - 1.0)):
        m.pin(name, (x, -d / 2, 1.6), (0, -1, 0))


def build(catalog_id, dims):
    """Return (model, anchors) for a catalog part, or None when it has no display model."""
    entry = CATALOG.get(catalog_id)
    if not entry:
        return None
    m = Model()
    if catalog_id == "esp32-devkit":
        esp32_devkit(m, dims)
    elif catalog_id == "oled-128x64":
        oled(m, dims, entry.get("screen", (26.6, 19.0)))
    elif catalog_id == "ir-beam-emitter":
        break_beam(m, dims, "+y", 2)  # Faces +y: the system layout puts the emitter on the -y side of each chute.
    elif catalog_id == "ir-beam-receiver":
        break_beam(m, dims, "-y", 3)
    elif catalog_id == "bme280-board":
        bme280_board(m, dims)
    elif catalog_id == "soil-sensor-i2c":
        soil_sensor(m, dims)
    elif catalog_id == "pump-3v":
        pump(m, dims)
    elif catalog_id == "servo-sg92r":
        servo(m, dims)
    elif catalog_id == "tact-switch":
        ports = entry.get("ports") or [{"size": (6.0, 6.0)}]
        tact_switch(m, dims, ports[0]["size"][0])
    elif catalog_id == "power-bus":
        power_bus(m, dims)
    elif catalog_id == "npn-driver":
        npn_driver(m, dims)
    else:
        return None
    return m


def anchors(catalog_id, dims):
    """Local pin anchors for any catalog part. Parts without a display model get anchors along their top edge."""
    model = build(catalog_id, dims)
    if model:
        return model.anchors
    pins = list((CATALOG.get(catalog_id) or {}).get("pins", {}))
    w, d, h = dims
    return {name: [{"p": [round((i - (len(pins) - 1) / 2) * min(PITCH, w / max(len(pins), 1)), 3), round(-d / 2, 3),
                          round(h, 3)], "d": [0.0, -1.0, 0.0]}] for i, name in enumerate(pins)}
