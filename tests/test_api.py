import time
from io import BytesIO
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient
import httpx
import pytest
import trimesh

from craftors.api import app


@pytest.fixture
def client(initialized):
    with TestClient(app) as session:
        yield session


def complete(client, job, status="completed"):
    key = job.json()["id"]
    started = time.monotonic()
    while time.monotonic()-started < 45:
        r = client.get(f"/api/jobs/{key}").json()
        if r["status"] in {"completed","failed","cancelled","awaiting_approval"}:
            assert r["status"] == status, r
            return r
        time.sleep(.15)
    pytest.fail("Job timed out")


def test_auth_project_creation_and_isolation(client):
    email, password = "maker@example.test", "craftors-test-password"
    assert client.post("/api/projects", json={"name":"Unauthorized"}).status_code == 401
    assert client.post("/api/auth/guest").status_code == 200
    p = client.post("/api/projects", json={"name":"My private project"}).json()
    assert client.post("/api/auth/register", json={"email":email,"password":password}).status_code == 200
    client.post("/api/auth/logout")
    assert client.get(f"/api/projects/{p['id']}").status_code == 404
    assert client.post("/api/auth/login", json={"email":email,"password":"wrong-password"}).status_code == 401
    assert client.post("/api/auth/login", json={"email":email,"password":password}).status_code == 200
    assert client.get(f"/api/projects/{p['id']}").json()["name"] == "My private project"
    assert client.patch(f"/api/projects/{p['id']}",json={"name":"Renamed"}).status_code == 200
    assert client.delete(f"/api/projects/{p['id']}").status_code == 200
    assert client.get(f"/api/projects/{p['id']}").status_code == 404


def test_jobs_assets_restore_duplicate_and_cancel(client):
    client.post("/api/auth/guest")
    p = client.post("/api/projects", json={"name":"Phone stand"}).json()
    path = f"/api/projects/{p['id']}"
    created = complete(client, client.post(path+"/jobs",json={"prompt":"Build a phone stand","mode":"local"}))
    first = created["revision_id"]
    first_asset = f"{path}/revisions/{first}/assets/stand/stl"
    original = client.get(first_asset)
    assert len(original.content) > 84
    extents = trimesh.load(BytesIO(original.content),file_type="stl").extents
    assert extents[0] == pytest.approx(80)
    report = client.post(f"{path}/revisions/{first}/print/stand?download=3mf",json={"orientation":[90,0,0]})
    assert report.status_code == 200
    with ZipFile(BytesIO(report.content)) as zipped:
        assert b"<triangle" in zipped.read("3D/3dmodel.model")
    updated = complete(client,client.post(path+"/jobs",json={"operations":[{"tool":"set_dimensions","parameters":{"width":100}}]}))
    second = updated["revision_id"]
    assert client.get(path+f"/compare?a={first}&b={second}").json()["parameters"][0]["after"]["value"] == 100
    invalid = complete(client,client.post(path+"/jobs",json={"operations":[{"tool":"set_dimensions","parameters":{"width":5}}]}),"failed")
    assert "Width" in invalid["error"]
    assert client.get(path).json()["head_id"] == second
    cancelled = client.post(path+"/jobs",json={"operations":[{"tool":"set_dimensions","parameters":{"width":101}}]}).json()
    assert client.post(f"/api/jobs/{cancelled['id']}/cancel").json()["status"] == "cancelled"
    assert client.post(path+f"/revisions/{first}/restore").json()["id"] == first
    assert client.get(first_asset).content == original.content
    copied = client.post(path+"/duplicate").json()
    artifact = f"/api/projects/{copied['id']}/revisions/{copied['head_id']}/assets/stand/stl"
    assert client.get(artifact).content == original.content
    client.post("/api/auth/logout")
    assert client.get(first_asset).status_code == 404
    assert client.get(f"/api/jobs/{created['id']}/events").status_code == 404


def test_hardware_clearance_and_import(client):
    client.post("/api/auth/guest")
    p = client.post("/api/projects", json={"name":"Hardware fixture"}).json()
    path = f"/api/projects/{p['id']}"
    complete(client,client.post(path+"/jobs",json={"prompt":"Make an electronics enclosure","mode":"local"}))
    result = complete(client,client.post(path+"/jobs",json={"operations":[
        {"tool":"place_hardware_component","catalog_id":"battery","position":[60,0,5]},
        {"tool":"place_hardware_component","catalog_id":"sensor","position":[60,0,5]},
    ]}))
    r = client.get(path+"/revisions/"+result["revision_id"]).json()
    assert any("extends beyond" in check["message"] for check in r["manifest"]["checks"])
    assert any("Clearance overlap" in check["message"] for check in r["manifest"]["checks"])
    assert any(check["code"] == "CAD_COMPONENT_COLLISION" and check["actual"] > 0
               for check in r["manifest"]["engineering_report"]["findings"])
    assert "Li-ion pouch" in client.get(path+"/revisions/"+r["id"]+"/documentation/csv").text
    model = trimesh.creation.box(extents=[1,2,3]).export(file_type="stl")
    assert client.post(path+"/import?filename=bad.obj",content=b"mtllib /etc/passwd").status_code == 422
    imported = complete(client,client.post(path+"/import?filename=part.stl",content=model))
    final = client.get(path+"/revisions/"+imported["revision_id"]).json()
    part = next(p for p in final["manifest"]["components"] if p["id"].startswith("import-"))
    assert part["stats"]["bounds"] == [1, 2, 3]
    assert "step" not in part["formats"]


