import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import csv
from datetime import timedelta, timezone
import hashlib
import hmac
from io import StringIO
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
from tempfile import TemporaryDirectory
import time
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.background import BackgroundTask

from .approval import hand_edits
from .catalog import CATALOG
from .engineering_types import RequirementInput
from .config import ENV, MAX_UPLOAD, ROOT
from .db import Job, Login, Message, Project, Revision, Session, User, now, uid
from .drafts import draft_dir, draft_index
from .knowledge import profiles, search
from .memory import add_requirement, requirement_record, requirements
from .providers import available, provider_config
from .runner import ACTIVE, TERMINAL, bounded, cache_dir, event_for, geometry, project_uploads, revision_dir, worker
from .schema import Component, JobRequest, Label, Model, Operation, PrintSettings, ProductSpec

COOKIE = "craftors_session"
FORMATS = {"visual": "model/gltf-binary", "glb": "model/gltf-binary", "stl": "model/stl", "step": "model/step", "obj": "model/obj",
           "3mf": "model/3mf", "dxf": "image/vnd.dxf"}
log = logging.getLogger("craftors.api")
rate_buckets = defaultdict(deque)
print_slots = asyncio.Semaphore(2)


@asynccontextmanager
async def lifespan(_app):
    stop = asyncio.Event()
    background = asyncio.create_task(worker(stop)) if os.getenv("CRAFTORS_EMBED_WORKER") == "1" else None
    yield
    if background:
        stop.set()
        background.cancel()
        await asyncio.gather(background, return_exceptions=True)


app = FastAPI(title="Craftors Engineering API", version="0.1.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)


@app.middleware("http")
async def protect(request, call_next):
    if request.method in {"POST", "PATCH", "DELETE", "PUT"}:
        origin = request.headers.get("origin")
        expected = urlsplit(os.getenv("CRAFTORS_PUBLIC_ORIGIN", "")).netloc
        host = request.headers.get("host", "")
        if origin and urlsplit(origin).netloc not in {host, expected}:
            return JSONResponse({"detail": "Request origin does not match Craftors."}, 403)
        if (request.url.path.startswith(("/api/auth/", "/api/account/phone", "/api/billing/checkout"))
                or request.url.path.endswith(("/jobs", "/import", "/shipments")) or "/print/" in request.url.path):
            tag = request.client.host if request.client else "unknown"
            cookie = request.cookies.get(COOKIE, "")
            group = ("auth" if request.url.path.startswith(("/api/auth/", "/api/account/phone", "/api/billing/checkout"))
                     else "print" if "/print/" in request.url.path else "work")
            key = (group, tag if group == "auth" or not cookie else hashlib.sha256(cookie.encode()).hexdigest())
            tick = time.monotonic()
            if len(rate_buckets) >= 4096:
                expired = [key for key, timestamps in rate_buckets.items() if not timestamps or timestamps[-1] <= tick-60]
                for old in expired:
                    rate_buckets.pop(old, None)
                if len(rate_buckets) >= 4096 and key not in rate_buckets:
                    return JSONResponse({"detail": "Too many requests. Try again shortly."}, 429)
            bucket = rate_buckets[key]
            while bucket and bucket[0] <= tick-60:
                bucket.popleft()
            if len(bucket) >= (18 if key[0] == "auth" else 30):
                return JSONResponse({"detail": "Too many requests. Try again shortly."}, 429)
            bucket.append(tick)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    return response


def session_db():
    with Session() as db:
        yield db


Db = Annotated[Session, Depends(session_db)]


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current(request, db, required=True):
    token = request.cookies.get(COOKIE)
    if token and len(token) <= 100:
        login = db.get(Login, hash_token(token))
        if login and login.expires_at.replace(tzinfo=timezone.utc) > now():
            return db.get(User, login.user_id)
    if required:
        raise HTTPException(401, "Sign in or start a guest session.")
    return None


def establish(response, db, user):
    token = secrets.token_urlsafe(32)
    db.flush()
    db.add(Login(token_hash=hash_token(token), user_id=user.id, expires_at=now()+timedelta(days=30)))
    db.commit()
    response.set_cookie(COOKIE, token, httponly=True, secure=ENV == "production", samesite="lax",
                        max_age=30*24*3600, path="/")
    return account(user)


def account(user):
    from .plans import plan_for
    return {"id": user.id, "email": user.email, "settings": user.settings, "plan": plan_for(user).key,
            "email_verified": bool(user.email_verified)}


class Credentials(Model):
    email: str = Field(max_length=254)
    password: str = Field(min_length=10, max_length=128)


class Settings(Model):
    provider: str = Field(pattern=r"^(openai|compatible|anthropic|gemini)$")
    model: str | None = Field(default=None, max_length=100)
    units: str = Field(pattern=r"^(mm|in)$")
    appearance: str = Field(pattern=r"^(graphite|high-contrast)$")


class NewProject(Model):
    name: Label
    description: str = Field(default="", max_length=1800)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f"{salt}:{digest}"


@app.get("/api/health")
def health(db: Db):
    from sqlalchemy import text
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/auth/session")
def get_session(request: Request, db: Db):
    user = current(request, db, False)
    return {"user": account(user) if user else None, "providers": available(), "default_provider": provider_config()[0]}


@app.post("/api/auth/guest")
def guest(request: Request, response: Response, db: Db):
    if user := current(request, db, False):
        return account(user)
    user = User(id=uid())
    db.add(user)
    return establish(response, db, user)


@app.post("/api/auth/register")
def register(credentials: Credentials, request: Request, response: Response, db: Db):
    email = credentials.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    user = current(request, db, False)
    if not user or user.email:
        user = User(id=uid())
        db.add(user)
    user.email = email
    user.password = password_hash(credentials.password)
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(409, "This email already has an account.") from error
    return establish(response, db, user)


@app.post("/api/auth/login")
def login(credentials: Credentials, response: Response, db: Db):
    user = db.scalar(select(User).where(User.email == credentials.email.strip().lower()))
    password = user.password if user else None
    computed = password_hash(credentials.password, password.split(":")[0] if password else "a1"*16)
    if not password or not hmac.compare_digest(computed, password):
        raise HTTPException(401, "Email or password is incorrect.")
    return establish(response, db, user)


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Db):
    if token := request.cookies.get(COOKIE):
        if login := db.get(Login, hash_token(token)):
            db.delete(login)
            db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.patch("/api/settings")
