# Hardware engine

The local catalog spans 15 hardware categories, including microcontrollers, single-board computers, batteries, motors and servos, sensors, user controls, displays, connectors, fasteners, and bearings. Entries define nominal dimensions, available mounting and connector reference points, and known placeholder pin metadata. The default catalog entries are explicitly generic. The Raspberry Pi example uses a clearly labeled Raspberry Pi–style SBC envelope.

Add catalog entries through the Hardware screen, select a component in the Builder to move or rotate it, and inspect the live assembly. A local STEP, STL, or OBJ can represent an actual physical part when accurate dimensions are available. The wiring diagram displays individual links and lets the user add and remove endpoint pairs. Nominal voltage mismatches, unknown pins, repeated endpoints, case envelope breaches, and overlapping hardware bounding boxes produce warnings. Warnings describe reference geometry and simple pin rules.

Revision artifacts include a bill of materials with source metadata. The workspace exports the BOM as CSV and the complete design graph as JSON.

KiCad CLI can import and validate its native board and schematic documents and export production formats, including STEP and Gerber. This release supports an exported KiCad STEP as rigid assembly geometry. It ships neither KiCad binaries nor its symbol or footprint libraries. The wiring canvas does not produce schematic or PCB manufacturing files. [KiCad CLI documentation](https://docs.kicad.org/10.0/en/cli/cli.html) · [KiCad library licensing](https://www.kicad.org/libraries/license/).

## Electronics modules and fitted enclosures

`craftors/electronics.py` adds common modules with electrical data: ESP32 DevKit, Arduino Nano, Raspberry Pi Pico, TP4056 USB-C charger, MP1584 buck and MT3608 boost converters, an 18650 cell holder, a 0.96 in OLED, a BME280 sensor, a 5 V relay and a 12 mm tactile switch. Each module records its supply range, typical and peak current, heat dissipation, maximum operating temperature, mounting holes and port positions. All of these are nominal vendor values, and each entry's provenance says so. Clone boards differ, so verify each physical module.

`create_electronics_enclosure` takes a list of modules and builds a fitted enclosure around them:

- **Layout:** modules are shelf-packed on the floor. Boards with ports sit against the right wall, rotated so the port faces outward.
- **Corner bosses:** every module is kept clear of the 8 mm lid-screw bosses.
- **Mounting:** each mounting hole gets a standoff.
- **Port openings:** any port within reach of a wall gets a rounded opening. Its margin is 1 mm plus the fabrication tolerance.

**Power budget:**
- **Supply:** the available supply is the strongest source present: a regulator output, a battery's continuous rating, or 500 mA USB.
- **Runtime:** battery runtime uses 80 % of the rated capacity.
- **Supply voltage:** boards that need 5 V are flagged when the only supply is a bare Li-ion cell.
- **Not modeled:** inrush current, brown-out and cable drop.