def test_streaming_provider_fixture_runs_the_engineering_pipeline(client, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-key")
    monkeypatch.setenv("CRAFTORS_AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "fixture-model")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://provider.example.test/v1")
    monkeypatch.setenv("CRAFTORS_VERIFIED_PRICING",
                       '{"openai/fixture-model":{"input_per_million":1,"output_per_million":2}}')
    plan = json.dumps({"message": "Use the adjustable stand template.",
                       "operations": [{"tool": "create_project_specification", "family": "stand"}]})
    attempts = []

    def respond(request):
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture-key"
        payload = json.loads(request.content)
        assert payload["stream"] is True
        attempts.append(payload)
        tool = payload["tool_choice"]["function"]["name"]
        if tool == "create_verification_plan":
            reply = '{"summary":"Check the stand mass.","tests":[{"id":"stand-mass","kind":"mass_limit","title":"Stand mass","component_id":"stand","maximum":500}]}'
        elif len(attempts) == 1:
            assert tool == "create_engineering_plan"
            reply = '{"summary":"Design a stand","subsystems":["mechanical"]}'
        else:
            assert tool == "submit_design_plan"
            reply = plan if len(attempts) > 2 else '{"message":"Use a stand.","operations":[{"operation":"stand"}]}'
        records = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": chunk}}]}}]}
                   for chunk in (reply[:30], reply[30:])]
        records.append({"usage": {"prompt_tokens": 30, "completion_tokens": 20}})
        body = "".join(f"data: {json.dumps(record)}\n\n" for record in records) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body, headers={"Content-Type": "text/event-stream"})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **settings: async_client(
        **settings, transport=httpx.MockTransport(respond)))
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Provider fixture"}).json()
    path = f"/api/projects/{project['id']}"
    job = complete(client, client.post(path + "/jobs", json={"mode": "provider", "prompt": "Make a phone stand."}))
    r = client.get(path + f"/revisions/{job['revision_id']}").json()
    assert len(attempts) == 4
    assert "plan_format_feedback" in attempts[2]["messages"][1]["content"]
    assert attempts[3]["tool_choice"]["function"]["name"] == "create_verification_plan"
    assert r["provider"] == "openai"
    assert r["usage"]["input_tokens"] == 120
    assert r["usage"]["output_tokens"] == 80
    assert abs(r["usage"]["cost_usd"] - .00028) < 1e-12
    tests = r["design"]["engineering"]["verification_tests"]
    assert [(t["id"], t["origin"]) for t in tests] == [("temperature-rating", "default"), ("stand-mass", "ai")]
    assert r["manifest"]["verification"][0]["status"] == "PASS"
    assert r["design"]["family"] == "stand"
    assert client.get(path + f"/revisions/{r['id']}/assets/stand/glb").content[:4] == b"glTF"
    assert [event["stage"] for event in job["events"]].count("FINAL_VALIDATION") == 1
    with ZipFile(BytesIO(client.get(path + f"/revisions/{r['id']}/prototype").content)) as package:
        assert package.testzip() is None
        assert "mechanical/assembly.step" in package.namelist()
        assert json.loads(package.read("validation/report.json"))["validation_runs"] == 1