def save_settings(settings: Settings, request: Request, db: Db):
    user = current(request, db)
    user.settings = settings.model_dump()
    db.commit()
    return account(user)


def project_for(db, request, key, edit=False, lock=False):
    project = db.get(Project, key, with_for_update=lock)
    user = current(request, db, required=False)
    owner = user and project and project.owner_id == user.id
    if not project or (not owner and (edit or not project.example_key)):
        raise HTTPException(404, "Project not found.")
    return project


def revision_for(db, project, revision_id):
    revision = db.get(Revision, revision_id)
    if not revision or revision.project_id != project.id:
        raise HTTPException(404, "Revision not found.")
    return revision


def project_data(p):
    return {"id": p.id, "name": p.name, "description": p.description, "example": p.example_key,
            "updated_at": p.updated_at, "head_id": p.head_id}


def revision_summary(r):
    return {"id": r.id, "parent_id": r.parent_id, "created_at": r.created_at, "instruction": r.instruction,
            "provider": r.provider, "model": r.model, "usage": r.usage}


def full_revision(r):
    return {**revision_summary(r), "design": r.design, "manifest": r.manifest, "operations": r.operations}


@app.get("/api/catalog")
def list_catalog():
    return list(CATALOG.values())


@app.get("/api/projects")
def list_projects(request: Request, db: Db):
    user = current(request, db, False)
    # Library products are found through library search, not listed with the featured examples.
    filters = Project.example_key.is_not(None) & Project.example_key.not_like("lib:%")
    if user:
        filters = or_(filters, Project.owner_id == user.id)
    return [project_data(p) for p in db.scalars(select(Project).where(filters).order_by(Project.updated_at.desc()))]


def check_project_limit(db, user):
    from .plans import plan_for
    plan = plan_for(user)
    count = len(db.scalars(select(Project.id).where(Project.owner_id == user.id).limit(plan.projects + 1)).all())
    if count >= plan.projects:
        if not user.email:
            raise HTTPException(402, detail={"code": "guest_project_limit", "message": (
                "Without an account you can build one project. Create a free account to start more."),
                "options": ["create_account"]})
        raise HTTPException(409, f"Your {plan.name} plan allows {plan.projects} projects. Delete one or upgrade.")


@app.post("/api/projects", status_code=201)
def new_project(data: NewProject, request: Request, db: Db):
    user = current(request, db)
    check_project_limit(db, user)
    p = Project(id=uid(), owner_id=user.id, name=data.name, description=data.description)
    db.add(p)
    db.commit()
    return project_data(p)


@app.get("/api/projects/{key}")
def get_project(key: str, request: Request, db: Db):
    p = project_for(db, request, key)
    revisions = db.scalars(select(Revision).where(Revision.project_id == key)
                           .order_by(Revision.created_at.desc()).limit(120)).all()
    messages = db.scalars(select(Message).where(Message.project_id == key)
                          .order_by(Message.created_at.desc()).limit(100)).all()
    active = db.scalar(select(Job).where(Job.project_id == key, Job.status.in_(ACTIVE))
                       .order_by(Job.created_at.desc()).limit(1))
    head = db.get(Revision, p.head_id) if p.head_id else None
    latest = db.scalar(select(Job).where(Job.project_id == key).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))
    return {**project_data(p), "revision": full_revision(head) if head else None,
            "history": [revision_summary(r) for r in revisions],
            "messages": [{"id": m.id, "role": m.role, "content": m.content} for m in reversed(messages)],
            "active_job": job_data(active) if active else None, "latest_job": job_data(latest) if latest else None}


@app.get("/api/projects/{key}/requirements")
def read_requirements(key: str, request: Request, db: Db):
    return requirements(db, project_for(db, request, key).id)


