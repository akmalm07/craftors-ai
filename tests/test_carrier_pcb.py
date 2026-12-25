"""Carrier boards: circuit, routing rules, exported files and the enclosure fit.

The mutation tests matter most: they break a good board on purpose and require the checks to notice."""
import copy
import csv
from io import StringIO
import json
import re
from zipfile import ZipFile

import pytest

from craftors import pcb, pcb_files, system
from craftors.engineering_types import SystemRequest
from craftors.visuals import DEVKITC, J2, J3


def item(name):
    return {"name": name, "width_mm": 24, "thickness_mm": 2, "value": 1}


BLOCKS = {
    "temperature": [{"kind": "temperature_sensor"}, {"kind": "display"}],
    "plant": [{"kind": "soil_moisture_sensor"}, {"kind": "water_pump"}, {"kind": "display"}],
    "feeder": [{"kind": "servo_dispenser"}, {"kind": "button", "purpose": "manual_feed"}],
    "money box": [{"kind": "item_input", "count": 5, "items": [item(f"Coin {i}") for i in range(5)]}, {"kind": "display"}],
    "everything": [{"kind": "display"}, {"kind": "temperature_sensor"}, {"kind": "soil_moisture_sensor"},
                   {"kind": "water_pump"}, {"kind": "servo_dispenser"}, {"kind": "button", "count": 3}],
}


def request(name, interconnect="carrier_pcb"):
    return SystemRequest(name=name, blocks=BLOCKS[name], interconnect=interconnect)


@pytest.fixture(scope="module", params=list(BLOCKS))
def routed(request):
    plan = system.synthesize(SystemRequest(name=request.param, blocks=BLOCKS[request.param], interconnect="carrier_pcb"))
    return plan, pcb.board(plan)


@pytest.fixture(scope="module")
def plant():
    plan = system.synthesize(request("plant"))
    return plan, pcb.board(plan)


def failed(rows):
    return {row["code"] for row in rows if row["status"] == "FAIL"}


def test_every_product_routes_and_passes_its_rules(routed):
    plan, board = routed
    assert not failed(pcb.checks(plan, board))
    assert not failed([row for row in system.electrical_checks(plan)])
    assert not any(row["id"] == "power-bus" for row in plan["parts"])


def test_exported_files_rebuild_the_same_nets(routed):
    _, board = routed
    row = pcb_files.files_check(board, pcb_files.fabrication(board))
    assert row["status"] == "PASS", row


def test_devkitc_socket_matches_the_official_pinout(plant):
    """Espressif's pinout, antenna up: 3V3 to 5V on the left (J2), GND to CLK on the right (J3). The board mounts the
    controller with its antenna toward -X, so the left column lands on -Y."""
    _, board = plant
    left, right = (next(f for f in board["footprints"] if f["ref"] == ref) for ref in ("J2", "J3"))
    assert [p["name"] for p in left["pads"]] == J2 and J2[0] == "v3v3" and J2[-1] == "vin"
    assert [p["name"] for p in right["pads"]] == J3 and J3[0] == "gnd"
    assert left["pads"][0]["y"] == -12.7 and right["pads"][0]["y"] == 12.7
    assert right["pads"][0]["y"] - left["pads"][0]["y"] == DEVKITC["row_spacing"]
    xs = [p["x"] for p in left["pads"]]
    assert all(b - a == pytest.approx(2.54, abs=0.002) for a, b in zip(xs, xs[1:]))


def test_board_sockets_sit_under_the_posed_controller_pins():
    """The board's pads and the controller model's pin anchors come from different code and must coincide."""
    from craftors import visuals
    from craftors.catalog import CATALOG
    plan = system.synthesize(request("temperature"))
    anchors = visuals.build("esp32-devkit", CATALOG["esp32-devkit"]["dimensions"]).anchors
    for item_ in pcb.board(plan)["footprints"][:2]:
        for pad in item_["pads"]:
            spots = [(-a["p"][0], -a["p"][1]) for a in anchors[pad["name"]]]  # Turned 180 degrees.
            assert any(abs(x - pad["x"]) < 0.01 and abs(y - pad["y"]) < 0.01 for x, y in spots), pad


def test_driver_polarity(plant):
    _, board = plant
    nets = {f["ref"]: {p["name"]: p["net"] for p in f["pads"]} for f in board["footprints"]}
    assert nets["Q1"] == {"E": "GND", "B": "PUMP_BASE", "C": "PUMP_LOW"}
    assert nets["D1"] == {"K": "3V3", "A": "PUMP_LOW"}  # Reverse biased while the pump runs.
    pump = next(f for f in board["footprints"] if f["part"] == "pump")
    assert {p["name"]: p["net"] for p in pump["pads"]} == {"positive": "3V3", "negative": "PUMP_LOW"}


def test_a_missing_track_is_found_in_the_design_and_in_the_files(plant):
    plan, board = plant
    broken = copy.deepcopy(board)
    broken["segments"] = [s for s in broken["segments"] if s["net"] != "I2C_SDA"]
    assert "PCB_CONNECTIVITY" in failed(pcb.checks(plan, broken))
    assert pcb_files.files_check(broken, pcb_files.fabrication(broken))["status"] == "FAIL"


