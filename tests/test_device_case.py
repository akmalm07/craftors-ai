"""Fitted device cases: device resolution, CAD fit, AI-planned verification and the repair loop."""
from io import BytesIO
import json
import time

import httpx
import pytest
import trimesh

from craftors.designs import device_case, local_plan
from craftors.devices import DEVICES, resolve
from craftors.engineering_types import VerificationPlan, VerificationTest
from craftors.schema import CaseSpec, CaseUpdate, Component, Decision, Operation, ProductSpec
from craftors.verification import auto_repair, merge


@pytest.mark.parametrize("text,expected,noted", [
    ("Make me an iPhone 18 case", "iphone-18-pro", True),
    ("iphone 18 pro max bumper", "iphone-18-pro-max", False),
    ("case for the iPhone-18 Pro", "iphone-18-pro", False),
    ("iPhone 17 cover", "iphone-17", False),
    ("a phone stand", None, False),
])
def test_device_resolution_never_invents_unpublished_models(text, expected, noted):
    device_id, note = resolve(text)
    assert device_id == expected
    assert bool(note) == noted
    if noted:
        assert "has not published" in note


def test_local_command_builds_a_case_instead_of_a_stand():
    decision = local_plan(ProductSpec(name="Blank"), "Make an iPhone 18 case")
    assert [op.tool for op in decision.operations] == ["create_device_case"]
    assert decision.operations[0].case.device_id == "iphone-18-pro"


def compile_case(tmp_path, spec, tests=None):
    from craftors.geometry import compile_design
    spec.engineering.verification_tests = merge(spec, tests or [])
    spec = ProductSpec.model_validate(spec.model_dump())
    return compile_design(spec, tmp_path, tmp_path / "uploads", tmp_path / "cache", {})


def results(manifest):
    return {row["id"]: row for row in manifest["verification"]}


def repaired(tmp_path, spec, limit=5):
    """Compile, then apply deterministic repairs until every test passes."""
    for attempt in range(limit):
        manifest = compile_case(tmp_path / str(attempt), spec)
        rows = results(manifest)
        if all(row["status"] == "PASS" for row in rows.values()):
            return spec, manifest, rows, attempt + 1
        fixed = auto_repair(spec, list(rows.values()))
        assert fixed, rows
        case, chosen, _ = fixed
        spec.graph.components[0].case, spec.graph.components[0].material = case, chosen
        spec = ProductSpec.model_validate(spec.model_dump())
    pytest.fail(f"Repair did not converge: {rows}")


@pytest.mark.parametrize("device_id", sorted(DEVICES))
def test_every_registered_device_gets_a_valid_fitted_case(tmp_path, device_id):
    spec, manifest, rows, compiles = repaired(tmp_path, device_case(CaseSpec(device_id=device_id)))
    assert compiles <= 3
    case = next(part for part in manifest["components"] if part["id"] == "case")
    assert case["stats"]["watertight"] and case["stats"]["non_manifold_edges"] == 0
    profile = DEVICES[device_id]
    # The case encloses the device: larger than the body in plan, open cavity, real mass.
    assert case["stats"]["bounds"][0] > profile["width"] + 2 and case["stats"]["bounds"][1] > profile["length"] + 2
    assert 10 < rows["case-mass"]["actual"] < 60
    assert manifest["geometry_evidence"]["collisions"] == []
    mesh = trimesh.load(tmp_path / str(compiles - 1) / "assembly.stl")
    assert mesh.extents[2] > profile["depth"]


@pytest.mark.parametrize("change,failed", [
    ({"lip": 0}, {"screen-retention"}),
    ({"bumper": 0}, {"drop-corner"}),
    ({"wall": 0.8}, {"case-wall"}),
    ({"clearance": 1.2}, {"fit-clearance"}),
])
def test_verifier_catches_defective_case_parameters(tmp_path, change, failed):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", **{"bumper": 2.6, **change}))
    rows = results(compile_case(tmp_path, spec))
    assert {key for key, row in rows.items() if row["status"] == "FAIL"} >= failed


def test_rigid_material_fails_installation_and_drop_physics(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6), material="PLA")
    rows = results(compile_case(tmp_path, spec))
    assert rows["insertion-strain"]["status"] == "FAIL"
    assert rows["drop-corner"]["status"] == "FAIL"
    case, material, notes = auto_repair(spec, list(rows.values()))
    assert material == "TPU" and notes


