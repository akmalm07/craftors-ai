"""Electronics MVP, environmental verification and fabrication tolerance."""
import math

import pytest

from craftors.designs import edit, electronics_enclosure, environment_from_text, local_plan, modules_in
from craftors.electronics import enclosure_layout, power_report, world_ports
from craftors.environmental import plate_under_point_load
from craftors.geometry import compile_design
from craftors.schema import EnvironmentUpdate, Operation, ProductSpec
from craftors.verification import merge, repair_operations


def compiled(tmp_path, spec):
    spec = spec.model_copy(deep=True)
    spec.engineering.verification_tests = merge(spec, [])
    spec = ProductSpec.model_validate(spec.model_dump())
    manifest = compile_design(spec, tmp_path, tmp_path / "uploads", tmp_path / "cache", {})
    return spec, manifest, {row["id"]: row for row in manifest["verification"]}


def build(prompt):
    spec = ProductSpec(name="Electronics")
    decision = local_plan(spec, prompt)
    return edit(spec, decision.operations)[0]


def test_prompt_cues_select_modules_and_environment():
    assert modules_in("ESP32 weather station with an 18650 and a TP4056 charger") == [
        "esp32-devkit", "tp4056-charger", "cell-18650", "bme280"]
    outdoor = environment_from_text("a waterproof garden sensor box")
    assert (outdoor.setting, outdoor.ip_target, outdoor.uv_exposure, outdoor.ambient_max_c) == ("outdoor", "IP67", True, 40)
    assert environment_from_text("dashboard mount for my car").vibration_hz == 200
    assert environment_from_text("IP54 box").ip_target == "IP54"
    assert environment_from_text("a desk lamp") is None


def test_layout_keeps_modules_inside_and_clear_of_lid_bosses():
    placements, width, depth, height = enclosure_layout(["arduino-nano", "oled-096", "relay-1ch"], wall=2.8)
    assert {key for key, _, _ in placements} == {"arduino-nano", "oled-096", "relay-1ch"}
    for key, (x, y, z), rotation in placements:
        assert abs(y) < depth / 2 - 12.3  # Corner bosses occupy the last 12.3 mm of the depth.
        assert z == pytest.approx(2.8 + 5.0)
    with pytest.raises(ValueError, match="not found"):
        enclosure_layout(["flux-capacitor"])


def test_fitted_enclosure_compiles_with_reachable_ports(tmp_path):
    spec, manifest, rows = compiled(tmp_path, build("enclosure for an Arduino Nano with an OLED display and a relay"))
    assert not manifest["geometry_evidence"]["collisions"]
    assert not [c for c in manifest["checks"] if c["severity"] == "warning" and "beyond" in c["message"]]
    base = next(part for part in manifest["components"] if part["id"] == "base")
    assert base["stats"]["watertight"] and base["stats"]["non_manifold_edges"] == 0
    assert rows["port-access"]["status"] == "PASS" and rows["port-access"]["actual"] == 2
    assert all(row["status"] == "PASS" for row in rows.values()), rows
    assert {"lid-stress", "thermal-rise", "power-budget", "temperature-rating"} <= rows.keys()


def test_port_far_from_the_wall_is_blocked(tmp_path):
    spec = build("enclosure for an Arduino Nano")
    nano = next(part for part in spec.graph.components if part.catalog_id == "arduino-nano")
    # 10 mm back from the wall the port is out of reach, so no opening is cut and the wall blocks the cable.
    nano.position = (nano.position[0] - 10, nano.position[1], nano.position[2])
    _, _, rows = compiled(tmp_path, ProductSpec.model_validate(spec.model_dump()))
    assert rows["port-access"]["status"] == "FAIL" and "Blocked" in rows["port-access"]["message"]


