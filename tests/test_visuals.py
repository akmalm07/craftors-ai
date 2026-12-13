"""Display models of catalog electronics: sourced sizes, envelope agreement, pin anchors and the wiring check."""
import copy
from io import BytesIO

import numpy as np
import pytest
import trimesh

import craftors.electronics  # noqa: F401  (registers catalog entries)
import craftors.parts  # noqa: F401
from craftors import system, visuals
from craftors.catalog import CATALOG
from craftors.engineering_types import SystemRequest
from craftors.geometry import export_glb, placed_anchors

MODELED = sorted(CATALOG)
# Details drawn past the envelope on purpose: header pins under boards, switch and LED legs, wire stubs.
OUTSIDE = {"esp32-devkit": ("header", "pins"), "arduino-nano": ("header",), "oled-096": ("header",),
           "display": ("header",), "tact-switch": ("legs",), "button": ("legs",), "switch": ("legs",),
           "led": ("legs",), "connector": ("legs",), "pump-3v": ("wire", "inlet"), "servo-sg92r": ("wire",),
           "servo": ("wire",), "battery": ("wire",), "compact-battery": ("wire",)}


def test_every_catalog_part_has_a_model_and_says_where_it_comes_from():
    for key in CATALOG:
        assert visuals.build(key, CATALOG[key]["dimensions"]) is not None, key
        entry = visuals.SOURCES[key]
        assert entry["assumed"], key  # Every model states what is drawn for illustration.
        assert entry["source"] is None or entry["source"].startswith("https://"), key


def test_pico_and_nano_follow_their_published_pinouts():
    pico = visuals.build("rp2040-pico", CATALOG["rp2040-pico"]["dimensions"])
    xy = lambda name: [tuple(a["p"][:2]) for a in pico.anchors[name]]
    # 40 pins in two rows 17.78 mm apart at 2.54 mm; pin 1 (GP0) and pin 40 (VBUS) at the USB end, opposite sides.
    rows = sorted({round(a["p"][1], 2) for name in visuals.PICO_LEFT + visuals.PICO_RIGHT for a in pico.anchors[name]
                   if abs(a["p"][1]) > 1})  # The SWD ground pad sits on the centre line.
    assert rows == [-8.89, 8.89]
    (x1, y1), (x40, y40) = xy("gp0")[0], xy("vbus")[0]
    assert x1 == x40 == min(p[0] for name in visuals.PICO_LEFT for p in xy(name)) and y1 * y40 < 0
    assert abs(x1 + 19 * 2.54 / 2) < 1e-6  # 20 pins per side, centred on the 51 mm board.
    assert abs(xy("gp1")[0][0] - x1 - 2.54) < 1e-6 and len(xy("gnd")) == 8  # Pins 3, 8, 13, 18, 23, 28, 38 and the SWD pad; pin 33 is AGND.
    nano = visuals.build("arduino-nano", CATALOG["arduino-nano"]["dimensions"])
    ys = {round(nano.anchors[name][0]["p"][1], 2) for name in visuals.NANO_D13_SIDE + visuals.NANO_D12_SIDE}
    assert sorted(ys) == [-7.62, 7.62]
    assert nano.anchors["d13"][0]["p"][0] == nano.anchors["d12"][0]["p"][0] == min(
        a["p"][0] for points in nano.anchors.values() for a in points)
    assert len(nano.anchors["gnd"]) == 2


def node(model, *words):
    found = [mesh for name, mesh in model.meshes() if all(word in name for word in words)]
    assert found, words
    return trimesh.util.concatenate(found) if len(found) > 1 else found[0]


@pytest.mark.parametrize("key", MODELED)
def test_model_fills_its_envelope_and_anchors_every_pin(key):
    dims = CATALOG[key]["dimensions"]
    model = visuals.build(key, dims)
    body = [mesh for name, mesh in model.meshes() if not any(word in name for word in OUTSIDE.get(key, ()))]
    bounds = trimesh.util.concatenate(body).bounds
    w, d, h = dims
    envelope = np.array([[-w / 2, -d / 2, 0], [w / 2, d / 2, h]])
    assert np.all(bounds[0] >= envelope[0] - 0.05) and np.all(bounds[1] <= envelope[1] + 0.05), (key, bounds)
    # Drawn at the stated size: the model spans the envelope's footprint.
    assert bounds[1][0] - bounds[0][0] >= 0.95 * w and bounds[1][1] - bounds[0][1] >= 0.95 * d, key
    assert set(CATALOG[key]["pins"]) <= set(model.anchors), key
    for points in model.anchors.values():
        for point in points:
            assert abs(np.linalg.norm(point["d"]) - 1) < 1e-6
            assert np.all(np.abs(point["p"]) <= np.array([w, d, h]) / 2 + 15)