def test_blank_ai_product_streams_solids_and_keeps_drafts_private(client, monkeypatch):
    from craftors.engineering_types import EngineeringPlan
    from craftors.schema import Decision, Operation

    async def provider(context, *_args, planning=False, stage=None):
        if stage == "tests":
            from craftors.engineering_types import VerificationPlan
            return VerificationPlan(summary="No extra tests."), "openai", "fixture", {}
        assert context["starting_from_blank"]
        if planning:
            return EngineeringPlan(summary="Design a small tool dock.", intent="build", template_family="custom",
                                   subsystems=["mechanical"]), "openai", "fixture", {}
        return Decision(message="A dock with a socket and a cover.", operations=[
            Operation(tool="create_primitive", component_id="dock", name="Tool dock",
                      feature={"operation": "box", "dimensions": [47, 28, 8]}),
            Operation(tool="apply_boolean_operation", component_id="dock",
                      feature={"operation": "hole", "radius": 4, "dimensions": [8, 8, 10], "at": [11, 0, -1]}),
            Operation(tool="create_primitive", component_id="cover", name="Socket cover", position=[0, 0, 13],
                      feature={"operation": "box", "dimensions": [39, 20, 2]}),
        ]), "openai", "fixture", {}

    monkeypatch.setattr("craftors.agent.generate", provider)
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Original tool dock"}).json()
    path = f"/api/projects/{project['id']}"
    job = complete(client, client.post(path + "/jobs", json={"prompt": "Design a small tool dock."}))
    revision = client.get(path).json()["revision"]
    assert revision["design"]["family"] == "custom"
    assert {part["shape"] for part in revision["design"]["graph"]["components"]} == {"custom"}
    assert [op["tool"] for op in revision["operations"]] == ["create_primitive", "apply_boolean_operation", "create_primitive"]
    assert [event["stage"] for event in job["events"]].count("FINAL_VALIDATION") == 1
    draft = job["draft"]
    assert [frame["part"]["id"] for frame in draft["frames"]] == ["dock", "dock", "cover"]
    assert draft["frames"][2]["part"]["position"] == [0, 0, 13]
    drafts = f"{path}/drafts/{job['id']}/{draft['token']}"
    original = client.get(drafts + "/1.glb")
    machined = client.get(drafts + "/2.glb")
    assert original.headers["cache-control"] == "private, no-store"
    assert original.content.startswith(b"glTF") and machined.content.startswith(b"glTF")
    def volume(content):
        scene = trimesh.load(BytesIO(content), file_type="glb")
        return sum(abs(mesh.volume) for mesh in scene.geometry.values())
    assert volume(machined.content) < volume(original.content)
    draft_url = drafts + "/3.glb"
    assert client.get(draft_url).status_code == 200
    client.post("/api/auth/logout")
    assert client.get(draft_url).status_code == 404


def test_ai_asks_only_before_overwriting_a_hand_edit_and_history_is_saved(client, monkeypatch):
    from craftors.engineering_types import EngineeringPlan
    from craftors.schema import Decision, Operation

    async def provider(context, *_args, planning=False, stage=None):
        if stage == "tests":
            from craftors.engineering_types import VerificationPlan
            return VerificationPlan(summary="No extra tests."), "openai", "fixture", {}
        assert [part["id"] for part in context["attached_parts"]] == ["stand"]
        if planning:
            return EngineeringPlan(summary="Recolor the selected part.", intent="revise"), "openai", "fixture", {}
        return Decision(message="Color the stand orange and add a gravity study.", operations=[
            Operation(tool="set_part_color", component_id="stand", color="F3AD67"),
            Operation(tool="set_motion_study", motion={
                "component_id": "stand", "kind": "drop", "height_mm": 50, "restitution": .3,
            }),
        ]), "openai", "fixture", {}

    monkeypatch.setattr("craftors.agent.generate", provider)
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Approval fixture"}).json()
    path = f"/api/projects/{project['id']}"
    first = complete(client, client.post(path + "/jobs", json={
        "operations": [{"tool": "create_project_specification", "family": "stand"}],
    }))["revision_id"]
    prompt = {"prompt": "Apply orange to this part and add a gravity study.", "context_parts": ["stand"], "base_revision": first}
    assert client.post(path + "/jobs", json={**prompt, "context_parts": ["unknown"]}).status_code == 422
    # Nobody edited the color by hand, so the AI change applies without a question.
    direct = complete(client, client.post(path + "/jobs", json=prompt))
    assert not any(event["status"] == "awaiting_approval" for event in direct["events"])
    first = complete(client, client.post(path + "/jobs", json={"base_revision": direct["revision_id"], "operations": [
        {"tool": "set_part_color", "component_id": "stand", "color": "#112233"}]}))["revision_id"]
    prompt["base_revision"] = first
    rejected = complete(client, client.post(path + "/jobs", json=prompt), "awaiting_approval")
    assert [row["id"] for row in rejected["approval"]["parts"]] == ["stand"]
    assert rejected["draft"] is None
    events = client.get(f"/api/jobs/{rejected['id']}/events")
    assert "awaiting_approval" in events.text
    assert "#f3ad67" in rejected["approval"]["parts"][0]["changes"][0]
    assert not any(event["stage"] == "FINAL_VALIDATION" for event in rejected["events"])
    assert client.get(path).json()["head_id"] == first
    endpoint = f"/api/jobs/{rejected['id']}/approval"
    assert client.post(endpoint, json={"proposal_id": "0"*64, "approve": True}).status_code == 409
    assert client.post(endpoint, json={"proposal_id": rejected["approval"]["id"], "approve": False}).json()["status"] == "cancelled"
    assert client.get(path).json()["head_id"] == first
    assert client.post(f"/api/jobs/{rejected['id']}/resume").status_code == 409

    waiting = complete(client, client.post(path + "/jobs", json=prompt), "awaiting_approval")
    endpoint = f"/api/jobs/{waiting['id']}/approval"
    allowed = client.post(endpoint, json={"proposal_id": waiting["approval"]["id"], "approve": True})
    published = complete(client, allowed)
    revision = published["revision_id"]
    current = client.get(path + f"/revisions/{revision}").json()
    assert current["design"]["motion_studies"][0]["kind"] == "drop"
    part = current["manifest"]["components"][0]
    assert part["color"].casefold() == "#f3ad67"
    assert len(part["world_bounds"]) == 2
    # The allowed change now belongs to the AI, so repeating it does not ask again.
    again = complete(client, client.post(path + "/jobs", json={**prompt, "base_revision": revision}))
    assert not any(event["status"] == "awaiting_approval" for event in again["events"])
    # Every edit is a saved revision with its author, newest first, and the old designs stay readable.
    history = client.get(path).json()["history"]
    assert [row["provider"] for row in history] == ["openai", "openai", "manual", "openai", "manual"]
    assert [row["parent_id"] for row in history] == [row["id"] for row in history[1:]] + [None]
    saved = client.get(path + f"/revisions/{first}").json()
    assert saved["design"]["graph"]["components"][0]["color"].casefold() == "#112233"
    assert saved["operations"][0]["tool"] == "set_part_color"
    assert saved["instruction"].casefold().endswith("color: #f3ad67 → #112233")
    revision = again["revision_id"]
    for target in ("stand", "assembly"):
        url = f"{path}/revisions/{revision}/assets/{target}/glb"
        scene = trimesh.load(BytesIO(client.get(url).content), file_type="glb")
        assert list(next(iter(scene.geometry.values())).visual.vertex_colors[0]) == [243, 173, 103, 255]

    verification = complete(client, client.post(path + "/jobs", json={"verify": True, "base_revision": revision}))
    assert verification["report"]["verified_revision_id"] == revision
    assert verification["report"]["validation_runs"] == 1
    assert verification["revision_id"] is None
    assert client.get(path).json()["head_id"] == revision


