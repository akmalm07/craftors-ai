"""Electronics MVP: common modules with electrical data, a power budget, and a fitted enclosure layout.

Coordinates are millimeters in each module's local frame: X along the board length, Y across it, Z up from the
bottom of the board. Ports are placed on a board edge ("+x", "-x", "+y", "-y") and give the opening the enclosure
must provide. Values are nominal module data for first-order checks. Verify each physical module before
fabrication: clone boards differ in outline, hole positions and connector placement.
"""
import math

from .catalog import CATALOG

NOMINAL = "Nominal module outline and electrical data from common vendor listings. Verify your physical module."

# Electrical data for the existing generic catalog entries. current_ma is a typical active average, peak_ma the
# short-term maximum, dissipation_w the heat released inside an enclosure, max_temp_c the operating limit.
ELECTRICAL = {
    "pi-board": {"supply_v": (4.75, 5.25), "current_ma": 600, "peak_ma": 1200, "dissipation_w": 3.0, "max_temp_c": 85},
    "mcu": {"supply_v": (3.0, 3.6), "current_ma": 30, "peak_ma": 120, "dissipation_w": 0.1, "max_temp_c": 85},
    "rp2040-pico": {"supply_v": (1.8, 5.5), "current_ma": 25, "peak_ma": 95, "dissipation_w": 0.1, "max_temp_c": 85},
    "pcb": {"supply_v": (3.0, 3.6), "current_ma": 5, "peak_ma": 20, "dissipation_w": 0.02, "max_temp_c": 85},
    "battery": {"capacity_mah": 500, "output_ma": 500, "max_temp_c": 60, "nominal_v": 3.7},
    "compact-battery": {"capacity_mah": 250, "output_ma": 250, "max_temp_c": 60, "nominal_v": 3.7},
    "sensor": {"supply_v": (1.7, 3.6), "current_ma": 1, "peak_ma": 4, "dissipation_w": 0.005, "max_temp_c": 85},
    "motor": {"supply_v": (3, 6), "current_ma": 300, "peak_ma": 1500, "dissipation_w": 0.6, "max_temp_c": 70},
    "servo": {"supply_v": (4.8, 6), "current_ma": 250, "peak_ma": 700, "dissipation_w": 0.3, "max_temp_c": 60},
    "led": {"current_ma": 10, "peak_ma": 20, "dissipation_w": 0.02, "max_temp_c": 85},
    "display": {"supply_v": (3.0, 5.0), "current_ma": 20, "peak_ma": 30, "dissipation_w": 0.08, "max_temp_c": 70},
    "speaker": {"current_ma": 100, "peak_ma": 400, "dissipation_w": 0.3, "max_temp_c": 70},
    "usb": {"source_ma": 500, "nominal_v": 5.0},
}


def module(key, name, category, dimensions, pins, mounts=(), ports=(), datasheet=None, **electrical):
    return {
        "id": key, "name": name, "category": category, "dimensions": dimensions, "mounting_points": mounts,
        "connectors": [{"label": port["kind"], "at": port["at"]} for port in ports], "pins": pins,
        "manufacturer": None, "model": None, "datasheet": datasheet, "provenance": NOMINAL,
        "geometry": "Parametric module envelope", "color": "#2f6f5e", "ports": list(ports), **electrical,
    }


def port(kind, side, at, size):
    return {"kind": kind, "side": side, "at": at, "size": size}


