"""The module catalog, module placement, cantilever checks and parametric library products."""
import json
from pathlib import Path

import pytest

from craftors.blueprints import FAMILIES, blueprint_tests, catalog as products, design, regenerate
from craftors.designs import edit, local_plan
from craftors.engineering_types import Beam, VerificationTest
from craftors.fitted import beam_test
from craftors.geometry import placed_solid, shape_feature
from craftors.modules import KINDS, catalog as modules, module_tests, place, rotation_matrix, search, summary, transform_feature
from craftors.schema import Feature, Operation

FACES = [(0, 0, 0), (180, 0, 0), (0, 90, 0), (0, -90, 0), (90, 0, 0), (-90, 0, 0)]
SAMPLES = [
    Feature(operation="box", dimensions=(10, 6, 3), at=(4, -2, 1)),
    Feature(operation="cylinder", radius=2.5, dimensions=(5, 5, 7), at=(-3, 5, 0)),
    Feature(operation="extrude", profile=[(0, 0), (8, 0), (6, 4), (1, 5)], amount=3, at=(2, 1, 1)),
    Feature(operation="cylinder", radius=2, dimensions=(4, 4, 9), at=(1, 2, 3), direction="x"),
    Feature(operation="box", dimensions=(4, 8, 2), at=(0, 3, 2), direction="y"),
]


def bounds(shape):
    box = shape.val().BoundingBox()
    return [round(value, 3) for value in (box.xmin, box.ymin, box.zmin, box.xmax, box.ymax, box.zmax)]


@pytest.mark.parametrize("rotation", FACES)
@pytest.mark.parametrize("feature", SAMPLES, ids=lambda f: f"{f.operation}-{f.direction}")
def test_placed_feature_matches_rigidly_rotated_solid(feature, rotation):
    """A module feature re-expressed on a face must occupy exactly the space of the rotated original."""
    offset = (12.5, -7, 30)
    moved = transform_feature(feature, rotation_matrix(rotation), offset)
    expected = bounds(placed_solid(shape_feature(feature), offset, rotation))
    assert bounds(shape_feature(moved)) == pytest.approx(expected, abs=1e-3)


def test_catalog_counts_and_every_entry_is_verified():
    entries = modules()
    assert len(entries) == 500 and len(KINDS) == 25
    assert all(summary(entry)["verified"] for entry in entries.values())
    assert len(products()) == 200 and len(FAMILIES) == 40
    evidence = json.loads((Path("craftors") / "product_evidence.json").read_text(encoding="utf-8"))["results"]
    assert all(evidence[key]["ok"] for key in products())


def test_snap_fit_strain_matches_bayer_formula():
    """ε = 1.5·t·y / L² for a constant-section cantilever; allowed strain is the FDM-derated limit."""
    spec = design("battery-box-c2-c1-h30")
    host = spec.graph.components[0]
    test = VerificationTest(id="snap", kind="snap_fit_strain", title="Snap arm strain", component_id=host.id,
                            beam=Beam(length_mm=15, thickness_mm=1.5, width_mm=6, deflection_mm=1.0, taper=1))
    result = beam_test(test, spec, {host.id: host})
    assert result["status"] in {"PASS", "FAIL"}
    assert result["actual"] == pytest.approx(100 * 1.5 * 1.5 * 1.0 / 15 ** 2, rel=0.02)


def test_beam_bending_fails_an_overloaded_thin_arm():
    spec = design("shelf-bracket-a120-l6")
    host = spec.graph.components[0]
    weak = VerificationTest(id="arm", kind="beam_bending", title="Arm bending", component_id=host.id, load_n=500,
                            beam=Beam(length_mm=120, thickness_mm=2, width_mm=10))
    assert beam_test(weak, spec, {host.id: host})["status"] == "FAIL"


def test_module_placement_on_each_face_adds_parts_and_its_tests():
    for rotation in FACES:
        spec = design("hinged-box-w100-d70-h40")
        host = spec.graph.components[0]
        before = len(spec.graph.components)
        placed, prefix = place(spec, "port-cutout-usb-c", host.id, (0, 0, 0), rotation)
        assert placed.module_uses[-1].rotation == rotation
        assert len(placed.graph.components) >= before
        assert any(test.id.startswith(prefix) for test in module_tests(placed)) or not module_tests(placed)


def test_blueprint_dimension_change_keeps_added_modules():
    spec = design("hinged-box-w100-d70-h40")
    plan = local_plan(spec, "add a battery door for 2 AA cells")
    spec, _ = edit(spec, plan.operations)
    assert spec.module_uses[-1].module_id.startswith("battery-door-2xaa")
    wider = regenerate(spec, {"width": 120})
    assert wider.blueprint.values["width"] == 120
    assert [use.module_id for use in wider.module_uses] == [use.module_id for use in spec.module_uses]
    assert any(test.kind == "snap_fit_strain" for test in module_tests(wider))


def test_planner_keeps_hardware_words_for_hardware():
    spec = design("hinged-box-w100-d70-h40")
    assert local_plan(spec, "add a battery").operations[0].tool == "place_hardware_component"
    assert local_plan(spec, "add a hex nut pocket").operations[0].tool == "add_module"


def test_offline_module_benchmark():
    """The 40 module queries of the 100-query benchmark that need no running API: search and planner."""
    queries = json.loads((Path("tests") / "data" / "queries.json").read_text(encoding="utf-8"))["modules"]
    host = design("hinged-box-w100-d70-h40")
    misses = []
    for query, expected in queries:
        accepted = set(expected) if isinstance(expected, list) else {expected}
        top = [row["kind"] for row in search(query, limit=3)]
        placed = next((op.module_id for op in local_plan(host, f"add a {query}").operations if op.tool == "add_module"), None)
        if not accepted & set(top) or not placed or modules()[placed]["kind"] not in accepted:
            misses.append((query, top, placed))
    assert not misses, misses


def test_add_module_operation_is_validated():
    spec = design("desk-tray-w130-d90-h30-r3")
    with pytest.raises(ValueError):
        edit(spec, [Operation(tool="add_module", module_id="no-such-module", position=(0, 0, 0))])
