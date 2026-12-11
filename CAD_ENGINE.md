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

## Named openings and fitted caps

`craftors/openings.py` names the open tops of cavities in assembly millimeters, for example `tray.compartment-1` to `-3` on the divided tray (−X to +X). It also names box cuts that open through the top of a custom box shell, which full-span divider boxes can split into separate openings. These names go into the agent's context. `fit_lid` takes an opening ID and builds a cap that:

- rests on the rim, covering the opening
- reaches onto shared dividers by at most half their thickness less 0.2 mm, so neighbouring caps don't touch
- locates with a 1.2 mm rectangular lip

The lip's clearance is 0.3 mm plus the fabrication tolerance. It grows to r(1 − 1/√2) + 0.15 mm next to filleted cavity corners. An optional slot can be sized for a US coin (US Mint nominal diameter + 1.5 mm, thickness + 1.0 mm) or given as length × width. Caps are re-derived after every edit, so they follow a resized host. They cannot be moved or have features edited by hand.

Assembly evidence that each part's own checks miss:

- **Floating parts:** a printable part is flagged when it doesn't stand on the assembly's ground plane and isn't linked, through solids within 1.05 mm of each other (OCCT minimum distance), to a part that does. The 1.05 mm allows functional gaps such as hinge pin clearance and clamp gaps.
- **Cap seating:** each cap's compiled bounding box must cover its opening, with the plate within 0.05 mm of the rim.
- **Coin slots:** a coin slot must exceed the coin's diameter by 0.5 mm and its thickness by 0.4 mm.

Rotated hosts and other cavity shapes have no named openings yet.

## Fabrication tolerance

`ProductSpec.fabrication` (schema v4) records the process and the XY tolerance per printed surface. Typical values are FDM 0.15 mm, SLA 0.05 mm and MJF 0.1 mm. The tolerance changes the tests as follows:

- **Fit and clearance tests** pass only if the measured gap stays inside the allowed range at both extremes, gap − tolerance and gap + tolerance.
- **Interference** is reported when the nominal gap is smaller than the tolerance.
- **Access probes** are enlarged by the tolerance.

The default case clearance is 0.4 mm, so an FDM print keeps a positive gap. A separate `port_margin` sizes port and grille openings independently of the button `opening_margin`.

At exact sizes, tangent bumper arcs can defeat OCCT booleans. When that happens, the case is rebuilt with the bumper 0.01 mm smaller, which is below print resolution.

## Environmental verification

`craftors/environmental.py` runs first-order screening tests, chosen from the item type and `ProductSpec.environment` (setting, ambient range, IP target, load, vibration and UV). Each result carries its method in `evidence`.

| Test | Model | Not modeled |
| --- | --- | --- |
| static_stress | Timoshenko central load on a simply supported plate, 15 mm contact. FDM strength is 80 % of bulk yield. The deflection limit is the headroom above the electronics. | Ribs, bosses and anisotropy beyond the strength factor. Use FEA or a load test. |
| ingress_protection | Aperture and seal rules derived from IEC 60529 probe sizes. Gasket, port plugs, 4 or more lid screws, and 2 mm walls for IP67. | Gasket compression and plug fit. This is not a certified test. |
| thermal_rise | ΔT = P/(hA), h = 5 W/m²K sealed or 8 W/m²K vented, plus 15 °C solar gain in sun. | Hot spots and conduction paths. |
| temperature_rating | Material service range against ambient, solar gain and internal heating. | Creep, and grade-specific datasheets. |
| vibration_resonance | FR-4 plate on four corner supports with doubled areal mass. The first mode must be at least 2× the excitation (Steinberg octave rule). | Component masses, connectors and potting. |
| uv_resistance | Material weathering class. | Additives and coatings. |
| power_budget | Nominal module currents, the available source, and supply voltage. | Transients. |

Deterministic repairs follow the test results:

- **Stress:** walls and lid are thickened, since stress scales with 1/t².
- **Ingress:** vents are closed, a lid gasket is added, and IP-rated port plugs are specified.
- **Heat:** vents are added when the IP target allows them.
- **Temperature and UV:** the material is changed, unless the user named one.

Conflicts that a parameter change cannot fix are left failing, with a recommendation. One example is a 5 V board running on a bare cell. Each report lists the physical qualification tests still required.
