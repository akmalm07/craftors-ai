"""Named openings, fitted caps, floating-part detection and requested-function coverage.

Generic example dimensions: the divided tray template at its default 128 × 88 × 30 mm and US coin sizes."""
import pytest

from craftors.coverage import coverage
from craftors.designs import edit, template
from craftors.geometry import compile_design
from craftors.openings import COINS, openings
from craftors.schema import CapSpec, Component, Feature, Operation, ProductSpec
from craftors.validation import validate

COIN_REQUEST = ("add a cap and each cap has a coin hole and it counts coins going in, and each box should have a "
                "labal quarters, dimes, and pennies, and it counts the coins going in and displays them in the outside "
                "of the box. make this real")


def coin_tray():
    ops = [Operation(tool="fit_lid", component_id=f"{coin}-cap", cap=CapSpec(opening_id=f"tray.compartment-{i}", coin=coin))
           for i, coin in enumerate(("quarter", "dime", "penny"), 1)]
    return edit(template("organizer"), ops)[0]


def test_tray_names_one_opening_per_compartment():
    rows = openings(template("organizer"))
    assert [row["id"] for row in rows] == ["tray.compartment-1", "tray.compartment-2", "tray.compartment-3"]
    xs = [row["center"][0] for row in rows]
    assert xs == sorted(xs) and all(row["top"] == 30 for row in rows)
    # Openings stop at the dividers: adjacent openings are one wall thickness apart.
    assert rows[1]["center"][0] - rows[1]["size"][0] / 2 - (rows[0]["center"][0] + rows[0]["size"][0] / 2) == pytest.approx(2.8)


def test_coin_caps_seat_on_their_compartments(tmp_path):
    spec = coin_tray()
    manifest = compile_design(spec, tmp_path, tmp_path / "uploads", tmp_path / "cache", {})
    evidence = manifest["geometry_evidence"]
    assert evidence["collisions"] == [] and evidence["floating"] == []
    assert [row["status"] for row in evidence["caps"]] == ["PASS"] * 3
    for row in evidence["caps"]:
        diameter, thickness = COINS[row["coin"]["coin"]]
        assert row["coin"]["status"] == "PASS" and row["coin"]["actual"][0] > diameter and row["coin"]["actual"][1] > thickness
    bounds = {row["id"]: row["world_bounds"] for row in manifest["components"]}
    tray = bounds["tray"]
    for key in ("quarter-cap", "dime-cap", "penny-cap"):
        (x0, y0, _), (x1, y1, z1) = bounds[key]
        assert tray[0][0] - 0.01 <= x0 and x1 <= tray[1][0] + 0.01 and tray[0][1] - 0.01 <= y0 and y1 <= tray[1][1] + 0.01
        assert z1 == pytest.approx(30 + 2.4, abs=0.01)
    report = validate(spec, manifest, [], {}, [])
    codes = {row["code"]: row["status"] for row in report["findings"]}
    assert codes["CAD_CAP_SEATED"] == "PASS" and codes["CAD_COIN_SLOT"] == "PASS" and "CAD_FLOATING_PART" not in codes


def test_caps_follow_a_resized_tray():
    spec = coin_tray()
    wider, _ = edit(spec, [Operation(tool="set_dimensions", parameters={"width": 180, "height": 40})])
    caps = {part.id: part for part in wider.graph.components if part.cap}
    centers = {row["id"]: row["center"] for row in openings(wider)}
    assert caps["quarter-cap"].position == (*centers["tray.compartment-1"], 40)
    assert caps["penny-cap"].position[0] > spec.graph.components[-1].position[0]


def test_cap_edits_are_bounded():
    spec = coin_tray()
    with pytest.raises(ValueError, match="follows it"):
        edit(spec, [Operation(tool="modify_component", component_id="dime-cap", position=(90, 0, 0))])
    with pytest.raises(ValueError, match="does not exist. Available openings: tray.compartment-1"):
        edit(template("organizer"), [Operation(tool="fit_lid", cap=CapSpec(opening_id="tray.compartment-9"))])
    small = edit(template("organizer"), [Operation(tool="set_dimensions", parameters={"width": 65, "depth": 45})])[0]
    with pytest.raises(ValueError, match="too small for a 60 × 3 mm slot"):
        edit(small, [Operation(tool="fit_lid", cap=CapSpec(opening_id="tray.compartment-1", slot=(60, 3)))])


