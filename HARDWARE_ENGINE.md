# Hardware engine

The local catalog spans 15 hardware categories, including microcontrollers, single-board computers, batteries, motors and servos, sensors, user controls, displays, connectors, fasteners, and bearings. Entries define nominal dimensions, available mounting and connector reference points, and known placeholder pin metadata. The default catalog entries are explicitly generic. The Raspberry Pi example uses a clearly labeled Raspberry Pi–style SBC envelope.

Add catalog entries through the Hardware screen, select a component in the Builder to move or rotate it, and inspect the live assembly. A local STEP, STL, or OBJ can represent an actual physical part when accurate dimensions are available. The wiring diagram displays individual links and lets the user add and remove endpoint pairs. Nominal voltage mismatches, unknown pins, repeated endpoints, case envelope breaches, and overlapping hardware bounding boxes produce warnings. Warnings describe reference geometry and simple pin rules.

Revision artifacts include a bill of materials with source metadata. The workspace exports the BOM as CSV and the complete design graph as JSON.

KiCad CLI can import and validate its native board and schematic documents and export production formats, including STEP and Gerber. This release supports an exported KiCad STEP as rigid assembly geometry. It ships neither KiCad binaries nor its symbol or footprint libraries. The wiring canvas does not produce schematic or PCB manufacturing files. [KiCad CLI documentation](https://docs.kicad.org/10.0/en/cli/cli.html) · [KiCad library licensing](https://www.kicad.org/libraries/license/).

