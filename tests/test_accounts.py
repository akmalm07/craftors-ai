"""Accounts and plans: guest limits, token budgets and finishing, metering, codes, billing webhooks, shipments."""
from datetime import timedelta
import hashlib
import hmac
import json
import time

from fastapi.testclient import TestClient
import pytest

from craftors.api import app
from craftors.db import Job, Project, Revision, Session, UsageEvent, User, now, uid
from craftors.plans import MINIMUM_TO_START, budget, charge, plans, today


@pytest.fixture(autouse=True)
def real_plans(monkeypatch):
    monkeypatch.delenv("CRAFTORS_PLANS", raising=False)


@pytest.fixture
def client(initialized):
    from craftors.api import rate_buckets
    rate_buckets.clear()  # Every test client shares one address, so auth limits would carry across tests.
    with TestClient(app) as test_client:
        yield test_client


def register(client, email=None, password="correct-horse-9"):
    email = email or f"user-{uid()[:8]}@example.com"
    assert client.post("/api/auth/register", json={"email": email, "password": password}).status_code == 200
    return email


def user_of(client):
    return client.get("/api/auth/session").json()["user"]["id"]


def spend(user_id, tokens, day=None):
    with Session.begin() as db:
        db.add(UsageEvent(user_id=user_id, day=day or today(), input_tokens=tokens, output_tokens=0, tokens=tokens))


def settle(client, job_id, limit=150):
    for _ in range(limit):
        row = client.get(f"/api/jobs/{job_id}").json()
        if row["status"] in {"completed", "failed", "cancelled", "awaiting_approval"}:
            return row
        time.sleep(0.1)
    pytest.fail("Job did not settle")


def test_guest_builds_one_project_then_must_create_an_account(client):
    client.post("/api/auth/guest")
    first = client.post("/api/projects", json={"name": "Guest one"})
    assert first.status_code == 201
    second = client.post("/api/projects", json={"name": "Guest two"})
    assert second.status_code == 402 and second.json()["detail"]["code"] == "guest_project_limit"
    assert client.post(f"/api/projects/{first.json()['id']}/duplicate").status_code == 402
    register(client)  # The guest's project carries over and the free account allows more.
    assert client.get(f"/api/projects/{first.json()['id']}").status_code == 200
    assert client.post("/api/projects", json={"name": "Account two"}).status_code == 201


def test_build_budget_then_finish_reserve_then_options(client):
    register(client)
    user_id = user_of(client)
    project = client.post("/api/projects", json={"name": "Budget"}).json()
    free = plans()["free"]
    spend(user_id, free.tokens - MINIMUM_TO_START + 1)  # Too little left to start a new build.
    refused = client.post(f"/api/projects/{project['id']}/jobs", json={"prompt": "Make a phone stand"})
    detail = refused.json()["detail"]
    assert refused.status_code == 402 and detail["code"] == "budget_exhausted"
    assert detail["budget"]["phase"] == "finish" and detail["options"] == ["finish", "wait", "upgrade"]
    # Template and manual work never needs AI tokens.
    local = client.post(f"/api/projects/{project['id']}/jobs", json={"prompt": "Make a phone stand", "mode": "local"})
    assert local.status_code == 202 and settle(client, local.json()["id"])["status"] == "completed"
    finish = client.post(f"/api/projects/{project['id']}/jobs", json={"finish": True})
    assert finish.status_code == 202
    with Session() as db:
        job = db.get(Job, finish.json()["id"])
        assert job.payload["request"]["finish"] and job.payload["token_limit"] >= MINIMUM_TO_START
    client.post(f"/api/jobs/{finish.json()['id']}/cancel")
    spend(user_id, free.finish_tokens)
    spent = client.post(f"/api/projects/{project['id']}/jobs", json={"finish": True}).json()["detail"]
    assert spent["budget"]["phase"] == "exhausted" and spent["options"] == ["wait", "upgrade"]


def test_daily_allowance_resets_for_accounts_but_not_guests(client):
    register(client)
    user_id = user_of(client)
    spend(user_id, 10_000_000, day="2000-01-01")
    with Session() as db:
        state = budget(db, db.get(User, user_id))
    assert state["phase"] == "build" and state["used"] == 0 and state["resets_at"]
    guest = TestClient(app)
    guest.post("/api/auth/guest")
    guest_id = user_of(guest)
    spend(guest_id, 10_000_000, day="2000-01-01")
    with Session() as db:
        state = budget(db, db.get(User, guest_id))
    assert state["phase"] == "exhausted" and state["resets_at"] is None
    project = guest.post("/api/projects", json={"name": "Guest"}).json()
    detail = guest.post(f"/api/projects/{project['id']}/jobs", json={"prompt": "Make a phone stand"}).json()["detail"]
    assert detail["options"] == ["create_account"]