@app.post("/api/projects/{key}/requirements", status_code=201)
def confirm_requirement(key: str, data: RequirementInput, request: Request, db: Db):
    p = project_for(db, request, key, True, True)
    if db.scalar(select(Job.id).where(Job.project_id == p.id, Job.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "Wait for the engineering task before changing confirmed requirements.")
    try:
        item = add_requirement(db, p, data)
        db.commit()
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except IntegrityError as error:
        raise HTTPException(409, "This requirement was already superseded.") from error
    return requirement_record(item)


@app.get("/api/engineering/manufacturers")
def manufacturing_profiles():
    return profiles()


@app.get("/api/engineering/knowledge")
def engineering_knowledge(query: str = Query(min_length=1, max_length=400)):
    return search(query)


@app.patch("/api/projects/{key}")
def rename_project(key: str, data: NewProject, request: Request, db: Db):
    p = project_for(db, request, key, True)
    p.name, p.description, p.updated_at = data.name, data.description, now()
    db.commit()
    return project_data(p)


def project_files(db, project):
    """Every on-disk folder that belongs to a project: revisions (with production documents), drafts, cache, uploads."""
    artifacts = db.scalars(select(Revision.artifact_id).where(Revision.project_id == project.id)).all()
    folders = [revision_dir(a) for a in artifacts if a] + [draft_dir(a) for a in artifacts if a]
    return folders + [cache_dir() / project.id, project_uploads(project.id)]


def remove_files(folders):
    for folder in folders:
        shutil.rmtree(folder, ignore_errors=True)


@app.delete("/api/projects/{key}")
def remove_project(key: str, request: Request, db: Db):
    p = project_for(db, request, key, True, True)
    folders = project_files(db, p)
    db.delete(p)
    db.commit()
    remove_files(folders)
    return {"ok": True}


@app.post("/api/projects/{key}/duplicate", status_code=201)
def duplicate(key: str, request: Request, db: Db):
    user = current(request, db)
    p = project_for(db, request, key)
    check_project_limit(db, user)
    copy = Project(id=uid(), owner_id=user.id, name=f"{p.name[:92]} copy", description=p.description)
    db.add(copy)
    if p.head_id:
        r = revision_for(db, p, p.head_id)
        target = uid()
        revision = Revision(id=uid(), project_id=copy.id, artifact_id=target,
                            instruction=f"Copied from {p.name}.", design=r.design,
                            manifest={**r.manifest, "hand_edits": sorted(map(list, hand_edits(db, r.id)))},
                            operations=[], provider="manual")
        db.flush()
        try:
            revision_dir(target).mkdir(parents=True)
            for fmt in r.manifest["exports"]:
                shutil.copyfile(revision_dir(r.artifact_id) / f"assembly.{fmt}", revision_dir(target) / f"assembly.{fmt}")
            if (revision_dir(r.artifact_id) / "prototype.zip").is_file():
                shutil.copyfile(revision_dir(r.artifact_id) / "prototype.zip", revision_dir(target) / "prototype.zip")
            for part in r.manifest["components"]:
                src, dest = (cache_dir() / project_id / part["artifact_key"] for project_id in (p.id, copy.id))
                shutil.copytree(src, dest, dirs_exist_ok=True)
            for part in r.design["graph"]["components"]:
                if filename := part.get("source"):
                    project_uploads(copy.id).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(project_uploads(p.id) / filename, project_uploads(copy.id) / filename)
            db.add(revision)
            copy.head_id = revision.id
            db.commit()
        except (OSError, IntegrityError) as error:
            db.rollback()
            shutil.rmtree(revision_dir(target), ignore_errors=True)
            shutil.rmtree(cache_dir() / copy.id, ignore_errors=True)
            shutil.rmtree(project_uploads(copy.id), ignore_errors=True)
            raise HTTPException(409, "The source project could not be copied. Try again.") from error
    else:
        db.commit()
    return project_data(copy)


def enqueue(db, p, job_request, upload=None, resumed=None, token_limit=None):
    if job_request.base_revision is not None and job_request.base_revision != p.head_id:
        raise HTTPException(409, "This revision changed. Refresh and retry.")
    active = db.scalar(select(Job.id).where(Job.project_id == p.id, Job.status.in_(ACTIVE)).limit(1))
    if active:
        raise HTTPException(409, "This project already has an active operation.")
    job = Job(id=uid(), project_id=p.id, payload={"head": p.head_id,
              "request": job_request.model_dump(mode="json"), "upload": upload},
              events=[], status="queued", stage="Waiting for worker")
    if token_limit is not None:
        job.payload["token_limit"] = token_limit
    if resumed:
        job.payload["message_id"] = resumed.get("message_id")
        # Tokens already charged before the pause carry over so the resumed job is not charged twice.
        job.payload["billed"] = resumed.get("billed")
        job.payload["token_limit"] = resumed.get("token_limit")
        job.payload["checkpoint"] = {key: value for key, value in resumed.get("checkpoint", {}).items()
                                     if key not in {"report", "approval", "approved_digest", "draft_token"}}
    event_for(job, "Waiting for worker")
    db.add(job)
    if job_request.prompt and not resumed:
        message_id = uid()
        content = "Finish my product to a minimum working state." if job_request.finish else job_request.prompt.strip()
        db.add(Message(id=message_id, project_id=p.id, role="user", content=content))
        job.payload["message_id"] = message_id
    db.commit()
    return job_data(job)


@app.get("/api/library/search")
def library_search(request: Request, db: Db, q: Annotated[str, Query(max_length=500)] = "",
                   limit: Annotated[int, Query(ge=1, le=20)] = 8, verified: bool = False):
    """Hybrid BM25 and vector search over published designs the caller may open."""
    from .library import search as library_lookup
    user = current(request, db, False)
    hits = library_lookup(db, q, user.id if user else None, limit=limit, verified_only=verified)
    return [{key: value for key, value in hit.items() if key != "document"} | {
        "hardware": hit["document"].get("hardware"), "materials": hit["document"].get("materials"),
        "device": hit["document"].get("device"), "verification": hit["document"].get("verification"),
        "source": hit["document"].get("source"),
        "printed_material_g": hit["document"].get("manufacturing", {}).get("printed_material_g"),
        "blueprint": (hit["document"].get("blueprint") or {}).get("key")} for hit in hits]


@app.get("/api/library/documents/{revision_id}")
def library_document(revision_id: str, request: Request, db: Db):
    """The clean JSON document of an accessible library revision."""
    from .db import DesignDocument
    from .library import accessible
    user = current(request, db, False)
    row = db.scalar(select(DesignDocument).where(DesignDocument.revision_id == revision_id,
                                                 accessible(user.id if user else None)))
    if not row:
        raise HTTPException(404, "Library design not found.")
    return row.document


@app.get("/api/library/compare")
def library_compare(request: Request, db: Db, a: Annotated[str, Query(max_length=64)],
                    b: Annotated[str, Query(max_length=64)]):
    """Two accessible library designs side by side: size, parts, materials, cost, checks and evidence."""
    from .db import DesignDocument
    from .library import accessible
    user = current(request, db, False)
    rows = {row.revision_id: row for row in db.scalars(select(DesignDocument).where(
        DesignDocument.revision_id.in_([a, b]), accessible(user.id if user else None)))}
    if a == b or a not in rows or b not in rows:
        raise HTTPException(404, "Choose two different library designs.")

    def facts(row):
        document, revision = row.document, db.get(Revision, row.revision_id)
        bounds = [entry.get("world_bounds") for entry in (revision.manifest or {}).get("components", [])
                  if entry.get("world_bounds")]
        size = ([round(max(b[1][i] for b in bounds) - min(b[0][i] for b in bounds), 1) for i in range(3)]
                if bounds else None)
        tests = document.get("evidence", {}).get("tests", [])
        return {"revision_id": row.revision_id, "project_id": row.project_id, "title": row.title,
                "family": document.get("family"), "verified": row.verified, "size_mm": size,
                "parts": len(document.get("components", [])),
                "printed_parts": sum(1 for part in document.get("components", []) if part.get("shape") != "hardware"),
                "materials": document.get("materials"), "hardware": document.get("hardware"),
                "modules": document.get("modules", []), "parameters": document.get("parameters"),
                "printed_material_g": document.get("manufacturing", {}).get("printed_material_g"),
                "estimated_material_cost_usd": document.get("manufacturing", {}).get("estimated_material_cost_usd"),
                "tests_passed": sum(1 for test in tests if test.get("status") == "PASS"), "tests": len(tests),
                "collisions": document.get("evidence", {}).get("collisions"),
                "physical_tests_required": document.get("physical_tests_required", []),
                "environment": document.get("environment"), "source": document.get("source")}

    left, right = facts(rows[a]), facts(rows[b])
    keys = ("size_mm", "parts", "materials", "printed_material_g", "estimated_material_cost_usd", "tests_passed",
            "collisions", "modules")
    return {"a": left, "b": right, "differences": [key for key in keys if left.get(key) != right.get(key)]}


@app.get("/api/modules")
def module_search(q: Annotated[str, Query(max_length=300)] = "", kind: Annotated[str | None, Query(max_length=40)] = None,
                  limit: Annotated[int, Query(ge=1, le=50)] = 12):
    """Search the verified engineering module catalog. Public data: generic, parametric features."""
    from .modules import search
    return search(q, limit=limit, kind=kind)


@app.get("/api/modules/{module_id}")
def module_detail(module_id: str):
    from .modules import catalog, summary
    entry = catalog().get(module_id)
    if not entry:
        raise HTTPException(404, "Module not found.")
    return summary(entry) | {"values": entry["values"], "keywords": entry["keywords"]}


@app.post("/api/library/reindex")
def library_reindex(request: Request, db: Db):
    """Index the caller's project heads that are missing from the library or embedded with another model."""
    from .db import DesignDocument
    from .library import embedding_model, index_revision
    user = current(request, db)
    # Heads already embedded with the current model are kept. Missing or stale documents are rebuilt.
    indexed = set(db.scalars(select(DesignDocument.revision_id).where(
        DesignDocument.owner_id == user.id, DesignDocument.embedding_model == embedding_model())))
    count = 0
    for project in db.scalars(select(Project).where(Project.owner_id == user.id, Project.head_id.is_not(None)).limit(50)):
        if project.head_id not in indexed and (revision := db.get(Revision, project.head_id)):
            index_revision(db, revision, project)
            count += 1
    db.commit()
    return {"indexed": count}


@app.post("/api/projects/{key}/jobs", status_code=202)
def queue_job(key: str, payload: JobRequest, request: Request, db: Db):
    if payload.profile_id and not any(profile["id"] == payload.profile_id for profile in profiles()):
        raise HTTPException(422, "Choose a reviewed manufacturing profile.")
    p = project_for(db, request, key, True, True)
    if payload.verify and not p.head_id:
        raise HTTPException(409, "Build a revision before running verification.")
    if payload.finish and not p.head_id:
        raise HTTPException(409, "Build a design before finishing it.")
    limit = token_gate(db, p, payload)
    if payload.context_parts:
        revision = db.get(Revision, p.head_id) if p.head_id else None
        parts = ProductSpec.model_validate(revision.design).graph.components if revision else []
        if set(payload.context_parts) - {part.id for part in parts}:
            raise HTTPException(422, "One or more attached parts are absent from the current revision.")
    return enqueue(db, p, payload, token_limit=limit)


def uses_ai(payload):
    return bool(payload.prompt.strip() and payload.mode == "provider" and not payload.operations and not payload.verify)


def token_gate(db, p, payload):
    """Refuse AI work the plan no longer covers. Returns the job's token limit, or None for jobs without AI."""
    from .plans import budget, exhausted_options
    if not uses_ai(payload):
        return None
    user = db.get(User, p.owner_id)
    state = budget(db, user)
    if state["phase"] == "build" and not payload.finish:
        return state["build_left"]
    if state["phase"] in {"build", "finish"} and payload.finish:
        return state["build_left"] + state["finish_left"]
    message = ("You have used this plan's AI design budget." if state["phase"] == "exhausted" else
               "You have used this plan's AI build budget. The remaining reserve can finish your current product.")
    raise HTTPException(402, detail={"code": "budget_exhausted", "message": message,
                                     "options": exhausted_options(state, user), "budget": state})


@app.post("/api/projects/{key}/import", status_code=202)
async def import_file(key: str, request: Request, db: Db, filename: str = Query(max_length=110)):
    project_for(db, request, key, True)
    db.rollback()
    extension = Path(filename).suffix.lower().lstrip(".")
    extension = "step" if extension == "stp" else extension
    if extension not in {"step", "stl", "obj"}:
        raise HTTPException(415, "Import a STEP, STL, or OBJ file.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD:
            raise HTTPException(413, "CAD imports must be under 8 MiB.")
        data.extend(chunk)
    if not data or (extension == "step" and not data.lstrip().startswith(b"ISO-10303-21;")):
        raise HTTPException(422, "The file header does not match the selected CAD format.")
    if extension == "obj" and re.search(rb"(?mi)^\s*(?:mtllib|call|csh)\s", data):
        raise HTTPException(422, "OBJ files with external references are unsupported. Export a standalone OBJ or STL.")
    if extension == "stl" and not data[:5].lower() == b"solid":
        if len(data) < 84 or len(data) != 84 + 50 * int.from_bytes(data[80:84], "little"):
            raise HTTPException(422, "The binary STL triangle count does not match the file size.")
    p = project_for(db, request, key, True, True)
    source = hashlib.sha256(data).hexdigest() + "." + extension
    location = project_uploads(p.id)
    location.mkdir(parents=True, exist_ok=True)
    if not (location / source).exists():
        temporary = location / f"{uid()}.tmp"
        temporary.write_bytes(data)
        temporary.replace(location / source)
    part = Component(id=f"import-{uid()[:10]}", name=Path(filename).stem.strip()[:100] or "Imported CAD",
                     shape="import", source=source)
    return enqueue(db, p, JobRequest(operations=[Operation(tool="create_component", component=part)]), upload=source)


def job_data(job):
    state = job.payload.get("checkpoint", {})
    token = state.get("draft_token")
    draft = draft_index(token) if token and job.status in {"running", "completed"} else None
    return {"id": job.id, "status": job.status, "stage": job.stage,
            "error": job.error, "revision_id": job.revision_id, "events": job.events,
            "report": state.get("report"), "usage": state.get("usage", {}), "tools": state.get("tool_records", []),
            "provider": state.get("provider"), "model": state.get("model"),
            "plan_summary": state.get("plan", {}).get("summary"),
            "draft": {**draft, "token": token} if draft and draft["frames"] else None,
            "approval": state.get("approval") if job.status == "awaiting_approval" else None}


def get_owned_job(db, request, key, lock=False):
    job = db.get(Job, key, with_for_update=lock)
    if not job:
        raise HTTPException(404, "Job not found.")
    project_for(db, request, job.project_id, True)
    return job


@app.get("/api/jobs/{key}")
def get_job(key: str, request: Request, db: Db):
    return job_data(get_owned_job(db, request, key))


@app.get("/api/projects/{key}/drafts/{job_id}/{token}/{frame}.glb")
def draft_mesh(key: str, job_id: str, token: str, frame: int, request: Request, db: Db):
    project = project_for(db, request, key, True)
    job = db.get(Job, job_id)
    if (not job or job.project_id != project.id or job.status not in {"running", "completed"}
            or token != job.payload.get("checkpoint", {}).get("draft_token")):
        raise HTTPException(404, "Draft preview is unavailable.")
    base_id = job.payload.get("head")
    if base_id:
        revision_for(db, project, base_id)
    if job.status == "completed":
        revision = revision_for(db, project, job.revision_id)
        if revision.parent_id != base_id or revision.id != project.head_id:
            raise HTTPException(404, "Draft preview is unavailable.")
    elif project.head_id != base_id:
        raise HTTPException(404, "Draft preview is unavailable.")
    index = draft_index(token)
    if not index or not 1 <= frame <= len(index["frames"]) or index["frames"][frame-1]["removed"]:
        raise HTTPException(404, "Draft preview is unavailable.")
    try:
        contents = (draft_dir(token) / f"{frame}.glb").read_bytes()
    except FileNotFoundError as error:
        raise HTTPException(404, "Draft preview expired.") from error
    return Response(contents, media_type=FORMATS["glb"], headers={"Cache-Control": "private, no-store"})


class ApprovalResponse(Model):
    proposal_id: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    approve: bool


@app.post("/api/jobs/{key}/approval")
def respond_to_approval(key: str, data: ApprovalResponse, request: Request, db: Db):
    job = get_owned_job(db, request, key, True)
    project = project_for(db, request, job.project_id, True, True)
    state = job.payload.get("checkpoint", {})
    proposal = state.get("approval", {})
    if job.status != "awaiting_approval" or data.proposal_id != proposal.get("id"):
        raise HTTPException(409, "This proposal is no longer awaiting approval.")
    if data.approve:
        if job.payload.get("head") != project.head_id:
            raise HTTPException(409, "The project revision has changed. Discard this proposal and submit a new request.")
        job.payload = {**job.payload, "checkpoint": {**state, "approved_digest": data.proposal_id}}
        event_for(job, "AI changes approved", "queued")
    else:
        job.payload = {**job.payload, "checkpoint": {k: v for k, v in state.items() if k not in {"approval", "approved_digest"}}}
        db.add(Message(project_id=project.id, role="assistant", content="Proposal declined."))
        event_for(job, "AI proposal declined", "cancelled")
    db.commit()
    return job_data(job)


@app.post("/api/jobs/{key}/resume", status_code=202)
def resume_job(key: str, request: Request, db: Db):
    job = get_owned_job(db, request, key)
    project = project_for(db, request, job.project_id, True, True)
    if job.status not in {"failed", "cancelled"} or job.stage == "AI proposal declined" or job.payload.get("head") != project.head_id:
        raise HTTPException(409, "Resume requires a failed or cancelled task on the current revision.")
    return enqueue(db, project, JobRequest.model_validate(job.payload["request"]),
                   upload=job.payload.get("upload"), resumed=job.payload)


@app.post("/api/jobs/{key}/cancel")
def cancel_job(key: str, request: Request, db: Db):
    job = get_owned_job(db, request, key, True)
    if job.status not in TERMINAL:
        event_for(job, "Cancelled", "cancelled")
        db.commit()
    return job_data(job)


@app.get("/api/jobs/{key}/events")
def stream_job(key: str, request: Request, db: Db):
    get_owned_job(db, request, key)

    async def events():
        previous = None
        for tick in range(800):
            if await request.is_disconnected():
                break
            with Session() as connection:
                job = connection.get(Job, key)
                if not job:
                    break
                state = job_data(job)
            if state != previous:
                yield f"data: {json.dumps(state)}\n\n"
                previous = state
            elif tick % 24 == 0:
                yield ": keepalive\n\n"
            if state["status"] in TERMINAL or state["status"] == "awaiting_approval":
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.get("/api/projects/{key}/revisions/{revision}")
def get_revision(key: str, revision: str, request: Request, db: Db):
    return full_revision(revision_for(db, project_for(db, request, key), revision))


@app.post("/api/projects/{key}/revisions/{revision}/restore")
def restore(key: str, revision: str, request: Request, db: Db):
    p = project_for(db, request, key, True, True)
    if db.scalar(select(Job.id).where(Job.project_id == p.id, Job.status.in_(ACTIVE)).limit(1)):
        raise HTTPException(409, "Resolve the active operation before restoring a revision.")
    r = revision_for(db, p, revision)
    p.head_id, p.updated_at = r.id, now()
    db.commit()
    return full_revision(r)


@app.get("/api/projects/{key}/compare")
def compare(key: str, a: str, b: str, request: Request, db: Db):
    p = project_for(db, request, key)
    old, new = revision_for(db, p, a), revision_for(db, p, b)

    def changes(items_a, items_b, field):
        left, right = [{item[field]: item for item in items} for items in (items_a, items_b)]
        return [{"key": key, "before": left.get(key), "after": right.get(key)}
                for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)]

    return {"parameters": changes(old.design["parameters"], new.design["parameters"], "key"),
            "components": changes(old.design["graph"]["components"], new.design["graph"]["components"], "id")}


def asset_for(project, revision, component, fmt):
    if fmt not in FORMATS:
        raise HTTPException(415, "This format is unsupported.")
    if component == "assembly":
        path = revision_dir(revision.artifact_id) / f"assembly.{fmt}"
    else:
        part = next((item for item in revision.manifest["components"] if item["id"] == component), None)
        if fmt == "visual":
            # The display-only model of a catalog part (craftors/visuals.py); never a CAD export.
            if not part or not part.get("visual"):
                raise HTTPException(404, "This component has no display model.")
            path = cache_dir() / project.id / part["artifact_key"] / "visual.glb"
        else:
            if not part or fmt not in part["formats"]:
                raise HTTPException(404, "This component does not have that export format.")
            path = cache_dir() / project.id / part["artifact_key"] / f"model.{fmt}"
    if not path.is_file():
        raise HTTPException(404, "This export is unavailable for the selected revision.")
    return path


@app.get("/api/projects/{key}/revisions/{revision}/assets/{component}/{fmt}")
def asset(key: str, revision: str, component: str, fmt: str, request: Request, db: Db, download: bool = False):
    p = project_for(db, request, key)
    r = revision_for(db, p, revision)
    path = asset_for(p, r, component, fmt)
    return FileResponse(path, media_type=FORMATS[fmt], filename=f"{component}.{fmt}" if download else None,
                        headers={"Cache-Control": "public, max-age=3600, immutable" if p.example_key else "private, no-store"})


@app.get("/api/projects/{key}/revisions/{revision}/prototype")
def download_prototype(key: str, revision: str, request: Request, db: Db):
    p = project_for(db, request, key)
    r = revision_for(db, p, revision)
    path = revision_dir(r.artifact_id) / "prototype.zip"
    if not path.is_file():
        raise HTTPException(404, "Generate a new engineering revision to create a prototype package.")
    return FileResponse(path, media_type="application/zip", filename="craftors-prototype.zip")


PCB_FILES = {"board.svg": "image/svg+xml", "schematic.svg": "image/svg+xml", "fabrication.zip": "application/zip",
             "carrier.kicad_sch": "application/octet-stream", "carrier.kicad_pcb": "application/octet-stream",
             "carrier.kicad_pro": "application/octet-stream", "cables.csv": "text/csv", "assembly.csv": "text/csv"}


@app.get("/api/projects/{key}/revisions/{revision}/pcb/{name}")
def pcb_file(key: str, revision: str, name: str, request: Request, db: Db):
    """One file of the revision's carrier board. Only the listed names are served."""
    r = revision_for(db, project_for(db, request, key), revision)
    path = revision_dir(r.artifact_id) / "electronics" / "pcb" / name
    if name not in PCB_FILES or not path.is_file():
        raise HTTPException(404, "This revision has no such board file.")
    headers = {"Cache-Control": "private, no-store"}
    if name.endswith(".svg"):
        headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
        return FileResponse(path, media_type=PCB_FILES[name], headers=headers)
    return FileResponse(path, media_type=PCB_FILES[name], filename=name, headers=headers)


@app.get("/api/projects/{key}/revisions/{revision}/documentation/{fmt}")
def documentation(key: str, revision: str, fmt: str, request: Request, db: Db):
    r = revision_for(db, project_for(db, request, key), revision)
    if fmt == "json":
        return JSONResponse({"design": r.design, "manifest": r.manifest, "operations": r.operations},
                            headers={"Content-Disposition": 'attachment; filename="design.json"'})
    if fmt != "csv":
        raise HTTPException(415, "Choose a JSON specification or CSV bill of materials.")
    buffer = StringIO()
    fields = ["part", "material", "quantity", "catalog_id", "provenance", "manufacturer", "mpn", "supplier"]
    writer = csv.DictWriter(buffer, fields, extrasaction="ignore")
    writer.writeheader()
    for row in r.manifest["bom"]:
        writer.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                         for k, v in row.items()})
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="bill-of-materials.csv"'})


