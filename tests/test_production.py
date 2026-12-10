"""Production documents: generation, the document tests, the release gate and supplier packages."""
from io import BytesIO
import hashlib
import json
import time
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pytest

from craftors.api import app


INPUTS = {
    "build_quantity": 100, "scrap_percent": 5, "currency": "USD", "tax_percent": 8.25,
    "delivery_date": "2027-02-01",
    "buyer": {"name": "Acme Devices LLC", "address": "1 Main St, Springfield"},
    "ship_to": "Acme Devices LLC, 1 Main St, Springfield",
    "suppliers": [{"id": "printfarm", "name": "Print Farm Inc", "address": "2 Mill Rd, Springfield", "kind": "printing"},
                  {"id": "parts", "name": "Parts Distributor Co", "address": "3 Dock St, Springfield",
                   "kind": "electronics"}],
    "unit_prices": {"arduino-nano": 24.9, "oled-096": 17.5, "m3-screw": 0.08, "standoff-screw": 0.05},
    "nda": {"effective_date": "2026-12-01"},
}


@pytest.fixture
def client(initialized):
    with TestClient(app) as test_client:
        yield test_client


def built(client, prompt):
    client.post("/api/auth/guest")
    project = client.post("/api/projects", json={"name": "Production"}).json()
    job = client.post(f"/api/projects/{project['id']}/jobs", json={"mode": "local", "prompt": prompt}).json()
    for _ in range(600):
        row = client.get(f"/api/jobs/{job['id']}").json()
        if row["status"] in {"completed", "failed"}:
            break
        time.sleep(0.2)
    assert row["status"] == "completed", row
    return project, row["revision_id"]


def statuses(release):
    return {row["id"]: row["status"] for row in release["tests"]}


def nda_signature(release, supplier):
    nda = next(row for row in release["documents"] if row["supplier"] == supplier and row["kind"] == "nda"
               and row["path"].endswith(".pdf"))
    return {"supplier_id": supplier, "signed_by": "Sam Ortiz", "customer_signed_by": "Alex Taylor",
            "date": "2026-12-02", "nda_sha256": nda["sha256"]}


def test_release_lifecycle_from_draft_to_supplier_package(client):
    project, revision = built(client, "enclosure for an Arduino Nano with an OLED display")
    response = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=INPUTS)
    assert response.status_code == 201, response.text
    release = response.json()
    status = statuses(release)
    failing = {key: value for key, value in status.items() if value == "FAIL"}
    assert not failing, [row for row in release["tests"] if row["status"] == "FAIL"]
    assert {key for key, value in status.items() if value == "PENDING"} == {"P6", "N4", "X4"}
    assert len(status) == 47
    confidence = release["confidence"]
    assert confidence["level"] == "Moderate" and not confidence["blockers"], confidence
    assert {row["key"]: row["status"] for row in confidence["areas"]}["physical"] == "PENDING"
    assert 50 <= confidence["score"] < 85
    paths = {row["path"] for row in release["documents"]}
    assert {"bom/bom.csv", "bom/bom.pdf", "work-order/work-order.pdf"} <= paths
    assert any(path.endswith(".dxf") for path in paths) and any(path.startswith("purchase-orders/") for path in paths)
    bom_response = client.get(f"/api/production/{release['id']}/files/bom/bom.json")
    assert bom_response.status_code == 200, bom_response.text
    bom = bom_response.json()
    assert {line["key"] for line in bom["lines"]} >= {"base", "lid", "arduino-nano", "oled-096", "m3-screw",
                                                      "standoff-screw"}
    po = next(path for path in paths if path.startswith("purchase-orders/") and path.endswith("PARTS.json"))
    order = client.get(f"/api/production/{release['id']}/files/{po}").json()
    nano = next(line for line in order["lines"] if line["part_number"].endswith("ARDUINO-NANO"))
    assert nano["quantity"] == 105 and nano["mpn"] == "A000005"  # 1 × 100 units × 1.05 scrap allowance.
    assert order["status"].startswith("DRAFT")
    # The gate refuses approval until every physical result is recorded.
    blocked = client.post(f"/api/production/{release['id']}/release", json={"approver": "Jordan Lee"})
    assert blocked.status_code == 409 and blocked.json()["detail"]["physical_missing"]
    results = [{"id": row["id"], "result": "PASS", "measured": "within limits", "tester": "QA Lab", "date": "2026-12-01"}
               for row in release["physical_required"]]
    release = client.post(f"/api/production/{release['id']}/physical", json={"results": results}).json()
    assert statuses(release)["X4"] == "PENDING"
    assert client.get(f"/api/production/{release['id']}/package/printfarm").status_code == 409
    release = client.post(f"/api/production/{release['id']}/release", json={"approver": "Jordan Lee"}).json()
    assert release["status"] == "released"
    assert release["confidence"]["level"] == "High", release["confidence"]
    report = client.get(f"/api/production/{release['id']}/files/release/confidence.json").json()
    assert report["level"] == "High" and report["areas"]
    assert client.get(f"/api/production/{release['id']}/files/release/confidence.pdf").content[:4] == b"%PDF"
    status = statuses(release)
    assert status["P6"] == "PASS" and status["X4"] == "PASS" and status["N4"] == "PENDING"
    order = client.get(f"/api/production/{release['id']}/files/{po}").json()
    assert order["issuable"] and order["approval"]["approver"] == "Jordan Lee"
    # Technical data stays locked until the supplier's NDA is signed.
    assert client.get(f"/api/production/{release['id']}/package/printfarm").status_code == 409
    documents = release["documents"]
    release = client.post(f"/api/production/{release['id']}/signatures",
                          json=nda_signature(release, "printfarm")).json()
    assert release["documents"] == documents
    assert release["confidence"]["level"] == "High"  # One supplier NDA is still unsigned.
    package = client.get(f"/api/production/{release['id']}/package/printfarm")
    assert package.status_code == 200
    names = ZipFile(BytesIO(package.content)).namelist()
    assert any(name.endswith(".3mf") for name in names) and "checksums.json" in names
    assert not any("PARTS" in name for name in names)  # Another supplier's PO and NDA are not shared.
    # A new release supersedes this one.
    again = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=INPUTS).json()
    assert client.get(f"/api/production/{release['id']}").json()["status"] == "superseded"
    assert again["status"] == "draft"


