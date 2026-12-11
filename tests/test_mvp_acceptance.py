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


def build(client, prompt):
    project = client.post("/api/projects", json={"name": prompt[:40]}).json()["id"]
    path = f"/api/projects/{project}"
    job = complete(client, client.post(path + "/jobs", json={"prompt": prompt, "mode": "local"}))
    revision = client.get(f"{path}/revisions/{job['revision_id']}").json()
    package = client.get(f"{path}/revisions/{job['revision_id']}/prototype")
    assert package.status_code == 200
    files = ZipFile(BytesIO(package.content))
    return revision, {name: files.read(name) for name in files.namelist()}


def findings(revision, code=None, status=None):
    rows = revision["manifest"]["engineering_report"]["findings"]
    return [row for row in rows if (code is None or row["code"] == code) and (status is None or row["status"] == status)]


@pytest.fixture(scope="module")
def products(client):
    return {key: build(client, prompt) for key, prompt in
            {"money_box": MONEY_BOX, "plant": PLANT, "temperature": TEMPERATURE, "feeder": FEEDER}.items()}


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
    return spec, config


def test_money_box(products):
    revision, files = products["money_box"]
    spec, config = common(revision, files, ["coin_input", "display"])
    coins = [row["name"] for row in spec["firmware"]["coins"]]
    assert len(coins) == len(set(coins)) == 5
    for code in ("CAD_COIN_PASSAGE", "CAD_BEAM_PATH", "CAD_COIN_SLOT"):
        rows = findings(revision, code)
        assert len(rows) == 5 and all(row["status"] == "PASS" for row in rows), code
    assert findings(revision, "CAD_DISPLAY_WINDOW", "PASS")
    receivers = [p for p in revision["design"]["graph"]["components"] if p.get("catalog_id") == "ir-beam-receiver"]
    assert len(receivers) == 5
    values = re.search(r"COIN_CENTS\[COIN_COUNT\] = \{([^}]*)\}", config).group(1)
    assert sorted(int(v) for v in values.split(",")) == [1, 5, 10, 25, 100]
    assert "BEAM_BROKEN_EDGE FALLING" in config  # Adafruit 2167: output LOW while the beam is broken.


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