def test_wrong_device_case_is_rejected_by_fit_tests(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-17"))
    reference = next(part for part in spec.graph.components if part.shape == "device")
    reference.case = CaseSpec(device_id="iphone-18-pro-max")
    rows = results(compile_case(tmp_path, ProductSpec.model_validate(spec.model_dump())))
    assert rows["fit-interference"]["status"] == "FAIL"
    assert rows["fit-interference"]["actual"] > 1000


def test_ai_tests_add_to_defaults_and_cannot_replace_them(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro"))
    proposed = [
        VerificationTest(id="fit-interference", kind="fit_no_interference", title="Weakened copy", maximum=5000),
        VerificationTest(id="rugged-drop", kind="drop_energy", title="2 m rugged drop", component_id="case",
                         drop_height_mm=2000),
        VerificationTest(id="camera-clear", kind="access_opening", title="Camera access", feature="camera"),
        VerificationTest(id="ghost", kind="mass_limit", title="Missing part", component_id="missing"),
    ]
    tests = merge(spec, proposed)
    by_id = {row.id: row for row in tests}
    assert by_id["fit-interference"].origin == "default" and by_id["fit-interference"].maximum == 0.001
    assert by_id["rugged-drop"].origin == "ai" and "ghost" not in by_id
    rows = results(compile_case(tmp_path, spec, proposed))
    assert rows["camera-clear"]["status"] == "PASS"
    assert rows["rugged-drop"]["status"] == "FAIL"  # The default 2 mm bumper is sized for 1.22 m.


@pytest.mark.parametrize("start", [
    {}, {"bumper": 0, "lip": 0}, {"clearance": 1.4, "wall": 0.8}, {"bumper": 0.5, "lip": 2.5, "wall": 3.5},
])
@pytest.mark.parametrize("material", ["TPU", "PLA"])
def test_deterministic_repair_converges(tmp_path, start, material):
    spec, _, _, _ = repaired(tmp_path, device_case(CaseSpec(device_id="iphone-18-pro", **start), material=material))
    assert spec.graph.components[0].material == "TPU"


def test_web_sources_are_cited_untrusted_records():
    from craftors.providers import web_sources
    document = {"output": [{"type": "web_search_call"}, {"type": "message", "content": [{
        "type": "output_text", "text": "The iPhone 18 Pro is 150.0 mm tall [apple].",
        "annotations": [{"type": "url_citation", "url": "https://www.apple.com/iphone-18-pro/specs/",
                         "title": "Tech specs", "start_index": 0, "end_index": 40},
                        {"type": "url_citation", "url": "http://insecure.example/", "title": "x"}]}]}]}
    sources = web_sources(document, ["iphone 18 dimensions"])
    assert [row["id"] for row in sources][0] == "web-summary"
    assert [row["source_url"] for row in sources[1:]] == ["https://www.apple.com/iphone-18-pro/specs/"]
    assert all(row["verification"] == "web" for row in sources)


def test_openai_web_search_uses_responses_tool(monkeypatch):
    import asyncio
    from craftors import providers
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://provider.example.test/v1")
    seen = []

    def respond(request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.url.path == "/v1/responses"
        if body["tools"][0]["type"] == "web_search":
            return httpx.Response(400, json={"error": {"message": "unsupported"}})
        return httpx.Response(200, json={"usage": {"input_tokens": 9, "output_tokens": 4}, "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Fact.", "annotations": []}]}]})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(**kw, transport=httpx.MockTransport(respond)))
    sources, usage = asyncio.run(providers.web_research(["iphone 18 pro dimensions"], "case"))
    assert [row["tools"][0]["type"] for row in seen] == ["web_search", "web_search_preview"]
    assert sources[0]["text"] == "Fact." and usage == {"input_tokens": 9, "output_tokens": 4}
    monkeypatch.setenv("CRAFTORS_WEB_SEARCH", "0")
    assert not providers.web_search_enabled("openai")
    monkeypatch.setenv("CRAFTORS_WEB_SEARCH", "1")
    assert providers.web_search_enabled("openai") and not providers.web_search_enabled("anthropic")


