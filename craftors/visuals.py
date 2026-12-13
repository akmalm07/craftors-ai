"""Display-only models of catalog electronics, and the 3D anchor of every pin for drawing wires.

The engineering envelope (a plain solid at the stated size) stays the part's CAD body: collisions, fit checks, STEP
export and the BOM read it. These models are for the viewer only. Each is drawn in the envelope's local frame
(x and y centred, z from 0 up), so it sits exactly where the envelope sits.

Sizes come from the sources named per model. Small details (chip positions, button placement, connector bodies) are
illustrative where no drawing gives them, and are marked as such below. Colours are representative, not specified.
"""
import numpy as np
import trimesh

from .catalog import CATALOG, M3_SHANK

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

    def annulus(self, finish, label, color, r_in, r_out, z0, z1, sections=48):
        mesh = trimesh.creation.annulus(r_min=r_in, r_max=r_out, height=z1 - z0, sections=sections)
        mesh.apply_translation((0, 0, (z0 + z1) / 2))
        self.add(finish, label, color, mesh)

    def sphere(self, finish, label, color, radius, center):
        mesh = trimesh.creation.uv_sphere(radius=radius, count=(16, 24))
        mesh.apply_translation(center)
        self.add(finish, label, color, mesh)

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


# ---------------------------------------------------------------------------------------------------------------
# Models for the rest of the catalog. Boards with a published drawing follow it (outline, pin rows, mounting holes);
# generic parts ("envelope" entries) get the typical features of their kind at the catalog size. SOURCES below says
# which is which for every model, and what is drawn for illustration only.

PICO_DATASHEET = "https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf"
NANO_DOCS = "https://docs.arduino.cc/hardware/nano"
# Raspberry Pi Pico pinout, pins 1-20 down one side and 40-21 down the other, from the Pico datasheet.
PICO_LEFT = ["gp0", "gp1", "gnd", "gp2", "gp3", "gp4", "gp5", "gnd", "gp6", "gp7", "gp8", "gp9", "gnd", "gp10",
             "gp11", "gp12", "gp13", "gnd", "gp14", "gp15"]
PICO_RIGHT = ["vbus", "vsys", "gnd", "v3v3_en", "v3v3", "adc_vref", "gp28", "agnd", "gp27", "gp26", "run", "gp22",
              "gnd", "gp21", "gp20", "gp19", "gp18", "gnd", "gp17", "gp16"]
# Arduino Nano header pins from its pinout, each list starting at the USB end.
NANO_D13_SIDE = ["d13", "v3v3", "aref", "a0", "a1", "a2", "a3", "a4", "a5", "a6", "a7", "v5", "reset", "gnd", "vin"]
NANO_D12_SIDE = ["d12", "d11", "d10", "d9", "d8", "d7", "d6", "d5", "d4", "d3", "d2", "gnd", "reset", "rx0", "tx1"]