MODULES = [
    module("esp32-devkit", "ESP32 DevKit board", "Microcontrollers", (55, 28, 9),
           {"v3v3": 3.3, "vin": 5, "gnd": 0, **{f"gpio{i}": 3.3 for i in (2, 4, 5, 12, 13, 14, 15, 16, 17, 18, 19,
                                                                          21, 22, 23, 25, 26, 27, 32, 33)}},
           ports=[port("usb-micro", "-x", (-27.5, 0, 3.0), (8.0, 3.2))],
           datasheet="https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/index.html",
           supply_v=(4.75, 5.25), current_ma=80, peak_ma=500, dissipation_w=0.4, max_temp_c=85),
    module("arduino-nano", "Arduino Nano", "Microcontrollers", (45, 18, 8),
           {"v5": 5, "v3v3": 3.3, "vin": 9, "gnd": 0, **{f"d{i}": 5 for i in range(2, 14)},
            **{f"a{i}": 5 for i in range(8)}},
           mounts=((-21.6, -7.6), (-21.6, 7.6), (21.6, -7.6), (21.6, 7.6)),
           ports=[port("usb-mini", "-x", (-22.5, 0, 3.4), (8.0, 4.2))],
           datasheet="https://docs.arduino.cc/hardware/nano",
           supply_v=(4.5, 5.5), current_ma=25, peak_ma=200, dissipation_w=0.15, max_temp_c=85),
    module("pico-module", "Raspberry Pi Pico module", "Microcontrollers", (51, 21, 4),
           {"vbus": 5, "vsys": 5, "v3v3": 3.3, "gnd": 0, **{f"gp{i}": 3.3 for i in range(23)}},
           mounts=((-23.5, -5.7), (-23.5, 5.7), (23.5, -5.7), (23.5, 5.7)),
           ports=[port("usb-micro", "-x", (-25.5, 0, 2.6), (8.0, 3.2))],
           datasheet="https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf",
           supply_v=(1.8, 5.5), current_ma=25, peak_ma=95, dissipation_w=0.1, max_temp_c=85),
    module("tp4056-charger", "Li-ion USB-C charger (TP4056)", "Power", (28, 17, 5),
           {"vbus": 5, "gnd": 0, "bat_p": 4.2, "bat_n": 0, "out_p": 4.2, "out_n": 0},
           ports=[port("usb-c", "-x", (-14, 0, 2.8), (9.2, 3.4))],
           datasheet="https://www.lcsc.com/datasheet/lcsc_datasheet_1809261820_TPOWER-TP4056_C16581.pdf",
           supply_v=(4.5, 5.5), current_ma=5, charge_ma=1000, dissipation_w=0.8, max_temp_c=85),
    module("buck-mp1584", "Buck converter (MP1584)", "Power", (22, 17, 4),
           {"in_p": None, "in_n": 0, "out_p": None, "out_n": 0},
           datasheet="https://www.monolithicpower.com/en/documents/download/productDocument/MP1584",
           supply_v=(4.5, 28), current_ma=2, output_ma=3000, efficiency=0.9, max_temp_c=85),
    module("boost-mt3608", "Boost converter (MT3608)", "Power", (37, 17, 6),
           {"in_p": None, "in_n": 0, "out_p": None, "out_n": 0},
           datasheet="https://www.olimex.com/Products/Breadboarding/BB-PWR-3608/resources/MT3608.pdf",
           supply_v=(2, 24), current_ma=2, output_ma=1000, efficiency=0.88, max_temp_c=85),
    module("cell-18650", "18650 cell in holder", "Batteries", (77, 21, 20),
           {"positive": 3.7, "negative": 0},
           capacity_mah=2500, output_ma=5000, nominal_v=3.7, max_temp_c=60),
    module("oled-096", "0.96 in OLED (SSD1306)", "Displays", (27, 27, 4),
           {"vcc": 3.3, "gnd": 0, "sda": 3.3, "scl": 3.3},
           mounts=((-11.5, -11.5), (-11.5, 11.5), (11.5, -11.5), (11.5, 11.5)),
           supply_v=(3.0, 5.0), current_ma=20, peak_ma=30, dissipation_w=0.08, max_temp_c=70),
    module("bme280", "BME280 environment sensor", "Sensors", (15, 12, 3),
           {"vin": 3.3, "gnd": 0, "sda": 3.3, "scl": 3.3},
           datasheet="https://www.bosch-sensortec.com/products/environmental-sensors/humidity-sensors-bme280/",
           supply_v=(1.7, 3.6), current_ma=0.5, peak_ma=1, dissipation_w=0.002, max_temp_c=85),
    module("relay-1ch", "5 V relay module (1 channel)", "Switches", (50, 26, 19),
           {"vcc": 5, "gnd": 0, "in": 5, "com": None, "no": None, "nc": None},
           mounts=((-22, -10.5), (22, -10.5), (-22, 10.5), (22, 10.5)),
           ports=[port("terminal", "+x", (25, 0, 8), (16.0, 10.0))],
           supply_v=(4.5, 5.5), current_ma=75, peak_ma=90, dissipation_w=0.4, max_temp_c=70),
    module("tact-switch", "12 mm tactile switch", "Buttons", (12, 12, 8),
           {"a": None, "b": None}, ports=[port("button", "+z", (0, 0, 8), (6.0, 6.0))]),
]