@app.post("/api/projects/{key}/revisions/{revision}/print/{component}")
async def prepare_print(key: str, revision: str, component: str, settings: PrintSettings,
                        request: Request, db: Db, download: str | None = None):
    p = project_for(db, request, key)
    r = revision_for(db, p, revision)
    part = next((part for part in r.design["graph"]["components"] if part["id"] == component), None)
    if not part or not part["printable"]:
        raise HTTPException(422, "Choose a printable component.")
    if download not in {None, "stl", "3mf"}:
        raise HTTPException(415, "Print preparation exports STL and 3MF.")
    source = asset_for(p, r, component, "stl")
    db.close()
    directory = TemporaryDirectory(dir=ROOT)
    target = Path(directory.name)
    dest = target / f"{component}.{download}" if download else None
    try:
        async with print_slots:
            result = await bounded(geometry({"action": "print", "source": str(source),
                                             "settings": settings.model_dump(mode="json"),
                                             "destination": str(dest) if dest else None, "format": download}, target), 25)
        if dest:
            return FileResponse(dest, media_type=FORMATS[download], filename=dest.name,
                                background=BackgroundTask(directory.cleanup))
        directory.cleanup()
        return result
    except (ValueError, OSError) as error:
        directory.cleanup()
        raise HTTPException(422, str(error)) from error