def test_devkitc_matches_the_espressif_drawing_and_module_datasheet():
    model = visuals.build("esp32-devkit", CATALOG["esp32-devkit"]["dimensions"])
    board = node(model, "pcb__board").extents
    assert board[0] == pytest.approx(48.26, abs=0.01) and board[1] == pytest.approx(27.94, abs=0.01)
    module = node(model, "module-board").bounds
    assert module[1][0] - module[0][0] == pytest.approx(25.5) and module[1][1] - module[0][1] == pytest.approx(18.0)
    pcb_end = node(model, "pcb__board").bounds[1][0]
    assert module[1][0] - pcb_end == pytest.approx(6.04, abs=0.01)  # Module overhangs the board end.
    shield_top = node(model, "module-shield").bounds[1][2]
    assert shield_top - 1.6 == pytest.approx(3.1, abs=0.01)  # Module height above the board.
    # Two rows of 19 pins on a 2.54 mm pitch, 25.40 mm apart; pin 1 (3V3) at the module end, 5V at the USB end.
    rows = {}
    for name in visuals.J2 + visuals.J3:
        for anchor in model.anchors[name]:
            rows.setdefault(round(anchor["p"][1], 2), set()).add(round(anchor["p"][0], 3))
    assert sorted(rows) == [-12.7, 12.7] and all(len(xs) == 19 for xs in rows.values())
    xs = sorted(next(iter(rows.values())))
    assert np.allclose(np.diff(xs), 2.54)
    assert model.anchors["v3v3"][0]["p"][0] > model.anchors["vin"][0]["p"][0]
    usb = node(model, "usb-connector").bounds
    assert usb[0][0] < model.anchors["vin"][0]["p"][0]
    assert len(model.anchors["gnd"]) == 3  # J2 pin 14, J3 pins 1 and 7.


def test_bus_strip_keeps_sda_and_scl_on_separate_strip_segments():
    # A 30 x 10 mm stripboard has four strips at 2.54 mm. SDA and SCL share the fourth strip, which is cut at its middle
    # hole, so every SDA pin must sit on one side of the cut and every SCL pin on the other, with no shared hole.
    dims = CATALOG["power-bus"]["dimensions"]
    assert tuple(dims[:2]) == (30.0, 10.0)
    model = visuals.build("power-bus", dims)
    sda = sorted(a["p"][0] for a in model.anchors["sda"])
    scl = sorted(a["p"][0] for a in model.anchors["scl"])
    assert sda and scl and max(sda) < min(scl) - 2.54 + 1e-6
    rows = {rail: {round(a["p"][1], 3) for a in model.anchors[rail]} for rail in model.anchors}
    assert rows["sda"] == rows["scl"] and all(len(r) == 1 for r in rows.values())
    assert len({next(iter(rows[r])) for r in ("v3v3", "vin", "gnd", "sda")}) == 4
    holes = [tuple(a["p"]) for pins in model.anchors.values() for a in pins]
    assert len(holes) == len(set(holes)), "two rails share a hole"
    record = next(r for r in craftors.parts.PART_RECORDS if r["id"] == "power-bus")
    assert "30 x 10" in record["model"] and any("cut at its middle hole" in note for note in record["assumed"])


def test_visual_glb_keeps_named_coloured_nodes(tmp_path):
    model = visuals.build("oled-128x64", CATALOG["oled-128x64"]["dimensions"])
    export_glb(tmp_path / "visual.glb", model.meshes())
    scene = trimesh.load(BytesIO((tmp_path / "visual.glb").read_bytes()), file_type="glb")
    names = set(scene.graph.nodes_geometry)
    assert any(name.startswith("glass__glass__") for name in names) and any(name.startswith("pcb__board__") for name in names)
    for name in names:
        # three.js keeps these names intact: no reserved characters, no whitespace.
        assert not set(name) & set("[].:/ \t"), name
        finish, label, color = name.split("__")
        assert finish in {"pcb", "metal", "gold", "plastic", "glass"} and len(color) == 6
    # Glass (the screen) faces +z, the side the front window sees once the display is rotated into the wall.
    glass = next(geometry for name, geometry in scene.geometry.items() if name.startswith("glass__glass"))
    assert glass.bounds[1][1] == pytest.approx(6.2e-3, abs=1e-5)  # Y-up and metres at the glTF boundary.