for entry in MODULES:
    CATALOG.setdefault(entry["id"], entry)
for key, values in ELECTRICAL.items():
    if key in CATALOG:
        CATALOG[key].update(values)

BOARD_CATEGORIES = {"Microcontrollers", "Single-board computers", "PCBs", "Power", "Displays", "Sensors", "Switches"}


def entry(part):
    return CATALOG.get(part.catalog_id or "", {})


def electrical_parts(spec):
    return [part for part in spec.graph.components if part.shape == "hardware" and part.catalog_id != "m3-screw"]


def power_report(spec):
    """A first-order DC budget: loads, sources, battery runtime and the heat released inside the enclosure.

    The supply is the strongest source present: a regulator output, a battery's continuous rating, or USB at
    500 mA. Regulator losses use the stated efficiency. Inrush, brown-out, and cable drop are not modeled."""
    loads, sources, batteries = [], [], []
    heat = 0.0
    for part in electrical_parts(spec):
        data = entry(part)
        if data.get("current_ma"):
            loads.append({"id": part.id, "name": part.name, "current_ma": data["current_ma"],
                          "peak_ma": data.get("peak_ma", data["current_ma"])})
        if data.get("capacity_mah"):
            batteries.append({"id": part.id, "capacity_mah": data["capacity_mah"], "output_ma": data["output_ma"]})
        for key in ("output_ma", "source_ma"):
            if data.get(key) and not data.get("capacity_mah"):
                sources.append({"id": part.id, "available_ma": data[key], "kind": key})
        heat += data.get("dissipation_w", 0.0)
    if not sources and not batteries and any(row["kind"].startswith("usb") for row in world_ports(spec)):
        sources.append({"id": "usb", "available_ma": 500, "kind": "usb"})  # USB 2.0 default port current.
    average = sum(row["current_ma"] for row in loads)
    peak = sum(row["peak_ma"] for row in loads)
    capacity = sum(row["capacity_mah"] for row in batteries)
    available = max([row["available_ma"] for row in sources] + [row["output_ma"] for row in batteries] or [0])
    regulator = next((entry(part) for part in electrical_parts(spec) if entry(part).get("efficiency")), None)
    if regulator and average:
        load_w = average / 1000 * 3.3
        heat += load_w * (1 / regulator["efficiency"] - 1)
    # 80 % usable capacity covers cut-off voltage and ageing.
    runtime = round(capacity * 0.8 / average, 2) if capacity and average else None
    return {"loads": loads, "average_ma": round(average, 2), "peak_ma": round(peak, 2),
            "available_ma": available or None, "battery_mah": capacity or None, "runtime_h": runtime,
            "dissipation_w": round(heat, 3),
            "method": "Sum of nominal module currents; 80 % usable battery capacity; regulator loss from efficiency."}


