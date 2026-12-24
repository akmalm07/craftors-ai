"""Database-backed worker with cancelable provider and CAD subprocess stages."""
import asyncio
import json
import logging
import os
import shutil
import sys
import time

from sqlalchemy import select, update
from pydantic import ValidationError

from . import pipeline
from .agent import checkpoint
from .approval import edit_summary
from .config import JOB_TIMEOUT, ROOT
from .db import Job, Message, Project, Revision, Session, User, now, uid
from .drafts import draft_dir, reap_drafts
from .schema import JobRequest, ProductSpec
from .memory import requirements
from .prototype import prototype_package
from .validation import requested_constraints, validate

LOG = logging.getLogger("craftors.worker")
TERMINAL = {"completed", "failed", "cancelled"}
ACTIVE = ("queued", "running", "awaiting_approval")


class Cancelled(Exception):
    pass


def describe_error(error):
    if isinstance(error, ValidationError):
        return " ".join(dict.fromkeys(entry["msg"].removeprefix("Value error, ")
                                      for entry in error.errors(include_url=False, include_input=False)))
    return str(error)


def cache_dir():
    return ROOT / "cache"


def project_uploads(project_id):
    return ROOT / "uploads" / project_id


def revision_dir(artifact_id):
    return ROOT / "revisions" / artifact_id


def event_for(job, stage, status=None, message=None):
    job.stage = stage
    if status:
        job.status = status
    job.updated_at = now()
    job.events = [*(job.events or []), {"stage": stage, "status": job.status,
                   "message": message, "at": job.updated_at.isoformat()}][-60:]


def progress(job_id, stage, status=None, message=None):
    with Session.begin() as db:
        job = db.get(Job, job_id, with_for_update=True)
        if not job or job.status == "cancelled":
            raise Cancelled
        event_for(job, stage, status, message)


def is_cancelled(job_id):
    with Session() as db:
        job = db.get(Job, job_id)
        return not job or job.status == "cancelled"


FIRMWARE_TIMEOUT = int(os.environ.get("CRAFTORS_TARGET_BUILD_TIMEOUT", "900")) + 60

async def bounded(coroutine, timeout, job_id=None, message="The operation timed out. Simplify the design and try again."):
    task = asyncio.create_task(coroutine)
    started = time.monotonic()
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=0.25)
            if task.done():
                break
            if job_id and is_cancelled(job_id):
                raise Cancelled
            if time.monotonic() - started > timeout:
                raise ValueError(message)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def geometry(request, directory):
    directory.mkdir(parents=True, exist_ok=True)
    request_path = directory / "input.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LD_LIBRARY_PATH", "LANG", "SYSTEMDRIVE", "USERPROFILE",
                            "PROGRAMFILES", "LOCALAPPDATA", "CRAFTORS_KICAD_CLI"}}
    env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "PYTHONUTF8": "1",
                "XDG_CONFIG_HOME": str(directory), "MPLCONFIGDIR": str(directory)})
    stdout_path = directory / "kernel.log"
    with stdout_path.open("wb") as output:
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "craftors.geometry", str(request_path),
                                                    env=env, stdout=output, stderr=output)
        try:
            result = await proc.wait()
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
    if result != 0:
        with stdout_path.open("rb") as output:
            output.seek(max(0, stdout_path.stat().st_size - 4096))
            lines = output.read().decode(errors="replace").splitlines()
        for line in reversed(lines):
            try:
                error = json.loads(line).get("error")
            except (ValueError, AttributeError):
                continue
            if error:
                raise ValueError(error)
        raise ValueError("The CAD worker could not compile this design. Check the dimensions and simplify the feature.")
    return json.loads((directory / "result.json").read_text(encoding="utf-8"))


async def compile_revision(spec, artifact_id, project_id, previous=None, job_id=None, preview=False):
    directory = revision_dir(artifact_id)
    return await bounded(geometry({
        "spec": spec.model_dump(mode="json"), "uploads": str(project_uploads(project_id)),
        "cache": str(cache_dir() / project_id), "previous": previous or {},
        "draft": str(draft_dir(artifact_id)) if preview else None,
    }, directory), JOB_TIMEOUT, job_id)


class Hooks:
    """Worker services the engineering graph uses. Compiled artifact directories are tracked for cleanup."""
    def __init__(self):
        self.artifacts = []

    progress = staticmethod(progress)
    bounded = staticmethod(bounded)
    describe = staticmethod(describe_error)
    request_approval = staticmethod(lambda *args: request_approval(*args))
    revision_dir = staticmethod(revision_dir)

    async def compile(self, spec, artifact_id, project_id, previous, job_id, preview):
        self.artifacts.append(artifact_id)
        return await compile_revision(spec, artifact_id, project_id, previous, job_id, preview)

    async def build(self, spec, artifact_id, job_id):
        directory = revision_dir(artifact_id)
        return await bounded(geometry({"action": "build", "spec": spec.model_dump(mode="json"),
                                       "output": str(directory)}, directory / ".build"),
                             # A synthesized product's ESP32 build compiles the Arduino core on a cold cache.
                             FIRMWARE_TIMEOUT if spec.engineering.system else 110, job_id)


