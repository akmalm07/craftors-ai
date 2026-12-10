"""Library publishing, search, comparison, "Use this design" and the module endpoints, end to end."""
import asyncio
import time

from fastapi.testclient import TestClient
import pytest

from craftors.api import app


@pytest.fixture(scope="module")
def client():
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def published(client):
    from craftors.blueprints import publish_one
    keys = ["shelf-bracket-a120-l6", "shelf-bracket-a180-l8"]
    for key in keys:
        asyncio.run(publish_one(key))
    from craftors.db import Session
    from craftors.library import index_heads
    with Session.begin() as db:
        index_heads(db, limit=5000)
    return keys


def wait(client, job):
    for _ in range(600):
        row = client.get(f"/api/jobs/{job}").json()
        if row["status"] in {"completed", "failed", "awaiting_approval"}:
            return row
        time.sleep(0.25)
    raise AssertionError("job timed out")


def test_module_endpoints(client):
    rows = client.get("/api/modules", params={"q": "battery door 2 AA"}).json()
    assert rows and rows[0]["kind"] == "battery-door" and rows[0]["verified"]
    detail = client.get(f"/api/modules/{rows[0]['id']}").json()
    assert detail["values"] and detail["host_wall_min_mm"] > 0
    assert client.get("/api/modules/not-a-module").status_code == 404


def test_library_products_are_searchable_comparable_and_usable(client, published):
    hits = client.get("/api/library/search", params={"q": "shelf bracket", "limit": 5}).json()
    brackets = [hit for hit in hits if hit.get("blueprint") == "shelf-bracket"]
    assert len(brackets) >= 2 and all(hit["verified"] for hit in brackets)
    # Library products are not listed as featured examples.
    assert not any(row["example"] and row["example"].startswith("lib:") for row in client.get("/api/projects").json())
    a, b = brackets[0]["revision_id"], brackets[1]["revision_id"]
    comparison = client.get("/api/library/compare", params={"a": a, "b": b}).json()
    assert comparison["a"]["size_mm"] and comparison["b"]["size_mm"] and "size_mm" in comparison["differences"]
    assert comparison["a"]["collisions"] == 0
    assert client.get("/api/library/compare", params={"a": a, "b": a}).status_code == 404
    # Use this design: a new project whose first revision is the library design.
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "From library"}).json()
    job = client.post(f"/api/projects/{project['id']}/jobs",
                      json={"operations": [{"tool": "use_library_design", "revision_id": a}]}).json()
    assert wait(client, job["id"])["status"] == "completed"
    detail = client.get(f"/api/projects/{project['id']}").json()
    assert detail["revision"]["design"]["blueprint"]["key"] == "shelf-bracket"
    # Manual mode: add a verified module, then run the checker.
    host = detail["revision"]["design"]["graph"]["components"][0]["id"]
    job = client.post(f"/api/projects/{project['id']}/jobs", json={"operations": [
        {"tool": "add_module", "module_id": "keyhole-h6-w4", "component_id": host, "position": [0, 0, 0],
         "rotation": [0, 0, 0]}]}).json()
    row = wait(client, job["id"])
    assert row["status"] == "completed", row
    detail = client.get(f"/api/projects/{project['id']}").json()
    assert detail["revision"]["design"]["module_uses"][-1]["module_id"] == "keyhole-h6-w4"
    check = wait(client, client.post(f"/api/projects/{project['id']}/jobs", json={"verify": True}).json()["id"])
    assert check["status"] == "completed" and check["report"]["verified_revision_id"]
