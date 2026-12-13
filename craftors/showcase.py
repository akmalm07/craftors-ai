"""Multi-part showcase products built from bounded solid features: a quadcopter and a tabletop refractor.

They seed the public examples beside the parametric templates and show what the feature graph can assemble.
Every part is an ordinary custom component, so the designs compile, export and edit like any other project.
Dimensions are generic and illustrative. They are not a flight-ready airframe or a working optical design:
motor, propeller, battery and lens envelopes are nominal and must be checked against the real hardware.
"""
import math

from .catalog import M3_SHANK
from .designs import hardware
from .schema import Component, DesignGraph, Feature, ProductSpec

SHOWCASE = {
    "drone": ("Quadcopter Frame (concept)", "Concept model, not flight-tested. A 220 mm class quadcopter: stacked "
              "carbon plates with bolt-on arms and tube legs, four motors and bought propellers, a flight controller "
              "under a canopy, a gimbal camera and a strapped battery. Thrust, vibration and crash loads are not "
              "verified; use a proven open frame for anything that flies."),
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
    """A stacked carbon frame: bottom plate, four bolt-on arms with tube legs, standoffs and a top plate."""
    B, reach = 46.0, 80 * math.sqrt(2)
    plate_top, arm_top, deck = B + 3, B + 8, B + 30
    standoffs = [(34, 12), (-34, 12), (-34, -12), (34, -12)]
    root = ((22, 5), (22, -5))  # Arm-root bolt positions in each arm's own frame.

    def turn(point, heading):
        c, s = math.cos(math.radians(heading)), math.sin(math.radians(heading))
        return (round(point[0] * c - point[1] * s, 3), round(point[0] * s + point[1] * c, 3), -1)

    arm_bolts = [turn(point, heading) for heading in (45, 135, 225, 315) for point in root]
    parts = [part("bottom-plate", "Bottom plate", "Carbon Fiber", "#24272b", [
        feature("extrude", profile=[(56, 0), (44, 32), (-44, 32), (-56, 0), (-44, -32), (44, -32)], amount=3),
        *[feature("hole", radius=6, dimensions=(12, 12, 5), at=(x, y, -1)) for x in (-24, 0, 24) for y in (-18, 18)],
        feature("cutout", dimensions=(4, 22, 5), at=(-8, 0, -1)),
        feature("cutout", dimensions=(4, 22, 5), at=(8, 0, -1)),
        *[feature("hole", radius=1.6, dimensions=(3.2, 3.2, 5), at=point) for point in arm_bolts],
    ], position=(0, 0, B), printable=False)]
    for index, heading in enumerate((45, 135, 225, 315), 1):
        parts.append(part(f"arm-{index}", f"Carbon arm {index}", "Carbon Fiber", "#24272b", [
            feature("extrude", profile=[(16, -8), (reach - 6, -9), (reach - 6, 9), (16, 8)], amount=5),
            feature("cylinder", radius=15, dimensions=(30, 30, 5), at=(reach, 0, 0)),
            feature("cutout", dimensions=(22, 6, 7), at=(48, 0, -1)),
            feature("cutout", dimensions=(18, 6, 7), at=(78, 0, -1)),
            feature("hole", radius=3.5, dimensions=(7, 7, 7), at=(reach, 0, -1)),
            *[feature("hole", radius=1.6, dimensions=(3.2, 3.2, 7), at=(round(reach + dx, 3), dy, -1))
              for dx, dy in ((8, 0), (-8, 0), (0, 8), (0, -8))],
            *[feature("hole", radius=1.6, dimensions=(3.2, 3.2, 7), at=(x, y, -1)) for x, y in root],
            feature("cylinder", radius=4, dimensions=(8, 8, B - 3), at=(60, 0, -(B + 3) + 6)),
            feature("sphere", radius=6, at=(60, 0, -(B + 3) + 6)),
        ], position=(0, 0, plate_top), rotation=(0, 0, heading), printable=False))
    for index, (x, y) in enumerate(standoffs, 1):
        parts.append(part(f"standoff-{index}", f"Standoff {index}", "Aluminum", "#3567d4", [
            feature("cylinder", radius=2.6, dimensions=(5.2, 5.2, deck - plate_top))], position=(x, y, plate_top),
            printable=False))
    parts.append(part("board", "Flight controller", "PCB", "#1d6b4a", [
        feature("box", dimensions=(36, 36, 1.6)),
        feature("box", dimensions=(9, 9, 1.4), at=(0, 0, 1.6)),
        feature("box", dimensions=(6, 4, 1.2), at=(-10, 10, 1.6)),
        feature("box", dimensions=(4, 7, 2.4), at=(11, -9, 1.6)),
        feature("box", dimensions=(8, 3, 2.2), at=(-12, -14, 1.6)),
        *[feature("cylinder", radius=2.2, dimensions=(4.4, 4.4, 4), at=(x, y, -4))
          for x in (-15.25, 15.25) for y in (-15.25, 15.25)],
    ], position=(0, 0, arm_top + 4), printable=False))
    for index, heading in enumerate((45, 135, 225, 315), 1):
        x, y = (round(80 * math.copysign(1, math.cos(math.radians(heading))), 3),
                round(80 * math.copysign(1, math.sin(math.radians(heading))), 3))
        parts.append(part(f"motor-{index}", f"Brushless motor {index}", "Aluminum", "#1f2328", [
            feature("cylinder", radius=12, dimensions=(24, 24, 3)),
            feature("cylinder", radius=14, dimensions=(28, 28, 15), at=(0, 0, 3)),
            feature("cutout", dimensions=(30, 4, 5), at=(0, 0, 4)),
            feature("cutout", dimensions=(4, 30, 5), at=(0, 0, 4)),
            feature("cylinder", radius=8, dimensions=(16, 16, 1.5), at=(0, 0, 18)),
            feature("cylinder", radius=2.5, dimensions=(5, 5, 9), at=(0, 0, 19.5)),
        ], position=(x, y, arm_top), printable=False))
    parts.append(part("top-plate", "Top plate", "Carbon Fiber", "#24272b", [
        feature("extrude", profile=[(44, 0), (40, 28), (-40, 28), (-44, 0), (-40, -28), (40, -28)], amount=2),
        *[feature("hole", radius=1.7, dimensions=(3.4, 3.4, 4), at=(x, y, -1)) for x, y in standoffs],
        feature("cutout", dimensions=(14, 5, 4), at=(0, 22, -1)),
        feature("cutout", dimensions=(14, 5, 4), at=(0, -22, -1)),
    ], position=(0, 0, deck), printable=False))
    for index, (x, y) in enumerate(standoffs, 1):
        parts.append(hardware("m3-screw", f"screw-{index}", (x, y, deck + 2 - M3_SHANK), f"Plate screw {index}"))
    parts.append(part("canopy", "Canopy", "PETG", "#3d434a", [
        feature("extrude", profile=[(30, 0), (20, 18), (-22, 18), (-26, 10), (-26, -10), (-22, -18), (20, -18)],
                amount=12),
        feature("extrude", profile=[(22, 0), (14, 12), (-16, 12), (-19, 7), (-19, -7), (-16, -12), (14, -12)],
                amount=4, at=(0, 0, 12)),
    ], position=(0, 0, deck + 2)))
    parts.append(part("battery", "4S LiPo battery", "Hardware", "#2f353b", [
        feature("box", dimensions=(72, 35, 27)), feature("fillet", amount=3)], position=(-8, 0, B - 28),
        printable=False))
    parts.append(part("strap", "Battery strap", "TPU", "#c0392b", [
        feature("box", dimensions=(14, 39, 30)),
        feature("cutout", dimensions=(16, 35.4, 27.4), at=(0, 0, 1.8))], position=(-8, 0, B - 30)))
    parts.append(part("gimbal", "Gimbal bracket", "Aluminum", "#2b3035", [
        feature("box", dimensions=(26, 38, 3), at=(0, 0, 22)),
        feature("box", dimensions=(16, 3, 22), at=(0, 17.5, 0)),
        feature("box", dimensions=(16, 3, 22), at=(0, -17.5, 0)),
    ], position=(45, 0, B - 25), printable=False))
    parts.append(part("camera", "FPV camera", "Aluminum", "#1b1e22", [
        feature("box", dimensions=(18, 26, 20)),
        feature("cylinder", radius=8.5, dimensions=(17, 17, 7), at=(0, 0, 20)),
    ], position=(35, 0, B - 14), rotation=(0, 90, 0), printable=False))
    parts.append(part("lens", "Camera lens", "Resin", "#7fb6e0", [
        feature("cylinder", radius=6.5, dimensions=(13, 13, 1.6))], position=(62.05, 0, B - 14),
        rotation=(0, 90, 0), printable=False))
    blade = [(5, -4.5), (22, -8), (44, -7.5), (58, -4.5), (63, -1), (62, 2.5), (52, 4.8), (30, 6.2), (12, 5.4),
             (5, 4)]
    for index, heading in enumerate((45, 135, 225, 315), 1):
        x, y = (round(80 * math.copysign(1, math.cos(math.radians(heading))), 3),
                round(80 * math.copysign(1, math.sin(math.radians(heading))), 3))
        parts.append(part(f"prop-{index}", f"Propeller {index} (bought, 5-inch)", "PA12", "#454b52", [
            feature("cylinder", radius=5.5, dimensions=(11, 11, 6)),
            feature("extrude", profile=blade, amount=1.8, at=(0, 0, 2)),
            feature("extrude", profile=[(-a, -b) for a, b in blade], amount=1.8, at=(0, 0, 2)),
            feature("hole", radius=2.65, dimensions=(5.3, 5.3, 8), at=(0, 0, -1)),
        ], position=(x, y, arm_top + 21), rotation=(0, 0, 35 + 50 * index), printable=False))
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
