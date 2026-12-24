"""Electromechanical synthesis from one engineering specification.

A SystemRequest lists the functions a product needs (counted item slots, a display, sensors, a pump, a servo dispenser,
buttons). synthesize() turns it into one deterministic plan: requirements with acceptance criteria, the parts, the
controller pin map and nets, the power budget, the firmware configuration and the enclosure layout. The CAD
graph, wiring, BOM, firmware and checks are all derived from that plan, so they cannot disagree. Editing the
request regenerates every artifact.

Enclosure layout (millimeters, Z-up, origin at the center of the base underside):
- Item slots sit in a row along X above a shared bin. Each item (coin, token, card...) has a top slot and a vertical
  chute whose face is the XZ plane. An IR break-beam pair sits in pockets on either side of each chute and shines
  along Y, through the item's face, so a passing item covers the whole aperture. Item sizes are never built in: the
  request carries each item's measured size and the source it came from.
- Electronics share a bay at +X, behind a partition the items cannot pass. The controller sits on a carrier above
  the removable base with its USB port at the +X wall; a display stands behind a window in the front (-Y) wall.
- External sensors and pumps leave through a cable hole in the back (+Y) wall.

Approximations are listed in plan["assumptions"] and become findings that require a physical check.
"""
from functools import cache
import json
import math
import re

from . import parts as _parts  # noqa: F401  Registers verified part records in the catalog.
from .catalog import CATALOG, M3_HEAD, M3_SHANK
from .engineering_types import SystemRequest
from .parts import ESP32_PINS, FLASH, STRAPPING, sourcing

I2C_ADDRESS = {"oled-128x64": 0x3C, "bme280-board": 0x77, "soil-sensor-i2c": 0x36}

WALL, TOP, BASE, FIT = 2.4, 3.0, 4.0, 0.3
SLOT_MARGIN = (1.5, 1.0)  # Slot length and width over item width and thickness.
CHUTE_MARGIN = (3.0, 2.0)  # Chute is wider than the slot so an item that enters falls freely.
CHUTE_WALL, CHUTE_LEN = 1.6, 36.0
POCKET = (10.0, 20.0, 8.0)  # Break-beam housing envelope: X, Y (along the beam), Z.
POCKET_FIT = 0.3
BEAM_ABOVE_BLOCK = 12.0
APERTURE_R = 1.6
BIN_HEIGHT = 40.0
PARTITION, PARTITION_GAP = 2.4, 0.6  # The gap under the partition is below the 0.8 mm minimum item thickness.
CARRIER_H, CARRIER_LEDGE, CARRIER_W = 18.0, 3.0, 5.0  # The board rests 18 mm up so header pins and jumpers clear.
BAY_X = 64.0
SCREW_BOSS_R, PILOT_R, CLEAR_R, HEAD_R = 4.0, 1.25, 1.7, 3.2
USB_OPENING = (12.0, 8.0)
CABLE_HOLE_R = 4.0
USB_SOURCE_MA = 500.0  # USB 2.0 default port current.
# When the peak load exceeds a USB port, the plan switches to a dedicated 5 V supply on the same Micro-USB input.
SUPPLY_5V = {"limit_ma": 2500.0, "item": "5 V 2.5 A switching power supply with Micro-USB cable",
             "manufacturer": "Adafruit Industries", "mpn": "1995", "supplier": "https://www.adafruit.com/product/1995",
             "verified": {"output": "5V DC up to 2.5 A (ships as 5.25 V since July 2018)", "plug": "Micro USB",
                          "input": "110V-220V AC", "cable": "at least 1.5 m"},
             "assumed": ["Listed out of stock on 2026-12-10 (also sold via DigiKey); any 5 V >= 2 A Micro-USB supply "
                         "works.", "The servo current passes through the DevKitC 5V pin; check the board's USB "
                         "input path tolerates the servo stall current on the bench."]}
RAIL_3V3_LIMIT_MA = 300.0  # Design limit for the DevKitC 3V3 rail; the regulator rating is an assumption.


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:24] or "item"


def items_of(block):
    """The block's items in slot order. Every item must come with its size; none are assumed."""
    if block.kind != "item_input":
        return []
    if not block.items:
        raise ValueError("item_input needs each item's name, width_mm and thickness_mm. State the sizes or research "
                         "them, with a source.")
    return list(block.items)


def requirement(key, text, acceptance, block=None):
    return {"id": key, "text": text, "acceptance": acceptance, "block": block}


@cache
def _synthesize(payload):
    return _plan(SystemRequest.model_validate_json(payload))


def synthesize(request):
    """The deterministic engineering plan for a SystemRequest. Raises ValueError when it cannot be built."""
    return json.loads(json.dumps(_synthesize(request.model_dump_json())))


