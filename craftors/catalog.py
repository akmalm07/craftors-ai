# ISO 7045 M3 pan head: head 5.6 mm across and 2.4 mm tall (both maxima). The screw's origin is the shank tip;
# the head's underside sits M3_SHANK above it, so a screw seats when its origin is M3_SHANK below the clamped face.
M3_SHANK, M3_HEAD = 8.0, 2.4


def item(key, name, category, dimensions, pins=None, mounts=(), connectors=(), color="#4e8888"):
    return {
        "id": key, "name": name, "category": category, "dimensions": dimensions,
        "mounting_points": mounts, "connectors": connectors, "pins": pins or {},
        "manufacturer": None, "model": None, "datasheet": None,
        "provenance": "Generic reference envelope. Verify your physical part before fabrication.",
        "geometry": "Parametric reference envelope", "color": color,
    }


CATALOG = {entry["id"]: entry for entry in [
    item("pi-board", "Raspberry Pi–style SBC", "Single-board computers", (85, 56, 13),
         {"v5": 5, "v3v3": 3.3, "gnd": 0, "gpio": None},
         ((-29, -24.5), (-29, 24.5), (29, -24.5), (29, 24.5)),
         ({"label": "USB envelope", "at": (42.5, 0, 5)},), "#58756b"),
    item("mcu", "Microcontroller board", "Microcontrollers", (51, 25, 7),
         {"v3v3": 3.3, "gnd": 0, "sda": None, "scl": None}),
    item("pcb", "Sensor carrier PCB", "PCBs", (53, 34, 2),
         {"v3v3": 3.3, "gnd": 0, "sda": None, "signal": None},
         ((-22, -13), (22, -13), (-22, 13), (22, 13)), color="#3e9886"),
    item("battery", "Li-ion pouch envelope", "Batteries", (38, 28, 7),
         {"positive": 3.7, "negative": 0}, color="#6a7697"),
    item("compact-battery", "Compact Li-ion pouch", "Batteries", (26, 19, 5),
         {"positive": 3.7, "negative": 0}, color="#6a7697"),
    item("sensor", "Environmental sensor module", "Sensors", (19, 15, 4),
         {"vcc": 3.3, "gnd": 0, "sda": None}, color="#355e65"),
    item("motor", "DC motor envelope", "Motors", (25, 25, 33), {"positive": 6, "negative": 0}),
    item("servo", "Micro servo envelope", "Servos", (24, 13, 28), {"vcc": 5, "gnd": 0, "signal": None}),
    item("button", "Momentary pushbutton", "Buttons", (12, 12, 8), {"a": None, "b": None}),
    item("switch", "Slide switch", "Switches", (12, 6, 8), {"common": None, "throw": None}),
    item("led", "5 mm LED", "LEDs", (5, 5, 9), {"anode": 2, "cathode": 0}),
    item("display", "OLED module", "Displays", (28, 27, 5), {"vcc": 3.3, "gnd": 0, "sda": None}),
    item("connector", "Two-pin connector", "Connectors", (7, 6, 5), {"a": None, "b": None}),
    item("usb", "USB-C receptacle envelope", "USB ports", (9, 7, 4), {"vbus": 5, "gnd": 0}),
    item("speaker", "Mini speaker envelope", "Speakers", (28, 28, 5), {"positive": None, "negative": None}),
    item("m3-screw", "M3 × 8 pan-head screw", "Fasteners", (5.6, 5.6, M3_SHANK + M3_HEAD), color="#c4b8ea"),
    item("bearing", "608 bearing envelope", "Bearings", (22, 22, 7), color="#a6afbd"),
]}

CATALOG["rp2040-pico"] = {
    **item("rp2040-pico", "Raspberry Pi Pico (RP2040)", "Microcontrollers", (51, 21, 4),
           {**{f"gp{i}": 3.3 for i in (*range(23), 26, 27, 28)}, "gnd": 0, "v3v3": 3.3,
            "vbus": 5, "swdio": 3.3, "swclk": 3.3}),
    "manufacturer": "Raspberry Pi", "model": "Pico",
    "datasheet": "https://datasheets.raspberrypi.com/pico/pico-datasheet.pdf",
    "provenance": "PCB plan dimensions are published. Height is an assumed CAD clearance envelope.",
    "flash_bytes": 2097152, "ram_bytes": 270336, "programming": ["USB BOOTSEL", "SWD"],
}


def wiring_findings(spec):
    parts = {part.id: part for part in spec.graph.components}
    used = set()
    warnings = []
    for wire in spec.graph.connections:
        left = (wire.component_a, wire.pin_a)
        right = (wire.component_b, wire.pin_b)
        if left == right or left in used or right in used:
            warnings.append({"severity": "warning", "message": f"Pin conflict at {left[0]}.{left[1]} or {right[0]}.{right[1]}."})
        used.update((left, right))
        pins_a = CATALOG.get(parts[left[0]].catalog_id, {}).get("pins", {})
        pins_b = CATALOG.get(parts[right[0]].catalog_id, {}).get("pins", {})
        if left[1] not in pins_a or right[1] not in pins_b:
            warnings.append({"severity": "warning", "message": "A connection references a pin missing from the catalog."})
            continue
        a, b = pins_a[left[1]], pins_b[right[1]]
        if a is not None and b is not None and abs(a - b) > 0.25:
            warnings.append({"severity": "warning", "message": f"Nominal voltage mismatch: {a:g} V and {b:g} V."})
    return warnings


def bom(spec):
    if spec.engineering.system:
        from .system import bom as system_bom, synthesize
        return [{"part": row["item"], "material": "Hardware" if row["catalog_ids"] else "Consumable",
                 "quantity": row["quantity"], "catalog_id": ",".join(row["catalog_ids"]) or None,
                 "provenance": "; ".join(f"{k}: {v}" for k, v in row["verified"].items()) or
                               "; ".join(row["assumed"]) or "Standard part",
                 "manufacturer": row["manufacturer"], "mpn": row["mpn"], "supplier": row["supplier"]}
                for row in system_bom(synthesize(spec.engineering.system))] + [
            {"part": part.name, "material": part.material, "quantity": 1, "catalog_id": None,
             "provenance": "Project CAD (print from mechanical/printable)", "manufacturer": None, "mpn": None,
             "supplier": None} for part in spec.graph.components if part.printable]
    entries = {}
    for part in spec.graph.components:
        key = part.catalog_id or part.id
        entry = entries.setdefault(key, {
            "part": CATALOG.get(part.catalog_id, {}).get("name", part.name),
            "material": part.material, "quantity": 0, "catalog_id": part.catalog_id,
            "provenance": CATALOG.get(part.catalog_id, {}).get("provenance", "Project CAD"),
        })
        entry["quantity"] += 1
    return list(entries.values())



from . import electronics  # noqa: E402,F401  Registers the electronics modules and electrical data.
