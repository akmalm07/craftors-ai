from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import trimesh

from craftors import firmware
from craftors.catalog import CATALOG
from craftors.designs import template
from craftors.engineering_types import EngineeringSpec, FirmwareSpec, PCBConstraints
from craftors.geometry import statistics
from craftors.knowledge import profiles, search
from craftors.schema import PrintSettings, ProductSpec
from craftors.validation import evaluate_profile, validate


@pytest.mark.parametrize("actual,status", [(.099, "FAIL"), (.1, "PASS"), (.101, "PASS")])
def test_standard_pcb_thresholds_with_stackup(actual, status):
    profile = next(p for p in profiles() if p["id"] == "jlcpcb-fr4-2l-1oz")
    findings = evaluate_profile(profile, {"layers": 2, "copper_oz": 1, "trace_width": actual, "trace_spacing": actual})
    assert [row["status"] for row in findings] == [status, status]
    assert all(row["source_url"].startswith("https://jlcpcb.com/") for row in findings)
    assert all(row["status"] == "UNKNOWN" for row in evaluate_profile(profile, {"trace_width": .11}))


def test_protolabs_us_mjf_profile_and_missing_feature_measurement():
    profile = next(p for p in profiles() if p["id"] == "protolabs-mjf")
    findings = evaluate_profile(profile, {"bounds": [600, 600, 600], "nominal_wall": .05}, material="PA12")
    assert {f["code"] for f in findings if f["status"] == "FAIL"} == {
        "MFG_MAX_BUILD_VOLUME_EXCEEDED", "MFG_MIN_WALL_THICKNESS_VIOLATED"
    }
    assert all(f["status"] == "UNKNOWN" for f in findings if f["code"] == "MFG_MANUAL_REVIEW_REQUIRED")
    assert any(row["id"] == "pico" for row in search("Pico RP2040 original firmware target USB", limit=8))


@pytest.mark.parametrize("updates", [
    {"retrieved": (date.today() - timedelta(days=181)).isoformat()},
    {"retrieved": None},
    {"source_url": None},
    {"verification": "unverified"},
])
def test_unverified_source_cannot_pass_a_rule(updates):
    profile = next(p for p in profiles() if p["id"] == "jlcpcb-fr4-2l-1oz")
    profile["rules"] = [{**rule, **updates} for rule in profile["rules"]]
    findings = evaluate_profile(profile, {"layers": 2, "copper_oz": 1, "trace_spacing": 0.2, "trace_width": 0.2})
    assert [(row["code"], row["status"]) for row in findings] == [("KNOWLEDGE_SOURCE_MISSING", "UNKNOWN")] * 2


@pytest.mark.parametrize("delta, expected", [(-1, "PASS"), (0, "PASS"), (1, "FAIL")])
def test_firmware_capacity_at_board_limit(delta, expected):
    maximum = CATALOG["rp2040-pico"]["flash_bytes"]
    result = {"status": "PASS", "code": "FW_COMPILED", "message": "Injected compiler report.", "flash_bytes": maximum + delta}
    report = validate(ProductSpec(name="Fixture"), {"components": []}, [], {"firmware": result}, [])
    check = next(row for row in report["findings"] if row.get("actual") == maximum + delta)
    assert check["status"] == expected
    assert check["expected"] == maximum
    assert any(row["code"] == "FW_CAPACITY_CHECK" and row["status"] == "UNKNOWN" for row in report["findings"])


def test_missing_tools_and_prohibited_programming():
    spec = ProductSpec(name="Fixture", engineering=EngineeringSpec(
        subsystems=["pcb", "firmware", "software"],
        pcb=PCBConstraints(layers=2, copper_oz=1, requires_factory_programming=True, programming_interface="none"),
    ))
    report = validate(spec, {"components": []}, [], {}, [])
    assert report["status"] == "NEEDS_REVISION"
    assert {(row["code"], row["status"]) for row in report["findings"]} == {
        ("ELEC_MISSING_PROGRAMMING_INTERFACE", "FAIL"),
        ("VALIDATOR_UNAVAILABLE", "UNKNOWN"),
    }
    assert sum(row["code"] == "VALIDATOR_UNAVAILABLE" for row in report["findings"]) == 3


def test_open_print_mesh_is_detected():
    spec = template("stand")
    mesh = trimesh.creation.box()
    mesh.update_faces([False, *([True] * (len(mesh.faces) - 1))])
    part = spec.graph.components[0]
    report = validate(spec, {"components": [{"id": part.id, "stats": statistics(mesh, part.material, PrintSettings())}]}, [], {}, [])
    assert any(row["code"] == "CAD_INVALID_GEOMETRY" and row["status"] == "FAIL" for row in report["findings"])


def test_firmware_compiler_failure_and_absence_do_not_pass(tmp_path, monkeypatch):
    target = FirmwareSpec(target="rp2040-pico", controller_id="pico", application="temperature-serial")
    monkeypatch.setattr(firmware.shutil, "which", lambda _: None)
    missing = firmware.build_firmware(target, tmp_path / "missing")
    assert (missing["code"], missing["status"]) == ("VALIDATOR_UNAVAILABLE", "UNKNOWN")

    class SDKPath:
        def __init__(self, path):
            assert path == "/opt/pico-sdk"

        def is_dir(self):
            return True

    monkeypatch.setattr(firmware, "Path", SDKPath)
    monkeypatch.setattr(firmware.shutil, "which", lambda _: "arm-none-eabi-gcc")
    monkeypatch.setattr(firmware, "run_checked", lambda *args, **kwargs:
                        SimpleNamespace(returncode=1, stdout="", stderr="Injected compile error."))
    failed = firmware.build_firmware(target, tmp_path / "failed")
    assert (failed["code"], failed["status"]) == ("FW_COMPILATION_FAILED", "FAIL")
    assert "Injected compile error." in (tmp_path / "failed" / "build.log").read_text()