# Production releases ----------------------------------------------------------------------------------------------
# Documents are generated in the timed CAD worker from one immutable revision. A release moves from draft to
# released only through the gate below, and supplier packages unlock only after that supplier's NDA is signed.

from .db import ProductionRelease  # noqa: E402
from .schema import NDASignature, PhysicalResults, ProductionInputs, ReleaseApproval  # noqa: E402

GATE_PENDING = {"P6", "X4", "N4"}  # Completed by approval, physical results and signatures.


def release_dir(revision, release_id):
    return revision_dir(revision.artifact_id) / "production" / release_id


def document_dir(db, release):
    revision = db.get(Revision, release.revision_id)
    return release_dir(revision, release.id) / release.tests.get("generation", "")


def release_for(db, request, release_id):
    release = db.get(ProductionRelease, release_id)
    if not release:
        raise HTTPException(404, "Production release not found.")
    project = project_for(db, request, release.project_id, edit=True)
    revision_for(db, project, release.revision_id)
    return release


def signed_ndas(release):
    hashes = {row["supplier"]: row["sha256"] for row in release.documents
              if row["kind"] == "nda" and row["path"].endswith(".pdf")}
    return [row for row in release.signatures if row.get("customer_signed_by") and
            row.get("nda_sha256") == hashes.get(row["supplier_id"]) and row.get("nda_sha256")]


