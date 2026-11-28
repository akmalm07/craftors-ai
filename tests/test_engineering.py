import json
from pathlib import Path
from zipfile import ZipFile

import cadquery as cq
import pytest
import trimesh

from craftors.catalog import wiring_findings
from craftors.designs import edit, local_plan, template
from craftors.geometry import compile_design, compile_solid, print_part
from craftors.schema import Component, DesignGraph, Feature, Operation, PrintSettings, ProductSpec


@pytest.mark.parametrize("family", ["sensor", "stand", "pi", "enclosure", "organizer"])
def test_examples_have_real_exports(tmp_path, family):
    spec = template(family)
    model_dir, cache = tmp_path / "revision", tmp_path / "cache"
    manifest = compile_design(spec, model_dir, tmp_path, cache, {})
    assert len(manifest["components"]) == len(spec.graph.components)
    assert {"step", "stl", "obj", "3mf", "glb"} == set(manifest["exports"])
    assert cq.importers.importStep(str(model_dir / "assembly.step")).val().isValid()
    assert (model_dir / "assembly.glb").read_bytes()[:4] == b"glTF"
    with ZipFile(model_dir / "assembly.3mf") as archive:
        assert b'unit="millimeter"' in archive.read("3D/3dmodel.model")
    part = next(p for p in manifest["components"] if p["id"] in {"base", "stand", "tray"})
    assert part["stats"]["watertight"]
    assert part["stats"]["volume_mm3"] > 0
    assert "dxf" in part["formats"]
    stl = cache / part["artifact_key"] / "model.stl"
    assert trimesh.load(stl).is_watertight
    oriented = tmp_path / "oriented.stl"
    result = print_part(stl, PrintSettings(orientation=(90, 0, 0), bed=(1, 1, 1)), oriented)
    assert result["bed_fit"] is False
    placed = trimesh.load(oriented)
    assert placed.bounds[0, 2] == pytest.approx(0)
    assert placed.extents[1] == pytest.approx(part["stats"]["bounds"][2], abs=.002)


def test_edit_rejects_dimensions_and_preserves_input(tmp_path):
    spec = template("stand")
    result, trace = edit(spec, local_plan(spec, "Make it 20 mm wider").operations)
    assert result.parameters[0].value == spec.parameters[0].value + 20
    assert trace[0].tool == "set_dimensions"
    assert compile_solid(result, result.graph.components[0], tmp_path).BoundingBox().xlen == pytest.approx(100)
    with pytest.raises(ValueError, match="Width must be between"):
        edit(spec, [Operation(tool="set_dimensions", parameters={"width": 2})])
    assert spec.parameters[0].value == 80


def test_boolean_feature_and_export_cache(tmp_path):
    features = [Feature(operation="box", dimensions=(20,20,10)),
                Feature(operation="hole", radius=3, dimensions=(6,6,12), at=(0,0,-1)),
                Feature(operation="fillet", amount=1)]
    part = Component(id="test", name="Test body", shape="custom", features=features)
    spec = ProductSpec(name="Test model", graph=DesignGraph(components=[part]))
    shape = compile_solid(spec, part, tmp_path)
    assert shape.Volume() < 3800
    result = compile_design(spec, tmp_path/"first", tmp_path, tmp_path/"cache", {})
    modified, _ = edit(spec, [Operation(tool="modify_component", component_id="test", position=(30,0,0))])
    shifted = compile_design(modified, tmp_path/"second", tmp_path, tmp_path/"cache", result)
    assert shifted["components"][0]["reused"]
    assert shifted["components"][0]["position"] == (30,0,0)
    with pytest.raises(ValueError, match="Cut does not intersect"):
        compile_solid(spec, part.model_copy(update={"features": features + [
            Feature(operation="cutout", at=(120,0,0))]}), tmp_path)


def test_wiring_checks_known_pin_voltages():
    spec, _ = edit(template("sensor"), [Operation(tool="create_assembly", connections=[
        {"component_a":"battery","pin_a":"positive","component_b":"sensor","pin_b":"vcc"}
    ])])
    assert any("voltage mismatch" in check["message"] for check in wiring_findings(spec))
    with pytest.raises(ValueError, match="missing component"):
        edit(spec, [Operation(tool="create_assembly", connections=[
            {"component_a":"unknown","pin_a":"vcc","component_b":"sensor","pin_b":"vcc"}
        ])])