def _plan(request):
    blocks = list(request.blocks)
    carrier = request.interconnect == "carrier_pcb"
    kinds = [block.kind for block in blocks]
    if kinds.count("display") > 1:
        raise ValueError("Use one display block.")
    items = [item for block in blocks for item in items_of(block)]
    if len(items) > 6:
        raise ValueError("This layout supports up to six item slots.")
    if len({slug(item.name) for item in items}) != len(items):
        raise ValueError("Give each item slot a different name.")
    valued = [block for block in blocks if block.kind == "item_input"]
    value_format = {"prefix": valued[0].value_prefix or "", "decimals": valued[0].value_decimals} if valued else None
    if valued and any((b.value_prefix or "", b.value_decimals) != (value_format["prefix"], value_format["decimals"])
                      for b in valued):
        raise ValueError("Item blocks must share one value unit.")
    requirements, parts, pins, assumptions = [], [], [], []
    free = {mode: list(values) for mode, values in ESP32_PINS.items() if isinstance(values, list)}
    used = set()

    def take(mode):
        for pin in free[mode]:
            if pin not in used:
                used.add(pin)
                return pin
        raise ValueError(f"The ESP32 DevKitC has no free {mode.replace('_', ' ')} pin left. Remove a function.")

    def add(part_id, catalog_id, block, role, position=(0, 0, 0), rotation=(0, 0, 0)):
        parts.append({"id": part_id, "catalog_id": catalog_id, "block": block, "role": role,
                      "position": position, "rotation": rotation})

    def wire(part_id, pin, controller_pin, net, mode):
        pins.append({"part": part_id, "pin": pin, "controller": "controller", "controller_pin": controller_pin,
                     "net": net, "mode": mode})

    add("controller", "esp32-devkit", None, "controller")
    i2c = []
    firmware = {"items": [], "value_format": value_format, "display": False, "temperature": None, "soil": None, "pump": None, "servo": None,
                "buttons": []}
    for index, block in enumerate(blocks):
        tag = f"{block.kind}-{index + 1}"
        if block.kind == "item_input":
            listed = items_of(block)
            requirements.append(requirement(
                f"req-{tag}", f"{len(listed)} slots, one per item: {', '.join(item.name for item in listed)}.",
                "Each item passes its slot and chute into the bin without touching the CAD (Boolean check).", tag))
            requirements.append(requirement(
                f"req-{tag}-sense", "Detect each inserted item.",
                "Each chute has a break-beam pair whose aperture the item fully covers, wired to its own GPIO, "
                "and the firmware counts one item per beam break (host test).", tag))
            if any(item.value for item in listed):
                requirements.append(requirement(
                    f"req-{tag}-value", "Keep the total value of the inserted items.",
                    "The firmware adds each slot's stated value per counted item and formats the total (host test).",
                    tag))
            for item in listed:
                key = slug(item.name)
                emitter, receiver = f"beam-tx-{key}", f"beam-rx-{key}"
                add(emitter, "ir-beam-emitter", tag, f"{item.name} slot emitter")
                add(receiver, "ir-beam-receiver", tag, f"{item.name} slot receiver")
                pin = take("input_pullup")
                wire(receiver, "out", pin, f"ITEM_{key.upper().replace('-', '_')}", "input_pullup")
                firmware["items"].append({"name": item.name, "key": key, "value": item.value, "pin": pin})
                if item.source_url:
                    assumptions.append(f"{item.name}: {item.width_mm:g} x {item.thickness_mm:g} mm from "
                                       f"{item.source_url}; check real items against the slot.")
                else:
                    assumptions.append(f"{item.name}: {item.width_mm:g} x {item.thickness_mm:g} mm has no recorded "
                                       "source; measure real items before printing.")
        elif block.kind == "display":
            requirements.append(requirement(f"req-{tag}", "Show the product's state on a display.",
                                             "The display is wired to the I2C bus, visible through a front window "
                                             "that covers the stated screen area, and driven by the firmware.", tag))
            add("display", "oled-128x64", tag, "display")
            i2c.append("display")
            firmware["display"] = True
        elif block.kind == "temperature_sensor":
            requirements.append(requirement(f"req-{tag}", "Measure the air temperature.",
                                             "A BME280 board on the I2C bus, ventilated by wall slots; readings at "
                                             "the sample interval (host test of the alert logic).", tag))
            add("temperature", "bme280-board", tag, "temperature sensor")
            i2c.append("temperature")
            firmware["temperature"] = {"interval_s": block.interval_s or 5, "alert_c": block.threshold}
        elif block.kind == "soil_moisture_sensor":
            requirements.append(requirement(f"req-{tag}", "Measure soil moisture.",
                                             "A capacitive I2C soil sensor whose cable leaves through the back-wall "
                                             "cable hole.", tag))
            add("soil", "soil-sensor-i2c", tag, "soil sensor")
            i2c.append("soil")
            firmware["soil"] = {"interval_s": block.interval_s or 10, "dry": block.threshold or 500}
        elif block.kind == "water_pump":
            requirements.append(requirement(f"req-{tag}", "Water the plant automatically.",
                                             "A pump switched by a low-side driver on its own GPIO; the firmware "
                                             "waters below the dry threshold, stops at the run limit and waits "
                                             "between runs (host test).", tag))
            add("pump", "pump-3v", tag, "pump")
            add("pump-driver", "npn-driver", tag, "pump driver")
            pin = take("output")
            wire("pump-driver", "in", pin, "PUMP", "output")
            firmware["pump"] = {"pin": pin, "run_s": block.run_s or 5, "min_gap_s": 600}
        elif block.kind == "servo_dispenser":
            requirements.append(requirement(f"req-{tag}", "Dispense food on a schedule.",
                                             "A servo on its own PWM GPIO opens the hopper gate for a set time at "
                                             "each feeding period (host test of the schedule).", tag))
            add("servo", "servo-sg92r", tag, "dispenser servo")
            pin = take("output")
            wire("servo", "signal", pin, "SERVO", "output")
            firmware["servo"] = {"pin": pin, "interval_s": block.interval_s or 8 * 3600, "open_ms": 700}
        elif block.kind == "button":
            for number in range(block.count):
                part_id = f"button-{len(firmware['buttons']) + 1}"
                add(part_id, "tact-switch", tag, f"{block.purpose or 'general'} button")
                pin = take("input_pullup")
                wire(part_id, "a", pin, f"BUTTON_{len(firmware['buttons']) + 1}", "input_pullup")
                firmware["buttons"].append({"pin": pin, "purpose": block.purpose or "general"})
            requirements.append(requirement(f"req-{tag}", f"{block.count} push button(s) for "
                                             f"{(block.purpose or 'general').replace('_', ' ')}.",
                                             "Each button is reachable through the front wall and read on its own "
                                             "GPIO with a pull-up.", tag))
    if firmware["items"] and not firmware["display"]:
        assumptions.append("No display was requested: the total is reported on the USB serial port.")
    if firmware["pump"] and not firmware["soil"]:
        raise ValueError("Automatic watering needs a soil_moisture_sensor block.")
    if firmware["items"]:
        assumptions.append("Each slot is sized for its item and counts every object that breaks its beam; it does "
                           "not identify items, so a smaller item pushed through a larger slot counts at that slot's "
                           "value.")
    if firmware["items"] and not any(b["purpose"] == "reset_total" for b in firmware["buttons"]):
        assumptions.append("The total is reset over USB serial (send 'reset') after emptying the box; no reset "
                           "button was requested.")
    addresses = {}
    for part_id in i2c:
        catalog_id = next(row["catalog_id"] for row in parts if row["id"] == part_id)
        address = I2C_ADDRESS[catalog_id]
        if address in addresses:
            raise ValueError(f"I2C address 0x{address:02X} is used by {addresses[address]} and {part_id}.")
        addresses[address] = part_id
        wire(part_id, "sda", ESP32_PINS["i2c"]["sda"], "I2C_SDA", "i2c")
        wire(part_id, "scl", ESP32_PINS["i2c"]["scl"], "I2C_SCL", "i2c")
    if not carrier:
        add("power-bus", "power-bus", None, "power bus strip")
    nets = power_nets(parts, "controller" if carrier else "power-bus")
    power = budget(parts)
    layout = enclosure(parts, items, firmware, {"parts": parts, "pins": pins, "nets": nets} if carrier else None)
    if carrier:
        requirements.append(requirement("req-carrier", "Connect the modules through a carrier circuit board.",
                                        "Every net of the pin map is routed in copper with no shorts, and the board's "
                                        "clearances meet the fabrication rules (exact geometric checks).", None))
        assumptions.append("The carrier board fits the Espressif ESP32-DevKitC V4: two 19-pin rows 25.4 mm apart. Many "
                           "ESP32 boards have other row spacings or pin orders and do not fit. Measure yours first.")
    requirements.append(requirement("req-power", "Run from USB power.",
                                    f"Total load stays within the {power['usb_limit_ma']:g} mA 5 V source and the 3V3 rail "
                                    f"stays under {RAIL_3V3_LIMIT_MA:g} mA.", None))
    requirements.append(requirement("req-enclosure", "Enclose and mount every part.",
                                    "Printed parts compile watertight, touch each other, and no part intersects "
                                    "another (OCCT Boolean checks); the USB port is reachable.", None))
    return {"name": request.name, "material": request.material, "requirements": requirements, "parts": parts,
            "pins": pins, "nets": nets, "i2c": {f"0x{key:02X}": value for key, value in addresses.items()},
            "power": power, "firmware": firmware, "layout": layout, "assumptions": assumptions}


HEADER_PINS = {"v3v3": 1, "vin": 1, "gnd": 3}  # DevKitC header: one 3V3, one 5V, three GND pins.
BUS_POSITIONS = 12  # Positions per rail on the power bus strip.


def power_nets(parts, hub="power-bus"):
    """Supply and ground connections. Servos take 5 V from VIN (USB); everything else runs from 3V3.

    One jumper fits one header pin, so every supply and ground runs to a power bus strip, which takes one wire
    per rail from the board. On a carrier board the hub is the controller itself: copper joins the rail."""
    nets = []
    rails = set()
    for row in parts:
        if row["id"] in {"controller", "power-bus"}:
            continue
        pins = CATALOG[row["catalog_id"]]["pins"]
        supply = next((pin for pin in ("vcc", "vin") if pin in pins), None)
        if supply:
            rail = "vin" if row["catalog_id"] == "servo-sg92r" else "v3v3"
            rails.add(rail)
            nets.append({"part": row["id"], "pin": supply, "peer": hub, "peer_pin": rail,
                         "net": "VIN_5V" if rail == "vin" else "3V3"})
        if "gnd" in pins:
            rails.add("gnd")
            nets.append({"part": row["id"], "pin": "gnd", "peer": hub, "peer_pin": "gnd", "net": "GND"})
        if row["catalog_id"] == "pump-3v":
            rails.add("v3v3")
            nets.append({"part": row["id"], "pin": "positive", "peer": hub, "peer_pin": "v3v3", "net": "3V3"})
        if row["catalog_id"] == "tact-switch":
            # The switch shorts its signal leg to ground; the GPIO's internal pull-up holds it high otherwise.
            rails.add("gnd")
            nets.append({"part": row["id"], "pin": "b", "peer": hub, "peer_pin": "gnd", "net": "GND"})
    for rail in sorted(rails) if hub == "power-bus" else ():
        nets.append({"part": "power-bus", "pin": rail, "controller_pin": rail,
                     "net": {"vin": "VIN_5V", "v3v3": "3V3", "gnd": "GND"}[rail]})
    for row in parts:
        if row["catalog_id"] == "pump-3v":
            nets.append({"part": "pump-driver", "pin": "load_n", "peer": row["id"], "peer_pin": "negative",
                         "net": "PUMP_LOW"})
    return nets


def budget(parts):
    rows = []
    for row in parts:
        data = CATALOG[row["catalog_id"]]
        if row["id"] == "power-bus":
            continue
        if row["id"] == "controller":
            # The generated firmware turns Wi-Fi and Bluetooth off, so the radio's transmit peak does not apply.
            rows.append({"part": row["id"], "rail": "5V", "average_ma": data["current_ma"],
                         "peak_ma": data["peak_no_radio_ma"], "basis": data["peak_no_radio_basis"]})
            continue
        rail = "VIN_5V" if row["catalog_id"] == "servo-sg92r" else "3V3"
        rows.append({"part": row["id"], "rail": rail, "average_ma": data.get("current_ma", 0),
                     "peak_ma": data.get("peak_ma", data.get("current_ma", 0))})
    rail_3v3 = sum(row["peak_ma"] for row in rows if row["rail"] == "3V3")
    total_peak = sum(row["peak_ma"] for row in rows)
    supply = SUPPLY_5V if total_peak > USB_SOURCE_MA else None
    return {"supply": supply, "loads": rows, "rail_3v3_peak_ma": round(rail_3v3, 1), "usb_peak_ma": round(total_peak, 1),
            "usb_average_ma": round(sum(row["average_ma"] for row in rows), 1),
            "usb_limit_ma": supply["limit_ma"] if supply else USB_SOURCE_MA, "rail_3v3_limit_ma": RAIL_3V3_LIMIT_MA,
            "method": "Sum of stated or budgeted module currents; 3V3 loads also count against USB because the "
                      "board regulates them from USB 5 V. Regulator loss is ignored."}