TYPICAL = "Typical features of this kind of part at the catalog size; no specific maker's drawing."
SOURCES = {
    "esp32-devkit": {"source": DEVKITC_DRAWING, "assumed": DEVKITC["assumed"]},
    "oled-128x64": {"source": None, "assumed": [TYPICAL]},
    "ir-beam-emitter": {"source": None, "assumed": [TYPICAL]},
    "ir-beam-receiver": {"source": None, "assumed": [TYPICAL]},
    "bme280-board": {"source": None, "assumed": ["Bosch BME280 package 2.5 x 2.5 x 0.93 mm; board layout typical."]},
    "soil-sensor-i2c": {"source": None, "assumed": [TYPICAL]},
    "pump-3v": {"source": None, "assumed": [TYPICAL]},
    "servo-sg92r": {"source": None, "assumed": [TYPICAL]},
    "tact-switch": {"source": None, "assumed": [TYPICAL]},
    "power-bus": {"source": None, "assumed": ["2.54 mm stripboard pitch; four strips, the fourth cut at its middle."]},
    "npn-driver": {"source": None, "assumed": [TYPICAL]},
    "rp2040-pico": {"source": PICO_DATASHEET, "assumed": [
        "Outline 51 x 21 mm, 1 mm board, 40 castellated pins at 2.54 mm in rows 17.78 mm apart, 2.1 mm holes at "
        "47 x 11.4 mm and the pin order follow the datasheet.",
        "Chip, flash, button, LED and regulator positions are illustrative."]},
    "pico-module": {"source": PICO_DATASHEET, "assumed": ["As rp2040-pico."]},
    "arduino-nano": {"source": NANO_DOCS, "assumed": [
        "Outline 45 x 18 mm, two rows of 15 pins at 2.54 mm, 15.24 mm apart, and the pin order follow the Nano "
        "pinout; holes at the catalog positions.",
        "Header pins are drawn pointing down, as when the board plugs into a socket; chip positions are illustrative."]},
    "pi-board": {"source": None, "assumed": [
        "Raspberry Pi style: 85 x 56 mm board, holes 58 x 49 mm, 40-pin header centred between the holes along one "
        "long edge, USB and Ethernet on the short edge. Port heights are cut to the 13 mm catalog envelope (real "
        "Ethernet and USB stacks stand about 16 mm)."]},
    "tp4056-charger": {"source": None, "assumed": [
        "Typical TP4056 charger with protection: USB-C at one end, IN pads beside it, B+/B- and OUT+/OUT- pads at "
        "the far end. Pad layout varies by vendor; check the board you buy."]},
    "buck-mp1584": {"source": None, "assumed": [
        "Typical MP1584 module: IN and OUT pads at the corners, inductor, trimmer. The inductor is drawn lower than "
        "most (about 4.5 mm) to fit the 4 mm catalog envelope."]},
    "boost-mt3608": {"source": None, "assumed": [
        "Typical MT3608 module: VIN pads at one end, VOUT at the other, inductor, diode and trimmer. The multi-turn "
        "trimmer is drawn lower than the usual 10 mm to fit the 6 mm catalog envelope."]},
    "cell-18650": {"source": None, "assumed": ["18650 cell is 18.6 mm x 65 mm (standard size); holder typical."]},
    "oled-096": {"source": None, "assumed": [
        "Typical SSD1306 0.96 in module: 4-pin header GND, VCC, SCL, SDA along the top edge (the order varies by "
        "vendor); holes at the catalog positions."]},
    "bme280": {"source": None, "assumed": ["Bosch BME280 package 2.5 x 2.5 x 0.93 mm; breakout layout typical."]},
    "relay-1ch": {"source": None, "assumed": [
        "Typical 1-channel 5 V relay module: sealed relay about 19 x 15.5 x 15.3 mm, 3-way screw terminal "
        "(COM, NO, NC) at one end and a 3-pin header (VCC, GND, IN) at the other."]},
    "mcu": {"source": None, "assumed": [TYPICAL]},
    "pcb": {"source": None, "assumed": [TYPICAL]},
    "battery": {"source": None, "assumed": [TYPICAL]},
    "compact-battery": {"source": None, "assumed": [TYPICAL]},
    "sensor": {"source": None, "assumed": [TYPICAL]},
    "motor": {"source": None, "assumed": [TYPICAL]},
    "servo": {"source": None, "assumed": [TYPICAL]},
    "button": {"source": None, "assumed": [TYPICAL]},
    "switch": {"source": None, "assumed": [TYPICAL]},
    "led": {"source": None, "assumed": ["Standard 5 mm LED; the longer leg is the anode."]},
    "display": {"source": None, "assumed": [TYPICAL]},
    "connector": {"source": None, "assumed": ["Typical 2-pin wire-to-board header (JST XH style, 2.5 mm pitch)."]},
    "usb": {"source": None, "assumed": ["USB-C receptacle opening 8.94 x 3.26 mm per the USB Type-C specification; "
                                       "body typical."]},
    "speaker": {"source": None, "assumed": [TYPICAL]},
    "m3-screw": {"source": None, "assumed": ["ISO 7045 M3 x 8 pan head: 5.6 mm head, 2.4 mm tall, 8 mm shank, "
                                            "0.5 mm pitch thread. Head on top; the shank tip is the origin."]},
    "bearing": {"source": None, "assumed": ["608 bearing: 22 mm outside, 8 mm bore, 7 mm wide (standard size); shields typical."]},
}

GREEN, BLUE, PURPLE, BLACK = "#1f6f43", "#1d4f91", "#5a2d82", "#16181b"


def board(m, w, d, t, color, z0=0.0, label="board"):
    m.box("pcb", label, color, (w, d, t), (0, 0, z0 + t / 2))


def holes(m, points, z_top, radius=1.1, ring=0.6):
    """Plated mounting holes, drawn as a gold ring with a dark centre on the top face."""
    for x, y in points:
        m.cylinder("gold", "hole rings", "#d4a641", radius + ring, 0.04, (x, y, z_top + 0.02), sections=20)
        m.cylinder("plastic", "holes", "#050505", radius, 0.06, (x, y, z_top + 0.03), sections=20)


def chip(m, size, center, label="chips", color="#111111"):
    m.box("plastic", label, color, size, center)


def pads(m, names, points, z, size=(1.8, 1.8)):
    """Solder pads on the top face; the wire leaves straight up from each."""
    for name, (x, y) in zip(names, points):
        m.box("gold", "pads", "#d4a641", (size[0], size[1], 0.06), (x, y, z + 0.03))
        m.pin(name, (x, y, z + 0.06), (0, 0, 1))


def up_header(m, names, xs, y, z_board, top, label="header pins"):
    """Male header standing up from the board: a plastic strip and gold pins; wires attach at the pin tops."""
    length = len(xs) * PITCH
    m.box("plastic", "header body", "#141414", (length, 2.5, min(2.5, top - z_board - 0.5)),
          ((min(xs) + max(xs)) / 2, y, z_board + min(2.5, top - z_board - 0.5) / 2))
    for name, x in zip(names, xs):
        m.box("gold", label, "#d4a641", (0.64, 0.64, top - z_board), (x, y, (z_board + top) / 2))
        m.pin(name, (x, y, top), (0, 0, 1))


