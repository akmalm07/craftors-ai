# CAD engine

CadQuery 2.7 compiles parametric geometry with Open CASCADE Technology. All templates and custom features use a validated product graph. A component defines a local Z-up coordinate system, feature sequence, material, and assembly placement. Template parameters include width, depth, height, and thickness. When supported, enclosure opt-ins control vents, screw bosses, board bosses, and left or right connector clearance.

The compiler supports boxes, cylinders, spheres, frustums, sketched extrusions and revolutions, vertical-edge fillets and chamfers, open-top shelling, union, difference, intersection, holes, repeated cylinder patterns, structural bosses, lids, and multi-part assemblies. The direct UI covers commonly used primitives and booleans. The API exposes the full constrained feature vocabulary.

## Exports

| Format | Output |
| --- | --- |
| STEP | Open CASCADE B-rep for solids and compound assembly; omitted with mesh-only parts |
| GLB | Tessellated CAD in standard glTF coordinates and meters |
| STL | Triangulated geometry in millimeters |
| OBJ | Triangulated geometry in millimeters |
| 3MF | Core model package with millimeter units |
| DXF | Highest upward-facing planar face with its inner and outer wires, when available |

Custom source files may be imported as rigid parts. STEP retains a B-rep and STL/OBJ remain meshes. CAD checks reject missing, invalid or empty solids, including ineffective subtraction. Watertightness, open edges, and non-manifold edges are measured from tessellation. The system annotates possible clearances using axis-aligned envelopes.

Print preparation uses the same millimeter mesh and a user-selected rotation. Exports apply the rotation and lower the exact minimum Z to the build plate. Overhang is a surface-normal heuristic. The material estimate uses geometric skin volume, infill percentage, and reference material density. The print workspace does not invoke a slicer.

## Fitted device cases

`device_case` and `device` components come from `CaseSpec` values: clearance, wall, back, screen lip, lip thickness, corner bumper, camera margin, camera guard and opening margin. Each case is paired with a non-printable reference body so that fit is measured on real solids. The reference body always follows its case's parameters.

- Body width, height, depth and weight come from the cited Apple specifications. Corner radius, camera plateau, button and port positions are labeled approximations with added margins. Verify them against Apple's Accessory Design Guidelines or a physical device before production.
- Adjacent openings closer than 2 mm are merged so that no thin wall bridge remains. The corner radius of each opening equals its margin, which keeps clearance uniform at feature corners.
- Executed tests: interference volume (OCCT Boolean), minimum gap and per-feature gap (BRepExtrema), access prisms swept from each lens, button and port, screen-lip probes, installation strain ε = 3tδ/(2h²), corner drop energy (quarter-annulus corner volume × ½Eε²), mass and nominal walls. Material constants in `craftors/verification.py` are nominal ranges for first-order estimates.