def test_jobs_are_charged_once_including_after_a_resume(client):
    register(client)
    user_id = user_of(client)
    project = client.post("/api/projects", json={"name": "Meter"}).json()
    with Session.begin() as db:
        job = Job(id=uid(), project_id=project["id"], status="completed", payload={
            "request": {"prompt": "x"}, "checkpoint": {"usage": {"input_tokens": 9000, "output_tokens": 1000}}})
        db.add(job)
        db.flush()
        assert charge(db, job) == 10_000 and charge(db, job) == 0
        resumed = Job(id=uid(), project_id=project["id"], status="completed", payload={
            "request": {"prompt": "x"}, "billed": job.payload["billed"],
            "checkpoint": {"usage": {"input_tokens": 12000, "output_tokens": 1500}}})
        db.add(resumed)
        db.flush()
        assert charge(db, resumed) == 3500
    with Session() as db:
        assert budget(db, db.get(User, user_id))["used"] == 13_500


def test_ai_repairs_stop_at_the_job_token_limit(client, monkeypatch):
    from craftors.engineering_types import EngineeringPlan, VerificationPlan, VerificationTest
    from craftors.schema import Decision, Operation
    calls = {"repair": 0}
    box = Operation(tool="create_primitive", component_id="block", name="Block",
                    feature={"operation": "box", "dimensions": [40, 30, 10]})
    tight = VerificationTest(id="slot", kind="extent_limit", title="Slot", component_id="block", axis="x", maximum=20)
    heavy = {"input_tokens": 30_000, "output_tokens": 2_000}

    async def provider(context, *_args, planning=False, stage=None):
        if planning:
            return EngineeringPlan(summary="Block", intent="build", subsystems=["mechanical"]), "openai", "m", heavy
        if stage == "tests":
            return VerificationPlan(summary="Slot", tests=[tight]), "openai", "m", heavy
        if "failed_tests" in context:
            calls["repair"] += 1
        return Decision(message="Block.", operations=[box]), "openai", "m", heavy

    monkeypatch.setattr("craftors.agent.generate", provider)
    register(client)
    project = client.post("/api/projects", json={"name": "Limited"}).json()
    job = client.post(f"/api/projects/{project['id']}/jobs", json={"prompt": "A 40 mm block"}).json()
    with Session.begin() as db:
        row = db.get(Job, job["id"])
        row.payload = {**row.payload, "token_limit": 60_000}  # Covers the plan and design calls only.
    assert settle(client, job["id"], 300)["status"] == "completed"
    assert calls["repair"] == 0
    with Session() as db:
        events = db.query(UsageEvent).filter_by(job_id=job["id"]).all()
        assert sum(event.tokens for event in events) >= 64_000


def test_password_reset_and_email_verification(client, monkeypatch):
    sent = []
    monkeypatch.setattr("craftors.accounts.send_email", lambda to, subject, text: sent.append((to, text)))
    email = register(client)
    other = TestClient(app)
    assert other.post("/api/auth/password/forgot", json={"email": "nobody@example.com"}).json() == {"ok": True}
    assert not sent  # Unknown emails get the same answer and no message.
    other.post("/api/auth/password/forgot", json={"email": email})
    token = sent[-1][1].split("reset=")[1].split()[0]
    assert other.post("/api/auth/password/reset", json={"token": "x" * 30, "password": "new-password-77"}).status_code == 400
    assert other.post("/api/auth/password/reset", json={"token": token, "password": "new-password-77"}).status_code == 200
    assert other.post("/api/auth/password/reset", json={"token": token, "password": "again-password-7"}).status_code == 400
    assert client.get("/api/auth/session").json()["user"] is None  # Older sessions were signed out.
    assert TestClient(app).post("/api/auth/login", json={"email": email, "password": "new-password-77"}).status_code == 200
    fresh = register(TestClient(app))
    verifier = TestClient(app)
    verifier.post("/api/auth/login", json={"email": fresh, "password": "correct-horse-9"})
    verifier.post("/api/auth/email/verify/request")
    link = sent[-1][1].split("verify=")[1].split()[0]
    assert verifier.post("/api/auth/email/verify", json={"token": link}).status_code == 200
    assert verifier.get("/api/account").json()["account"]["email_verified"] is True