def row(count, pitch=PITCH):
    return [(i - (count - 1) / 2) * pitch for i in range(count)]


def pico(m, dims):
    w, d, h = dims
    t = 1.0
    board(m, w, d, t, GREEN)
    xs = row(20)
    for names, y in ((PICO_LEFT, -8.89), (PICO_RIGHT, 8.89)):
        edge = -d / 2 + 0.7 if y < 0 else d / 2 - 0.7
        for name, x in zip(names, xs):
            m.box("gold", "castellated pads", "#d4a641", (1.6, 1.4, t + 0.04), (x, edge, (t + 0.04) / 2))
            # Through-hole pads on the 17.78 mm row spacing; a soldered wire or header pin attaches here.
            m.cylinder("gold", "pin holes", "#d4a641", 0.85, 0.06, (x, y, t + 0.03), sections=16)
            m.cylinder("plastic", "pin holes dark", "#050505", 0.5, 0.08, (x, y, t + 0.04), sections=16)
            m.pin(name, (x, y, t + 0.06), (0, 0, 1))
    holes(m, [(-23.5, -5.7), (-23.5, 5.7), (23.5, -5.7), (23.5, 5.7)], t, 1.05)
    m.box("metal", "usb micro", "#c8ccd0", (5.0, 7.5, 2.6), (-w / 2 + 2.5, 0, t + 1.3))
    chip(m, (7.0, 7.0, 0.85), (0.5, 0, t + 0.425), "rp2040")
    chip(m, (5.0, 4.0, 0.8), (-8.0, 1.5, t + 0.4), "flash")
    m.box("plastic", "bootsel button", "#f2f2f2", (3.5, 4.5, 1.6), (-12.5, -2.5, t + 0.8))
    m.box("glass", "led", "#4cd964", (1.6, 0.8, 0.5), (-16.5, 4.0, t + 0.25))
    m.box("metal", "crystal", "#c8ccd0", (3.2, 2.5, 0.8), (6.0, 5.5, t + 0.4))
    m.box("plastic", "inductor", "#2a2a2a", (3.0, 3.0, 1.2), (10.5, -4.5, t + 0.6))
    for name, y in (("swclk", -2.54), ("gnd", 0.0), ("swdio", 2.54)):
        m.box("gold", "debug pads", "#d4a641", (1.2, 1.6, 0.06), (w / 2 - 1.5, y, t + 0.03))
        m.pin(name, (w / 2 - 1.5, y, t + 0.06), (0, 0, 1))


def arduino_nano(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, BLUE)
    xs = row(15)
    for names, y in ((NANO_D13_SIDE, -7.62), (NANO_D12_SIDE, 7.62)):
        header_pins(m, xs, y, 0.0)
        for name, x in zip(names, xs):
            m.cylinder("gold", "pads", "#d4a641", 0.85, 0.06, (x, y, t + 0.03), sections=16)
            m.pin(name, (x, y, -8.5), (0, 0, -1))
    holes(m, [(-21.6, -7.6), (-21.6, 7.6), (21.6, -7.6), (21.6, 7.6)], t, 0.7, 0.2)
    m.box("metal", "usb mini", "#c8ccd0", (9.2, 7.7, 3.9), (-w / 2 + 4.6, 0, t + 1.95))
    chip(m, (7.0, 7.0, 1.2), (6.0, 0, t + 0.6), "atmega328p")
    chip(m, (5.0, 4.0, 1.5), (-6.5, 0, t + 0.75), "usb bridge")
    m.box("metal", "crystal", "#c8ccd0", (3.2, 2.5, 0.8), (13.0, 3.0, t + 0.4))
    m.box("plastic", "reset button", "#f2f2f2", (3.0, 4.0, 1.8), (0.5, 0, t + 0.9))
    for i, color in enumerate(("#4cd964", "#ff3b30", "#ffcc00", "#ff3b30")):
        m.box("glass", "leds", color, (1.6, 0.8, 0.5), (-12.0 + i * 2.2, -4.0, t + 0.25))
    chip(m, (6.5, 3.5, 1.6), (17.0, -2.5, t + 0.8), "regulator")