def test_a_short_is_found_in_the_design_and_in_the_files(plant):
    plan, board = plant
    broken = copy.deepcopy(board)
    pads = {p["name"]: p for p in broken["footprints"][1]["pads"]}
    broken["segments"].append({"net": "GND", "layer": 0, "width": 0.3, "a": [pads["gpio22"]["x"], pads["gpio22"]["y"]],
                               "b": [pads["gpio21"]["x"], pads["gpio21"]["y"]]})
    assert {"PCB_CONNECTIVITY", "PCB_CLEARANCE"} <= failed(pcb.checks(plan, broken))
    assert "shorted" in pcb_files.files_check(broken, pcb_files.fabrication(broken))["message"]


def test_a_swapped_net_a_near_miss_and_copper_off_the_board_fail(plant):
    plan, board = plant
    swapped = copy.deepcopy(board)
    display = next(f for f in swapped["footprints"] if f["part"] == "display")
    pads = {p["name"]: p for p in display["pads"]}
    pads["sda"]["net"], pads["scl"]["net"] = pads["scl"]["net"], pads["sda"]["net"]
    assert "PCB_NETLIST_MATCH" in failed(pcb.checks(plan, swapped))
    close = copy.deepcopy(board)
    via = {"net": "GND", "x": pcb.devkit_x(17) + 1.27, "y": -12.7 + 0.6}  # Under 0.2 mm from an unused pin, not touching.
    close["vias"].append(via)
    assert "PCB_CLEARANCE" in failed(pcb.checks(plan, close))
    outside = copy.deepcopy(board)
    outside["segments"].append({"net": "GND", "layer": 0, "width": 0.6, "a": [0, 0], "b": [0, 40]})
    assert "PCB_EDGE_CLEARANCE" in failed(pcb.checks(plan, outside))


def test_overloaded_track_fails(plant):
    plan, board = copy.deepcopy(plant)
    for row in plan["power"]["loads"]:
        if row["part"] == "pump":
            row["peak_ma"] = 5000
    assert "PCB_TRACE_CURRENT" in failed(pcb.checks(plan, board))
    assert pcb.capacity_ma(0.254) == pytest.approx(880, rel=0.05)  # 10 mil, 1 oz, 10 °C rise: about 0.9 A.


def balanced(text):
    depth, quoted, escape = 0, False, False
    for char in text:
        if escape:
            escape = False
        elif char == "\\":
            escape = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            depth += (char == "(") - (char == ")")
            assert depth >= 0
    return depth == 0 and not quoted


def test_build_writes_a_complete_project(tmp_path, monkeypatch):
    monkeypatch.setenv("CRAFTORS_KICAD_CLI", "")  # Not installed.
    plan = system.synthesize(request("plant"))
    summary, rows = pcb_files.build(plan, tmp_path)
    assert summary["status"] == "PASS" and summary["fabrication"] and not summary["kicad_checked"]
    status = {row["code"]: row["status"] for row in rows}
    assert status["PCB_KICAD_ERC"] == status["PCB_KICAD_DRC"] == "UNKNOWN"  # Never PASS without KiCad.
    assert "have not passed" in (tmp_path / "README.md").read_text(encoding="utf-8")
    for name in ("carrier.kicad_sch", "carrier.kicad_pcb"):
        assert balanced((tmp_path / name).read_text(encoding="utf-8")), name
    json.loads((tmp_path / "carrier.kicad_pro").read_text(encoding="utf-8"))
    board, sheet = ((tmp_path / f"carrier.kicad_{kind}").read_text(encoding="utf-8") for kind in ("pcb", "sch"))
    ids = re.findall(r'\(uuid "([^"]+)"\)', board)
    assert len(ids) == len(set(ids))
    labels = set(re.findall(r'global_label "([^"]+)"', sheet))
    assert labels == {n for n in re.findall(r'\(net \d+ "([^"]*)"\)', board) if n and not n.startswith("unconnected-")}
    with ZipFile(tmp_path / "fabrication.zip") as bundle:
        assert {n.rsplit(".", 1)[1] for n in bundle.namelist()} == {"gtl", "gbl", "gts", "gbs", "gto", "gm1", "drl"}
        assert all(bundle.read(n).rstrip().endswith((b"M02*", b"M30")) for n in bundle.namelist())
    cables = list(csv.DictReader(StringIO((tmp_path / "cables.csv").read_text(encoding="utf-8"))))
    assert {"soil.sda", "display.scl", "pump.negative"} <= {row["to"] for row in cables}
    first = (tmp_path / "fabrication.zip").read_bytes()
    pcb_files.build(plan, tmp_path)
    assert (tmp_path / "fabrication.zip").read_bytes() == first