def test_phone_verification_limits_attempts(client, monkeypatch):
    texts = []
    monkeypatch.setattr("craftors.accounts.send_sms", lambda to, text: texts.append((to, text)))
    client.post("/api/auth/guest")
    assert client.post("/api/account/phone", json={"phone": "+15555550100"}).status_code == 409
    register(client)
    assert client.post("/api/account/phone", json={"phone": "555-0100"}).status_code == 422
    client.post("/api/account/phone", json={"phone": "+15555550100"})
    code = texts[-1][1].split("code is ")[1][:6]
    wrong = "000000" if code != "000000" else "111111"
    assert client.post("/api/account/phone/verify", json={"code": wrong}).status_code == 400
    state = client.post("/api/account/phone/verify", json={"code": code}).json()
    assert state["phone"] == "+15555550100" and state["phone_verified"]
    client.post("/api/account/phone", json={"phone": "+15555550101"})
    for _ in range(5):
        client.post("/api/account/phone/verify", json={"code": wrong})
    code = texts[-1][1].split("code is ")[1][:6]
    assert client.post("/api/account/phone/verify", json={"code": code}).status_code == 400  # Locked after 5 tries.


def signed(payload, secret, stamp=None):
    stamp = stamp or int(time.time())
    signature = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={signature}"


def test_stripe_webhooks_set_plans_once_and_downgrade(client, monkeypatch):
    for name, value in {"STRIPE_SECRET_KEY": "sk_test_x", "STRIPE_WEBHOOK_SECRET": "whsec_test",
                        "STRIPE_PRICE_STARTER": "price_s", "STRIPE_PRICE_PRO": "price_p",
                        "STRIPE_PRICE_STUDIO": "price_u"}.items():
        monkeypatch.setenv(name, value)
    register(client)
    user_id = user_of(client)
    subscription = {"id": "sub_1", "customer": "cus_1", "status": "active", "metadata": {"user_id": user_id},
                    "current_period_end": int(time.time()) + 86400 * 30,
                    "items": {"data": [{"price": {"id": "price_u"}}]}}
    monkeypatch.setattr("craftors.accounts.stripe", lambda method, path, data=None: subscription)

    def send(event):
        body = json.dumps(event).encode()
        return client.post("/api/billing/webhook", content=body,
                           headers={"stripe-signature": signed(body, "whsec_test"), "content-type": "application/json"})

    body = b'{"id":"evt_x"}'
    assert client.post("/api/billing/webhook", content=body,
                       headers={"stripe-signature": signed(body, "wrong")}).status_code == 400
    assert client.post("/api/billing/webhook", content=body,
                       headers={"stripe-signature": signed(body, "whsec_test", int(time.time()) - 900)}).status_code == 400
    completed = {"id": "evt_1", "type": "checkout.session.completed", "data": {"object": {
        "mode": "subscription", "client_reference_id": user_id, "customer": "cus_1", "subscription": "sub_1"}}}
    assert send(completed).json() == {"received": True}
    assert send(completed).json()["duplicate"] is True
    account = client.get("/api/account").json()["account"]
    assert account["plan"] == "studio" and account["budget"]["prototypes_left"] == 3
    send({"id": "evt_2", "type": "invoice.payment_failed", "data": {"object": {"customer": "cus_1"}}})
    assert client.get("/api/account").json()["account"]["plan_status"] == "past_due"
    send({"id": "evt_3", "type": "customer.subscription.deleted", "data": {"object": subscription}})
    account = client.get("/api/account").json()["account"]
    assert account["plan"] == "free" and account["billing_portal"]


def test_checkout_requires_an_account_and_configuration(client, monkeypatch):
    for name in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    client.post("/api/auth/guest")
    assert client.post("/api/billing/checkout", json={"plan": "pro"}).json()["detail"]["code"] == "account_required"
    register(client)
    assert client.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 503
    assert client.post("/api/billing/checkout", json={"plan": "enterprise"}).status_code == 422


