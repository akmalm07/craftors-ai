"""MVP acceptance: a natural-language idea becomes a coherent, manufacturable prototype package.

Each product runs its prompt through the real API and pipeline (local planner, so the run is deterministic and
needs no AI credentials), downloads the prototype package, and checks the artifacts themselves: the CAD solids,
the wiring, the firmware sources and their checks, the BOM and the documents. An API success alone passes nothing.
The live-AI version of the same runs is scripts/run_prompt.py; MVP_ACCEPTANCE.md records both.
"""
import csv
from io import BytesIO, StringIO
import json
import re
import time
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest
import numpy as np
import trimesh

from craftors.api import app

MONEY_BOX = ("I want to create a money box with five slots for five different coin denominations, sensors that detect "
             "inserted coins, and a display showing the total monetary value.")
PLANT = "An automatic plant watering system that waters my plant when the soil is dry, with a display."
STAND = "An adjustable phone stand."
TEMPERATURE = "A temperature monitoring device that shows the temperature on a display and alerts above 30 C."
FEEDER = "An automatic pet feeder that feeds my cat twice a day, with a button for manual feeding."


@pytest.fixture(scope="module")
def client(initialized):
    with TestClient(app) as session:
        session.post("/api/auth/guest")
        yield session


def complete(client, job, limit=900):
    """Wait for a job. A synthesized product includes a real ESP32 build, so this waits longer than test_api."""
    key = job.json()["id"]
    started = time.monotonic()
    while time.monotonic() - started < limit:
        row = client.get(f"/api/jobs/{key}").json()
        if row["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
            assert row["status"] == "completed", row
            return row
        time.sleep(0.5)
    pytest.fail("Job timed out")


# What the AI's research step supplies for the money box prompt: US coin sizes from the US Mint specifications as
# tabulated on Wikipedia (usmint.gov refuses automated requests), values in cents. The engine has no coin data of
# its own; the live run in MVP_ACCEPTANCE.md shows the AI finding and citing these itself.
US_COINS = "https://en.wikipedia.org/wiki/Coins_of_the_United_States_dollar"
RESEARCHED_MONEY_BOX = {"tool": "create_system_product", "system": {"name": "Money box", "blocks": [
    {"kind": "item_input", "count": 5, "value_prefix": "$", "value_decimals": 2, "items": [
        {"name": "Penny", "width_mm": 19.05, "thickness_mm": 1.52, "value": 1, "source_url": US_COINS},
        {"name": "Nickel", "width_mm": 21.21, "thickness_mm": 1.95, "value": 5, "source_url": US_COINS},
        {"name": "Dime", "width_mm": 17.91, "thickness_mm": 1.35, "value": 10, "source_url": US_COINS},
        {"name": "Quarter", "width_mm": 24.26, "thickness_mm": 1.75, "value": 25, "source_url": US_COINS},
        {"name": "Dollar coin", "width_mm": 26.49, "thickness_mm": 2.0, "value": 100, "source_url": US_COINS}]},
    {"kind": "display"}], "interconnect": "carrier_pcb"}}


def build(client, prompt, operations=None):
    project = client.post("/api/projects", json={"name": prompt[:40]}).json()["id"]
    path = f"/api/projects/{project}"
    body = {"operations": operations} if operations else {"prompt": prompt, "mode": "local"}
    job = complete(client, client.post(path + "/jobs", json=body))
    revision = client.get(f"{path}/revisions/{job['revision_id']}").json()
    package = client.get(f"{path}/revisions/{job['revision_id']}/prototype")
    assert package.status_code == 200
    files = ZipFile(BytesIO(package.content))
    revision["_path"] = f"{path}/revisions/{job['revision_id']}"
    revision["_client"] = client
    return revision, {name: files.read(name) for name in files.namelist()}


def findings(revision, code=None, status=None):
    rows = revision["manifest"]["engineering_report"]["findings"]
    return [row for row in rows if (code is None or row["code"] == code) and (status is None or row["status"] == status)]


@pytest.fixture(scope="module")
def products(client):
    built = {key: build(client, prompt) for key, prompt in
             {"plant": PLANT, "temperature": TEMPERATURE, "feeder": FEEDER}.items()}
    built["money_box"] = build(client, MONEY_BOX, [RESEARCHED_MONEY_BOX])
    return built


def common(revision, files, kinds):
    """Criteria every electromechanical product meets, measured on its artifacts."""
    system = revision["design"]["engineering"]["system"]
    assert {block["kind"] for block in system["blocks"]} >= set(kinds)
    # 1. Requirements and architecture: every requirement traces to parts and wired pins; nothing fails.
    assert not findings(revision, status="FAIL"), [r["message"] for r in findings(revision, status="FAIL")]
    trace = findings(revision, "SYS_REQUIREMENT_TRACE")
    assert trace and all(row["status"] == "PASS" for row in trace)
    spec = json.loads(files["engineering-specification.json"])
    assert spec["requirements"] and spec["parts"] and spec["pins"] and spec["layout"]
    # 2. Geometry: printable parts are closed solids that touch, no part intersects another.
    evidence = revision["manifest"]["geometry_evidence"]
    assert evidence["collisions"] == [] and evidence["floating"] == []
    for name in ("mechanical/printable/shell.stl", "mechanical/printable/base.stl"):
        mesh = trimesh.load(BytesIO(files[name]), file_type="stl")
        assert mesh.is_watertight and mesh.volume > 1000
    assert files["mechanical/assembly.step"].startswith(b"ISO-10303-21;")
    assert all(row["status"] == "PASS" for row in findings(revision, "CAD_PORT_ACCESS"))
    # 3. Components: every electronic BOM line has a manufacturer, part number and supplier (or is a standard part).
    bom = list(csv.DictReader(StringIO(files["electronics/bom.csv"].decode())))
    electronic = [row for row in bom if row["catalog_id"] and row["catalog_id"] != "m3-screw"]
    assert electronic
    for row in electronic:
        assert row["manufacturer"] and row["mpn"], row
        assert row["supplier"].startswith("https://") or row["manufacturer"].startswith("Standard"), row
    # 4. Electrical: capable, conflict-free pins, header fan-out and the power budget.
    for code in ("SYS_PIN_ASSIGNMENT", "SYS_PIN_FANOUT", "SYS_POWER_BUDGET"):
        rows = findings(revision, code)
        assert rows and all(row["status"] == "PASS" for row in rows), code
    pins = list(csv.DictReader(StringIO(files["electronics/pin-map.csv"].decode())))
    signal = [row for row in pins if row["mode"] in {"input_pullup", "output"}]
    assert len({row["from"] for row in signal}) == len(signal)  # One GPIO per signal.
    if system["interconnect"] == "carrier_pcb":
        for code in ("PCB_CONNECTIVITY", "PCB_NETLIST_MATCH", "PCB_CLEARANCE", "PCB_FILES_MATCH"):
            assert findings(revision, code, "PASS"), code
        assert {"electronics/pcb/fabrication.zip", "electronics/pcb/carrier.kicad_pcb"} <= set(files)
        board = revision["_client"].get(f"{revision['_path']}/pcb/board.svg")
        assert board.status_code == 200 and board.headers["content-type"].startswith("image/svg+xml")
        assert revision["_client"].get(f"{revision['_path']}/pcb/board.json").status_code == 404  # Not on the list.
        with TestClient(app) as stranger:  # Private artifacts need the owner's session.
            stranger.post("/api/auth/guest")
            assert stranger.get(f"{revision['_path']}/pcb/board.svg").status_code in {403, 404}
    # 5. Firmware: generated from the same pins, well-formed, logic tested.
    config = files["firmware/include/config.h"].decode()
    for row in signal:
        assert str(int(row["from"].split("gpio")[1])) in config
    assert findings(revision, "FW_PIN_AGREEMENT", "PASS")
    assert findings(revision, "FW_SOURCE_CHECK", "PASS")
    logic = findings(revision, "FW_LOGIC_TESTS")
    # The Windows host may refuse to run a fresh binary (Application Control); that is reported, not hidden.
    assert logic and (logic[0]["status"] == "PASS" or "refused" in logic[0]["message"])
    assert "firmware/src/main.cpp" in files and "firmware/platformio.ini" in files
    # Target build: a real ESP32 image when PlatformIO is installed; otherwise it must say so, never pass.
    target = findings(revision, "FW_TARGET_BUILD")
    from craftors.firmware_gen import platformio
    if platformio():
        assert target and target[0]["status"] == "PASS", target
        image = files["firmware/firmware.bin"]
        assert image[0] == 0xE9 and len(image) > 100_000  # ESP32 application image magic byte.
        assert target[0]["actual"] < target[0]["expected"]  # Fits the app flash partition.
        assert not any(name.startswith("firmware/.pio/") for name in files)
    else:
        assert target and target[0]["status"] == "UNKNOWN"
    # 6. BOM, assembly and validation documents.
    assembly = files["manufacturing/assembly-instructions.md"].decode()
    assert len(re.findall(r"^\d+\. ", assembly, re.M)) >= 5
    feasibility = files["validation/feasibility.md"].decode()
    assert "Verified by computation" in feasibility and "physical tests required" in feasibility
    # 7. Viewer: every electronic part has a display model and posed pin anchors; every wire has both ends.
    assert all(row["status"] == "PASS" for row in findings(revision, "SYS_PIN_CONNECTED"))
    client = revision["_client"]
    placed = {part["id"]: part for part in revision["manifest"]["components"]}
    hardware = [part for part in revision["design"]["graph"]["components"]
                if part["shape"] == "hardware" and part["catalog_id"] != "m3-screw"]
    for part in hardware:
        shown = placed[part["id"]]
        assert shown.get("visual") and shown.get("pins"), part["id"]
        model = client.get(f"{revision['_path']}/assets/{part['id']}/visual")
        assert model.status_code == 200 and model.content[:4] == b"glTF", part["id"]
        lo, hi = np.array(shown["world_bounds"])
        for anchors in shown["pins"].values():
            for anchor in anchors:  # Anchors sit on or just outside the posed part.
                assert np.all(np.array(anchor["p"]) >= lo - 12) and np.all(np.array(anchor["p"]) <= hi + 12), part["id"]
    for wire in revision["design"]["graph"]["connections"]:
        for part, pin in ((wire["component_a"], wire["pin_a"]), (wire["component_b"], wire["pin_b"])):
            assert placed[part]["pins"].get(pin), (part, pin)
    printable = next(part["id"] for part in revision["design"]["graph"]["components"] if part["shape"] != "hardware")
    assert client.get(f"{revision['_path']}/assets/{printable}/visual").status_code == 404
    return spec, config


def test_money_box_needs_researched_sizes(client):
    """Without research (local mode), the engine knows no coin sizes: it asks instead of building a guess."""
    project = client.post("/api/projects", json={"name": "Money box, local"}).json()["id"]
    job = client.post(f"/api/projects/{project}/jobs", json={"prompt": MONEY_BOX, "mode": "local"})
    key, started = job.json()["id"], time.monotonic()
    while time.monotonic() - started < 120:
        row = client.get(f"/api/jobs/{key}").json()
        if row["status"] not in {"queued", "running"}:
            break
        time.sleep(0.3)
    assert not row.get("revision_id"), row
    text = json.dumps(row)
    assert "width and thickness" in text and "5 slot" in text


def test_money_box(products):
    revision, files = products["money_box"]
    spec, config = common(revision, files, ["item_input", "display"])
    items = [row["name"] for row in spec["firmware"]["items"]]
    assert len(items) == len(set(items)) == 5
    for code in ("CAD_ITEM_PASSAGE", "CAD_BEAM_PATH", "CAD_ITEM_SLOT"):
        rows = findings(revision, code)
        assert len(rows) == 5 and all(row["status"] == "PASS" for row in rows), code
    assert findings(revision, "CAD_DISPLAY_WINDOW", "PASS")
    receivers = [p for p in revision["design"]["graph"]["components"] if p.get("catalog_id") == "ir-beam-receiver"]
    assert len(receivers) == 5
    values = re.search(r"ITEM_VALUES\[ITEM_COUNT\] = \{([^}]*)\}", config).group(1)
    assert sorted(int(v) for v in values.split(",")) == [1, 5, 10, 25, 100]
    assert 'VALUE_PREFIX "$"' in config and "VALUE_DECIMALS 2" in config and "HAS_VALUE 1" in config
    assert "BEAM_BROKEN_EDGE FALLING" in config  # Adafruit 2167: output LOW while the beam is broken.
    # Every slot size traces to the source the research cited.
    assert sum(US_COINS in note for note in spec["assumptions"]) == 5


def test_money_box_scene_coordinates_sit_on_the_parts(products):
    """The Verify run draws each geometry check at the coordinates it measured; they must land on the compiled parts."""
    revision, _ = products["money_box"]
    parts = {c["id"]: c["world_bounds"] for c in revision["manifest"]["components"]}
    shell = parts["shell"]
    for row in findings(revision, "CAD_BEAM_PATH"):
        (x0, y0, z0), (x1, y1, z1) = row["scene"]["beam"]
        assert x0 == x1 and z0 == z1 and y0 < 0 < y1
        # The beam joins an emitter and a receiver: both pads straddle its x and z.
        ends = [b for b in parts.values() if b[0][0] <= x0 <= b[1][0] and b[0][2] <= z0 <= b[1][2]
                and (b[1][1] <= y0 + 1 or b[0][1] >= y1 - 1)]
        assert len(ends) >= 2, row["scene"]
    for row in findings(revision, "CAD_ITEM_PASSAGE"):
        scene = row["scene"]
        assert shell[0][0] < scene["x"] < shell[1][0] and scene["bottom"] < scene["top"] <= shell[1][2] + 5
    port = findings(revision, "CAD_PORT_ACCESS")[0]["scene"]
    assert port["opening"][0] == shell[1][0] and port["normal"] == [1, 0, 0]
    window = findings(revision, "CAD_DISPLAY_WINDOW")[0]["scene"]
    assert window["opening"][1] == shell[0][1] and shell[0][2] < window["opening"][2] < shell[1][2]
    (lo, hi) = findings(revision, "CAD_BIN_CAPACITY")[0]["scene"]["bin"]
    assert all(shell[0][i] <= lo[i] < hi[i] <= shell[1][i] for i in range(3))


def test_counted_items_are_not_coin_specific():
    """The same block sizes slots, chutes and firmware for arbitrary items, including a card taller than it is wide."""
    from craftors.engineering_types import SystemRequest
    from craftors.system import synthesize
    plan = synthesize(SystemRequest(name="Token and card counter", blocks=[{"kind": "item_input", "count": 2, "items": [
        {"name": "Arcade token", "width_mm": 25, "thickness_mm": 2},
        {"name": "Game card", "width_mm": 63, "thickness_mm": 1.2, "length_mm": 88}]}]))
    card = next(c for c in plan["layout"]["columns"] if c["item"] == "game-card")
    assert card["slot"][0] > 63 and card["slot"][1] > 1.2
    assert plan["layout"]["chute_len"] >= 88 + 12  # The card has fully entered the chute before the beam.
    assert [item["value"] for item in plan["firmware"]["items"]] == [0, 0]


def test_plant_watering(products):
    revision, files = products["plant"]
    spec, config = common(revision, files, ["soil_moisture_sensor", "water_pump"])
    assert "HAS_PUMP 1" in config and "HAS_SOIL 1" in config
    assert spec["layout"]["cable_hole"]
    parts = {p["catalog_id"] for p in spec["parts"]}
    assert {"soil-sensor-i2c", "pump-3v", "npn-driver"} <= parts


def test_temperature_monitor(products):
    revision, files = products["temperature"]
    spec, config = common(revision, files, ["temperature_sensor", "display"])
    assert "TEMPERATURE_ALERT_C 30.0f" in config
    assert spec["layout"]["vents"]["count"] >= 3


def test_pet_feeder_electronics(products):
    revision, files = products["feeder"]
    spec, config = common(revision, files, ["servo_dispenser", "button"])
    assert "FEED_INTERVAL_MS 43200000UL" in config  # Twice a day.
    assert "BUTTON_ACTIONS[BUTTON_COUNT] = {\"feed\"}" in config


@pytest.mark.xfail(strict=True, reason="No hopper, gate or food chute geometry is generated yet; the servo is placed "
                                       "outside the enclosure. See MVP_ACCEPTANCE.md.")
def test_pet_feeder_dispensing_mechanism(products):
    revision, _ = products["feeder"]
    assert findings(revision, "CAD_DISPENSE_PATH", "PASS")


def test_adjustable_phone_stand(client):
    revision, files = build(client, STAND)
    assert not findings(revision, status="FAIL")
    mesh = trimesh.load(BytesIO(files["mechanical/assembly.stl"]), file_type="stl")
    assert mesh.extents[2] > 40


@pytest.mark.xfail(strict=True, reason="The stand template has one fixed rest angle (a design parameter, not a "
                                       "user adjustment). See MVP_ACCEPTANCE.md.")
def test_phone_stand_is_physically_adjustable(client):
    revision, _ = build(client, STAND)
    assert len(revision["manifest"].get("rest_angles", [])) >= 2


def test_extraction_ignores_purely_mechanical_requests():
    from craftors.system import request_from_prompt
    for prompt in ("a desk organizer with three trays", "a display stand for figurines", STAND, "coin tray for quarters"):
        assert request_from_prompt(prompt) is None, prompt