# End-to-end through the API, worker and LangGraph pipeline.

@pytest.fixture
def client(initialized):
    from fastapi.testclient import TestClient
    from craftors.api import app
    with TestClient(app) as session:
        yield session


def complete(client, job, status="completed", limit=150):
    key = job.json()["id"]
    started = time.monotonic()
    while time.monotonic() - started < limit:
        row = client.get(f"/api/jobs/{key}").json()
        if row["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
            assert row["status"] == status, row
            return row
        time.sleep(.2)
    pytest.fail("Job timed out")


def case_revision(client, prompt, mode="provider"):
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Phone case"}).json()
    path = f"/api/projects/{project['id']}"
    job = complete(client, client.post(path + "/jobs", json={"prompt": prompt, "mode": mode}))
    return path, job, client.get(path + f"/revisions/{job['revision_id']}").json()


def assert_verified_case(client, path, revision):
    report = revision["manifest"]["engineering_report"]
    summary = report["verification"]
    failing = [(row["id"], row["status"], row["message"]) for row in revision["manifest"]["verification"] if row["status"] != "PASS"]
    assert summary["failed"] == 0 and summary["unverified"] == 0 and summary["computational_checks_passed"], (failing, summary)
    assert summary["physical_tests_required"]
    shapes = {part["shape"] for part in revision["design"]["graph"]["components"]}
    assert shapes == {"device_case", "device"}
    stl = client.get(f"{path}/revisions/{revision['id']}/assets/case/stl")
    mesh = trimesh.load(BytesIO(stl.content), file_type="stl")
    assert mesh.is_watertight and mesh.extents[1] > 150
    step = client.get(f"{path}/revisions/{revision['id']}/assets/case/step").content
    assert b"ISO-10303-21" in step[:200] and b"ADVANCED_FACE" in step
    return summary


def test_local_iphone_18_case_runs_the_repair_loop_to_a_verified_case(client):
    path, job, revision = case_revision(client, "Make an iPhone 18 case", mode="local")
    summary = assert_verified_case(client, path, revision)
    assert len(summary["iterations"]) >= 2
    assert "drop-corner" in summary["iterations"][0]["failed"]
    assert "has not published a base iPhone 18" in job["events"][-1]["message"]
    assert revision["operations"][-1]["tool"] == "set_case_parameters"


def test_provider_box_case_is_replaced_and_ai_tests_drive_repairs(client, monkeypatch):
    from craftors.engineering_types import EngineeringPlan
    calls = []

    async def provider(context, *_args, planning=False, stage=None):
        calls.append(stage or ("plan" if planning else "design"))
        if planning:
            return EngineeringPlan(summary="Protective iPhone 18 case", intent="build", subsystems=["mechanical"],
                                   target_device="iPhone 18", research_queries=["iPhone 18 dimensions"]), "openai", "f", {}
        if stage == "tests":
            assert context["device_profile"]["id"] == "iphone-18-pro"
            assert {row["id"] for row in context["default_tests"]} >= {"fit-interference", "drop-corner"}
            return VerificationPlan(summary="Rugged drop", tests=[VerificationTest(
                id="rugged-drop", kind="drop_energy", title="1.5 m drop", component_id="case",
                drop_height_mm=1500)]), "openai", "f", {}
        if "failed_tests" in context:
            assert any(row["rule_id"] == "rugged-drop" for row in context["failed_tests"])
            return Decision(message="Thicker corners.", operations=[Operation(
                tool="create_device_case", case=CaseUpdate(device_id="iphone-18-pro", bumper=3.2),
                material="TPU")]), "openai", "f", {}
        # The original defect: a rectangle instead of a case.
        return Decision(message="A case.", operations=[Operation(
            tool="create_primitive", component_id="case", name="Case",
            feature={"operation": "box", "dimensions": [75, 154, 10]})]), "openai", "f", {}

    monkeypatch.setattr("craftors.agent.generate", provider)
    path, job, revision = case_revision(client, "Make me an iPhone 18 case")
    summary = assert_verified_case(client, path, revision)
    assert calls == ["plan", "design", "tests", "design"]
    assert summary["ai_generated"] == 1
    tests = {row["id"]: row for row in revision["manifest"]["verification"]}
    assert tests["rugged-drop"]["status"] == "PASS" and tests["rugged-drop"]["origin"] == "ai"
    assert revision["design"]["graph"]["components"][0]["case"]["bumper"] == 3.2
    assert any(event["stage"] == "Repairing design" for event in job["events"])


def test_reference_device_follows_case_parameters(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro"))
    thick = CaseSpec(device_id="iphone-18-pro", back=3.0, clearance=0.6, bumper=2.6)
    from craftors.designs import edit
    edited, _ = edit(spec, [Operation(tool="set_case_parameters", case=CaseUpdate(**thick.model_dump()))])
    reference = next(part for part in edited.graph.components if part.shape == "device")
    assert reference.case == thick
    rows = results(compile_case(tmp_path, edited))
    assert rows["fit-interference"]["status"] == "PASS"
    assert rows["fit-clearance"]["actual"] == pytest.approx(0.3, abs=0.01)


def test_feature_clearance_measures_the_named_feature(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6))
    proposed = [VerificationTest(id=f"gap-{name}", kind="fit_clearance", title=name, component_id="case",
                                 feature=name, minimum=0.5)
                for name in ("action_button", "volume_buttons", "side_button", "usb_c_port", "camera")]
    rows = results(compile_case(tmp_path, spec, proposed))
    for name in ("action_button", "volume_buttons", "side_button", "usb_c_port", "camera"):
        assert rows[f"gap-{name}"]["status"] == "PASS", rows[f"gap-{name}"]
        assert rows[f"gap-{name}"]["actual"] >= 0.9


def test_partial_case_parameters_merge_onto_the_current_case():
    from craftors.designs import edit
    spec = device_case(CaseSpec(device_id="iphone-18-pro", lip=1.1))
    edited, _ = edit(spec, [Operation(tool="set_case_parameters", component_id="case",
                                      parameters={"bumper": 3.0, "opening_margin": 1.4})])
    case = edited.graph.components[0].case
    assert (case.bumper, case.opening_margin, case.lip) == (3.0, 1.4, 1.1)
    with pytest.raises(ValueError, match="Unknown case parameters"):
        edit(spec, [Operation(tool="set_case_parameters", parameters={"radius": 3})])
    # Body dimensions come from the device envelope and are ignored, never applied to the case.
    kept, _ = edit(spec, [Operation(tool="set_case_parameters", parameters={"width": 80, "bumper": 3.0})])
    assert kept.graph.components[0].case.bumper == 3.0


def test_feature_clearance_repair_moves_toward_the_allowed_range(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6, opening_margin=3.0))
    tight = [VerificationTest(id="button-gap", kind="fit_clearance", title="Snug buttons", component_id="case",
                              feature="side_button", minimum=0.5, maximum=1.2)]
    for attempt in range(4):
        rows = results(compile_case(tmp_path / str(attempt), spec, tight))
        if rows["button-gap"]["status"] == "PASS":
            break
        case, material, _ = auto_repair(spec, list(rows.values()))
        spec.graph.components[0].case = case
        spec = ProductSpec.model_validate(spec.model_dump())
    assert rows["button-gap"]["status"] == "PASS" and attempt <= 2
    assert 0.5 <= rows["button-gap"]["actual"] <= 1.2