def verification_note(report):
    summary = (report or {}).get("verification") or {}
    if not summary.get("tests"):
        return ""
    compiles = len(summary.get("iterations", []))
    applicable = summary["tests"] - summary.get("not_applicable", 0)
    if not applicable:
        return ""
    text = (f"Verification: {summary['passed']} of {applicable} applicable tests passed"
            f" ({summary['ai_generated']} AI-generated)")
    text += f" after {compiles} design iterations." if compiles > 1 else "."
    if summary["failed"]:
        text += f" {summary['failed']} test(s) still fail. Review the findings."
    elif summary.get("physical_tests_required"):
        text += " Physical prototype tests are still required before production."
    return text


def assembly_note(report):
    """Name parts that float or caps that do not sit on their opening, which per-part tests cannot catch."""
    rows = [row for row in (report or {}).get("findings", [])
            if row["status"] == "FAIL" and row["code"] in {"CAD_FLOATING_PART", "CAD_CAP_SEATED", "CAD_COIN_SLOT"}]
    if not rows:
        return ""
    return "Assembly problems: " + "; ".join(row["message"].rstrip(".") for row in rows[:6]) + "."


def claim():
    with Session.begin() as db:
        job_id = db.scalar(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(1))
        if not job_id:
            return None
        changed = db.execute(update(Job).where(Job.id == job_id, Job.status == "queued")
                             .values(status="running", stage="Preparing design", updated_at=now())).rowcount
        return job_id if changed else None


def index_published(revision_id):
    """Add a published revision to the design library. Indexing never affects the published revision."""
    from .library import index_revision
    try:
        with Session.begin() as db:
            revision = db.get(Revision, revision_id)
            if revision:
                index_revision(db, revision)
    except Exception:
        LOG.warning("Library indexing failed for revision %s", revision_id, exc_info=True)


def finish(job_id, project_id, base_id, revision, answer, completed_stage=None):
    with Session.begin() as db:
        job = db.get(Job, job_id, with_for_update=True)
        project = db.get(Project, project_id, with_for_update=True)
        if not job or not project or job.status == "cancelled":
            raise Cancelled
        if project.head_id != base_id:
            raise ValueError("The project changed since this job started. Reopen the current revision and retry.")
        if revision:
            db.add(revision)
            project.head_id = revision.id
            project.updated_at = now()
            job.revision_id = revision.id
        if answer:
            db.add(Message(project_id=project_id, role="assistant", content=answer))
        event_for(job, completed_stage or ("Revision published" if revision else "Response ready"), "completed", answer)


def request_approval(job_id, proposal, answer):
    with Session.begin() as db:
        job = db.get(Job, job_id, with_for_update=True)
        if not job or job.status != "running":
            raise Cancelled
        state = job.payload.get("checkpoint", {})
        job.payload = {**job.payload, "checkpoint": {**state, "approval": {**proposal, "summary": answer}}}
        event_for(job, "AI changes need approval", "awaiting_approval")