def test_memory_survives_chat_window_and_enforces_confirmed_requirements(client):
    from craftors.db import Message, Session
    from craftors.memory import context_memory

    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Persistent requirements"}).json()
    project_id = project["id"]
    path = f"/api/projects/{project_id}"
    budget = client.post(path + "/requirements", json={"text": "Prototype budget must stay under $75", "category": "budget"}).json()
    width = client.post(path + "/requirements", json={
        "text": "Stand width must stay at 80 mm", "category": "dimension", "parameter": "width", "value": 80,
    }).json()
    with Session.begin() as db:
        db.add(Message(project_id=project_id, role="user", content="My preferred coating is ocean-blue."))
        db.flush()
        for i in range(31):
            db.add(Message(project_id=project_id, role="user", content=f"Unrelated discussion {i}"))
            db.flush()
    with Session() as db:
        memory = context_memory(db, project_id, "What ocean-blue coating was preferred?")
    assert {r["id"] for r in memory["requirements"]} == {budget["id"], width["id"]}
    assert any("ocean-blue" in row["text"] for row in memory["episodes"])
    assert all("ocean-blue" not in row["content"] for row in memory["conversation"])

    first = complete(client, client.post(path + "/jobs", json={"prompt": "Design a phone stand", "mode": "local"}))
    draft = complete(client, client.post(path + "/jobs", json={
        "operations": [{"tool": "set_dimensions", "parameters": {"width": 100}}],
    }), "failed")
    assert any(row["code"] == "REQ_UNSATISFIED" and row["requirement_id"] == width["id"]
               for row in draft["report"]["findings"])
    assert client.get(path).json()["head_id"] == first["revision_id"]
    replacement = client.post(path + "/requirements", json={"text": "Stand width must now be 100 mm",
        "category": "dimension", "parameter": "width", "value": 100, "supersedes": width["id"]}).json()
    records = {row["id"]: row for row in client.get(path + "/requirements").json()}
    assert records[width["id"]]["status"] == "superseded"
    assert records[replacement["id"]]["status"] == "confirmed"
    resumed = complete(client, client.post(f'/api/jobs/{draft["id"]}/resume'))
    assert resumed["revision_id"] != first["revision_id"]