def test_rotated_board_gets_an_opening_in_the_wall_it_faces(tmp_path):
    spec = build("enclosure for an Arduino Nano")
    nano = next(part for part in spec.graph.components if part.catalog_id == "arduino-nano")
    depth = next(p.value for p in spec.parameters if p.key == "depth")
    nano.rotation = (0, 0, 90)  # The port now faces -y.
    nano.position = (0, -(depth / 2 - 2.8 - 0.5 - 22.5), nano.position[2])
    spec = ProductSpec.model_validate(spec.model_dump())
    assert world_ports(spec)[0]["direction"] == (0, -1)
    _, manifest, rows = compiled(tmp_path, spec)
    assert rows["port-access"]["status"] == "PASS"


def test_waterproof_enclosure_repairs_seals_and_reports_real_conflicts(tmp_path):
    spec = build("waterproof outdoor enclosure for an ESP32, BME280, 18650 and TP4056 charger")
    assert spec.gasket and not spec.ventilation and spec.environment.ip_target == "IP67"
    spec, manifest, rows = compiled(tmp_path, spec)
    assert rows["ingress"]["status"] == "FAIL" and "usb" in rows["ingress"]["message"]
    assert "boost converter" in rows["power-budget"]["message"]  # A DevKit cannot run from a bare Li-ion cell.
    ops, notes, _ = repair_operations(spec, manifest["verification"])
    assert any("port plugs" in note for note in notes)
    repaired, _ = edit(spec, ops)
    assert repaired.sealed_ports
    _, _, rows = compiled(tmp_path / "repaired", repaired)
    assert rows["ingress"]["status"] == "PASS"
    # Adding a boost converter resolves the supply conflict.
    boosted, _ = edit(repaired, [Operation(tool="place_hardware_component", catalog_id="boost-mt3608",
                                           position=(-50, 0, 7.8))])
    _, _, rows = compiled(tmp_path / "boosted", boosted)
    assert "boost converter" not in rows["power-budget"]["message"]


def test_vehicle_environment_changes_material_and_checks_vibration(tmp_path):
    spec = build("enclosure for an Arduino Nano")
    spec, _ = edit(spec, [Operation(tool="assign_material", material="PLA"),
                          Operation(tool="set_service_environment", environment=EnvironmentUpdate(
                              setting="vehicle", ambient_min_c=-30, ambient_max_c=85, vibration_hz=200))])
    spec, manifest, rows = compiled(tmp_path, spec)
    assert rows["temperature-rating"]["status"] == "FAIL"
    assert rows["vibration"]["status"] == "PASS" and rows["vibration"]["actual"] > 400
    ops, notes, _ = repair_operations(spec, manifest["verification"])
    assert any(op.tool == "assign_material" and op.material == "PA12" for op in ops)
    locked = repair_operations(spec, manifest["verification"], lock_material=True)
    assert not locked or not any(op.tool == "assign_material" for op in locked[0])


def test_unmounted_board_fails_vibration(tmp_path):
    spec = build("enclosure for an ESP32")
    spec, _ = edit(spec, [Operation(tool="set_service_environment",
                                    environment=EnvironmentUpdate(setting="industrial", vibration_hz=300))])
    _, _, rows = compiled(tmp_path, spec)
    assert rows["vibration"]["status"] == "FAIL" and "screw-mounted" in rows["vibration"]["message"]


def test_plate_formula_matches_hand_calculation():
    stress, deflection, allowed = plate_under_point_load(100, 100, 2, 50, "PETG", "fdm")
    expected = 3 * 50 / (2 * math.pi * 4) * (1.35 * math.log(200 / (math.pi * 7.5)) + 0.435)
    assert stress == pytest.approx(expected, rel=1e-6)
    rigidity = 2.1e9 * 0.002 ** 3 / (12 * (1 - 0.35 ** 2))
    assert deflection == pytest.approx(0.0116 * 50 * 0.1 ** 2 / rigidity * 1000, rel=1e-6)
    assert allowed == pytest.approx(45 * 0.8)