def test_anchors_follow_the_part_pose():
    anchors = {"p": [{"p": [1.0, 0.0, 0.0], "d": [1.0, 0.0, 0.0]}]}
    placed = placed_anchors(anchors, (10.0, 20.0, 30.0), (0, 0, 90))
    assert placed["p"][0]["p"] == pytest.approx([10.0, 21.0, 30.0], abs=1e-3)
    assert placed["p"][0]["d"] == pytest.approx([0.0, 1.0, 0.0], abs=1e-4)


def test_parts_without_a_model_still_get_anchors():
    anchors = visuals.anchors("relay-1ch", CATALOG["relay-1ch"]["dimensions"])
    assert set(anchors) == set(CATALOG["relay-1ch"]["pins"])


BLOCKS = {
    "money box": [{"kind": "item_input", "count": 2, "items": [{"name": "A", "width_mm": 20, "thickness_mm": 2, "value": 1},
                                                              {"name": "B", "width_mm": 24, "thickness_mm": 2, "value": 5}]},
                  {"kind": "display"}],
    "feeder": [{"kind": "servo_dispenser"}, {"kind": "button"}],
    "plant": [{"kind": "soil_moisture_sensor"}, {"kind": "water_pump"}, {"kind": "display"}],
    "monitor": [{"kind": "temperature_sensor"}, {"kind": "display"}, {"kind": "button", "count": 2}],
}


@pytest.mark.parametrize("name", BLOCKS)
def test_every_part_pin_is_wired(name):
    plan = system.synthesize(SystemRequest(name=name, blocks=BLOCKS[name]))
    rows = [row for row in system.electrical_checks(plan) if row["code"] == "SYS_PIN_CONNECTED"]
    assert rows and all(row["status"] == "PASS" for row in rows), [row["message"] for row in rows]
    spec = system.build(SystemRequest(name=name, blocks=BLOCKS[name]))
    ends = {(c.component_a, c.pin_a) for c in spec.graph.connections} | {(c.component_b, c.pin_b) for c in spec.graph.connections}
    for part in spec.graph.components:
        if part.shape == "hardware" and part.catalog_id not in {"esp32-devkit", "power-bus", "m3-screw"}:
            for pin in CATALOG[part.catalog_id]["pins"]:
                assert (part.id, pin) in ends, (part.id, pin)
            for pin in {pin for part_id, pin in ends if part_id == part.id}:
                assert pin in visuals.anchors(part.catalog_id, part.dimensions)


def test_button_ground_leg_is_wired():
    plan = system.synthesize(SystemRequest(name="b", blocks=[{"kind": "button"}]))
    assert {"part": "button-1", "pin": "b", "peer": "power-bus", "peer_pin": "gnd", "net": "GND"} in plan["nets"]


def test_an_unwired_pin_fails():
    plan = system.synthesize(SystemRequest(name="b", blocks=[{"kind": "button"}]))
    broken = copy.deepcopy(plan)
    broken["nets"] = [row for row in broken["nets"] if not (row["part"] == "button-1" and row["pin"] == "b")]
    rows = [row for row in system.electrical_checks(broken) if row["code"] == "SYS_PIN_CONNECTED" and row["status"] == "FAIL"]
    assert rows and "b" in rows[0]["message"]


@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_every_wire_joins_pins_at_the_same_voltage(name):
    plan = system.synthesize(SystemRequest(name=name, blocks=BLOCKS[name]))
    rows = [row for row in system.electrical_checks(plan) if row["code"] == "SYS_WIRE_VOLTAGE"]
    assert [row["status"] for row in rows] == ["PASS"], rows
    assert rows[0]["actual"] == len(system.wires(plan))