def test_first_article_shares_exact_customer_nda_schedule_without_production_approval(client):
    from craftors.db import ProductionRelease, Revision, Session
    from craftors.runner import revision_dir

    project, revision = built(client, "enclosure for an Arduino Nano and a relay")
    path = f"/api/projects/{project['id']}/revisions/{revision}/production"
    inputs = {**INPUTS, "purpose": "first_article", "build_quantity": 3, "unit_prices": {},
              "suppliers": INPUTS["suppliers"][:1], "nda": {**INPUTS["nda"], "kind": "one_way"}}
    response = client.post(path, json=inputs)
    assert response.status_code == 201, response.text
    release = response.json()
    assert release["counts"]["FAIL"] == 0, [row for row in release["tests"] if row["status"] == "FAIL"]
    assert not release["physical_required"] and not release["approval"]
    root = f"/api/production/{release['id']}"
    assert client.post(f"{root}/release", json={"approver": "Alex Taylor"}).status_code == 409
    assert client.get(f"{root}/package/printfarm").status_code == 409
    nda = client.get(f"{root}/files/nda/NDA-PRINTFARM.json").json()
    template = client.get(f"{root}/files/nda/NDA-PRINTFARM.md").text
    assert nda["fields"]["party_a_name"] == INPUTS["buyer"]["name"]
    assert "between Acme Devices LLC, located at 1 Main St, Springfield" in template
    assert "Print Farm Inc, located at 2 Mill Rd, Springfield" in template
    assert 'Party A is the "Disclosing Party"' in template
    signature = nda_signature(release, "printfarm")
    assert client.post(f"{root}/signatures", json={**signature, "nda_sha256": "0" * 64}).status_code == 409
    assert client.post(f"{root}/signatures", json={**signature, "customer_signed_by": ""}).status_code == 422
    signed = client.post(f"{root}/signatures", json=signature)
    assert signed.status_code == 200, signed.text
    assert statuses(signed.json())["N4"] == "PASS" and signed.json()["documents"] == release["documents"]
    package = client.get(f"{root}/package/printfarm")
    assert package.status_code == 200, package.text[:400]
    with ZipFile(BytesIO(package.content)) as archive:
        checksums = json.loads(archive.read("checksums.json"))
        assert set(archive.namelist()) == set(checksums) | {"checksums.json"}
        assert checksums == {row["path"]: row["sha256"] for row in nda["shared_documents"]} | {
            "nda/NDA-PRINTFARM.pdf": signature["nda_sha256"]}
        for name, digest in checksums.items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest
        order = json.loads(archive.read("first-article/first-article.json"))
        assert order["revision_id"] == revision and order["status"] == "FIRST ARTICLE ONLY"
        assert order["process"] == "FDM" and len(order["parts"]) == 2
        assert all(part["quantity"] == 3 and len(part["cad"]) == 3 for part in order["parts"])
        assert any(row["critical"] for row in order["inspection_plan"])
        assert not any(name.startswith(("purchase-orders/", "bom/")) for name in checksums)
    with Session() as db:
        stored = db.get(ProductionRelease, release["id"])
        artifact = db.get(Revision, stored.revision_id).artifact_id
    altered = revision_dir(artifact) / "production" / release["id"] / "first-article" / "first-article.pdf"
    with altered.open("ab") as file:
        file.write(b"tampered")
    assert client.get(f"{root}/package/printfarm").status_code == 409
    production = client.post(path, json=INPUTS).json()
    assert client.get(root).json()["status"] == "draft" and production["status"] == "draft"
    replacement = client.post(path, json=inputs).json()
    assert replacement["signatures"] == []
    assert client.get(root).json()["status"] == "superseded"
    assert client.get(f"{root}/package/printfarm").status_code == 409