def release_data(release):
    tests = release.tests.get("tests", []) if isinstance(release.tests, dict) else []
    signatures = signed_ndas(release)
    if len(signatures) == len(release.inputs["suppliers"]):
        nda_status, nda_message = "PASS", "Both signatures are recorded for every supplier NDA."
    else:
        nda_status, nda_message = "PENDING", "Record both parties’ signatures to unlock each supplier package."
    tests = [{**row, "status": nda_status, "message": nda_message}
             if row["id"] == "N4" else row for row in tests]
    counts = {status: sum(row["status"] == status for row in tests)
              for status in ("PASS", "FAIL", "PENDING", "NOT_APPLICABLE")}
    return {"id": release.id, "project_id": release.project_id, "revision_id": release.revision_id,
            "status": release.status, "created_at": release.created_at.isoformat(), "inputs": release.inputs,
            "documents": release.documents, "tests": tests, "counts": counts,
            "physical_required": release.tests.get("physical_required", []) if isinstance(release.tests, dict) else [],
            "physical": release.physical, "approval": release.approval, "signatures": signatures,
            "confidence": live_confidence(release, tests)}


def live_confidence(release, tests):
    """Confidence recomputed with the current NDA signatures, which change without regenerating documents."""
    from .confidence import assess
    stored = release.tests.get("confidence") if isinstance(release.tests, dict) else None
    if not stored:
        return None
    with Session() as db:
        revision = db.get(Revision, release.revision_id)
        if not revision:
            return stored
        return assess(revision.design, revision.manifest, tests, release.tests.get("physical_required", []),
                      {row["id"]: row for row in release.physical or []},
                      release.approval, release.inputs.get("purpose", "production"), release.status == "released")