def enclosure(parts, items, firmware, wiring=None):
    """Enclosure dimensions and the position of every interface, in assembly millimeters.

    wiring holds the parts, pins and nets when a carrier board connects them; its connectors set the depth."""
    columns = []
    for item in items:
        width, thickness = item.width_mm, item.thickness_mm
        chute = (width + CHUTE_MARGIN[0], thickness + CHUTE_MARGIN[1])
        columns.append({"item": slug(item.name), "name": item.name, "width_mm": width, "thickness": thickness,
                        "length": item.length_mm or width,
                        "slot": (round(width + SLOT_MARGIN[0], 2), round(thickness + SLOT_MARGIN[1], 2)),
                        "chute": (round(chute[0], 2), round(chute[1], 2)), "width": chute[0] + 2 * CHUTE_WALL})
    # The chute is long enough that an item has fully entered it before it reaches the beam.
    chute_len = max([CHUTE_LEN, *(column["length"] + BEAM_ABOVE_BLOCK + 2 for column in columns)])
    bin_x = sum(column["width"] for column in columns) + 2.0 if columns else 0.0
    half_gap = max((column["chute"][1] / 2 for column in columns), default=0)
    pocket_inner = half_gap + CHUTE_WALL
    pocket_outer = pocket_inner + POCKET[1] + POCKET_FIT * 2
    block_half = pocket_outer + CHUTE_WALL
    soil_or_pump = firmware["soil"] or firmware["pump"]
    inner_y = math.ceil(max(2 * block_half, 44.0))
    if wiring:
        from .pcb import depth as carrier_depth
        inner_y, board_half = carrier_depth(wiring, inner_y)
    inner_x = bin_x + (PARTITION if columns else 0) + BAY_X
    height = BASE + BIN_HEIGHT + chute_len + TOP if columns else 0
    display = any(row["catalog_id"] == "oled-128x64" for row in parts)
    controller_top = BASE + CARRIER_H + 1.6 + 9.0
    if display:
        height = max(height, controller_top + 2 + 26.7 + TOP + 1)
    height = max(height, controller_top + 6 + TOP)
    if firmware["temperature"]:
        height = max(height, controller_top + 1.5 + 14.0 + TOP + 1)
    # Buttons sit in a row on the front wall above the controller, below the display when there is one.
    button_z = controller_top + 8.0
    if firmware["buttons"]:
        height = max(height, button_z + 7.0 + 1.0 + (26.7 + 0.2 if display else 0) + TOP)
    height = math.ceil(height)
    width, depth = math.ceil(inner_x + 2 * WALL), math.ceil(inner_y + 2 * WALL)
    inner_x, inner_y = width - 2 * WALL, depth - 2 * WALL
    left = -inner_x / 2
    x = left + 1.0
    for column in columns:
        column["x"] = round(x + column["width"] / 2, 3)
        x += column["width"]
    block_bottom = height - TOP - chute_len
    bay_left = left + bin_x + (PARTITION if columns else 0)
    controller_x = inner_x / 2 - FIT - CARRIER_W - 27.5 + CARRIER_LEDGE  # Carrier post ends at the base edge.
    layout = {
        "width": width, "depth": depth, "height": height, "inner": [inner_x, inner_y], "wall": WALL, "top": TOP,
        "base": BASE, "fit": FIT, "columns": columns, "bin": [left, left + bin_x] if columns else None,
        "block_bottom": block_bottom, "chute_len": chute_len, "beam_z": block_bottom + BEAM_ABOVE_BLOCK, "pocket": [pocket_inner, pocket_outer],
        "block_half": block_half, "partition_x": left + bin_x + PARTITION / 2 if columns else None,
        "bay": [bay_left, inner_x / 2],
        "controller": {"x": round(controller_x, 3), "y": 0.0, "z": BASE + CARRIER_H + 0.05, "rotation": 180},
        "usb": {"y": 0.0, "z": round(BASE + CARRIER_H + 0.05 + 3.0, 3), "size": USB_OPENING},
        # Bosses overlap the walls by 0.4 mm: a boss exactly tangent to a wall leaves non-manifold edges.
        "screws": [(round(left + SCREW_BOSS_R - 0.4, 3), round(-inner_y / 2 + SCREW_BOSS_R - 0.4, 3)),
                   (round(inner_x / 2 - SCREW_BOSS_R + 0.4, 3), round(inner_y / 2 - SCREW_BOSS_R + 0.4, 3))],
        "cable_hole": None,
        "bus": {"x": round(controller_x, 3), "y": round(inner_y / 2 - 6.5, 3), "z": BASE + 0.05},
    }
    if wiring:
        from .pcb import STACK, THICKNESS
        top = BASE + CARRIER_H - STACK
        layout["carrier"] = {"x": layout["controller"]["x"], "y": 0.0, "z": round(top - THICKNESS, 3),
                             "top": round(top, 3), "half": board_half,
                             "bosses": [[round(x - controller_x, 3), y, SCREW_BOSS_R] for x, y in layout["screws"]]}
        layout["bus"] = None
    if display:
        center_x = (bay_left + inner_x / 2) / 2
        z_center = height - TOP - 0.2 - 26.7 / 2
        layout["display"] = {"x": round(center_x, 3), "y": round(-inner_y / 2 + 0.1 + 6.2, 3), "z": round(z_center, 3),
                             "window": [28.6, 21.0]}
    if soil_or_pump:
        layout["cable_hole"] = {"x": round((bay_left + inner_x / 2) / 2 - 12, 3), "z": round(BASE + (20 if wiring else 8), 3),
                                "radius": CABLE_HOLE_R}  # Above the carrier board when there is one.
    if firmware["temperature"]:
        shelf_z = round(controller_top + 1.5, 3)  # Above the controller, against the back wall.
        layout["vents"] = {"x": round(bay_left + 10, 3), "z": shelf_z, "count": 4, "pitch": 6.0}
        layout["temperature"] = {"x": round(bay_left + 10 + 9, 3), "y": round(inner_y / 2 - 9.0 - 1.0, 3),
                                 "z": shelf_z}
    if firmware["pump"]:
        # Clear of the corner screw boss.
        layout["driver"] = {"x": round(bay_left + 22, 3), "y": round(-inner_y / 2 + 4.6, 3), "z": BASE}
        if wiring:  # Soldered on the board, under the controller.
            layout["driver"] = {"x": round(controller_x + 5.21, 3), "y": 0.0, "z": layout["carrier"]["top"]}
    if firmware["buttons"]:
        layout["buttons"] = [{"x": round(bay_left + 10 + 16 * i, 3), "z": round(button_z, 3)}
                             for i in range(len(firmware["buttons"]))]
    return layout