def test_studio_ships_three_verified_prototypes_a_month(client):
    register(client)
    user_id = user_of(client)
    project = client.post("/api/projects", json={"name": "Ship"}).json()
    job = client.post(f"/api/projects/{project['id']}/jobs", json={"prompt": "Make a phone stand", "mode": "local"})
    settle(client, job.json()["id"], 600)
    address = {"name": "A Customer", "line1": "1 Main St", "city": "Springfield", "region": "IL",
               "postal_code": "62701"}
    path = f"/api/projects/{project['id']}/shipments"
    assert client.post(path, json={"address": address}).json()["detail"]["code"] == "plan_required"
    with Session.begin() as db:
        user = db.get(User, user_id)
        user.plan, user.plan_status = "studio", "active"
    for _ in range(3):
        assert client.post(path, json={"address": address}).status_code == 201
    assert client.post(path, json={"address": address}).status_code == 409
    assert len(client.get("/api/account/shipments").json()) == 3
    with Session.begin() as db:
        head = db.get(Project, project["id"]).head_id
        revision = db.get(Revision, head)
        manifest = dict(revision.manifest)
        manifest["engineering_report"] = {**manifest.get("engineering_report", {}), "verification": {"failed": 1}}
        revision.manifest = manifest
        from craftors.db import PrototypeShipment
        db.query(PrototypeShipment).filter_by(user_id=user_id).delete()
    refused = client.post(path, json={"address": address})
    assert refused.status_code == 409 and "no failing tests" in refused.json()["detail"]
    other = TestClient(app)
    other.post("/api/auth/guest")
    assert other.post(path, json={"address": address}).status_code in {401, 402, 404}


def test_google_sign_in_is_unavailable_until_configured(client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    assert client.get("/api/auth/google/start", follow_redirects=False).status_code == 503
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    start = client.get("/api/auth/google/start", follow_redirects=False)
    assert start.status_code == 303 and start.headers["location"].startswith("https://accounts.google.com/")
    assert "state=" in start.headers["location"] and "craftors_oauth_state" in start.headers.get("set-cookie", "")
    bad = client.get("/api/auth/google/callback?code=abc&state=forged", follow_redirects=False)
    assert bad.status_code == 303 and "google_failed" in bad.headers["location"]


def test_delete_account_erases_projects_and_files_and_waits_for_cancellation(client):
    from craftors.runner import cache_dir, project_uploads
    email = register(client)
    user_id = user_of(client)
    project = client.post("/api/projects", json={"name": "Erase me"}).json()["id"]
    for folder in (project_uploads(project), cache_dir() / project):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "part.stl").write_bytes(b"solid x\nendsolid x\n")
    erase = lambda body: client.request("DELETE", "/api/account", json=body)
    assert erase({"confirm": "yes"}).status_code == 422
    with Session.begin() as db:
        user = db.get(User, user_id)
        user.plan, user.plan_status, user.stripe_subscription_id = "pro", "active", "sub_test"
    assert erase({"confirm": "DELETE"}).status_code == 409
    with Session.begin() as db:
        db.get(User, user_id).plan_status = "canceled"
    assert erase({"confirm": "DELETE"}).status_code == 200
    with Session() as db:
        assert db.get(User, user_id) is None and db.get(Project, project) is None
    assert not project_uploads(project).exists() and not (cache_dir() / project).exists()
    assert client.get("/api/auth/session").json()["user"] is None
    assert client.post("/api/auth/login", json={"email": email, "password": "correct-horse-9"}).status_code == 401


def test_deleting_a_project_removes_its_files(client):
    from craftors.runner import project_uploads
    register(client)
    project = client.post("/api/projects", json={"name": "Files"}).json()["id"]
    project_uploads(project).mkdir(parents=True, exist_ok=True)
    (project_uploads(project) / "a.stl").write_bytes(b"solid a\nendsolid a\n")
    assert client.delete(f"/api/projects/{project}").status_code == 200
    assert not project_uploads(project).exists()


def test_unlimited_emails_get_an_unmetered_internal_plan(client, monkeypatch):
    email = register(client)
    monkeypatch.setenv("CRAFTORS_UNLIMITED_EMAILS", f" other@example.com , {email.upper()} ")
    spend(user_of(client), 50_000_000)
    account = client.get("/api/account").json()["account"]
    assert account["plan"] == "unlimited" and account["budget"]["phase"] == "build"
    assert account["budget"]["prototypes_left"] == 0
    assert "unlimited" not in {plan["key"] for plan in client.get("/api/plans").json()}
    monkeypatch.setenv("CRAFTORS_UNLIMITED_EMAILS", "")
    assert client.get("/api/account").json()["account"]["budget"]["phase"] == "exhausted"
