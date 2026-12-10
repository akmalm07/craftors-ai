"""Multi-part showcase products built from bounded solid features: a quadcopter and a tabletop refractor.

They seed the public examples beside the parametric templates and show what the feature graph can assemble.
Every part is an ordinary custom component, so the designs compile, export and edit like any other project.
Dimensions are generic and illustrative. They are not a flight-ready airframe or a working optical design:
motor, propeller, battery and lens envelopes are nominal and must be checked against the real hardware.
"""
import math

from .designs import hardware
from .schema import Component, DesignGraph, Feature, ProductSpec

SHOWCASE = {
    "drone": ("Quadcopter Frame", "A 220 mm class quadcopter: a nylon X frame with landing legs, four motors, "
              "propellers, a flight controller under a canopy, a camera pod and an underslung battery."),
    "telescope": ("Tabletop Refractor", "An 80 mm class refractor on an alt-azimuth fork and a tabletop tripod, "
                  "with a dew shield, finder scope, focuser and eyepiece."),
}


def feature(operation, **values):
    return Feature(operation=operation, **values)


def revolved(profile, at=(0, 0, 0)):
    """A solid of revolution about the part's Z axis. Profile points are (radius, z) in millimeters."""
    return feature("revolve", profile=[(round(r, 3), round(z, 3)) for r, z in profile], at=at)