def build(request, product=None):
    """A ProductSpec whose graph, wiring and engineering derive from the request."""
    from .designs import hardware
    from .engineering_types import EngineeringSpec
    from .schema import Component, Connection, DesignGraph, Feature, ProductSpec
    plan = synthesize(request)
    L = plan["layout"]
    material = plan["material"]
    W, D, H = L["width"], L["depth"], L["height"]
    ix, iy = L["inner"]

    def box(w, d, h, x=0, y=0, z=0, cut=False):
        return Feature(operation="cutout" if cut else "box", dimensions=(round(w, 3), round(d, 3), round(h, 3)),
                       at=(round(x, 3), round(y, 3), round(z, 3)))

    def cyl(r, h, x, y, z, cut=False, direction="z"):
        return Feature(operation="hole" if cut else "cylinder", radius=r, dimensions=(2 * r, 2 * r, round(h, 3)),
                       at=(round(x, 3), round(y, 3), round(z, 3)), direction=direction)

    shell = [box(W, D, H), box(ix, iy, H - TOP + 1, z=-1, cut=True)]
    columns = L["columns"]
    if columns:
        left, right = L["bin"]
        center = (left + right) / 2
        zb = L["block_bottom"]
        shell.append(box(right - left, 2 * L["block_half"], L["chute_len"] + 0.5, center, 0, zb))
        for column in columns:
            shell.append(box(*column["slot"], TOP + 2, column["x"], 0, H - TOP - 1, cut=True))
            shell.append(box(*column["chute"], L["chute_len"] + 1, column["x"], 0, zb - 1, cut=True))
        inner, outer = L["pocket"]
        pocket_h = BEAM_ABOVE_BLOCK + POCKET[2] / 2 + POCKET_FIT + 1
        for sign in (-1, 1):  # Pockets stop 0.4 mm short of the end walls so no cut face is coplanar with them.
            shell.append(box(right - left - 0.8, outer - inner, pocket_h, center, sign * (inner + outer) / 2, zb - 1,
                             cut=True))
        for column in columns:
            shell.append(cyl(APERTURE_R, 2 * inner + 2, column["x"], -(inner + 1), L["beam_z"], cut=True, direction="y"))
        px = L["partition_x"]
        bottom = BASE + PARTITION_GAP
        shell.append(box(PARTITION, iy, H - TOP - bottom + 0.5, px, 0, bottom))
        shell.append(box(PARTITION + 2, 8, 8, px, 0, zb - 10, cut=True))  # Sensor wires pass into the bay.
    for x, y in L["screws"]:
        shell.append(cyl(SCREW_BOSS_R, 12, x, y, BASE))
        shell.append(cyl(PILOT_R, 10.5, x, y, BASE - 0.5, cut=True))
    usb = L["usb"]
    shell.append(box(WALL + 2, usb["size"][0], usb["size"][1], ix / 2 + WALL / 2, usb["y"], usb["z"] - usb["size"][1] / 2,
                     cut=True))
    if display := L.get("display"):
        x, z = display["x"], display["z"]
        shell.append(box(display["window"][0], WALL + 2, display["window"][1], x, -(iy / 2 + WALL / 2),
                         z - display["window"][1] / 2, cut=True))
        rail_z = z - 26.7 / 2 - 1
        for sign in (-1, 1):
            shell.append(box(2.0, 8.0, H - TOP - rail_z + 0.5, x + sign * (29.2 / 2 + FIT + 1.0), -iy / 2 + 4.0, rail_z))
            shell.append(box(3.0, 1.6, H - TOP - rail_z + 0.5, x + sign * (29.2 / 2 + FIT - 0.5), -iy / 2 + 7.4, rail_z))
    if hole := L.get("cable_hole"):
        shell.append(cyl(hole["radius"], WALL + 2, hole["x"], iy / 2 - 1, hole["z"], cut=True, direction="y"))
    if vents := L.get("vents"):
        for i in range(vents["count"]):
            shell.append(box(2.0, WALL + 2, 14.0, vents["x"] + i * vents["pitch"], iy / 2 + WALL / 2, vents["z"],
                             cut=True))
    if sensor := L.get("temperature"):
        shell.append(box(28.0, 20.0, 2.0, sensor["x"], sensor["y"] + 0.5, sensor["z"] - 2.0))  # Sensor shelf.
    for button in L.get("buttons", []):
        shell.append(cyl(3.6, WALL + 2, button["x"], -(iy / 2 + WALL + 1), button["z"], cut=True, direction="y"))
        for sign in (-1, 1):  # Side arms and a backstop hold the switch against the wall.
            shell.append(box(2.0, 10.6, 14.0, button["x"] + sign * 7.3, -iy / 2 + 5.3 - 0.01, button["z"] - 7.0))
        shell.append(box(16.6, 2.0, 14.0, button["x"], -iy / 2 + 9.6, button["z"] - 7.0))
    base = [box(ix - 2 * FIT, iy - 2 * FIT, BASE)]
    for x, y in L["screws"]:
        base.append(cyl(CLEAR_R, BASE + 2, x, y, -1, cut=True))
        base.append(cyl(HEAD_R, 2.4, x, y, -0.01, cut=True))
    controller = L["controller"]
    cx = controller["x"]
    carrier = L.get("carrier")
    if carrier:
        from .pcb import HOLES, HOLE_D, PITCH, STACK, THICKNESS, X_MAX, X_MIN, place
        for x, y in HOLES:
            base.append(cyl(3.5, carrier["z"] - BASE + 0.5 - 0.02, cx + x, y, BASE - 0.5))
            base.append(cyl(PILOT_R, carrier["z"] - 2.5 + 1, cx + x, y, 2.5, cut=True))  # 1.5 mm floor remains.
    for sign in (-1, 1) if not carrier else ():
        post_x = cx + sign * (27.5 - CARRIER_LEDGE + CARRIER_W / 2)
        base.append(box(CARRIER_W, 30.0, CARRIER_H + (2.8 if sign < 0 else 0) + 0.5, post_x, 0, BASE - 0.5))
        if sign < 0:  # The antenna end is captured in a notch; the USB end rests on its ledge.
            notch_w = CARRIER_LEDGE + FIT
            base.append(box(notch_w, 28.6, 1.6 + 0.4, cx - 27.5 - FIT + notch_w / 2, 0, BASE + CARRIER_H - 0.15, cut=True))
    driver = L.get("driver")
    components = [
        Component(id="shell", name="Enclosure shell", shape="custom", material=material, features=shell,
                  dimensions=(W, D, H)),
        Component(id="base", name="Removable base", shape="custom", material=material, features=base,
                  dimensions=(ix, iy, BASE), dependencies=["shell"]),
    ]
    for index, (x, y) in enumerate(L["screws"], 1):
        screw = hardware("m3-screw", f"screw-{index}", (x, y, M3_SHANK + M3_HEAD), f"M3 x 8 base screw {index}")
        screw.rotation = (180, 0, 0)  # Head down, flush in the 2.4 mm base counterbore.
        components.append(screw)
    placed = {"controller": ((cx, controller["y"], controller["z"]), (0, 0, 180))}
    for column in columns:
        inner, outer = L["pocket"]
        y = (inner + outer) / 2
        z = L["beam_z"] - POCKET[2] / 2
        placed[f"beam-tx-{column['item']}"] = ((column["x"], -y, z), (0, 0, 0))
        placed[f"beam-rx-{column['item']}"] = ((column["x"], y, z), (0, 0, 0))
    if carrier:
        placement = place(plan, carrier["half"], [tuple(b) for b in carrier["bosses"]])
        half = carrier["half"]
        features = [box(X_MAX - X_MIN, 2 * half, THICKNESS, (X_MAX + X_MIN) / 2, 0)]
        for bx, by, r in carrier["bosses"]:  # The same corner notches as the board outline.
            sx, sy = (1 if bx > 0 else -1), (1 if by > 0 else -1)
            edge_x, nx, ny = (X_MAX if sx > 0 else X_MIN), bx - sx * (r + 0.4), by - sy * (r + 0.4)
            if [round(nx, 3), round(ny, 3)] in [list(p) for p in placement["outline"]]:
                features.append(box(abs(edge_x - nx) + 1, abs(half - abs(ny)) + 1, THICKNESS + 2,
                                    (edge_x + nx + sx) / 2, (sy * half + ny + sy) / 2, -1, cut=True))
        features += [cyl(HOLE_D / 2, THICKNESS + 2, x, y, -1, cut=True) for x, y in HOLES]
        for item in placement["footprints"]:
            if item["kind"] == "header":  # Sockets reach the controller; module headers show their plastic base.
                tall = STACK if item["part"] == "controller" else 2.5
                features.append(box(item["body"][0], 2.5, tall + 0.1, *item["at"], THICKNESS - 0.1))
        components.append(Component(id="carrier-pcb", name="Carrier circuit board", shape="custom", material="PCB",
                                    color="#1d6b4a", features=features, printable=False, dependencies=["base"],
                                    position=(cx, 0, carrier["z"]), dimensions=(X_MAX - X_MIN, 2 * half, THICKNESS)))
        if len(plan["parts"]) + len(components) + len(HOLES) <= 32:
            for index, (x, y) in enumerate(HOLES, 1):
                components.append(hardware("m3-screw", f"pcb-screw-{index}",
                                           (round(cx + x, 3), y, round(carrier["top"] - M3_SHANK, 3)),
                                           f"M3 x 8 board screw {index}"))
    else:
        placed["power-bus"] = ((L["bus"]["x"], L["bus"]["y"], L["bus"]["z"]), (0, 0, 0))
    if display:
        placed["display"] = ((display["x"], display["y"], display["z"]), (90, 0, 0))
    if sensor:
        placed["temperature"] = ((sensor["x"], sensor["y"], sensor["z"]), (0, 0, 0))
    if driver:
        placed["pump-driver"] = ((driver["x"], driver["y"], driver["z"] + 0.05), (0, 0, 0))
    for index, button in enumerate(L.get("buttons", []), 1):
        placed[f"button-{index}"] = ((button["x"], -iy / 2 + 8.5 - 0.0, button["z"]), (90, 0, 0))
    outside = -W / 2 - 50
    if any(row["id"] == "soil" for row in plan["parts"]):
        placed["soil"] = ((outside, 30, 0), (0, 0, 0))
    if any(row["id"] == "pump" for row in plan["parts"]):
        placed["pump"] = ((outside, -30, 0), (0, 0, 0))
    if any(row["id"] == "servo" for row in plan["parts"]):
        placed["servo"] = ((outside, 0, 0), (0, 0, 0))
    for row in plan["parts"]:
        position, rotation = placed.get(row["id"], ((0, 0, 0), (0, 0, 0)))
        part = hardware(row["catalog_id"], row["id"], tuple(round(v, 3) for v in position), row["role"].capitalize())
        part.rotation = rotation
        components.append(part)
    connections = []
    for row in plan["pins"]:
        connections.append(Connection(component_a="controller", pin_a=row["controller_pin"],
                                      component_b=row["part"], pin_b=row["pin"]))
    for row in plan["nets"]:
        if "peer" in row:
            connections.append(Connection(component_a=row["part"], pin_a=row["pin"],
                                          component_b=row["peer"], pin_b=row["peer_pin"]))
        else:
            connections.append(Connection(component_a="controller", pin_a=row["controller_pin"],
                                          component_b=row["part"], pin_b=row["pin"]))
    previous = product.engineering if product else EngineeringSpec()
    engineering = previous.model_copy(update={
        "subsystems": ["mechanical", "electronics", "firmware"], "system": request, "firmware": None,
        "companion": None, "protocol": None, "assembly_steps": assembly(plan)[:24],
        "open_issues": [], "verification_tests": []})
    return ProductSpec(
        name=plan["name"][:80], family="custom", description=f"{plan['name']}: synthesized from "
        f"{len(request.blocks)} functional block(s) with an ESP32 controller and USB power.",
        requirements=[row["text"][:260] for row in plan["requirements"]][:16],
        assumptions=[text[:260] for text in plan["assumptions"]][:16],
        **({"environment": product.environment, "fabrication": product.fabrication} if product else {}),
        graph=DesignGraph(components=components, connections=connections), engineering=engineering)