def enclosure_layout(modules, wall=2.4, clearance=3.0, standoff=5.0, gap=4.0):
    """Shelf-pack modules on the enclosure floor. Ported modules sit against the right wall, port outward.

    Returns (placements, width, depth, height): placements are (catalog_id, (x, y, z), rotation_z)."""
    rows = []
    for key in modules:
        if key not in CATALOG:
            raise ValueError(f"Catalog entry '{key}' was not found.")
        data = CATALOG[key]
        w, d, h = data["dimensions"]
        side = next((p["side"] for p in data.get("ports", []) if p["side"] in {"+x", "-x", "+y", "-y"}), None)
        # Rotate so the port faces +x (the right wall), where the enclosure provides the openings.
        rotation = {"-x": 180, "+y": -90, "-y": 90}.get(side, 0)
        size = (d, w) if rotation in {90, -90} else (w, d)
        rows.append({"key": key, "size": size, "height": h, "rotation": rotation, "ported": bool(side)})
    if not rows:
        raise ValueError("Choose at least one electronics module.")
    rows.sort(key=lambda row: (not row["ported"], -row["size"][1]))
    # Ported modules form a column against the right wall. The rest are packed in columns to its left.
    columns, current = [], []
    limit = max(60.0, max(row["size"][1] for row in rows))
    for row in rows:
        used = sum(item["size"][1] for item in current) + gap * len(current)
        if current and (used + row["size"][1] > limit * 1.6 or row["ported"] != current[0]["ported"]):
            columns.append(current)
            current = []
        current.append(row)
    columns.append(current)
    widths = [max(item["size"][0] for item in column) for column in columns]
    depths = [sum(item["size"][1] for item in column) + gap * (len(column) - 1) for column in columns]
    inner_w = sum(widths) + gap * (len(columns) - 1) + 2 * clearance
    # The lid screw bosses sit 8 mm in from each outer corner with a 4.3 mm radius. Keep modules clear of them.
    inner_d = max(depths) + 2 * max(clearance, 12.8 - wall)
    tallest = max(row["height"] for row in rows)
    width, depth = inner_w + 2 * wall, inner_d + 2 * wall
    height = wall + standoff + tallest + clearance + 2.2
    placements = []
    x_right = width / 2 - wall - clearance
    for column, column_width in zip(columns, widths):
        y = -sum(item["size"][1] for item in column) / 2 - gap * (len(column) - 1) / 2
        for item in column:
            # Ported modules touch the right inner wall so the port lines up with the opening.
            x = x_right - item["size"][0] / 2 if item["ported"] else x_right - column_width / 2
            if item["ported"]:
                x += clearance - 0.5  # 0.5 mm from the inner wall, so the port reaches the opening.
            placements.append((item["key"], (round(x, 2), round(y + item["size"][1] / 2, 2), wall + standoff),
                               item["rotation"]))
            y += item["size"][1] + gap
        x_right -= column_width + gap
    return placements, math.ceil(width), math.ceil(depth), math.ceil(height)


def world_ports(spec):
    """Ports of placed modules in world coordinates with their outward direction."""
    rows = []
    for part in electrical_parts(spec):
        for item in entry(part).get("ports", []):
            angle = math.radians(part.rotation[2])
            x, y, z = item["at"]
            wx = part.position[0] + x * math.cos(angle) - y * math.sin(angle)
            wy = part.position[1] + x * math.sin(angle) + y * math.cos(angle)
            vector = {"+x": (1, 0), "-x": (-1, 0), "+y": (0, 1), "-y": (0, -1)}.get(item["side"])
            if vector:
                vector = (round(vector[0] * math.cos(angle) - vector[1] * math.sin(angle)),
                          round(vector[0] * math.sin(angle) + vector[1] * math.cos(angle)))
            rows.append({"part": part.id, "kind": item["kind"], "side": item["side"], "direction": vector,
                         "at": (wx, wy, part.position[2] + z), "size": item["size"]})
    return rows


def module_solid(cq, part):
    """A board, its component block, and port envelopes. Generic reference geometry."""
    data = entry(part)
    w, d, h = part.dimensions
    board = min(1.6, h)
    body = cq.Workplane("XY").box(w, d, board, centered=(True, True, False)).edges("|Z").fillet(min(1.0, w / 4, d / 4))
    for x, y in data.get("mounting_points", ()):
        body = body.cut(cq.Workplane("XY").circle(1.1).extrude(board + 2).translate((x, y, -1)))
    if h > board + 0.2:
        body = body.union(cq.Workplane("XY").box(w * 0.6, d * 0.6, h - board, centered=(True, True, False))
                          .translate((0, 0, board - 0.01)))
    for item in data.get("ports", []):
        x, y, z = item["at"]
        sw, sh = item["size"]
        if item["side"] in {"+x", "-x"}:
            # The connector body ends flush with the board edge.
            direction = 1 if item["side"] == "+x" else -1
            block = cq.Workplane("XY").box(6, sw - 1, sh - 0.6).translate((x - direction * 3, y, z))
            body = body.union(block)
    return body