def pi_board(m, dims):
    w, d, h = dims
    t = 1.4
    board(m, w, d, t, GREEN)
    holes(m, [(-29, -24.5), (-29, 24.5), (29, -24.5), (29, 24.5)], t, 1.35)
    # 40-pin header, 2 x 20, centred between the holes and on their line along the +y edge.
    xs = [x - 10.0 for x in row(20)]
    m.box("plastic", "header body", "#141414", (20 * PITCH, 2 * PITCH, 2.5), (-10.0, 24.5, t + 1.25))
    numbers = {1: "v3v3", 2: "v5", 6: "gnd", 7: "gpio"}
    for n in range(1, 41):
        x, y = xs[(n - 1) // 2], 24.5 - PITCH / 2 if n % 2 else 24.5 + PITCH / 2
        m.box("gold", "header pins", "#d4a641", (0.64, 0.64, 8.5), (x, y, t + 4.25))
        m.pin(numbers.get(n, f"pin{n}"), (x, y, t + 8.5), (0, 0, 1))
    # Short edge (+x): two USB stacks and Ethernet, cut to the envelope height.
    top = h - t
    for y, size, label in ((-16.0, (17.0, 13.5, top), "usb stacks"), (1.5, (17.0, 13.5, top), "usb stacks"),
                           (19.5, (21.0, 16.0, top), "ethernet")):
        m.box("metal", label, "#c8ccd0", size, (w / 2 - size[0] / 2, y, t + top / 2))
    for y in (-16.0, 1.5):
        m.box("plastic", "usb tongues", "#1d4f91", (0.2, 11.0, 1.5), (w / 2 - 0.09, y, t + top * 0.3))
        m.box("plastic", "usb tongues", "#1d4f91", (0.2, 11.0, 1.5), (w / 2 - 0.09, y, t + top * 0.72))
    # Long edge (-y): USB-C power, two micro HDMI, audio.
    for x, size, label in ((-31.0, (9.0, 7.5, 3.2), "usb c"), (-17.5, (6.5, 7.5, 3.0), "micro hdmi"),
                           (-4.0, (6.5, 7.5, 3.0), "micro hdmi")):
        m.box("metal", label, "#c8ccd0", size, (x, -d / 2 + size[1] / 2, t + size[2] / 2))
    m.box("plastic", "audio jack", "#151515", (7.0, 12.0, 6.0), (11.0, -d / 2 + 6.0, t + 3.0))
    m.box("metal", "soc", "#b9bdc2", (15.0, 15.0, 1.6), (-12.0, 2.0, t + 0.8))
    chip(m, (14.0, 10.0, 1.0), (6.0, 4.0, t + 0.5), "ram")
    chip(m, (6.0, 6.0, 1.0), (22.0, 6.0, t + 0.5), "usb controller")
    for x in (-30.0, -2.0):
        m.box("plastic", "fpc connectors", "#e8e8e8", (2.5, 22.0, 5.0), (x, -2.0, t + 2.5))


def mcu_board(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, BLACK)
    xs = row(int((w - 6) // PITCH))
    names = ["v3v3", "gnd", "sda", "scl"]
    up_header(m, names + [f"io{i}" for i in range(len(xs) - 4)], xs, d / 2 - 1.5, t, h)
    up_header(m, [f"io{i + 40}" for i in range(len(xs))], xs, -d / 2 + 1.5, t, h)
    chip(m, (7.0, 7.0, 0.9), (2.0, 0, t + 0.45), "microcontroller")
    m.box("metal", "usb c", "#c8ccd0", (7.4, 9.0, 3.2), (-w / 2 + 3.7, 0, t + 1.6))
    m.box("metal", "crystal", "#c8ccd0", (3.2, 2.5, 0.8), (9.0, 3.5, t + 0.4))
    m.box("plastic", "buttons", "#f2f2f2", (3.0, 4.0, 1.6), (15.0, -3.0, t + 0.8))
    m.box("glass", "led", "#4cd964", (1.6, 0.8, 0.5), (15.0, 4.5, t + 0.25))


def carrier_pcb(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, GREEN)
    holes(m, [(-22, -13), (22, -13), (-22, 13), (22, 13)], t, 1.6)
    pads(m, ["v3v3", "gnd", "sda", "signal"], [(x, -d / 2 + 2.5) for x in row(4)], t)
    chip(m, (4.0, 4.0, 0.35), (-6.0, 3.0, t + 0.175))
    chip(m, (2.0, 1.25, 0.35), (4.0, 3.0, t + 0.175), "passives", "#5a4632")
    chip(m, (2.0, 1.25, 0.35), (7.0, 3.0, t + 0.175), "passives", "#5a4632")
    for i in range(6):  # Traces, for scale.
        m.box("metal", "traces", "#2c8a57", (18.0, 0.3, 0.02), (0, -6.0 + i * 1.2, t + 0.01))


def pouch(m, dims):
    w, d, h = dims
    pcb = min(5.0, w * 0.14)
    cell = w - pcb
    m.box("metal", "pouch", "#c9ccd2", (cell, d, h - 0.6), (-w / 2 + cell / 2, 0, (h - 0.6) / 2))
    m.box("metal", "pouch seal", "#b3b7be", (cell - 1.0, d - 1.0, 0.6), (-w / 2 + cell / 2, 0, h - 0.3))
    m.box("pcb", "protection board", GREEN, (pcb, d * 0.8, 1.0), (w / 2 - pcb / 2, 0, h / 2))
    for name, y, color in (("positive", 1.4, "#d0312d"), ("negative", -1.4, "#111111")):
        m.cylinder("plastic", f"{name} wire", color, 0.6, 3.0, (w / 2 + 1.5 - 0.01, y, h / 2), axis="x")
        m.pin(name, (w / 2 + 3.0, y, h / 2), (1, 0, 0))


def small_sensor(m, dims, names):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, PURPLE)
    m.box("metal", "sensor", "#c2c6cb", (2.5, 2.5, 0.93), (1.5, 1.5, t + 0.465))
    chip(m, (2.0, 1.25, 0.5), (-2.5, 2.0, t + 0.25), "regulator")
    m.cylinder("plastic", "holes", "#050505", 1.0, 0.06, (-w / 2 + 2.2, d / 2 - 2.2, t + 0.03), sections=16)
    xs = row(len(names))
    up_header(m, names, xs, -d / 2 + 1.5, t, h)


def dc_motor(m, dims):
    w, d, h = dims
    r = min(w, d) / 2
    cap, shaft = 3.0, 5.0
    m.cylinder("plastic", "end cap", "#16181b", r, cap, (0, 0, cap / 2), sections=40)
    m.cylinder("metal", "can", "#b9bdc2", r, h - cap - shaft, (0, 0, cap + (h - cap - shaft) / 2), sections=40)
    m.cylinder("metal", "bushing", "#d4a641", 3.5, 1.2, (0, 0, h - shaft + 0.6))
    m.cylinder("metal", "shaft", "#e0e3e6", 1.0, shaft - 1.2, (0, 0, h - (shaft - 1.2) / 2))
    for name, x in (("positive", 6.0), ("negative", -6.0)):
        m.box("metal", "terminals", "#d4a641", (1.6, 0.3, 2.4), (x, 0, 1.2))
        m.box("plastic", f"{name} mark", "#d0312d" if name == "positive" else "#111111", (1.2, 1.2, 0.05),
              (x, 3.0, 0.02))
        m.pin(name, (x, 0, 0), (0, 0, -1))


def slide_switch(m, dims):
    w, d, h = dims
    body = h - 2.5
    m.box("metal", "shell", "#c8ccd0", (w, d, body), (0, 0, body / 2))
    m.box("plastic", "actuator", "#151515", (2.0, 2.0, h - body), (-1.5, 0, body + (h - body) / 2))
    for i, x in enumerate((-2.5, 0.0, 2.5)):
        m.box("metal", "legs", "#c8ccd0", (0.6, 0.3, 3.5), (x, 0, -1.75))
    m.pin("throw", (-2.5, 0, -3.5), (0, 0, -1))
    m.pin("common", (0.0, 0, -3.5), (0, 0, -1))


def led(m, dims):
    w, d, h = dims
    r = min(w, d) / 2
    m.cylinder("glass", "flange", "#c0262d", r, 1.0, (0, 0, 0.5))
    m.cylinder("glass", "epoxy", "#e0353d", r * 0.94, h - r * 0.94 - 1.0, (0, 0, 1.0 + (h - r * 0.94 - 1.0) / 2))
    m.sphere("glass", "epoxy", "#e0353d", r * 0.94, (0, 0, h - r * 0.94))
    for name, x, length in (("anode", 1.27, 9.0), ("cathode", -1.27, 7.5)):
        m.box("metal", "legs", "#c8ccd0", (0.5, 0.5, length), (x, 0, -length / 2))
        m.pin(name, (x, 0, -length), (0, 0, -1))


def oled_module(m, dims, names):
    w, d, h = dims
    t = 1.2
    board(m, w, d, t, BLUE)
    holes(m, [(-11.5, -11.5), (-11.5, 11.5), (11.5, -11.5), (11.5, 11.5)], t, 1.0)
    m.box("glass", "glass", "#05070a", (w - 0.6, d * 0.72, h - t - 0.2), (0, -1.6, t + (h - t - 0.2) / 2))
    m.box("glass", "active area", "#0d2236", (w - 4.6, d * 0.72 - 8.0, 0.02), (0, -0.6, h - 0.19))
    xs = row(len(names))
    y = d / 2 - 1.6
    header_pins(m, xs, y, 0.0)
    for name, x in zip(names, xs):
        m.cylinder("gold", "pads", "#d4a641", 0.85, 0.06, (x, y, t + 0.03), sections=16)
        m.pin(name, (x, y, -8.5), (0, 0, -1))


def tp4056(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, BLUE)
    m.box("metal", "usb c", "#c8ccd0", (7.35, 8.94, 3.2), (-w / 2 + 3.68, 0, t + 1.6))
    chip(m, (4.9, 3.9, 1.5), (0.5, 2.5, t + 0.75), "tp4056")
    chip(m, (3.0, 3.0, 1.1), (4.5, -3.5, t + 0.55), "protection")
    chip(m, (3.0, 3.0, 1.0), (8.0, -3.5, t + 0.5), "mosfet")
    m.box("glass", "leds", "#ff3b30", (1.6, 0.8, 0.5), (-5.0, 5.5, t + 0.25))
    m.box("glass", "leds", "#2d7ff9", (1.6, 0.8, 0.5), (-5.0, -5.5, t + 0.25))
    pads(m, ["vbus", "gnd"], [(-w / 2 + 8.8, 6.5), (-w / 2 + 8.8, -6.5)], t)
    pads(m, ["out_p", "bat_p", "bat_n", "out_n"], [(w / 2 - 1.6, 6.5), (w / 2 - 1.6, 2.2), (w / 2 - 1.6, -2.2),
                                                   (w / 2 - 1.6, -6.5)], t, (2.2, 2.6))


def buck(m, dims):
    w, d, h = dims
    t = 1.2
    board(m, w, d, t, BLUE)
    m.box("plastic", "inductor", "#2a2a2a", (5.8, 5.2, h - t), (-1.0, 0, t + (h - t) / 2))
    chip(m, (2.9, 2.8, 1.1), (4.5, 3.5, t + 0.55), "mp1584")
    m.box("plastic", "trimmer", "#1d6fd1", (3.0, 3.0, 1.6), (5.0, -3.5, t + 0.8))
    m.box("metal", "trimmer screw", "#d9d9d9", (1.6, 0.4, 0.1), (5.0, -3.5, t + 1.65))
    for x in (-6.5, 7.5):
        chip(m, (3.2, 1.6, 1.6), (x, 0, t + 0.8), "capacitors", "#c9a46b")
    pads(m, ["in_p", "in_n"], [(-w / 2 + 1.5, d / 2 - 1.8), (-w / 2 + 1.5, -d / 2 + 1.8)], t, (2.2, 2.6))
    pads(m, ["out_p", "out_n"], [(w / 2 - 1.5, d / 2 - 1.8), (w / 2 - 1.5, -d / 2 + 1.8)], t, (2.2, 2.6))


def boost(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, BLUE)
    m.box("plastic", "trimmer", "#1d6fd1", (9.5, 4.8, h - t), (-6.0, 4.5, t + (h - t) / 2))
    m.cylinder("metal", "trimmer screw", "#d9b44a", 1.0, 0.6, (-11.0, 4.5, t + (h - t) - 1.0), axis="x")
    m.box("plastic", "inductor", "#2a2a2a", (4.0, 4.0, 3.0), (3.0, -3.0, t + 1.5))
    chip(m, (3.0, 1.7, 1.1), (-4.0, -3.5, t + 0.55), "mt3608")
    chip(m, (4.3, 2.6, 2.2), (9.5, 2.5, t + 1.1), "diode")
    m.box("metal", "diode band", "#c8ccd0", (0.6, 2.62, 2.22), (8.0, 2.5, t + 1.1))
    for x in (-12.0, 13.5):
        chip(m, (3.2, 1.6, 1.6), (x, -4.0, t + 0.8), "capacitors", "#c9a46b")
    pads(m, ["in_p", "in_n"], [(-w / 2 + 1.6, 3.0), (-w / 2 + 1.6, -3.0)], t, (2.2, 2.6))
    pads(m, ["out_p", "out_n"], [(w / 2 - 1.6, 3.0), (w / 2 - 1.6, -3.0)], t, (2.2, 2.6))


def cell_holder(m, dims):
    w, d, h = dims
    base, wall = 1.2, 1.2
    m.box("plastic", "holder", "#16181b", (w, d, base), (0, 0, base / 2))
    for y in (-d / 2 + wall / 2, d / 2 - wall / 2):
        m.box("plastic", "holder", "#16181b", (w - 2 * wall, wall, h * 0.55), (0, y, h * 0.55 / 2))
    for x in (-w / 2 + wall / 2, w / 2 - wall / 2):
        m.box("plastic", "holder", "#16181b", (wall, d, h * 0.8), (x, 0, h * 0.8 / 2))
    r = 9.3
    m.cylinder("plastic", "cell wrap", "#2463b0", r, 65.0, (0, 0, h - r - 0.05), axis="x", sections=40)
    m.cylinder("metal", "positive cap", "#c8ccd0", 3.0, 1.0, (32.5 + 0.5, 0, h - r - 0.05), axis="x")
    m.cylinder("metal", "spring", "#c8ccd0", 4.0, w / 2 - wall - 32.5, (-(w / 2 - wall + 32.5) / 2, 0, h - r - 0.05),
               axis="x")
    for name, x in (("positive", w / 2 - wall / 2), ("negative", -w / 2 + wall / 2)):
        m.box("metal", "terminals", "#c8ccd0", (0.4, 3.0, 4.0), (x, 0, -0.0 + 2.0))
        m.pin(name, (x, 0, 0), (0, 0, -1))


def relay_module(m, dims):
    w, d, h = dims
    t = 1.6
    board(m, w, d, t, BLUE)
    holes(m, [(-22, -10.5), (22, -10.5), (-22, 10.5), (22, 10.5)], t, 1.5)
    m.box("plastic", "relay", "#1d6fd1", (19.0, 15.5, 15.3), (3.0, 1.0, t + 7.65))
    m.box("plastic", "terminal block", "#2a73d9", (7.5, 15.0, 10.0), (w / 2 - 3.75, 0, t + 5.0))
    for name, y in (("nc", -5.0), ("com", 0.0), ("no", 5.0)):
        m.cylinder("metal", "terminal screws", "#c8ccd0", 1.4, 0.4, (w / 2 - 3.75, y, t + 10.2))
        m.box("plastic", "wire entries", "#0b0b0b", (0.2, 3.0, 3.0), (w / 2 - 0.09, y, t + 3.0))
        m.pin(name, (w / 2, y, t + 3.0), (1, 0, 0))
    for name, y in (("vcc", PITCH), ("gnd", 0.0), ("in", -PITCH)):
        m.box("gold", "header pins", "#d4a641", (0.64, 0.64, 8.5), (-w / 2 + 2.5, y, t + 4.25))
        m.pin(name, (-w / 2 + 2.5, y, t + 8.5), (0, 0, 1))
    m.box("plastic", "header body", "#141414", (2.5, 3 * PITCH, 2.5), (-w / 2 + 2.5, 0, t + 1.25))
    chip(m, (3.0, 1.5, 1.1), (-12.0, -7.0, t + 0.55), "transistor")
    m.cylinder("plastic", "diode", "#111111", 1.0, 4.0, (-12.0, 6.0, t + 1.0), axis="x")
    m.box("glass", "leds", "#ff3b30", (1.6, 0.8, 0.5), (-17.0, -9.0, t + 0.25))


def jst_connector(m, dims):
    w, d, h = dims
    m.box("plastic", "housing", "#efe9dc", (w, d, h), (0, 0, h / 2))
    m.box("plastic", "cavity", "#3a352c", (w - 1.6, d - 2.0, 0.05), (0, 0.4, h - 0.02))
    m.box("plastic", "key", "#d8d1c2", (2.0, 0.3, h - 1.0), (0, -d / 2 + 0.15, (h - 1.0) / 2))
    for name, x in (("a", -1.25), ("b", 1.25)):
        m.box("gold", "contacts", "#d4a641", (0.64, 0.64, h - 0.8), (x, 0.4, (h - 0.8) / 2 + 0.4))
        m.box("metal", "legs", "#c8ccd0", (0.64, 0.64, 3.4), (x, 0.4, -1.7))
        m.pin(name, (x, 0.4, h), (0, 0, 1))


def usb_c(m, dims):
    w, d, h = dims
    t = 3.26
    m.box("metal", "shell", "#c8ccd0", (8.94 - t, d, t), (0, 0, t / 2))
    for x in (-(8.94 - t) / 2, (8.94 - t) / 2):
        m.cylinder("metal", "shell", "#c8ccd0", t / 2, d, (x, 0, t / 2), axis="y", sections=24)
    m.box("plastic", "opening", "#0b0b0b", (7.6, 0.05, 2.0), (0, -d / 2 + 0.02, t / 2))
    m.box("plastic", "tongue", "#2a2a2a", (5.6, 0.06, 0.7), (0, -d / 2 + 0.04, t / 2))
    m.box("metal", "tabs", "#c8ccd0", (0.6, 1.2, h - t), (-w / 2 + 0.3, d / 2 - 1.5, t + (h - t) / 2))
    m.box("metal", "tabs", "#c8ccd0", (0.6, 1.2, h - t), (w / 2 - 0.3, d / 2 - 1.5, t + (h - t) / 2))
    for name, x in (("vbus", -1.25), ("gnd", 1.25)):
        m.box("gold", "contacts", "#d4a641", (0.5, 0.8, 0.2), (x, d / 2 - 0.4, 0.1))
        m.pin(name, (x, d / 2, 0.1), (0, 1, 0))


def speaker(m, dims):
    w, d, h = dims
    r = min(w, d) / 2
    m.cylinder("metal", "magnet", "#8f949a", r * 0.42, h * 0.55, (0, 0, h * 0.275), sections=36)
    m.annulus("metal", "frame", "#2a2d31", r - 1.2, r, h * 0.35, h, sections=56)
    m.cylinder("plastic", "cone", "#1c1c1c", r - 1.2, 0.3, (0, 0, h - 1.0), sections=56)
    m.annulus("plastic", "surround", "#3a3a3a", r - 2.8, r - 1.2, h - 0.9, h - 0.4, sections=56)
    m.cylinder("plastic", "dust cap", "#2b2b2b", r * 0.3, 0.6, (0, 0, h - 0.5), sections=36)
    for name, y in (("positive", 2.5), ("negative", -2.5)):
        m.box("gold", "terminals", "#d4a641", (2.0, 1.6, 0.3), (r - 2.2, y, h * 0.35 + 0.15))
        m.pin(name, (r - 2.2, y, h * 0.35 + 0.3), (0, 0, 1))


def thread(major, pitch, z0, z1, steps=48):
    """A closed helical thread: the radius follows a 60-degree V profile that advances one pitch per turn."""
    major = major / 2  # Diameters in, radii from here on.
    minor = major - 1.0825 * pitch / 2  # ISO metric external thread: minor diameter = major - 1.0825 P.
    angles = np.linspace(0, 2 * np.pi, steps, endpoint=False)
    rows = int(round((z1 - z0) / (pitch / 8))) + 1
    zs = np.linspace(z0, z1, rows)
    phase = (zs[:, None] / pitch - angles[None, :] / (2 * np.pi)) % 1.0
    radius = minor + (major - minor) * (1 - np.abs(2 * phase - 1))  # Triangle wave between minor and major.
    taper = np.clip((zs - z0) / (2 * pitch), 0.35, 1.0)[:, None]  # The first turns run out toward the tip.
    radius = minor + (radius - minor) * taper
    x, y = radius * np.cos(angles), radius * np.sin(angles)
    vertices = np.column_stack([x.ravel(), y.ravel(), np.repeat(zs, steps)])
    faces = []
    for r in range(rows - 1):
        for c in range(steps):
            a, b = r * steps + c, r * steps + (c + 1) % steps
            faces += [(a, b, b + steps), (a, b + steps, a + steps)]
    bottom, top = len(vertices), len(vertices) + 1
    vertices = np.vstack([vertices, [(0, 0, z0), (0, 0, z1)]])
    for c in range(steps):
        faces.append((bottom, (c + 1) % steps, c))
        last = (rows - 1) * steps
        faces.append((top, last + c, last + (c + 1) % steps))
    return trimesh.Trimesh(vertices, np.array(faces), process=True)


def m3_screw(m, dims):
    """Shank tip at z = 0, head on top, as the CAD screw (craftors.geometry) and every placement assume."""
    w, d, h = dims
    shank = M3_SHANK
    head = max(1.6, h - shank)
    tip = 0.3
    m.add("metal", "thread", "#b4b9bf", thread(3.0, 0.5, tip, shank + 0.05))
    m.cylinder("metal", "thread", "#b4b9bf", 1.15, tip, (0, 0, tip / 2), sections=24)
    # Pan head: a short cylinder with a rounded crown (a squashed sphere cap), then a cross recess.
    side = head * 0.55
    m.cylinder("metal", "head", "#c8ccd1", w / 2, side, (0, 0, shank + side / 2), sections=48)
    t = np.linspace(0, np.pi / 2, 12)
    profile = np.array([(0.0, 0.0)] + [((w / 2) * np.cos(a), (head - side) * np.sin(a)) for a in t[:-1]]
                       + [(0.0, head - side)])
    crown = trimesh.creation.revolve(profile, sections=48)
    if crown.volume < 0:
        crown.invert()
    crown.apply_translation((0, 0, shank + side))
    m.add("metal", "head", "#c8ccd1", crown)
    for size in ((2.9, 0.62), (0.62, 2.9)):
        m.box("plastic", "cross recess", "#2a2d31", (*size, 0.05), (0, 0, shank + head + 0.005))


def bearing(m, dims):
    w, d, h = dims
    r = min(w, d) / 2
    m.annulus("metal", "outer ring", "#c3c7cc", r - 2.0, r, 0, h)
    m.annulus("metal", "inner ring", "#c3c7cc", 4.0, 6.3, 0, h)
    for z0, z1 in ((0.3, 0.6), (h - 0.6, h - 0.3)):
        m.annulus("plastic", "shields", "#22252a", 6.3, r - 2.0, z0, z1)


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
    elif catalog_id in ("rp2040-pico", "pico-module"):
        pico(m, dims)
    elif catalog_id == "arduino-nano":
        arduino_nano(m, dims)
    elif catalog_id == "pi-board":
        pi_board(m, dims)
    elif catalog_id == "mcu":
        mcu_board(m, dims)
    elif catalog_id == "pcb":
        carrier_pcb(m, dims)
    elif catalog_id in ("battery", "compact-battery"):
        pouch(m, dims)
    elif catalog_id == "sensor":
        small_sensor(m, dims, ["vcc", "gnd", "sda"])
    elif catalog_id == "bme280":
        small_sensor(m, dims, ["vin", "gnd", "scl", "sda"])
    elif catalog_id == "motor":
        dc_motor(m, dims)
    elif catalog_id == "servo":
        servo(m, dims)
    elif catalog_id == "button":
        tact_switch(m, dims, 6.0)
    elif catalog_id == "switch":
        slide_switch(m, dims)
    elif catalog_id == "led":
        led(m, dims)
    elif catalog_id == "display":
        oled_module(m, dims, ["gnd", "vcc", "sda"])
    elif catalog_id == "oled-096":
        oled_module(m, dims, ["gnd", "vcc", "scl", "sda"])
    elif catalog_id == "tp4056-charger":
        tp4056(m, dims)
    elif catalog_id == "buck-mp1584":
        buck(m, dims)
    elif catalog_id == "boost-mt3608":
        boost(m, dims)
    elif catalog_id == "cell-18650":
        cell_holder(m, dims)
    elif catalog_id == "relay-1ch":
        relay_module(m, dims)
    elif catalog_id == "connector":
        jst_connector(m, dims)
    elif catalog_id == "usb":
        usb_c(m, dims)
    elif catalog_id == "speaker":
        speaker(m, dims)
    elif catalog_id == "m3-screw":
        m3_screw(m, dims)
    elif catalog_id == "bearing":
        bearing(m, dims)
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
