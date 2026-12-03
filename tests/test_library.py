"""Design library retrieval: clean JSON parsing, BM25, embeddings, access control and design reuse."""
import math
from pathlib import Path
import os
import time

from fastapi.testclient import TestClient
import pytest

from craftors.api import app
from craftors.db import DesignDocument
from craftors.library import SCHEMA, bm25, hashed_embedding, searchable, tokens


@pytest.fixture
def client(initialized):
    with TestClient(app) as test_client:
        yield test_client


def complete(client, job, limit=90):
    key = job.json()["id"]
    started = time.monotonic()
    while time.monotonic() - started < limit:
        row = client.get(f"/api/jobs/{key}").json()
        if row["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
            assert row["status"] == "completed", row
            return row
        time.sleep(0.2)
    pytest.fail("Job timed out")


def build(client, name, prompt):
    project = client.post("/api/projects", json={"name": name}).json()
    job = complete(client, client.post(f"/api/projects/{project['id']}/jobs", json={"mode": "local", "prompt": prompt}))
    return project, job


def test_tokens_split_identifiers_and_fold_plurals():
    assert tokens("Two ESP32-DevKit boards, IP67 cases") == ["two", "esp32-devkit", "esp32", "devkit", "board",
                                                             "ip67", "case"]


def test_hashed_embedding_is_deterministic_and_normalized():
    first, second = hashed_embedding("rugged iphone case"), hashed_embedding("rugged iphone case")
    assert first == second and len(first) == 256
    assert math.isclose(sum(x * x for x in first), 1.0, rel_tol=1e-9)
    assert sum(a * b for a, b in zip(first, hashed_embedding("rugged iphone case tpu"))) > 0.6


def test_bm25_prefers_rare_matching_terms():
    class Row:
        def __init__(self, key, text):
            self.id, self.terms = key, {}
            for word in tokens(text):
                self.terms[word] = self.terms.get(word, 0) + 1
            self.length = sum(self.terms.values())

    rows = [Row("case", "iphone case tpu bumper case"), Row("box", "esp32 enclosure petg box"),
            Row("stand", "phone stand pla")]
    scores = bm25(tokens("esp32 enclosure"), rows)
    assert max(scores, key=scores.get) == "box" and "stand" not in scores
    scores = bm25(tokens("iphone case"), rows)
    assert max(scores, key=scores.get) == "case"


def test_published_revisions_are_indexed_searched_and_reused(client):
    from craftors.db import Session
    client.post("/api/auth/guest")
    case_project, case_job = build(client, "Library case", "Make an iPhone 18 case")
    box_project, box_job = build(client, "Library box", "enclosure for an Arduino Nano with an OLED display")
    with Session() as db:
        row = db.query(DesignDocument).filter_by(revision_id=case_job["revision_id"]).one()
        assert row.document["schema"] == SCHEMA and row.document["device"]["id"] == "iphone-18-pro"
        assert row.embedding_model == "hash-256-v1" and len(row.embedding) == 256
        assert "iphone" in row.terms and row.verified
        assert "def " not in searchable(row.document)  # Clean records carry data, never code.
    hits = client.get("/api/library/search", params={"q": "iphone 18 protective case"}).json()
    assert hits[0]["revision_id"] == case_job["revision_id"] and hits[0]["bm25"] > 0
    hits = client.get("/api/library/search", params={"q": "arduino nano oled enclosure"}).json()
    assert hits[0]["revision_id"] == box_job["revision_id"]
    assert hits[0]["unit_cost_usd"] > 0 and "Arduino Nano" in hits[0]["hardware"]
    document = client.get(f"/api/library/documents/{box_job['revision_id']}").json()
    assert document["components"][0]["id"] == "base"
    # A new project starts from the verified library design and applies only the requested change.
    reuse, job = build(client, "Reuse", "Based on the existing iPhone case, make the bumper 3 mm")
    revision = client.get(f"/api/projects/{reuse['id']}/revisions/{job['revision_id']}").json()
    assert revision["operations"][0]["tool"] == "use_library_design"
    assert revision["operations"][0]["revision_id"] == case_job["revision_id"]
    case = next(part for part in revision["design"]["graph"]["components"] if part["shape"] == "device_case")
    assert case["case"]["device_id"] == "iphone-18-pro"
    assert any("library revision" in note for note in revision["design"]["assumptions"])


def test_private_designs_stay_private(client):
    client.post("/api/auth/guest")
    _, job = build(client, "Secret", "enclosure for an ESP32 and a relay")
    other = TestClient(app)
    other.post("/api/auth/guest")
    hits = other.get("/api/library/search", params={"q": "esp32 relay enclosure"}).json()
    assert job["revision_id"] not in {hit["revision_id"] for hit in hits}
    assert other.get(f"/api/library/documents/{job['revision_id']}").status_code == 404
    project = other.post("/api/projects", json={"name": "Thief"}).json()
    stolen = other.post(f"/api/projects/{project['id']}/jobs", json={"operations": [
        {"tool": "use_library_design", "revision_id": job["revision_id"]}]})
    row = other.get(f"/api/jobs/{stolen.json()['id']}").json()
    for _ in range(100):
        if row["status"] in {"completed", "failed"}:
            break
        time.sleep(0.1)
        row = other.get(f"/api/jobs/{stolen.json()['id']}").json()
    assert row["status"] == "failed" and "not available" in row["error"]


@pytest.mark.skipif(not os.getenv("CRAFTORS_TEST_POSTGRES"), reason="Set CRAFTORS_TEST_POSTGRES to a pgvector URL.")
def test_pgvector_storage_and_cosine_search():
    """Runs the migration and vector search against PostgreSQL with pgvector."""
    import subprocess
    import sys
    script = r'''
import os, sys
os.environ["DATABASE_URL"] = os.environ["CRAFTORS_TEST_POSTGRES"]
from alembic import command
from alembic.config import Config
command.upgrade(Config("alembic.ini"), "head")
from sqlalchemy import text
from craftors.db import Session, Project, Revision, DesignDocument
from craftors.designs import device_case, electronics_enclosure
from craftors.schema import CaseSpec
from craftors.library import index_revision, search, dense, embed
with Session.begin() as db:
    db.execute(text("DELETE FROM projects WHERE name LIKE 'pgvector-%'"))
    for name, spec in (("pgvector-case", device_case(CaseSpec(device_id="iphone-17-pro"))),
                       ("pgvector-box", electronics_enclosure(["esp32-devkit", "relay-1ch"]))):
        project = Project(name=name, example_key=name)
        db.add(project); db.flush()
        revision = Revision(project_id=project.id, artifact_id=project.id, instruction=name,
                            design=spec.model_dump(mode="json"), manifest={}, operations=[])
        db.add(revision); db.flush()
        project.head_id = revision.id
        index_revision(db, revision, project)
with Session() as db:
    kind = db.execute(text("SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                           "WHERE attrelid = 'design_documents'::regclass AND attname = 'embedding'")).scalar()
    assert kind == "vector(256)", kind
    vector, model = embed("esp32 relay enclosure")
    ranked = dense(db, vector, model, None)
    top = db.get(DesignDocument, max(ranked, key=ranked.get))
    assert top.title.startswith("Electronics"), top.title
    hits = search(db, "iphone 17 pro case", None)
    assert hits[0]["title"].startswith("iPhone 17 Pro"), hits[0]["title"]
print("pgvector ok")
'''
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300,
                            env={**os.environ, "CRAFTORS_EMBEDDINGS": "hash"})
    assert "pgvector ok" in result.stdout, result.stderr[-2000:]