def test_hand_set_case_parameters_require_consent():
    from craftors.approval import proposal_for
    from craftors.designs import edit
    spec = device_case(CaseSpec(device_id="iphone-18-pro"))
    edited, _ = edit(spec, [Operation(tool="set_case_parameters", parameters={"bumper": 3.5})])
    assert proposal_for(spec, edited, set()) is None
    proposal = proposal_for(spec, edited, {("part", "case", "case.bumper")})
    assert proposal and proposal["parts"][0]["id"] == "case"
    assert "Bumper: 2 → 3.5" in proposal["parts"][0]["changes"]


def test_explicit_material_is_never_silently_substituted(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-17", bumper=0.5), material="PETG")
    rows = results(compile_case(tmp_path, spec))
    assert rows["drop-corner"]["status"] == "FAIL"
    case, material, _ = auto_repair(spec, list(rows.values()), lock_material=True)
    assert material == "PETG" and case.bumper > 0.5
    assert auto_repair(spec, list(rows.values()))[1] == "TPU"


def test_delta_repairs_compose_onto_the_previous_plan():
    from craftors.pipeline import composed
    blank = {"spec": ProductSpec(name="Blank"), "job": None}
    first = [Operation(tool="create_device_case", case=CaseUpdate(device_id="iphone-18-pro"))]
    delta = [Operation(tool="set_case_parameters", parameters={"bumper": 3.0})]
    assert [op.tool for op in composed(blank, first, delta)] == ["create_device_case", "set_case_parameters"]
    full = [Operation(tool="create_device_case", case=CaseUpdate(device_id="iphone-18-pro", bumper=3.0))]
    assert composed(blank, first, full) == full


def test_partial_case_object_without_device_id_edits_the_current_case():
    from craftors.designs import edit
    spec = device_case(CaseSpec(device_id="iphone-18-pro", lip=1.1))
    edited, _ = edit(spec, [Operation(tool="set_case_parameters", case=CaseUpdate(bumper=3.5, wall=2.2))])
    case = edited.graph.components[0].case
    assert (case.device_id, case.bumper, case.wall, case.lip) == ("iphone-18-pro", 3.5, 2.2, 1.1)
    with pytest.raises(ValueError, match="device_id"):
        edit(ProductSpec(name="Blank"), [Operation(tool="create_device_case", case=CaseUpdate(bumper=3))])


def test_small_opening_margins_give_uniform_feature_clearance(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6, opening_margin=0.45))
    tests = [VerificationTest(id=f"gap-{name}", kind="fit_clearance", title=name, component_id="case", feature=name)
             for name in ("side_button", "usb_c_port")]
    rows = results(compile_case(tmp_path, spec, tests))
    # Protruding buttons sit inside their opening, so the gap equals the margin. A flush port sits behind the
    # wall line by the fit clearance, so its gap is slightly larger.
    assert rows["gap-side_button"]["actual"] == pytest.approx(0.45, abs=0.02)
    assert 0.45 <= rows["gap-usb_c_port"]["actual"] <= (0.45 ** 2 + 0.4 ** 2) ** 0.5 + 0.02