def assembly(plan):
    L = plan["layout"]
    steps = ["Print the enclosure shell upside down (top plate on the bed) and the base flat. "
             f"Use {plan['material']}, 0.2 mm layers, 3 perimeters."]
    if L["columns"]:
        steps.append("Push each break-beam emitter into the pocket on the front (-Y) side of its chute and the "
                     "matching receiver into the back pocket, lenses facing the aperture. Secure each with a drop of "
                     "hot glue; keep glue off the aperture.")
        steps.append("Route the sensor wires down out of the pockets and through the hole in the partition into the "
                     "electronics bay.")
    if L.get("display"):
        steps.append("Slide the display up between the front rails, screen facing the window, until it stops "
                     "against the top. Fix its lower edge with hot glue.")
    if L.get("temperature"):
        steps.append("Glue the BME280 board on the shelf beside the back-wall vents, sensor facing the vents.")
    if L.get("cable_hole"):
        steps.append("Pass the external sensor and pump cables through the back-wall cable hole and add a strain "
                     "relief knot inside.")
    if L.get("carrier"):
        steps += [
            "Order the board from electronics/pcb/fabrication.zip (2 layers, 1.6 mm FR-4, 1 oz copper). Before "
            "soldering, check with a multimeter that 3V3, 5V and GND are not shorted.",
            "Solder the low parts first (electronics/pcb/assembly.csv), then the pin headers, then the two 19-pin "
            "sockets. Plug the DevKitC into the sockets while soldering so they stay parallel. The cathode band of D1, "
            "the flat side of Q1 and the + lead of C1 must match the silkscreen.",
            "Fix the board to the four posts on the base with M3 x 8 screws, then plug in the ESP32 DevKitC with its "
            "antenna at the end marked ANT and its USB port at the end marked USB.",
            "Connect each module to its labeled header with female jumper wires, following electronics/pcb/cables.csv. "
            "Match the pin names: module boards order their pins differently."]
    else:
        steps.append("Wire every connection in electronics/pin-map.csv with female jumper wires on the DevKitC header "
                     "pins. Connect each supply to the rail named in the net column.")
        steps.append("Slide the ESP32 DevKitC sideways into the carrier: antenna end under the notch, USB end on the "
                     "ledge facing the opening. Fix the USB end with a cable tie or hot glue.")
    steps.append("Flash the firmware over USB (firmware/README.md), then check every function with the bench tests "
                 "in validation/feasibility.md before closing the box.")
    steps.append("Fit the base into the shell and fasten it with two M3 x 8 thread-forming screws into the corner "
                 "bosses.")
    return steps


def bom(plan):
    """Bill of materials grouped by orderable item, with supplier, MPN and what is verified or assumed."""
    rows = {}
    for row in plan["parts"]:
        data = CATALOG[row["catalog_id"]]
        key = data.get("sold_as") or row["catalog_id"]
        entry = rows.setdefault(key, {
            "item": "IR break-beam sensor pair (emitter + receiver)" if key == "ir-beam-pair" else data["name"],
            "quantity": 0, **sourcing(row["catalog_id"]), "catalog_ids": []})
        if key == "ir-beam-pair":
            if row["catalog_id"] == "ir-beam-emitter":
                entry["quantity"] += 1
        else:
            entry["quantity"] += 1
        entry["catalog_ids"] = sorted({*entry["catalog_ids"], row["catalog_id"]})
    L = plan["layout"]
    carrier = L.get("carrier")
    if carrier:
        from .pcb import HOLES, THICKNESS, X_MAX, X_MIN, cables, parts_list
        rows.pop("npn-driver", None)  # Its three parts are listed one by one below.
        rows["carrier-pcb"] = {
            "item": f"Carrier circuit board, 2 layers, {X_MAX - X_MIN:g} x {2 * carrier['half']:g} x {THICKNESS} mm, 1 oz",
            "quantity": 1, "manufacturer": "Standard process, any two-layer PCB fabricator",
            "mpn": "electronics/pcb/fabrication.zip", "supplier": None, "datasheet": None, "verified": {},
            "assumed": ["Fabricators set a minimum order quantity, often five boards."], "catalog_ids": ["carrier-pcb"]}
        for item in parts_list(plan):
            rows[f"board-{item['mpn']}"] = {
                "item": f"{item['item']} ({', '.join(item['refs'])})", "quantity": item["quantity"],
                "manufacturer": "Standard part, any maker", "mpn": item["mpn"], "supplier": None, "datasheet": None,
                "verified": {}, "assumed": ["Check that the P2N2222A variant is not supplied: its pin order is reversed."]
                if item["mpn"] == "PN2222A" else [], "catalog_ids": ["carrier-part"]}
    rows["m3-screw"] = {"item": "M3 x 8 thread-forming pan-head screw for plastic",
                        "quantity": len(L["screws"]) + (len(HOLES) if carrier else 0),
                        "manufacturer": "Standard part", "mpn": "ISO 7045 M3x8 or thread-forming equivalent",
                        "supplier": None, "datasheet": "https://www.iso.org/standard/53587.html", "verified": {},
                        "assumed": ["Any M3 x 8 pan head screw; the 2.5 mm pilot hole suits thread-forming screws."],
                        "catalog_ids": ["m3-screw"]}
    wires = len(cables(plan)) if carrier else len(plan["pins"]) + sum(1 for row in plan["nets"])
    rows["jumpers"] = {"item": "Female jumper wire, 150 mm", "quantity": wires, "manufacturer": "Standard part",
                       "mpn": "Dupont female-female 2.54 mm, 150 mm", "supplier": None, "datasheet": None,
                       "verified": {}, "assumed": ["One jumper per connection; break-beam leads may need a 2.54 mm "
                                                    "female housing crimped on."], "catalog_ids": []}
    supply = plan["power"].get("supply")
    if supply:
        rows["usb"] = {"item": supply["item"], "quantity": 1, "manufacturer": supply["manufacturer"],
                       "mpn": supply["mpn"], "supplier": supply["supplier"], "datasheet": supply["supplier"],
                       "verified": supply["verified"], "assumed": supply["assumed"], "catalog_ids": ["supply-5v"]}
    else:
        rows["usb"] = {"item": "USB cable, Micro-B, and a 5 V USB supply (500 mA or more)", "quantity": 1,
                       "manufacturer": "Standard part", "mpn": "USB 2.0 A to Micro-B", "supplier": None,
                       "datasheet": None, "verified": {}, "assumed": [], "catalog_ids": []}
    rows["filament"] = {"item": f"{plan['material']} filament for the shell and base", "quantity": 1,
                        "manufacturer": "Any", "mpn": f"1.75 mm {plan['material']}", "supplier": None, "datasheet": None,
                        "verified": {}, "assumed": [], "catalog_ids": []}
    return list(rows.values())


def shared_bus_pins(plan):
    """Controller pins that more than one I2C device connects to: they are wired through the bus strip. A carrier
    board joins them in copper, so none need a strip."""
    if plan["layout"].get("carrier"):
        return set()
    count = {}
    for row in plan["pins"]:
        if row["mode"] == "i2c":
            count[row["controller_pin"]] = count.get(row["controller_pin"], 0) + 1
    return {pin for pin, n in count.items() if n > 1}


def pin_rows(plan):
    """Physical wires: one per header pin. A shared I2C line runs from the header to a bus strip rail."""
    shared = shared_bus_pins(plan)
    rows = []
    for row in plan["pins"]:
        pin = row["controller_pin"]
        if pin in shared:
            rows.append({"net": row["net"], "from": f"{row['part']}.{row['pin']}", "to": f"power-bus.{row['pin']}",
                         "mode": row["mode"]})
        else:
            rows.append({"net": row["net"], "from": f"controller.{pin}", "to": f"{row['part']}.{row['pin']}",
                         "mode": row["mode"]})
    for pin in sorted(shared):
        name = next(row for row in plan["pins"] if row["controller_pin"] == pin)
        rows.append({"net": name["net"], "from": f"controller.{pin}", "to": f"power-bus.{name['pin']}",
                     "mode": "i2c"})
    for row in plan["nets"]:
        if "peer" in row:
            rows.append({"net": row["net"], "from": f"{row['part']}.{row['pin']}", "to": f"{row['peer']}.{row['peer_pin']}",
                         "mode": "power"})
        else:
            rows.append({"net": row["net"], "from": f"controller.{row['controller_pin']}",
                         "to": f"{row['part']}.{row['pin']}", "mode": "power"})
    return rows