def test_a_wire_between_different_voltages_fails():
    # Move the servo's supply from the 5 V rail to the 3.3 V rail: the check must name both ends and both levels.
    plan = system.synthesize(SystemRequest(name="f", blocks=BLOCKS["feeder"]))
    broken = copy.deepcopy(plan)
    for row in broken["nets"]:
        if row["part"] == "servo" and row["pin"] == "vcc":
            row["peer_pin"] = "v3v3"
    rows = [row for row in system.electrical_checks(broken) if row["code"] == "SYS_WIRE_VOLTAGE"]
    assert rows and all(row["status"] == "FAIL" for row in rows)
    assert "servo.vcc (5 V)" in rows[0]["message"] and "power-bus.v3v3 (3.3 V)" in rows[0]["message"]


def test_screw_display_model_matches_the_cad_screw_head_up():
    # The CAD screw, every placement and the display model share one frame: shank tip at z = 0, head on top.
    from craftors.catalog import M3_HEAD, M3_SHANK
    dims = CATALOG["m3-screw"]["dimensions"]
    assert tuple(dims) == (5.6, 5.6, M3_SHANK + M3_HEAD) == (5.6, 5.6, 10.4)  # ISO 7045 M3 x 8.
    model = visuals.build("m3-screw", dims)
    head, thread = node(model, "head"), node(model, "thread")
    assert abs(head.bounds[0][2] - M3_SHANK) < 1e-6 and abs(head.bounds[1][2] - 10.4) < 1e-6
    assert thread.bounds[0][2] == 0 and thread.bounds[1][2] <= M3_SHANK + 0.06
    radii = np.hypot(*thread.vertices[(thread.vertices[:, 2] > 2) & (thread.vertices[:, 2] < 6)][:, :2].T)
    assert abs(radii.max() - 1.5) < 0.01 and abs(radii.min() - (3 - 1.0825 * 0.5) / 2) < 0.01  # M3 x 0.5 thread.


@pytest.mark.parametrize("family", ["sensor", "pi", "enclosure"])
def test_template_screws_seat_on_the_lid_and_bite_the_corner_boss(family):
    from pathlib import Path
    import cadquery as cq
    from craftors import geometry
    from craftors.designs import template
    spec = template(family)
    sizes = geometry.parameters(spec)
    parts = {part.id: part for part in spec.graph.components}
    solid = lambda part: geometry.placed_solid(geometry.compile_solid(spec, part, Path(".")),
                                               geometry.placement(spec, part), part.rotation)
    base, lid, screw = solid(parts["base"]), solid(parts["lid"]), solid(parts["screw-1"])
    tip = screw.BoundingBox().zmin
    assert abs(tip + geometry.M3_SHANK - lid.BoundingBox().zmax) < 1e-6  # Head underside on the lid's top face.
    assert screw.intersect(lid).Volume() < 1e-6  # The lid hole clears the shank.
    x, y, _ = geometry.placement(spec, parts["screw-1"])
    rim = cq.Workplane("XY").box(1, 1, 0.2).translate((x + 2.5, y, sizes["height"] - 0.15)).val()
    assert base.intersect(rim).Volume() > 0.15  # The boss reaches the rim: no gap under the lid.
    bite = screw.intersect(base).Volume()  # Only the thread's bite into the 2.6 mm pilot hole.
    assert 0 < bite < np.pi * (1.5 ** 2 - 1.3 ** 2) * geometry.M3_SHANK


def test_product_and_showcase_screws_seat_flush():
    from pathlib import Path
    from craftors import geometry, showcase
    solid = lambda spec, part: geometry.placed_solid(geometry.compile_solid(spec, part, Path(".")),
                                                     geometry.placement(spec, part), part.rotation)
    spec = system.build(SystemRequest(name="m", blocks=BLOCKS["money box"]))
    parts = {part.id: part for part in spec.graph.components}
    screw = solid(spec, parts["screw-1"]).BoundingBox()
    assert abs(screw.zmin) < 1e-6 and abs(screw.zmax - 10.4) < 1e-6  # Head flush in the base counterbore.
    drone = showcase.drone()
    parts = {part.id: part for part in drone.graph.components}
    plate, screw = solid(drone, parts["top-plate"]), solid(drone, parts["screw-1"])
    assert abs(screw.BoundingBox().zmin + geometry.M3_SHANK - plate.BoundingBox().zmax) < 1e-6