def test_reference_catalog_files_match_checksums_and_carry_licenses():
    import hashlib
    from craftors.reference import ROOT, catalog
    assert "openearable-v1.3" in catalog()
    for entry in catalog().values():
        source = entry["source"]
        assert source["license"] and source["copyright"] and source["url"].startswith("https://")
        folder = {Path(part["file"]).parent for part in entry["parts"]}
        assert all((ROOT / name / "LICENSE").is_file() for name in folder)
        for part in entry["parts"]:
            data = (ROOT / part["file"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == part["sha256"], part["file"]


def test_reference_earbud_is_imported_unchanged_searchable_and_reusable(client):
    import asyncio
    from craftors.db import Project, Revision, Session
    from craftors.reference import catalog, seed_references
    from craftors.library import index_heads
    from craftors.runner import project_uploads
    from sqlalchemy import select
    asyncio.run(seed_references())
    with Session.begin() as db:
        index_heads(db)
    with Session() as db:
        project = db.scalar(select(Project).where(Project.example_key == "ref:openearable-v1.3"))
        revision = db.get(Revision, project.head_id)
        parts = revision.design["graph"]["components"]
        expected = {part["id"]: part["sha256"] for part in catalog()["openearable-v1.3"]["parts"]}
        # The publisher's files are the parts, byte for byte. Nothing is regenerated.
        assert {part["id"]: part["source"].split(".")[0] for part in parts} == expected
        assert all(part["shape"] == "import" for part in parts)
        assert len(revision.manifest["components"]) == 4
        row = db.query(DesignDocument).filter_by(revision_id=revision.id).one()
        assert row.public and not row.verified and row.document["source"]["license"] == "MIT"
        origin = project.id
    client.post("/api/auth/guest")
    for query in ("earbud", "wireless earbuds housing", "in-ear earphone shell"):
        hits = client.get("/api/library/search", params={"q": query}).json()
        assert hits[0]["revision_id"] == revision.id, query
        assert hits[0]["source"]["copyright"].startswith("Copyright (c) 2022")
    reuse = client.post("/api/projects", json={"name": "Earbud variant"}).json()
    job = complete(client, client.post(f"/api/projects/{reuse['id']}/jobs", json={"operations": [
        {"tool": "use_library_design", "revision_id": revision.id}]}))
    copied = client.get(f"/api/projects/{reuse['id']}/revisions/{job['revision_id']}").json()
    assert {part["id"] for part in copied["design"]["graph"]["components"]} == set(expected)
    assert {path.name for path in project_uploads(reuse["id"]).iterdir()} == {
        path.name for path in project_uploads(origin).iterdir()}