def test_generic_parts_need_buyer_part_numbers(client):
    project, revision = built(client, "enclosure for an Arduino Nano and a relay")
    inputs = {**INPUTS, "unit_prices": {**INPUTS["unit_prices"], "relay-1ch": 2.4}}
    release = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=inputs).json()
    status = statuses(release)
    assert status["B4"] == "FAIL" and status["B8"] == "FAIL" and status["P5"] == "FAIL"
    inputs["part_numbers"] = {"relay-1ch": {"mpn": "SRD-05VDC-SL-C module", "manufacturer": "Songle",
                                            "datasheet": "https://www.example-relay-datasheet.test/srd.pdf",
                                            "alternates": ["HK4100F-DC5V-SHG module"]}}
    release = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=inputs).json()
    status = statuses(release)
    assert status["B4"] == "PASS" and status["B8"] == "PASS" and status["P5"] == "PASS", [
        row for row in release["tests"] if row["id"] in {"B4", "B8", "P5"}]


def test_missing_prices_suppliers_and_placeholders_fail(client):
    project, revision = built(client, "enclosure for an Arduino Nano")
    inputs = {**INPUTS, "unit_prices": {}, "suppliers": INPUTS["suppliers"][:1],
              "buyer": {"name": "TBD", "address": "1 Main St"}}
    release = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=inputs).json()
    status = statuses(release)
    assert status["B7"] == "FAIL" and status["P7"] == "FAIL" and status["P3"] == "FAIL"


def test_tampered_document_is_refused(client):
    from craftors.db import ProductionRelease, Revision, Session
    from craftors.runner import revision_dir
    project, revision = built(client, "Design a phone stand")
    release = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=INPUTS).json()
    with Session() as db:
        row = db.get(ProductionRelease, release["id"])
        artifact = db.get(Revision, row.revision_id).artifact_id
    path = revision_dir(artifact) / "production" / release["id"] / "bom" / "bom.csv"
    path.write_text(path.read_text() + "tampered\n")
    assert client.get(f"/api/production/{release['id']}/files/bom/bom.csv").status_code == 409


def test_nda_template_tampering_fails_n5(monkeypatch, tmp_path):
    from craftors import production
    original = production.TEMPLATES / "nda-mutual-v1.md"
    copy = tmp_path / "nda-mutual-v1.md"
    copy.write_text(original.read_text(encoding="utf-8").replace("reasonable care", "some care"), encoding="utf-8")
    monkeypatch.setattr(production, "TEMPLATES", tmp_path)
    from craftors import production_tests
    monkeypatch.setattr(production_tests, "TEMPLATES", tmp_path)

    class Fake:
        inputs = type("I", (), {"nda": type("N", (), {"kind": "mutual"})()})()
        documents = {"ndas": []}
    assert production_tests.n5(Fake())["status"] == "FAIL"


def test_other_users_cannot_read_releases(client):
    project, revision = built(client, "Design a phone stand")
    release = client.post(f"/api/projects/{project['id']}/revisions/{revision}/production", json=INPUTS).json()
    other = TestClient(app)
    other.post("/api/auth/guest")
    assert other.get(f"/api/production/{release['id']}").status_code == 404
    assert other.get(f"/api/production/{release['id']}/files/bom/bom.json").status_code == 404