def test_a_failed_check_withholds_the_fabrication_files(tmp_path, monkeypatch):
    monkeypatch.setattr(pcb_files, "kicad_checks", lambda *_: [
        {"code": "PCB_KICAD_ERC", "status": "PASS", "message": ""}, {"code": "PCB_KICAD_DRC", "status": "FAIL", "message": "x"}])
    (tmp_path / "fabrication.zip").write_bytes(b"stale")
    summary, _ = pcb_files.build(system.synthesize(request("temperature")), tmp_path)
    assert summary["status"] == "FAIL" and not summary["fabrication"] and not (tmp_path / "fabrication.zip").exists()


@pytest.mark.skipif(not pcb_files.kicad_cli(), reason="kicad-cli is not installed")
def test_kicad_accepts_every_board(routed, tmp_path):
    plan, _ = routed
    summary, rows = pcb_files.build(plan, tmp_path)
    found = [row for row in rows if row["code"].startswith("PCB_KICAD")]
    assert summary["kicad_checked"] and len(found) == 2, found
    assert all(row["message"].endswith("no errors.") for row in found), found  # No warnings either.


@pytest.mark.skipif(not pcb_files.kicad_cli(), reason="kicad-cli is not installed")
@pytest.mark.parametrize("suffix, pattern, replacement, code, kind", [
    ("pcb", r"(?m)^\s*\(segment .*$", "", "PCB_KICAD_DRC", "unconnected_items"),
    ("pcb", r"(\(segment .*?\(width )[\d.]+", r"\g<1>1.5", "PCB_KICAD_DRC", "shorting_items"),
    ("sch", r'(\((?:global_)?label ")I2C_SDA"', r'\1I2C_SCL"', "PCB_KICAD_DRC", "net_conflict"),
    ("sch", r"(?m)^\s*\(no_connect .*$", "", "PCB_KICAD_ERC", "pin_not_connected"),
], ids=["missing tracks", "shorted tracks", "schematic differs", "loose pins"])
def test_kicad_rejects_a_damaged_board(plant, tmp_path, suffix, pattern, replacement, code, kind):
    pcb_files.build(plant[0], tmp_path)
    path = tmp_path / f"carrier.kicad_{suffix}"
    text, count = re.subn(pattern, replacement, path.read_text(encoding="utf-8"))
    assert count
    path.write_text(text, encoding="utf-8")
    row = next(row for row in pcb_files.kicad_checks(tmp_path, "carrier") if row["code"] == code)
    assert row["status"] == "FAIL" and kind in row["message"], row


def test_kicad_is_found_in_either_install_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("CRAFTORS_KICAD_CLI", raising=False)
    monkeypatch.setattr(pcb_files.shutil, "which", lambda _: None)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "all"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "me"))
    assert pcb_files.kicad_cli() is None
    for folder in ("all/KiCad/9.0", "me/Programs/KiCad/10.0"):
        (tmp_path / folder / "bin").mkdir(parents=True)
        (tmp_path / folder / "bin" / "kicad-cli.exe").touch()
    assert "10.0" in pcb_files.kicad_cli()


def test_saved_requests_keep_their_jumper_wiring():
    old = {"name": "Old", "blocks": BLOCKS["temperature"]}  # Stored before the field existed.
    plan = system.synthesize(SystemRequest.model_validate(old))
    assert "carrier" not in plan["layout"] and any(row["id"] == "power-bus" for row in plan["parts"])


def test_prompts_choose_the_interconnect():
    prompt = "A temperature monitor with a display"
    assert system.request_from_prompt(prompt).interconnect == "carrier_pcb"
    for ending in (" using jumper wires", " on a breadboard", " without a PCB"):
        assert system.request_from_prompt(prompt + ending).interconnect == "jumpers", ending


@pytest.mark.parametrize("name", ["temperature", "plant", "money box"])
def test_board_fits_the_enclosure(name, tmp_path):
    """OCCT intersections on the compiled solids: the board touches its posts and hits nothing."""
    from craftors.geometry import compile_design
    spec = system.build(request(name))
    (tmp_path / "out").mkdir(), (tmp_path / "up").mkdir(), (tmp_path / "cache").mkdir()
    manifest = compile_design(spec, tmp_path / "out", tmp_path / "up", tmp_path / "cache", {}, None)
    evidence = manifest["geometry_evidence"]
    assert evidence["collisions"] == [] and evidence["floating"] == [] and evidence["unverified_intersections"] == 0
    assert all(row["status"] == "PASS" for row in evidence["system"]), evidence["system"]


def test_worker_lets_the_build_find_kicad(tmp_path, monkeypatch):
    """The compile subprocess gets a filtered environment; the KiCad path must survive it and credentials must not."""
    import asyncio
    from craftors import runner
    seen = {}

    async def fake(*args, env, **kwargs):
        seen.update(env)
        raise OSError("stop here")

    monkeypatch.setenv("CRAFTORS_KICAD_CLI", "C:/kicad-cli.exe")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setattr(runner.asyncio, "create_subprocess_exec", fake)
    with pytest.raises(OSError):
        asyncio.run(runner.geometry({"action": "build"}, tmp_path / "job"))
    assert seen["CRAFTORS_KICAD_CLI"] == "C:/kicad-cli.exe" and "OPENAI_API_KEY" not in seen