def bar(length, width, angle):
    """A flat bar centered on the origin along the given heading, as an extrudable outline."""
    u = (math.cos(math.radians(angle)), math.sin(math.radians(angle)))
    n = (-u[1], u[0])
    corners = [(s * length / 2, t * width / 2) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return [(round(a * u[0] + b * n[0], 3), round(a * u[1] + b * n[1], 3)) for a, b in corners]


def part(id, name, material, color, features, position=(0, 0, 0), rotation=(0, 0, 0), printable=True):
    return Component(id=id, name=name, shape="custom", material=material, color=color, features=features,
                     position=position, rotation=rotation, printable=printable)


def drone():
    reach, deck = 78, 38
    frame = [feature("box", dimensions=(70, 56, 4)),
             feature("extrude", profile=bar(2 * reach * math.sqrt(2) + 12, 16, 45), amount=4),
             feature("extrude", profile=bar(2 * reach * math.sqrt(2) + 12, 16, -45), amount=4)]
    for x in (-reach, reach):
        for y in (-reach, reach):
            frame.append(feature("cylinder", radius=14, dimensions=(28, 28, 4), at=(x, y, 0)))
    for x in (-50, 50):
        for y in (-50, 50):
            frame.append(feature("cylinder", radius=4, dimensions=(8, 8, 32), at=(x, y, -32)))
            frame.append(feature("sphere", radius=5.5, at=(x, y, -32)))
    for x in (-12.5, 12.5):
        for y in (-12.5, 12.5):
            frame.append(feature("cylinder", radius=2.2, dimensions=(4.4, 4.4, 6), at=(x, y, 4)))
    top = deck + 4
    parts = [part("frame", "X frame with landing legs", "PA12", "#2b3034", frame, position=(0, 0, deck))]
    parts.append(part("board", "Flight controller", "PCB", "#1d6b4a", [
        feature("box", dimensions=(32, 32, 1.6)),
        feature("box", dimensions=(9, 9, 1.4), at=(0, 0, 1.6)),
        feature("box", dimensions=(5, 3, 1), at=(-9, 9, 1.6)),
        feature("box", dimensions=(4, 6, 2.2), at=(10, -8, 1.6)),
        feature("hole", radius=1.6, dimensions=(3.2, 3.2, 4), at=(12.5, 12.5, -1)),
        feature("hole", radius=1.6, dimensions=(3.2, 3.2, 4), at=(-12.5, 12.5, -1)),
        feature("hole", radius=1.6, dimensions=(3.2, 3.2, 4), at=(12.5, -12.5, -1)),
        feature("hole", radius=1.6, dimensions=(3.2, 3.2, 4), at=(-12.5, -12.5, -1)),
    ], position=(0, 0, top + 6), printable=False))
    for index, (x, y) in enumerate(((reach, reach), (-reach, reach), (-reach, -reach), (reach, -reach)), 1):
        parts.append(part(f"motor-{index}", f"Brushless motor {index}", "Aluminum", "#b8352b", [
            feature("cylinder", radius=11, dimensions=(22, 22, 4)),
            feature("cylinder", radius=14, dimensions=(28, 28, 13), at=(0, 0, 4)),
            feature("cylinder", radius=6, dimensions=(12, 12, 1.5), at=(0, 0, 17)),
            feature("cylinder", radius=2.5, dimensions=(5, 5, 9), at=(0, 0, 18.5)),
        ], position=(x, y, top), printable=False))
    parts.append(part("battery", "4S LiPo battery", "Hardware", "#30363d", [
        feature("box", dimensions=(74, 35, 26)),
        feature("fillet", amount=4),
        feature("box", dimensions=(62, 36, 6), at=(0, 0, 10)),
    ], position=(0, 0, deck - 27), printable=False))
    parts.append(part("canopy", "Canopy", "PETG", "#e9eef0", [revolved([
        (26, 0), (25.2, 7), (22.5, 13.5), (17.5, 19), (10, 22.5), (0, 23.6),
        (0, 21.8), (9.2, 20.8), (16, 17.6), (20.8, 12.6), (23.4, 6.6), (24.2, 0)])],
        position=(0, 0, top)))
    parts.append(part("camera", "FPV camera pod", "Aluminum", "#24292e", [
        feature("box", dimensions=(18, 19, 18)),
        feature("cylinder", radius=7, dimensions=(14, 14, 6), at=(0, 0, 18)),
        feature("cylinder", radius=5, dimensions=(10, 10, 1.2), at=(0, 0, 24)),
    ], position=(29.5, 0, top + 9), rotation=(0, 90, 0), printable=False))
    for index, (x, y) in enumerate(((31, 23), (-31, 23), (-31, -23), (31, -23)), 1):
        screw = hardware("m3-screw", f"screw-{index}", (x, y, top - 7.4), f"Frame screw {index}")
        parts.append(screw)
    blade = [(5, -4.5), (22, -8), (44, -7.5), (58, -4.5), (63, -1), (62, 2.5), (52, 4.8), (30, 6.2), (12, 5.4),
             (5, 4)]
    for index, (x, y) in enumerate(((reach, reach), (-reach, reach), (-reach, -reach), (reach, -reach)), 1):
        parts.append(part(f"prop-{index}", f"Propeller {index}", "PLA", "#f08a3c", [
            feature("cylinder", radius=5.5, dimensions=(11, 11, 6)),
            feature("extrude", profile=blade, amount=1.8, at=(0, 0, 2)),
            feature("extrude", profile=[(-a, -b) for a, b in blade], amount=1.8, at=(0, 0, 2)),
            feature("hole", radius=2.65, dimensions=(5.3, 5.3, 8), at=(0, 0, -1)),
        ], position=(x, y, top + 20.5), rotation=(0, 0, 35 + 50 * index)))
    return ProductSpec(
        name=SHOWCASE["drone"][0], family="custom", description=SHOWCASE["drone"][1],
        requirements=["Use millimeters for all engineering dimensions.",
                      "Keep 5-inch propellers clear of each other and of the canopy."],
        assumptions=["Generic 220 mm class airframe. Motor, propeller, battery and camera envelopes are nominal.",
                     "Not flight-tested. Check arm stiffness, propeller clearance and balance on the real build."],
        graph=DesignGraph(components=parts))


def telescope():
    hub = 272.2
    legs = []
    for index, heading in enumerate((0, 120, 240), 1):
        outward = (-math.sin(math.radians(heading)), math.cos(math.radians(heading)))
        legs.append(part(f"leg-{index}", f"Tripod leg {index}", "Aluminum", "#c9ced4", [
            feature("cylinder", radius=6, dimensions=(12, 12, 280), at=(0, 0, -280)),
            feature("sphere", radius=9, at=(0, 0, -280)),
        ], position=(round(24 * outward[0], 3), round(24 * outward[1], 3), hub), rotation=(20, 0, heading),
            printable=False))
    tray = [(round(62 * -math.sin(math.radians(h)), 3), round(62 * math.cos(math.radians(h)), 3))
            for h in (0, 120, 240)]
    eyepieces = [feature("hole", radius=8, dimensions=(16, 16, 8), at=(round(x * .42, 3), round(y * .42, 3), -1))
                 for x, y in tray]
    head_top = hub + 2.5 + 40
    altitude = head_top + 105
    tilt = (-55, 0, 0)
    tube = (0, 0, altitude)
    parts = [*legs,
             part("head", "Tripod head", "Aluminum", "#3a4046", [revolved([
                 (0, 0), (36, 0), (36, 10), (20, 15), (15, 40), (0, 40)])], position=(0, 0, hub + 2.5),
                 printable=False),
             part("tray", "Accessory tray", "PETG", "#3b4a52", [
                 feature("extrude", profile=tray, amount=5), *eyepieces], position=(0, 0, 138)),
             part("fork", "Altitude fork", "PA12", "#2f3439", [
                 feature("box", dimensions=(140, 50, 10)),
                 feature("box", dimensions=(10, 40, 112), at=(-63, 0, 8)),
                 feature("box", dimensions=(10, 40, 112), at=(63, 0, 8)),
                 feature("cutout", dimensions=(12.5, 14, 14), at=(-63, 0, 98)),
                 feature("cutout", dimensions=(12.5, 14, 14), at=(63, 0, 98)),
             ], position=(0, 0, head_top)),
             part("tube", "Optical tube", "PETG", "#f1f2ee", [revolved([
                 (44, -170), (46, -170), (46, 190), (44, 190)])], position=tube, rotation=tilt),
             part("cradle", "Tube cradle ring", "PA12", "#2f3439", [revolved([
                 (46.3, -22), (52, -22), (52, 22), (46.3, 22)])], position=tube, rotation=tilt),
             part("knobs", "Altitude axle and clutch knobs", "Aluminum", "#b48a3c", [
                 feature("cylinder", radius=6, dimensions=(12, 12, 16.5), at=(0, 0, 52.5)),
                 feature("cylinder", radius=12, dimensions=(24, 24, 12), at=(0, 0, 69)),
                 feature("cylinder", radius=6, dimensions=(12, 12, 16.5), at=(0, 0, -69)),
                 feature("cylinder", radius=12, dimensions=(24, 24, 12), at=(0, 0, -81)),
             ], position=tube, rotation=(0, 90, 0), printable=False),
             part("dew-shield", "Dew shield", "PETG", "#2a2f33", [revolved([
                 (46.6, 150), (50, 150), (50, 296), (52.5, 296), (52.5, 302), (46.6, 302)])],
                 position=tube, rotation=tilt),
             part("lens", "Objective lens", "Resin", "#a9d8f2", [revolved([
                 (0, 184), (43.4, 184.6), (43.4, 187.6), (0, 189.2)])], position=tube, rotation=tilt,
                 printable=False),
             part("focuser", "Rack-and-pinion focuser", "Aluminum", "#25292d", [
                 revolved([(0, -170), (46, -170), (46, -180), (21, -185), (21, -214), (16.5, -214),
                           (16.5, -240), (0, -240)]),
                 feature("box", dimensions=(12, 30, 14), at=(0, -26, -206)),
             ], position=tube, rotation=tilt, printable=False),
             part("finder", "Finder scope", "Aluminum", "#25292d", [
                 feature("box", dimensions=(10, 8, 34), at=(0, -50.2, 70)),
                 revolved([(0, -30), (10, -30), (10, 70), (13.5, 74), (13.5, 96), (0, 96)], at=(0, -64, 40)),
             ], position=tube, rotation=tilt, printable=False),
             part("eyepiece", "Eyepiece", "Aluminum", "#1b1e21", [revolved([
                 (0, -240.2), (12.5, -240.2), (12.5, -262), (15, -264), (15, -280), (11, -284), (0, -284)])],
                 position=tube, rotation=tilt, printable=False)]
    return ProductSpec(
        name=SHOWCASE["telescope"][0], family="custom", description=SHOWCASE["telescope"][1],
        requirements=["Use millimeters for all engineering dimensions.",
                      "Keep the eyepiece reachable from a seated position at a 35° altitude."],
        assumptions=["Generic 80 mm class refractor envelope. The lens is a placeholder, not an optical design.",
                     "Check tripod stability with the real tube weight and balance point."],
        graph=DesignGraph(components=parts))


SPECS = {"drone": drone, "telescope": telescope}