# Sourcing records for production BOMs. Only parts with a recognized orderable part number are listed. Generic
# breakout modules (chargers, converters, relay boards) vary by vendor, so the buyer supplies their part number.
# Lifecycle values come from catalog review and must be confirmed with a distributor before ordering.
SOURCING = {
    "carrier-pcb": {"manufacturer": "Standard two-layer PCB process", "mpn": "electronics/pcb/fabrication.zip",
                    "lifecycle": "standard", "alternates": ["Any fabricator with 0.2 mm track and gap or finer"],
                    "datasheet": "https://jlcpcb.com/capabilities/pcb-capabilities/"},
    "esp32-devkit": {"manufacturer": "Espressif Systems", "mpn": "ESP32-DevKitC-32E", "lifecycle": "active",
                     "alternates": ["ESP32-DevKitC-VE"]},
    "arduino-nano": {"manufacturer": "Arduino", "mpn": "A000005", "lifecycle": "active",
                     "alternates": ["ABX00028 (Nano Every, verify pinout)"]},
    "pico-module": {"manufacturer": "Raspberry Pi", "mpn": "SC0915", "lifecycle": "active",
                    "alternates": ["SC0917 (Pico H)"]},
    "rp2040-pico": {"manufacturer": "Raspberry Pi", "mpn": "SC0915", "lifecycle": "active",
                    "alternates": ["SC0917 (Pico H)"]},
    "cell-18650": {"manufacturer": "Samsung SDI / Keystone", "mpn": "INR18650-35E + Keystone 1042",
                   "lifecycle": "active", "alternates": ["LG INR18650-MJ1 + Keystone 1042"],
                   "datasheet": "https://www.keyelco.com/userAssets/file/M65p9.pdf"},
    "bme280": {"manufacturer": "Adafruit", "mpn": "2652", "lifecycle": "active",
               "alternates": ["SparkFun SEN-15440"]},
    "oled-096": {"manufacturer": "Adafruit", "mpn": "326", "lifecycle": "active",
                 "alternates": ["Adafruit 938 (1.3 in, verify outline)"],
                 "datasheet": "https://cdn-shop.adafruit.com/datasheets/SSD1306.pdf"},
    "tact-switch": {"manufacturer": "Omron", "mpn": "B3F-4055", "lifecycle": "active",
                    "alternates": ["C&K PTS125SM43SMTR"],
                    "datasheet": "https://omronfs.omron.com/en_US/ecb/products/pdf/en-b3f.pdf"},
    "m3-screw": {"manufacturer": "ISO 7045 standard", "mpn": "ISO 7045 M3x8 A2 stainless pan head",
                 "lifecycle": "standard", "alternates": ["DIN 7985 M3x8"],
                 "datasheet": "https://www.iso.org/standard/53587.html"},
}

# Items the design implies but does not model as solids. Each is a standard part with a recorded specification.
IMPLIED = {
    "gasket": {"name": "Silicone cord gasket, 1.8 mm, 40 Shore A", "manufacturer": "Standard",
               "mpn": "Silicone O-ring cord 1.8 mm VMQ 40A", "lifecycle": "standard", "alternates": ["EPDM cord 1.8 mm"],
               "datasheet": "https://www.iso.org/standard/50184.html", "unit": "mm"},
    "port-plug": {"name": "Silicone dust plug for USB opening", "manufacturer": "Standard",
                  "mpn": "Silicone port plug, sized to opening", "lifecycle": "standard",
                  "alternates": ["IP67 panel-mount USB-C receptacle with cap"],
                  "datasheet": "https://www.iec.ch/ip-ratings", "unit": "pcs"},
    "standoff-screw": {"name": "M2.5 x 6 self-tapping screw for plastics", "manufacturer": "Standard",
                       "mpn": "ISO 1481 ST2.2x6.5 / M2.5x6 thread-forming", "lifecycle": "standard",
                       "alternates": ["M2.5 x 6 PT screw"], "datasheet": "https://www.iso.org/standard/5590.html",
                       "unit": "pcs"},
    "wire": {"name": "Hook-up wire, 26 AWG silicone, 100 mm", "manufacturer": "Standard",
             "mpn": "UL3135 26 AWG 100 mm", "lifecycle": "standard", "alternates": ["UL1007 26 AWG"],
             "datasheet": "https://www.ul.com/", "unit": "pcs"},
    "carrier-kit": {"name": "Through-hole parts for the carrier board, per electronics/pcb/assembly.csv",
                    "manufacturer": "Standard", "mpn": "Kit per assembly.csv (sockets, pin headers, discretes)",
                    "lifecycle": "standard", "alternates": ["Any maker with the listed values and lead pitch"],
                    "datasheet": "https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html",
                    "unit": "kit"},
}