async def generate_release(db, release, released=False, approval=None, physical=None):
    project = db.get(Project, release.project_id)
    revision = db.get(Revision, release.revision_id)
    generation = uid() if release.documents else ""
    request_body = {"action": "production", "spec": revision.design, "manifest": revision.manifest,
                    "inputs": release.inputs, "revision_id": revision.id, "release_id": release.id,
                    "released": released, "approval": approval, "physical": physical,
                    "head_id": project.head_id,
                    "output": str(release_dir(revision, release.id) / generation), "cache": str(cache_dir() / project.id),
                    "revision_dir": str(revision_dir(revision.artifact_id)), "today": now().date().isoformat()}
    work = TemporaryDirectory(ignore_cleanup_errors=True)
    try:
        async with print_slots:
            result = await bounded(geometry(request_body, Path(work.name)), 240)
    finally:
        work.cleanup()
    return {"documents": result["documents"], "tests": {
        "tests": result["tests"], "physical_required": result["physical_required"], "generation": generation,
        "confidence": result.get("confidence")}}


@app.post("/api/projects/{key}/revisions/{revision}/production", status_code=201)
async def create_release(key: str, revision: str, inputs: ProductionInputs, request: Request, db: Db):
    project = project_for(db, request, key, edit=True)
    target = revision_for(db, project, revision)
    if not target.manifest.get("components"):
        raise HTTPException(409, "Build CAD for this revision before generating production documents.")
    release = ProductionRelease(id=uid(), project_id=project.id, revision_id=target.id, status="draft",
                                inputs=inputs.model_dump(mode="json"), documents=[], tests={}, physical=[],
                                signatures=[])
    try:
        artifacts = await generate_release(db, release)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    release.documents, release.tests = artifacts["documents"], artifacts["tests"]
    # Serialize only the publication transaction; the timed CAD subprocess runs outside the write lock.
    db.refresh(project, with_for_update=True)
    if project.head_id != target.id and inputs.purpose == "first_article":
        raise HTTPException(409, "The design changed. Generate a first-article package from the current revision.")
    purpose = func.coalesce(ProductionRelease.inputs["purpose"].as_string(), "production")
    db.execute(update(ProductionRelease).where(ProductionRelease.project_id == project.id, purpose == inputs.purpose,
                                                ProductionRelease.status != "superseded")
               .values(status="superseded", updated_at=now()))
    db.add(release)
    db.commit()
    return release_data(release)


@app.get("/api/projects/{key}/production")
def list_releases(key: str, request: Request, db: Db):
    project = project_for(db, request, key, edit=True)
    rows = db.scalars(select(ProductionRelease).where(ProductionRelease.project_id == project.id)
                      .order_by(ProductionRelease.created_at.desc()).limit(20))
    return [release_data(row) for row in rows]


@app.get("/api/production/{release_id}")
def get_release(release_id: str, request: Request, db: Db):
    return release_data(release_for(db, request, release_id))


@app.get("/api/production/{release_id}/files/{path:path}")
def release_file(release_id: str, path: str, request: Request, db: Db):
    release = release_for(db, request, release_id)
    entry = next((row for row in release.documents if row["path"] == path), None)
    if not entry:
        raise HTTPException(404, "Document not found.")
    file = document_dir(db, release) / path
    verified_document(file, entry["sha256"])
    media = {"pdf": "application/pdf", "json": "application/json", "csv": "text/csv", "md": "text/markdown",
             "dxf": "image/vnd.dxf", **FORMATS}.get(path.rsplit(".", 1)[-1], "application/octet-stream")
    return FileResponse(file, media_type=media, filename=Path(path).name, headers={"Cache-Control": "private, no-store"})


def editable_release(db, request, release_id):
    release = release_for(db, request, release_id)
    if release.status == "superseded":
        raise HTTPException(409, "This release is superseded. Generate documents for the current revision.")
    return release


def first_article(release):
    return release.inputs.get("purpose") == "first_article"


def verified_document(file, digest):
    try:
        contents = file.read_bytes()
    except FileNotFoundError:
        raise HTTPException(409, f"Stored document is missing: {file.name}.") from None
    if hashlib.sha256(contents).hexdigest() != digest:
        raise HTTPException(409, f"Stored document failed checksum verification: {file.name}.")
    return contents


def handoff_gate(db, release):
    if first_article(release):
        project = db.get(Project, release.project_id)
        if release.status != "draft" or project.head_id != release.revision_id:
            raise HTTPException(409, "Generate a first-article package from the current revision before sharing.")
    elif release.status != "released":
        raise HTTPException(409, "Approve the release before sending documents to suppliers.")
    blocking = [row["id"] for row in release.tests.get("tests", []) if row["id"] != "N4" and
                row["status"] not in {"PASS", "NOT_APPLICABLE"}]
    if blocking:
        raise HTTPException(409, f"Resolve the failed or pending document checks before sharing: {', '.join(blocking)}.")