def test_joint_margin_solution_satisfies_buttons_and_ports_together(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6))
    tests = [VerificationTest(id=f"gap-{name}", kind="fit_clearance", title=name, component_id="case",
                              feature=name, minimum=low, maximum=high)
             for name, low, high in (("side_button", 0.25, 0.6), ("action_button", 0.25, 0.6),
                                     ("usb_c_port", 0.5, 2.0), ("speaker_grille", 0.5, 2.0))]
    for attempt in range(3):
        rows = results(compile_case(tmp_path / str(attempt), spec, tests))
        if all(rows[f"gap-{n}"]["status"] == "PASS" for n in ("side_button", "action_button", "usb_c_port", "speaker_grille")):
            break
        case, _, notes = auto_repair(spec, list(rows.values()))
        spec.graph.components[0].case = case
        spec = ProductSpec.model_validate(spec.model_dump())
    else:
        pytest.fail(str(rows))
    assert attempt <= 2  # A flush port gap is sqrt(margin² + clearance²), so the linear solve may need a second pass.


def test_contradictory_ai_tests_are_dropped_individually():
    plan = VerificationPlan.model_validate({"summary": "Mixed", "tests": [
        {"id": "bad", "kind": "fit_clearance", "title": "Impossible", "minimum": 1.2, "maximum": 0.6},
        {"id": "good", "kind": "mass_limit", "title": "Light", "maximum": 40},
        {"id": "worse", "kind": "run_python", "title": "Not a test"},
    ]})
    assert [row.id for row in plan.tests] == ["good"]


def test_solid_features_cannot_be_added_to_a_fitted_case():
    from craftors.designs import edit
    spec = device_case(CaseSpec(device_id="iphone-18-pro"))
    with pytest.raises(ValueError, match="set_case_parameters"):
        edit(spec, [Operation(tool="apply_boolean_operation", component_id="case",
                              feature={"operation": "box", "dimensions": [5, 5, 5]})])
    with pytest.raises(ValueError, match="not solid features"):
        Component(id="case", name="Case", shape="device_case", case=CaseSpec(device_id="iphone-18-pro"),
                  features=[{"operation": "box"}])