def test_heavy_lid_load_thickens_the_walls(tmp_path):
    spec = build("enclosure for an Arduino Nano")
    spec, _ = edit(spec, [Operation(tool="set_service_environment", environment=EnvironmentUpdate(load_n=400))])
    spec, manifest, rows = compiled(tmp_path, spec)
    assert rows["lid-stress"]["status"] == "FAIL"
    ops, notes, _ = repair_operations(spec, manifest["verification"])
    wall = next(op for op in ops if op.tool == "set_dimensions").parameters["wall"]
    assert wall > 2.8
    _, _, rows = compiled(tmp_path / "thick", edit(spec, ops)[0])
    assert rows["lid-stress"]["actual"] > 2.0 or wall == 6


def test_power_budget_flags_overload():
    spec = electronics_enclosure(["pico-module"])
    report = power_report(spec)
    assert report["available_ma"] == 500 and report["peak_ma"] == 95  # USB-powered.
    spec, _ = edit(spec, [Operation(tool="place_hardware_component", catalog_id="servo", position=(0, 0, 8)),
                          Operation(tool="place_hardware_component", catalog_id="servo", position=(0, 20, 8))])
    assert power_report(spec)["peak_ma"] > 500


def test_case_tolerance_is_applied_at_both_extremes(tmp_path):
    from craftors.designs import device_case
    from craftors.schema import CaseSpec
    spec = device_case(CaseSpec(device_id="iphone-18-pro", clearance=0.2))
    _, _, rows = compiled(tmp_path / "fdm", spec)
    assert rows["fit-interference"]["status"] == "FAIL"  # 0.2 mm nominal closes under FDM tolerance.
    spec, _ = edit(spec, [Operation(tool="set_service_environment",
                                    environment=EnvironmentUpdate(process="sla", xy_tolerance=0.05))])
    _, _, rows = compiled(tmp_path / "sla", spec)
    assert rows["fit-interference"]["status"] == "PASS" and rows["fit-interference"]["tolerance"] == 0.05


def test_infeasible_ai_clearance_ranges_are_widened_to_the_tolerance():
    from craftors.designs import device_case
    from craftors.engineering_types import VerificationTest
    from craftors.schema import CaseSpec
    spec = device_case(CaseSpec(device_id="iphone-18-pro"))
    narrow = VerificationTest(id="gap-side", kind="fit_clearance", title="Side", component_id="case",
                              feature="side_button", minimum=0.4, maximum=0.6)
    row = next(test for test in merge(spec, [narrow]) if test.id == "gap-side")
    assert row.maximum == 0.8 and "widened" in row.rationale


def test_guards_route_requests_to_dedicated_tools():
    from types import SimpleNamespace
    from craftors.pipeline import guard_tools
    from craftors.schema import Decision, JobRequest
    state = {"req": JobRequest(prompt="waterproof outdoor enclosure for an ESP32 and a relay"),
             "spec": ProductSpec(name="Blank"), "library": [], "plan": None, "device_id": None}
    primitive = Decision(message="Box.", operations=[Operation(tool="create_primitive", component_id="box",
                                                               feature={"operation": "box"})])
    decision, records = guard_tools(state, primitive, True)
    assert [op.tool for op in decision.operations] == ["set_service_environment", "create_electronics_enclosure"]
    assert {name for name, _ in records} == {"electronics_enclosure_guard", "service_environment_guard"}
    state = {**state, "req": JobRequest(prompt="Based on the existing iPhone case, thicker bumper"),
             "library": [{"revision_id": "abc", "title": "iPhone 18 Pro case"}], "device_id": "iphone-18-pro"}
    decision, _ = guard_tools(state, Decision(message="Case.", operations=[
        Operation(tool="create_device_case", case={"device_id": "iphone-18-pro"})]), True)
    assert decision.operations[0].tool == "use_library_design" and len(decision.operations) == 1