async def run_job(job_id):
    artifact_id = None
    artifacts = []
    try:
        with Session() as db:
            job = db.get(Job, job_id)
            project = db.get(Project, job.project_id)
            user = db.get(User, project.owner_id)
            base_id = job.payload.get("head")
            if project.head_id != base_id:
                raise ValueError("The project changed before the job started. Retry from its current revision.")
            base = db.get(Revision, base_id) if base_id else None
            req = JobRequest.model_validate(job.payload["request"])
            settings = user.settings if user else {}
            snapshot = base.design if base else ProductSpec(name=project.name).model_dump()
        spec = ProductSpec.model_validate(snapshot)
        if req.verify:
            if not base:
                raise ValueError("Build a revision before running verification.")
            with Session() as db:
                records = [r for r in requirements(db, project.id) if r["status"] != "superseded"]
            previous = base.manifest.get("engineering_report", {})
            progress(job_id, "FINAL_VALIDATION")
            report = validate(spec, base.manifest, records, previous.get("builds", {}), previous.get("sources", []))
            checkpoint(job_id, report={**report, "verified_revision_id": base_id})
            finish(job_id, project.id, base_id, None, None, completed_stage="Verification complete")
            return
        requested = requested_constraints(req.prompt)
        hooks = Hooks()
        try:
            state = await pipeline.run(job=job, req=req, spec=spec, snapshot=snapshot, base=base, settings=settings,
                                       requested=requested, hooks=hooks)
        finally:
            artifacts = hooks.artifacts
        if state["outcome"] == "approval":
            return
        name, model, usage, answer = state["name"], state["model"], state["usage"], state.get("answer")
        if state["outcome"] == "respond":
            finish(job_id, project.id, base_id, None, answer)
            return
        artifact_id = state.get("artifact_id")
        if not artifact_id:
            raise ValueError("No design compiled successfully. Describe the part differently or start from a template.")
        result, manifest, report, ops = state["result"], state["manifest"], state["report"], state["ops"]
        directory = revision_dir(artifact_id)
        manifest["engineering_report"] = report
        if any(row["requires_user_approval"] and row["category"] == "requirements" for row in report["findings"]):
            raise ValueError("The draft conflicts with a confirmed requirement. Review the findings and revise the design or explicitly supersede the requirement.")
        if not manifest.get("exports") and not any((directory / path).is_file() for path in (
            "firmware/src/main.c", "software/logger.py",
        )):
            finish(job_id, project.id, base_id, None, f"No prototype artifacts were generated. {answer or 'Review the engineering findings.'}")
            return
        await bounded(asyncio.to_thread(prototype_package, result, manifest, directory, cache_dir() / project.id),
                      JOB_TIMEOUT, job_id)
        instruction = req.prompt or edit_summary(spec, result, [op.model_dump(mode="json") for op in ops]) or \
            "Change manufacturing profile"
        revision = Revision(id=uid(), project_id=project.id, parent_id=base_id, artifact_id=artifact_id,
                            instruction=instruction, design=result.model_dump(mode="json"), manifest=manifest,
                            provider=name, model=model, usage=usage, operations=[op.model_dump(mode="json") for op in ops])
        # The design answer leads; the verified status and the save confirmation follow it.
        from .coverage import coverage_note
        gaps = coverage_note(report)
        assembly = assembly_note(report)
        if gaps or assembly:
            confirmation = "Saved as a partial draft. It does not yet do everything you asked."
        else:
            confirmation = "Revision saved." if manifest.get("exports") else "Engineering revision saved."
        summary = verification_note(report)
        if result.engineering.system:
            # Describe what was built from the specification; the AI's prose may name parts it did not choose.
            from .system import describe
            answer, summary = describe(result, report), ""
        finish(job_id, project.id, base_id, revision,
               " ".join(part for part in (answer, gaps, assembly, summary, confirmation) if part).strip()
               if req.prompt else None)
        artifact_id = None
        artifacts = [key for key in artifacts if key != revision.artifact_id]
        await asyncio.to_thread(index_published, revision.id)
    except Cancelled:
        LOG.info("Job %s cancelled", job_id)
    except Exception as error:
        if isinstance(error, ValueError):
            message = describe_error(error)[:1000]
        else:
            LOG.exception("Job %s failed", job_id)
            message = "Unexpected worker failure. Retry the job from the last valid revision."
        try:
            with Session.begin() as db:
                job = db.get(Job, job_id, with_for_update=True)
                if job and job.status not in TERMINAL:
                    job.error = message
                    event_for(job, "Design was not changed", "failed", message)
                    if job.payload["request"].get("prompt"):
                        db.add(Message(project_id=job.project_id, role="assistant", content=message))
        except Exception:
            LOG.exception("Could not record failure for job %s", job_id)
    finally:
        meter(job_id)
        for key in {*artifacts, *([artifact_id] if artifact_id else [])}:
            shutil.rmtree(revision_dir(key), ignore_errors=True)
            shutil.rmtree(draft_dir(key), ignore_errors=True)


def meter(job_id):
    """Charge the project owner for the AI tokens this job used, whatever its outcome."""
    from .plans import charge
    try:
        with Session.begin() as db:
            job = db.get(Job, job_id, with_for_update=True)
            if job:
                charge(db, job)
    except Exception:
        LOG.exception("Could not record token usage for job %s", job_id)


def recover_stale():
    from datetime import timedelta
    with Session.begin() as db:
        jobs = db.scalars(select(Job).where(Job.status == "running", Job.updated_at < now()-timedelta(minutes=8))
                          .with_for_update())
        for job in jobs:
            job.error = "The worker stopped responding. Retry from the last valid revision."
            event_for(job, "Worker timed out", "failed", job.error)


def concurrency():
    """Jobs one worker process runs at once. AI jobs mostly wait on providers and CAD runs in subprocesses."""
    try:
        return max(1, min(8, int(os.getenv("CRAFTORS_WORKER_CONCURRENCY", "3"))))
    except ValueError:
        return 3


async def worker(stop=None):
    """Runs job slots concurrently. Claims are atomic, so slots and worker processes never share a job."""
    await asyncio.gather(*(slot(stop, index == 0) for index in range(concurrency())))


async def slot(stop=None, maintenance=True):
    last_recovery = 0
    while stop is None or not stop.is_set():
        try:
            if maintenance and time.monotonic() - last_recovery > 60:
                recover_stale()
                reap_drafts()
                last_recovery = time.monotonic()
            if (job_id := claim()):
                await run_job(job_id)
            else:
                await asyncio.sleep(0.3)
        except Exception:
            LOG.exception("Worker loop failed")
            await asyncio.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(worker())