def electrical_checks(plan):
    """Pin capability, conflicts, bus addresses and the power budget. Returns check rows."""
    checks = []
    signals = [row for row in plan["pins"] if row["mode"] != "i2c"]
    seen = {}
    for row in signals:
        pin = row["controller_pin"]
        problems = []
        if pin in seen:
            problems.append(f"also drives {seen[pin]}")
        if pin in STRAPPING:
            problems.append("is a strapping pin")
        if pin in FLASH:
            problems.append("connects to the SPI flash")
        if row["mode"] == "output" and pin in ESP32_PINS["input_only"]:
            problems.append("is input only")
        if row["mode"] == "input_pullup" and pin in ESP32_PINS["input_only"]:
            problems.append("has no internal pull-up")
        seen[pin] = row["part"]
        checks.append({"code": "SYS_PIN_ASSIGNMENT", "status": "FAIL" if problems else "PASS",
                       "message": f"{row['net']} on {pin.upper()} for {row['part']}" +
                                  (f": {pin.upper()} {', '.join(problems)}." if problems else " is a free, capable GPIO."),
                       "source_url": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/peripherals/gpio.html"})
    bus = [row for row in plan["pins"] if row["mode"] == "i2c"]
    for pin in sorted({row["controller_pin"] for row in bus}):
        problems = [text for flag, text in ((pin in STRAPPING, "is a strapping pin"), (pin in FLASH, "connects to "
                    "the SPI flash"), (pin in seen, f"also drives {seen.get(pin)}")) if flag]
        net = next(row["net"] for row in bus if row["controller_pin"] == pin)
        checks.append({"code": "SYS_PIN_ASSIGNMENT", "status": "FAIL" if problems else "PASS",
                       "message": f"{net} on {pin.upper()}, the ESP32 Arduino default I2C pin" +
                                  (f": {pin.upper()} {', '.join(problems)}." if problems else ", is free."),
                       "source_url": "https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/peripherals/i2c.html"})
    load = {}
    for row in plan["nets"]:
        if row.get("peer") == "power-bus":
            load[row["peer_pin"]] = load.get(row["peer_pin"], 0) + 1
    for row in pin_rows(plan):
        if row["to"].startswith("power-bus.") and row["mode"] == "i2c" and not row["from"].startswith("controller."):
            rail = row["to"].split(".", 1)[1]
            load[rail] = load.get(rail, 0) + 1
    for rail, count in sorted(load.items()):
        checks.append({"code": "SYS_PIN_FANOUT", "status": "PASS" if count <= BUS_POSITIONS else "FAIL",
                       "message": f"The {rail.upper()} rail feeds {count} part pins from the power bus strip "
                                  f"({BUS_POSITIONS} positions); the board header carries one wire per rail.",
                       "actual": count, "expected": BUS_POSITIONS})
    if plan["layout"].get("carrier"):
        from .pcb import cables
        ends = [row["from"] for row in cables(plan)]
        checks.append({"code": "SYS_PIN_FANOUT", "status": "PASS" if len(set(ends)) == len(ends) else "FAIL",
                       "message": f"Each of the {len(ends)} module wires has its own header pin on the carrier board.",
                       "actual": len(ends), "expected": len(set(ends))})
    direct = {}
    for row in plan["nets"]:
        if "controller_pin" in row:
            direct[row["controller_pin"]] = direct.get(row["controller_pin"], 0) + 1
    for pin, count in direct.items():
        if count > HEADER_PINS.get(pin, 1):
            checks.append({"code": "SYS_PIN_FANOUT", "status": "FAIL",
                           "message": f"{count} wires land on {pin.upper()}, which has {HEADER_PINS.get(pin, 1)} "
                                      "header pin(s).", "actual": count, "expected": HEADER_PINS.get(pin, 1)})
    wired = {(row["part"], row["pin"]) for row in plan["pins"]}
    for row in plan["nets"]:
        wired.add((row["part"], row["pin"]))
        if "peer" in row:
            wired.add((row["peer"], row["peer_pin"]))
    for row in plan["parts"]:
        if row["id"] in {"controller", "power-bus"}:
            continue  # Their spare header pins stay unused by design.
        loose = [pin for pin in CATALOG[row["catalog_id"]]["pins"] if (row["id"], pin) not in wired]
        checks.append({"code": "SYS_PIN_CONNECTED", "status": "FAIL" if loose else "PASS",
                       "message": f"{row['id']}: " + (f"pin(s) {', '.join(loose)} are not wired to anything." if loose
                                                       else "every pin is wired.")})
    checks.extend(wire_voltage_checks(plan))
    addresses = plan["i2c"]
    if addresses:
        checks.append({"code": "SYS_I2C_ADDRESSES", "status": "PASS",
                       "message": "I2C devices have distinct addresses: " +
                                  ", ".join(f"{part} {address}" for address, part in addresses.items()) + "."})
    power = plan["power"]
    for value, limit, label in ((power["usb_peak_ma"], power["usb_limit_ma"], "USB peak load"),
                                (power["rail_3v3_peak_ma"], power["rail_3v3_limit_ma"], "3V3 rail peak load")):
        checks.append({"code": "SYS_POWER_BUDGET", "status": "PASS" if value <= limit else "FAIL",
                       "message": f"{label} {value:g} mA against a {limit:g} mA limit.", "actual": value,
                       "expected": limit, "unit": "mA"})
    return checks


def wires(plan):
    """Every physical wire as a pair of "part.pin" ends, each listed once."""
    ends = {tuple(sorted((row["from"], row["to"]))) for row in pin_rows(plan)}
    for row in plan["nets"]:
        if "peer" in row:
            ends.add(tuple(sorted((f"{row['part']}.{row['pin']}", f"{row['peer']}.{row['peer_pin']}"))))
    return sorted(ends)


def wire_voltage_checks(plan):
    """Both ends of every wire must sit at the same nominal voltage (catalog pin levels, within 0.25 V). A pin with
    no fixed level (a switch contact, a motor terminal) takes the level of what it connects to, so it passes."""
    catalog = {row["id"]: row["catalog_id"] for row in plan["parts"]}
    level = lambda end: CATALOG[catalog[end.split(".")[0]]]["pins"].get(end.split(".", 1)[1])
    checks, passive, matched = [], 0, 0
    for a, b in wires(plan):
        va, vb = level(a), level(b)
        if va is None or vb is None:
            passive += 1
        elif abs(va - vb) > .25:
            checks.append({"code": "SYS_WIRE_VOLTAGE", "status": "FAIL", "actual": va, "expected": vb, "unit": "V",
                           "message": f"{a} ({va:g} V) is wired to {b} ({vb:g} V)."})
        else:
            matched += 1
    if not checks:
        checks.append({"code": "SYS_WIRE_VOLTAGE", "status": "PASS", "actual": matched + passive,
                       "message": f"{matched} wires join pins at the same voltage; {passive} reach a passive pin "
                                  "(switch contact or motor terminal) that takes the level it is connected to."})
    return checks


def sourcing_checks(plan):
    checks = []
    for row in bom(plan):
        if not row["catalog_ids"] or row["catalog_ids"] == ["m3-screw"]:
            continue
        standard = (row["manufacturer"] or "").startswith("Standard")
        complete = bool(row["manufacturer"] and row["mpn"] and (row["supplier"] or standard))
        checks.append({"code": "SYS_BOM_SOURCED", "status": "PASS" if complete else "FAIL",
                       "message": f"{row['item']}: {row['manufacturer']} {row['mpn']}" +
                                  ("" if complete else " has no supplier reference."),
                       "source_url": row["supplier"]})
        for text in row["assumed"]:
            checks.append({"code": "SYS_SPEC_ASSUMPTION", "status": "PHYSICAL_TEST_REQUIRED",
                           "message": f"{row['item']}: {text}", "source_url": row["supplier"]})
    return checks


def request_checks(plan, request, prompt):
    """Compare the specification with what the user's words ask for: the functions, the slot count, and a value
    total when one is asked for. Each mismatch is a FAIL that names the field to correct."""
    if not prompt:
        return []
    asked = request_from_prompt(prompt)
    if not asked:
        return []
    built = {block.kind for block in request.blocks}
    rows = []
    for block in asked.blocks:
        if block.kind not in built:
            rows.append({"code": "SYS_REQUEST_MATCH", "status": "FAIL",
                         "message": f"The request asks for {block.kind.replace('_', ' ')}, which the specification "
                                    "does not include. Add the block."})
        elif block.kind == "item_input":
            items = plan["firmware"]["items"]
            if block.count > 1 and len(items) != block.count:
                rows.append({"code": "SYS_REQUEST_MATCH", "status": "FAIL", "actual": len(items),
                             "expected": block.count,
                             "message": f"The request asks for {block.count} slots; the specification has "
                                        f"{len(items)}. Give item_input one item per slot."})
            if re.search(VALUE_WORDS, prompt.casefold()) and not any(item["value"] for item in items):
                rows.append({"code": "SYS_REQUEST_MATCH", "status": "FAIL",
                             "message": "The request asks for a total value, but every item's value is 0, so the "
                                        "display would show a count. Set each item's value (in the smallest unit) "
                                        "and value_prefix and value_decimals."})
    if not rows:
        rows.append({"code": "SYS_REQUEST_MATCH", "status": "PASS",
                     "message": "The specification includes every function the request names, with the stated "
                                "slot count" + (" and item values for the total." if any(
                                    i["value"] for i in plan["firmware"]["items"]) else ".")})
    return rows


def trace(plan, spec):
    """Every requirement must reach parts in the CAD graph, wired pins and firmware configuration."""
    ids = {part.id for part in spec.graph.components}
    wired = {(wire.component_b, wire.pin_b) for wire in spec.graph.connections}
    rows = []
    for item in plan["requirements"]:
        block = item["block"]
        members = [row for row in plan["parts"] if row["block"] == block] if block else []
        missing = [row["id"] for row in members if row["id"] not in ids]
        unwired = [f"{row['part']}.{row['pin']}" for row in plan["pins"]
                   if any(m["id"] == row["part"] for m in members) and (row["part"], row["pin"]) not in wired]
        status = "FAIL" if missing or unwired else "PASS"
        detail = (f"missing parts {', '.join(missing)}" if missing else "") + (
            f" unwired pins {', '.join(unwired)}" if unwired else "")
        rows.append({"code": "SYS_REQUIREMENT_TRACE", "status": status, "requirement_id": item["id"],
                     "message": f"{item['text']} " + (f"Not traced: {detail.strip()}." if status == "FAIL" else
                                                       f"Traced to {len(members) or 'the'} part(s). Acceptance: "
                                                       f"{item['acceptance']}")})
    return rows


def system_geometry(spec, solids):
    """Item passage, beam path, window and port checks on the compiled solids. Returns evidence rows."""
    import cadquery as cq
    request = spec.engineering.system
    if not request or "shell" not in solids:
        return []
    plan = synthesize(request)
    L = plan["layout"]
    shell = solids["shell"]
    others = [solid for key, solid in solids.items() if key not in {"shell"} and not key.startswith("screw-")]
    rows = []

    def overlap(probe, targets):
        total = 0.0
        for target in targets:
            try:
                total += sum(abs(s.Volume()) for s in probe.intersect(target).Solids())
            except Exception:
                return None
        return total

    for column in L["columns"]:
        d, t, length = column["width_mm"], column["thickness"], column["length"]
        top = L["height"] + 2
        bottom = L["block_bottom"] - length - 2
        sweep = cq.Solid.makeBox(d, t, top - bottom, cq.Vector(column["x"] - d / 2, -t / 2, bottom))
        volume = overlap(sweep, [shell, *others])
        floor_clear = bottom - L["base"]
        passes = volume is not None and volume < 1e-3 and floor_clear > 0
        rows.append({"code": "CAD_ITEM_PASSAGE", "status": "UNKNOWN" if volume is None else "PASS" if passes else "FAIL",
                     "message": f"The {column['name']} ({d:g} x {t:g} mm) falls from its slot through the chute into the bin "
                                f"{'without contact' if passes else 'but meets solid geometry'}.",
                     "actual": None if volume is None else round(volume, 4), "expected": 0, "unit": "mm³",
                     "component_id": "shell", "item": column["item"],
                     "scene": {"item": column["name"], "x": column["x"], "width": d, "thickness": t, "top": top,
                               "bottom": bottom},
                     "evidence": "OCCT intersection of the item's swept envelope (width x thickness box from above "
                                 "the slot to below the chute) with every other solid."})
        inner = L["pocket"][0]
        beam = cq.Solid.makeCylinder(0.5, 2 * inner + 0.6, cq.Vector(column["x"], -inner - 0.3, L["beam_z"]),
                                     cq.Vector(0, 1, 0))
        blocked = overlap(beam, [shell])
        cover = d / 2 - CHUTE_MARGIN[0] / 2 - APERTURE_R
        clear = blocked is not None and blocked < 1e-4
        rows.append({"code": "CAD_BEAM_PATH", "status": "UNKNOWN" if blocked is None else "PASS" if clear and cover > 0 else "FAIL",
                     "message": f"The {column['name']} beam crosses its chute unobstructed, and a passing item covers "
                                f"the {2 * APERTURE_R:g} mm aperture with {cover:.1f} mm to spare at the worst offset.",
                     "actual": round(cover, 2), "expected": "> 0", "unit": "mm", "component_id": "shell",
                     "scene": {"beam": [[column["x"], -inner, L["beam_z"]], [column["x"], inner, L["beam_z"]]]},
                     "evidence": "OCCT intersection of the beam axis with the shell, and half the item width minus chute play "
                                 "minus aperture radius."})
        rows.append({"code": "CAD_ITEM_SLOT", "status": "PASS", "component_id": "shell", "item": column["item"],
                     "message": f"The {column['name']} slot {column['slot'][0]} x {column['slot'][1]} mm passes a "
                                f"{d:g} x {t:g} mm item.", "actual": column["slot"], "expected": [d, t], "unit": "mm"})
    if L["columns"]:
        left, right = L["bin"]
        volume = (right - left) * L["inner"][1] * (L["block_bottom"] - L["base"])
        item_volume = max(c["width_mm"] * c["length"] * c["thickness"] for c in L["columns"])  # Box envelope.
        rows.append({"code": "CAD_BIN_CAPACITY", "status": "PASS", "component_id": "shell",
                     "message": f"The bin holds about {int(volume * 0.5 / item_volume)} of the largest item "
                                f"(50 % packing of {volume / 1000:.0f} cm³).", "actual": round(volume / 1000, 1),
                     "unit": "cm³", "scene": {"bin": [[left, -L["inner"][1] / 2, L["base"]],
                                                       [right, L["inner"][1] / 2, L["block_bottom"]]]}})
    display = L.get("display")
    if display:
        screen = CATALOG["oled-128x64"]["screen"]
        margin = min((display["window"][0] - screen[0]) / 2, (display["window"][1] - screen[1]) / 2)
        rows.append({"code": "CAD_DISPLAY_WINDOW", "status": "PASS" if margin >= 0 else "FAIL", "component_id": "shell",
                     "message": f"The front window {display['window'][0]} x {display['window'][1]} mm exposes the "
                                f"{screen[0]} x {screen[1]} mm screen with {margin:.1f} mm per side for the unstated "
                                "screen offset.", "actual": round(margin, 2), "expected": ">= 0", "unit": "mm",
                     "scene": {"opening": [display["x"], -L["depth"] / 2, display["z"]], "normal": [0, -1, 0],
                               "size": display["window"], "probe": "screen"}})
    usb = L["usb"]
    if "controller" in solids:
        bounds = solids["controller"].BoundingBox()
        reach = L["width"] / 2 - bounds.xmax
        inside = abs(usb["y"]) + 7.0 / 2 <= usb["size"][0] / 2 and 3.2 / 2 <= usb["size"][1] / 2
        status = "PASS" if inside and reach <= 6.0 else "FAIL"
        rows.append({"code": "CAD_PORT_ACCESS", "status": status, "component_id": "shell",
                     "message": f"The USB port faces the +X opening ({usb['size'][0]} x {usb['size'][1]} mm) and sits "
                                f"{reach:.1f} mm inside the outer surface (limit 6 mm for a Micro-B plug).",
                     "actual": round(reach, 2), "expected": "<= 6", "unit": "mm",
                     "scene": {"opening": [L["width"] / 2, usb["y"], usb["z"]], "normal": [1, 0, 0], "size": usb["size"],
                               "depth": round(reach, 2), "probe": "usb"}})
    return rows


NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "single": 1}
# Words that say slots take objects and count them. They name the function, never an object's size or value.
ITEM_SLOTS = r"\bslots?\b|\binsert(?:s|ed|ing)?\b|\bdrop(?:s|ped|ping)?\s+in\b"
ITEM_COUNT = r"\b(?:sens\w*|detect\w*|count\w*|tally\w*|total\w*|track\w*)\b"
VALUE_WORDS = r"\b(?:monetary|money|value|worth|savings|cash|balance)\b|\$"
DISPLAY = (r"\b(?:display(?:s|ed|ing)?|screens?|oled|lcd|readout)\b"
           r"(?!\s+(?:stand|case|shelf|shelves|rack|box|holder|cabinet|tray|mount|riser|dock))")


def count_near(text, noun):
    match = re.search(rf"\b(\d+|{'|'.join(NUMBERS)})\s+(?:\w+\s+){{0,3}}?{noun}", text)
    if not match:
        return None
    word = match.group(1)
    return int(word) if word.isdigit() else NUMBERS[word]


def interval_from(text):
    """Seconds from phrases like 'every 8 hours', 'twice a day' or 'every 30 minutes'."""
    match = re.search(r"every\s+(\d+|" + "|".join(NUMBERS) + r")?\s*(second|minute|hour|day)s?", text)
    if match:
        amount = match.group(1)
        amount = 1 if not amount else int(amount) if amount.isdigit() else NUMBERS[amount]
        return amount * {"second": 1, "minute": 60, "hour": 3600, "day": 86400}[match.group(2)]
    match = re.search(r"\b(once|twice|three times|\d+ times)\s+(?:a|per)\s+day\b", text)
    if match:
        times = {"once": 1, "twice": 2, "three times": 3}.get(match.group(1)) or int(match.group(1).split()[0])
        return 86400 // max(1, times)
    return None


def request_from_prompt(prompt):
    """A SystemRequest for the electromechanical functions a request names, or None when it names none.

    Function detection is deliberately conservative: each block needs a word that names the function, not just
    the product. Purely mechanical requests (a stand, a tray, a case) return None."""
    text = (prompt or "").casefold()
    blocks = []
    item_function = re.search(ITEM_SLOTS, text) and re.search(ITEM_COUNT, text)
    if item_function:
        count = max(1, min(6, count_near(text, r"slots?") or count_near(text, r"(?:kinds?|types?|denominations?)")
                           or 1))
        blocks.append({"kind": "item_input", "count": count, "items": stated_items(text, count)})
    if re.search(r"\b(?:temperature|thermometer|thermal)\b", text) and re.search(
            r"\b(?:monitor\w*|measur\w*|sens\w*|log\w*|track\w*|read\w*|alert\w*|show\w*|display\w*)\b", text):
        threshold = re.search(r"(?:above|over|exceeds?|higher than)\s+(-?\d+(?:\.\d+)?)\s*(?:°|degrees|deg)?\s*c\b", text)
        interval = interval_from(text)
        blocks.append({"kind": "temperature_sensor", "threshold": float(threshold[1]) if threshold else None,
                       **({"interval_s": interval} if interval else {})})
    watering = re.search(r"\b(?:water(?:s|ing|er)?|irrigat\w*)\b", text) and re.search(
        r"\b(?:plants?|soil|garden|pots?|herbs?|seedlings?)\b", text)
    if watering or re.search(r"\bsoil\s+moisture\b", text):
        blocks.append({"kind": "soil_moisture_sensor"})
        if watering:
            blocks.append({"kind": "water_pump"})
    if re.search(r"\b(?:pet|cat|dog|fish|bird|hamster|rabbit)s?\s+feeder\b|\bfeed(?:s|ing)?\s+(?:my|the|a)?\s*"
                 r"(?:pet|cat|dog|fish|bird)s?\b|\b(?:food|kibble|treat)\s+dispens\w*", text):
        interval = interval_from(text)
        blocks.append({"kind": "servo_dispenser", **({"interval_s": interval} if interval else {})})
        if re.search(r"\b(?:button|manual(?:ly)?|on demand)\b", text):
            blocks.append({"kind": "button", "purpose": "manual_feed"})
    if re.search(r"\bbuttons?\b", text) and not any(block["kind"] == "button" for block in blocks):
        purpose = "reset_total" if re.search(r"\breset\w*\b", text) and item_function else "general"
        blocks.append({"kind": "button", "purpose": purpose})
    if not blocks:
        return None
    if re.search(DISPLAY, text) or re.search(r"\bshow(?:s|ing)?\b.*\b(?:total|value|reading|temperature)\b", text):
        blocks.append({"kind": "display"})
    loose = re.search(r"\bjumpers?\b|\bbreadboards?\b|\b(?:no|without)\s+(?:an?\s+)?(?:custom\s+)?(?:pcb|circuit board)\b", text)
    name = re.sub(r"\s+", " ", re.sub(r"^(?:i want to|please|can you|i need|i'd like to)?\s*(?:create|make|build|design)?"
                                      r"\s*(?:me\s+)?(?:an?\s+)?", "", text).split(",")[0])
    name = re.split(r"\s+(?:with|that|which|when|for my|to)\s+", name)[0].strip()
    return SystemRequest(name=(name[:1].upper() + name[1:60]) if name else "Electromechanical product", blocks=blocks,
                         interconnect="jumpers" if loose else "carrier_pcb")


def stated_items(text, count):
    """Items whose size the request states, such as '24 mm tokens, 2 mm thick'. One stated size applies to every
    slot. Returns [] when the request gives no size: the sizes must then be researched, never assumed."""
    width = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:wide|across|diameter|discs?|tokens?|coins?|chips?|cards?)", text) \
        or re.search(r"(?:diameter|width)\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*mm", text)
    thick = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*thick", text) or re.search(r"thickness\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*mm", text)
    if not (width and thick):
        return []
    return [{"name": f"Slot {index}" if count > 1 else "Item", "width_mm": float(width[1]),
             "thickness_mm": float(thick[1]), "source_url": None} for index in range(1, count + 1)]