def test_custom_shell_with_dividers_has_named_cavities():
    shell = Component(id="bin", name="Bin", shape="custom", features=[
        Feature(operation="box", dimensions=(100, 60, 40)),
        Feature(operation="cutout", dimensions=(96, 56, 40), at=(0, 0, 2)),
        Feature(operation="box", dimensions=(2, 56, 30), at=(0, 0, 2))])
    spec = ProductSpec(name="Bin", graph={"components": [shell]})
    rows = openings(spec)
    assert [row["id"] for row in rows] == ["bin.cavity-1-1", "bin.cavity-1-2"]
    assert rows[0]["size"] == [47, 56] and rows[0]["top"] == 40
    capped, _ = edit(spec, [Operation(tool="fit_lid", component_id="lid-a", cap=CapSpec(opening_id="bin.cavity-1-1"))])
    assert capped.graph.components[-1].dependencies == ["bin"]


def test_floating_part_fails_verification(tmp_path):
    spec = template("organizer")
    spec.graph.components.append(Component(id="loose", name="Loose plate", shape="custom",
                                           position=(150, 0, 60), features=[Feature(operation="box", dimensions=(30, 30, 2))]))
    manifest = compile_design(spec, tmp_path, tmp_path / "uploads", tmp_path / "cache", {})
    assert manifest["geometry_evidence"]["floating"] == ["loose"]
    report = validate(spec, manifest, [], {}, [])
    assert any(row["code"] == "CAD_FLOATING_PART" and row["status"] == "FAIL" for row in report["findings"])
    from craftors.verification import failing
    assert any(row["code"] == "CAD_FLOATING_PART" for row in failing(report))


def test_unbuilt_requested_functions_are_reported(tmp_path):
    spec = coin_tray()
    rows = {row["function"]: row["status"] for row in coverage(COIN_REQUEST, spec)}
    assert rows == {"counting": "not_built", "display": "not_built", "text labels": "not_built"}
    manifest = compile_design(spec, tmp_path, tmp_path / "uploads", tmp_path / "cache", {})
    report = validate(spec, manifest, [], {}, [], prompt=COIN_REQUEST)
    missing = [row for row in report["findings"] if row["code"] == "REQUEST_NOT_BUILT"]
    assert len(missing) == 3 and report["status"] == "NEEDS_REVISION"
    from craftors.coverage import coverage_note
    assert coverage_note(report).startswith("Not built from your request: counting")


@pytest.mark.parametrize("prompt", ["a display stand for figurines", "a phone stand", "desk organizer with three trays"])
def test_coverage_ignores_requests_without_functions(prompt):
    assert coverage(prompt, template("organizer")) == []


def test_sensor_template_satisfies_sensing():
    assert [row["status"] for row in coverage("environment sensor housing", template("sensor"))] == ["built"]


def test_fit_lid_job_publishes_a_seated_cap_revision(initialized):
    from fastapi.testclient import TestClient
    from craftors.api import app
    from tests.test_api import complete
    with TestClient(app) as client:
        client.post("/api/auth/guest")
        path = f"/api/projects/{client.post('/api/projects', json={'name': 'Coin tray'}).json()['id']}"
        complete(client, client.post(path + "/jobs", json={"prompt": "desk organizer", "mode": "local"}))
        done = complete(client, client.post(path + "/jobs", json={"operations": [
            {"tool": "fit_lid", "component_id": "quarters", "cap": {"opening_id": "tray.compartment-1", "coin": "quarter"}}]}))
        revision = client.get(f"{path}/revisions/{done['revision_id']}").json()
        cap = next(part for part in revision["design"]["graph"]["components"] if part["id"] == "quarters")
        assert cap["cap"]["opening_id"] == "tray.compartment-1" and cap["dependencies"] == ["tray"]
        evidence = revision["manifest"]["geometry_evidence"]
        assert evidence["caps"][0]["status"] == "PASS" and evidence["floating"] == []
        stl = client.get(f"{path}/revisions/{done['revision_id']}/assets/quarters/stl")
        import trimesh
        from io import BytesIO
        mesh = trimesh.load(BytesIO(stl.content), file_type="stl")
        assert mesh.is_watertight and mesh.extents[2] == pytest.approx(2.4 + 3.0, abs=0.01)
