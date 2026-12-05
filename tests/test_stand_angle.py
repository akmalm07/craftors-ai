"""Phone stand rest angle: parsed from the prompt, honored by the geometry and kept over the platform."""
import math
from pathlib import Path

import pytest

from craftors.designs import edit, local_plan, template
from craftors.geometry import compile_solid, stand_depth, stand_profile
from craftors.schema import Operation, ProductSpec


def build(prompt):
    blank = ProductSpec(name="Stand")
    spec, _ = edit(blank, local_plan(blank, prompt).operations)
    return spec, {p.key: p.value for p in spec.parameters}


@pytest.mark.parametrize("prompt, angle", [("A phone stand that holds the phone at 60 degrees", 60),
                                           ("tablet stand at 75°", 75), ("phone stand", 70)])
def test_requested_angle_reaches_the_solid(prompt, angle):
    spec, values = build(prompt)
    assert values["angle"] == angle
    rest, _ = stand_profile(values["depth"], values["height"], values["wall"], values["angle"])
    (y0, z0), (y1, z1) = rest[0], rest[1]
    assert math.degrees(math.atan2(z1 - z0, y1 - y0)) == pytest.approx(angle, abs=0.01)
    solid = compile_solid(spec, spec.graph.components[0], Path("."))
    box = solid.BoundingBox()
    assert solid.isValid() and box.ymax <= values["depth"] / 2 + 0.01  # The rest never overhangs the platform.


def test_shallow_angle_deepens_platform_or_explains():
    spec, values = build("phone stand at 60 degrees")
    assert values["depth"] >= stand_depth(values["height"], 60)
    assert any("Depth increased" in note for note in spec.assumptions)
    with pytest.raises(ValueError, match="needs a depth of at least"):
        edit(spec, [Operation(tool="set_dimensions", parameters={"angle": 45, "depth": 80})])


def test_legacy_stand_without_angle_compiles_unchanged_and_can_gain_one():
    legacy = template("stand")
    legacy.parameters = [p for p in legacy.parameters if p.key != "angle"]
    profile, _ = stand_profile(71, 95, 6)
    assert profile[0] == pytest.approx((71 * 0.15 - 71 * 0.24, 2))
    assert compile_solid(legacy, legacy.graph.components[0], Path(".")).isValid()
    updated, _ = edit(legacy, [Operation(tool="set_dimensions", parameters={"angle": 65})])
    assert {p.key: p.value for p in updated.parameters}["angle"] == 65
