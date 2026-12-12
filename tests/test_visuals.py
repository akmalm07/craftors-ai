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

MODELED = ["esp32-devkit", "oled-128x64", "ir-beam-emitter", "ir-beam-receiver", "bme280-board", "soil-sensor-i2c",
           "pump-3v", "servo-sg92r", "tact-switch", "power-bus", "npn-driver"]
# Details drawn past the envelope on purpose: header pins under the DevKitC, switch legs, wire stubs.
OUTSIDE = {"esp32-devkit": ("header", "pins"), "tact-switch": ("legs",), "pump-3v": ("wire", "inlet"),
           "servo-sg92r": ("wire",)}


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
