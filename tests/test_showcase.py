import json

from craftors.geometry import compile_design
from craftors.schema import ProductSpec
from craftors.showcase import SPECS


def test_showcase_products_compile_without_collisions(tmp_path):
    for key, make in SPECS.items():
        spec = make()
        ProductSpec.model_validate(json.loads(spec.model_dump_json()))
        manifest = compile_design(spec, tmp_path / key / "out", tmp_path / key / "up", tmp_path / key / "cache", {})
        evidence = manifest["geometry_evidence"]
        assert evidence["solid_count"] == len(spec.graph.components)
        assert evidence["collisions"] == [] and evidence["unverified_intersections"] == 0
        assert not [check for check in manifest["checks"] if check["severity"] == "warning"]
        assert {"step", "stl", "glb", "3mf"} <= set(manifest["exports"])
        # Every part rests on or above the ground plane.
        assert min(part["world_bounds"][0][2] for part in manifest["components"]) >= -0.01