def missing_inputs(request, prompt=""):
    """What a request still needs before it can be built, phrased for the user or the AI researching it."""
    needs = []
    for block in request.blocks:
        if block.kind == "item_input" and not block.items:
            what = "the item each slot takes"
            if re.search(VALUE_WORDS, (prompt or "").casefold()):
                what += " and its value"
            needs.append(f"For {block.count} slot(s): {what}, plus its width and thickness in mm with a source.")
    return needs


def requirement_match(text, plan):
    """PASS or FAIL with a reason when a requirement's text names functions of this plan, else None.

    The text is matched loosely (a recorded requirement is a paraphrase), and counts are compared when stated."""
    text = (text or "").casefold()
    kinds = {}
    items = plan["firmware"]["items"]
    if re.search(ITEM_SLOTS, text) or (re.search(ITEM_COUNT, text) and re.search(r"\binserted\b", text)):
        kinds["item_input"] = count_near(text, r"slots?")
    if re.search(DISPLAY, text):
        kinds["display"] = None
    if re.search(r"\btemperature|thermometer\b", text):
        kinds["temperature_sensor"] = None
    if re.search(r"\bsoil|moisture\b", text):
        kinds["soil_moisture_sensor"] = None
    if re.search(r"\bpump|water(?:s|ing)?\b|\birrigat", text):
        kinds["water_pump"] = None
    if re.search(r"\bfeed\w*|dispens\w*|servo", text):
        kinds["servo_dispenser"] = None
    if re.search(r"\bbuttons?\b", text):
        kinds["button"] = None
    if not kinds:
        return None
    built = {row["block"].rsplit("-", 1)[0] for row in plan["parts"] if row["block"]}
    missing = [kind for kind in kinds if kind not in built]
    if missing:
        return "FAIL", f"Not in the engineering specification: {', '.join(k.replace('_', ' ') for k in missing)}."
    wanted = kinds.get("item_input")
    if wanted and wanted != len(items):
        return "FAIL", f"The request names {wanted} slots; the specification has {len(items)}."
    names = ", ".join(kind.replace("_", " ") for kind in kinds)
    return "PASS", f"Traced to the specification's {names} block(s); see SYS_REQUIREMENT_TRACE for parts, pins and tests."