def test_invalid_ai_repairs_fall_back_to_the_last_good_candidate(client, monkeypatch):
    from craftors.engineering_types import EngineeringPlan

    async def provider(context, *_args, planning=False, stage=None):
        if planning:
            return EngineeringPlan(summary="Case", intent="build", subsystems=["mechanical"],
                                   target_device="iPhone 18 Pro"), "openai", "f", {}
        if stage == "tests":
            return VerificationPlan(summary="None"), "openai", "f", {}
        if "failed_tests" in context or "error" in context:
            # Every repair is unusable: a solid feature on the fitted case.
            return Decision(message="Add ribs.", operations=[Operation(
                tool="apply_boolean_operation", component_id="case",
                feature={"operation": "box", "dimensions": [5, 5, 5]})]), "openai", "f", {}
        return Decision(message="Case.", operations=[Operation(
            tool="create_device_case", case=CaseUpdate(device_id="iphone-18-pro"))]), "openai", "f", {}

    monkeypatch.setattr("craftors.agent.generate", provider)
    path, job, revision = case_revision(client, "Make an iPhone 18 Pro case")
    summary = assert_verified_case(client, path, revision)
    assert revision["operations"][-1]["tool"] == "set_case_parameters"
    assert len(summary["iterations"]) >= 2


def test_wall_minimum_can_target_one_case_dimension(tmp_path):
    spec = device_case(CaseSpec(device_id="iphone-18-pro", bumper=2.6))
    tests = [VerificationTest(id="rugged-bumper", kind="wall_minimum", title="Bumper", component_id="case",
                              feature="bumper", minimum=3.5),
             VerificationTest(id="rugged-wall", kind="wall_minimum", title="Wall", component_id="case",
                              feature="wall", minimum=2.0)]
    rows = results(compile_case(tmp_path / "a", spec, tests))
    assert rows["rugged-bumper"]["status"] == rows["rugged-wall"]["status"] == "FAIL"
    case, _, _ = auto_repair(spec, list(rows.values()))
    assert case.bumper >= 3.5 and case.wall >= 2.0 and case.back == spec.graph.components[0].case.back
    spec.graph.components[0].case = case
    rows = results(compile_case(tmp_path / "b", ProductSpec.model_validate(spec.model_dump()), tests))
    assert rows["rugged-bumper"]["status"] == rows["rugged-wall"]["status"] == "PASS"


def test_failed_repair_compiles_publish_the_last_verified_artifact(client, monkeypatch):
    """A repair that never compiles must not delete or lose the verified candidate it falls back to."""
    from craftors.engineering_types import EngineeringPlan
    box = Operation(tool="create_primitive", component_id="block", name="Block",
                    feature={"operation": "box", "dimensions": [40, 30, 10]})
    impossible = VerificationTest(id="tiny", kind="extent_limit", title="Fits a 20 mm slot",
                                  component_id="block", axis="x", maximum=20)

    async def provider(context, *_args, planning=False, stage=None):
        if planning:
            return EngineeringPlan(summary="Block", intent="build", subsystems=["mechanical"]), "openai", "f", {}
        if stage == "tests":
            return VerificationPlan(summary="Slot", tests=[impossible]), "openai", "f", {}
        if "failed_tests" in context or "error" in context:
            # Every repair cuts empty space, which the CAD kernel rejects.
            return Decision(message="Trim it.", operations=[box, Operation(
                tool="apply_boolean_operation", component_id="block",
                feature={"operation": "box", "combine": "difference", "dimensions": [5, 5, 5],
                         "at": [500, 500, 500]})]), "openai", "f", {}
        return Decision(message="Block.", operations=[box]), "openai", "f", {}

    monkeypatch.setattr("craftors.agent.generate", provider)
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Block"}).json()
    path = f"/api/projects/{project['id']}"
    job = complete(client, client.post(path + "/jobs", json={"prompt": "A 40 mm block", "mode": "provider"}))
    revision = client.get(path + f"/revisions/{job['revision_id']}").json()
    assert [part["id"] for part in revision["design"]["graph"]["components"]] == ["block"]
    stl = client.get(f"{path}/revisions/{revision['id']}/assets/block/stl")
    assert stl.status_code == 200 and trimesh.load(BytesIO(stl.content), file_type="stl").extents[0] > 39