def save_release(db, release, **columns):
    saved = db.execute(update(ProductionRelease).where(ProductionRelease.id == release.id,
                                                      ProductionRelease.updated_at == release.updated_at,
                                                      ProductionRelease.status == release.status)
                       .values(**columns, updated_at=now()))
    if saved.rowcount != 1:
        raise HTTPException(409, "The package changed. Refresh it and try again.")
    db.commit()
    return release_data(release)


@app.post("/api/production/{release_id}/physical")
async def record_physical(release_id: str, data: PhysicalResults, request: Request, db: Db):
    release = editable_release(db, request, release_id)
    if first_article(release):
        raise HTTPException(409, "Record physical results on a production release.")
    if release.status == "released":
        raise HTTPException(409, "Released results are final. Generate a new release to change them.")
    required = {row["id"] for row in release.tests.get("physical_required", [])}
    unknown = [row.id for row in data.results if row.id not in required]
    if unknown:
        raise HTTPException(422, f"Unknown physical test IDs: {', '.join(unknown)}.")
    merged = {row["id"]: row for row in release.physical}
    merged.update({row.id: row.model_dump() for row in data.results})
    physical = list(merged.values())
    artifacts = await generate_release(db, release, physical=physical)
    return save_release(db, release, physical=physical, **artifacts)


@app.post("/api/production/{release_id}/signatures")
def record_signature(release_id: str, data: NDASignature, request: Request, db: Db):
    release = editable_release(db, request, release_id)
    if data.supplier_id not in {row["id"] for row in release.inputs["suppliers"]}:
        raise HTTPException(422, "Unknown supplier.")
    handoff_gate(db, release)
    agreement = next((row for row in release.documents if row["supplier"] == data.supplier_id and
                      row["kind"] == "nda" and row["path"].endswith(".pdf")), None)
    if not agreement or agreement["sha256"] != data.nda_sha256:
        raise HTTPException(409, "Use the current NDA PDF for this supplier before recording signatures.")
    verified_document(document_dir(db, release) / agreement["path"], data.nda_sha256)
    signatures = [row for row in release.signatures if row["supplier_id"] != data.supplier_id] + [data.model_dump()]
    return save_release(db, release, signatures=signatures)


@app.post("/api/production/{release_id}/release")
async def approve_release(release_id: str, data: ReleaseApproval, request: Request, db: Db):
    release = editable_release(db, request, release_id)
    if first_article(release):
        raise HTTPException(409, "Generate a production release to record approval.")
    if release.status == "released":
        return release_data(release)
    blocking = [row for row in release.tests.get("tests", [])
                if row["status"] == "FAIL" or (row["status"] == "PENDING" and row["id"] not in GATE_PENDING)]
    required = {row["id"] for row in release.tests.get("physical_required", [])}
    recorded = {row["id"] for row in release.physical if row["result"] == "PASS"}
    if blocking or required - recorded:
        raise HTTPException(409, {"message": "The release gate is not met.",
                                  "failing": [f"{row['id']}: {row['message']}" for row in blocking][:20],
                                  "physical_missing": sorted(required - recorded)[:40]})
    approval = {**data.model_dump(), "date": now().date().isoformat()}
    artifacts = await generate_release(db, release, released=True, approval=approval, physical=release.physical)
    failing = [row for row in artifacts["tests"]["tests"] if row["status"] == "FAIL" or
               (row["status"] == "PENDING" and row["id"] != "N4")]
    if failing:
        raise HTTPException(409, {"message": "Approval checks failed.",
                                  "failing": [f"{row['id']}: {row['message']}" for row in failing]})
    return save_release(db, release, status="released", approval=approval, **artifacts)


@app.get("/api/production/{release_id}/package/{supplier_id}")
def supplier_package(release_id: str, supplier_id: str, request: Request, db: Db):
    """Export the files covered by this supplier's signed agreement."""
    release = release_for(db, request, release_id)
    if supplier_id not in {row["id"] for row in release.inputs["suppliers"]}:
        raise HTTPException(404, "Supplier not found.")
    handoff_gate(db, release)
    signature = next((row for row in signed_ndas(release) if row["supplier_id"] == supplier_id), None)
    if not signature:
        raise HTTPException(409, "Record both NDA signatures before sharing technical data.")
    base = document_dir(db, release)
    index = {row["path"]: row for row in release.documents}
    nda = next(row for row in release.documents if row["kind"] == "nda" and row["supplier"] == supplier_id
               and row["path"].endswith(".json"))
    schedule = json.loads(verified_document(base / nda["path"], nda["sha256"]))["shared_documents"]
    checksums = {row["path"]: row["sha256"] for row in schedule}
    for path, digest in checksums.items():
        entry = index.get(path)
        if not entry or entry["sha256"] != digest or entry.get("supplier") not in {None, supplier_id}:
            raise HTTPException(409, "The NDA schedule does not match the supplier documents.")
    agreement = next(row for row in release.documents if row["supplier"] == supplier_id and
                     row["kind"] == "nda" and row["path"].endswith(".pdf"))
    checksums[agreement["path"]] = signature["nda_sha256"]
    work = TemporaryDirectory(ignore_cleanup_errors=True)
    purpose = "first-article" if first_article(release) else "production"
    target = Path(work.name) / f"{supplier_id}-{purpose}-{release.revision_id[:8]}.zip"
    from zipfile import ZIP_DEFLATED, ZipFile
    try:
        with ZipFile(target, "w", ZIP_DEFLATED) as archive:
            for path, digest in sorted(checksums.items()):
                archive.writestr(path, verified_document(base / path, digest))
            archive.writestr("checksums.json", json.dumps(checksums, indent=2, sort_keys=True))
    except Exception:
        work.cleanup()
        raise
    return FileResponse(target, media_type="application/zip", filename=target.name,
                        headers={"Cache-Control": "private, no-store"}, background=BackgroundTask(work.cleanup))


# Accounts, plans, billing and plan entitlements live in their own module.
from .accounts import router as accounts_router  # noqa: E402

app.include_router(accounts_router)