def describe(spec, report):
    """The chat answer for a synthesized product, written from the specification rather than the AI's prose."""
    plan = synthesize(spec.engineering.system)
    L, power = plan["layout"], plan["power"]
    parts = []
    for row in bom(plan):
        if row["catalog_ids"] and row["catalog_ids"][0] not in {"m3-screw", "carrier-pcb", "carrier-part"} and not row["item"].startswith(("Power bus", "Power and I2C bus")):
            parts.append(f"{row['quantity']} x {row['item']} ({row['manufacturer']} {row['mpn']})")
    items = plan["firmware"]["items"]
    lines = [f"Built {plan['name']} from one engineering specification."]
    if items:
        lines.append(f"{len(items)} slots ({', '.join(item['name'] for item in items)}), each with a break-beam "
                     "sensor across its chute, drop into a shared bin. Slot sizes come from the item dimensions "
                     "and sources listed in the specification.")
    lines.append("Parts: " + "; ".join(parts) + ".")
    lines.append(f"Enclosure {L['width']} x {L['depth']} x {L['height']} mm in {plan['material']} with a removable "
                 f"base. USB powered: {power['usb_peak_ma']:g} mA peak of {power['usb_limit_ma']:g} mA.")
    findings = report.get("findings", [])
    if carrier := L.get("carrier"):
        from .pcb import X_MAX, X_MIN
        kicad = [row for row in findings if row["code"].startswith("PCB_KICAD")]
        lines.append(f"A {X_MAX - X_MIN:g} x {2 * carrier['half']:g} mm two-layer carrier board replaces the jumper harness; the "
                     "DevKitC plugs into it. " + ("KiCad's electrical and design rule checks pass."
                     if kicad and all(row["status"] == "PASS" for row in kicad) else
                     "KiCad's own checks report errors, so do not order it." if any(row["status"] == "FAIL" for row in kicad) else
                     "KiCad's own checks have not run, so run them before ordering boards."))
    failed = [row for row in findings if row["status"] == "FAIL"]
    passed = sum(row["status"] == "PASS" for row in findings)
    bench = sum(row["status"] == "PHYSICAL_TEST_REQUIRED" for row in findings)
    unknown = [row for row in findings if row["status"] == "UNKNOWN" and row["code"].startswith("FW_")]
    lines.append(f"{passed} engineering checks pass, {len(failed)} fail, and {bench} items need a bench test "
                 "(validation/feasibility.md).")
    if failed:
        lines.append("Failing: " + "; ".join(row["message"].rstrip(".") for row in failed[:4]) + ".")
    for row in unknown:
        lines.append(row["message"])
    return " ".join(lines)
