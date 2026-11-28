"""Database-backed worker with cancelable provider and CAD subprocess stages."""
import asyncio
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import time

from sqlalchemy import select, update
from pydantic import ValidationError

from .agent import checkpoint, plan_job
from .approval import proposal_for
from .engineering_types import EngineeringSpec
from .config import JOB_TIMEOUT, ROOT
from .db import Job, Message, Project, Revision, Session, User, now, uid
from .designs import edit, local_plan
from .drafts import draft_dir, reap_drafts
from .providers import generate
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


async def bounded(coroutine, timeout, job_id=None):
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
                raise ValueError("The operation timed out. Simplify the design and try again.")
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
           if k.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LD_LIBRARY_PATH", "LANG", "SYSTEMDRIVE", "USERPROFILE"}}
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


def claim():
    with Session.begin() as db:
        job_id = db.scalar(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(1))
        if not job_id:
            return None
        changed = db.execute(update(Job).where(Job.id == job_id, Job.status == "queued")
                             .values(status="running", stage="Preparing design", updated_at=now())).rowcount
        return job_id if changed else None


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
        ops = req.operations
        name, model, usage, answer = "manual", None, {}, None
        plan, decision, sources, tool_records, context = None, None, [], [], {}
        if not ops and req.prompt:
            if req.mode == "local":
                progress(job_id, "UNDERSTANDING")
                decision = local_plan(spec, req.prompt)
                name = "local"
            else:
                decision, plan, sources, tool_records, name, model, usage, context = await plan_job(
                    job, req, snapshot, base, settings, progress, bounded)
            ops, answer = decision.operations, decision.message
        blocked_request = any(row["status"] == "FAIL" for row in requested)
        original_build = plan and plan.intent == "build" and not spec.graph.components and "mechanical" in plan.subsystems
        if blocked_request or (not original_build and not ops and not req.profile_id and not (decision and decision.engineering)):
            if blocked_request or (plan and plan.subsystems and not base):
                result = spec.model_copy(deep=True)
                result.engineering.subsystems = plan.subsystems if plan else []
                result.engineering.open_issues = [answer] if answer and len(answer) <= 350 else []
                with Session() as db:
                    records = [r for r in requirements(db, project.id) if r["status"] != "superseded"]
                progress(job_id, "FINAL_VALIDATION")
                report = validate(result, {"components": []}, records, {}, sources, requested)
                checkpoint(job_id, report=report, usage=usage)
            if blocked_request:
                answer = " ".join(row["message"] for row in requested if row["status"] == "FAIL")
            finish(job_id, project.id, base_id, None, answer)
            return
        artifact_id = uid()
        result, tool_results = None, []
        for attempt in range(2):
            try:
                progress(job_id, "GENERATING_MECHANICAL")
                result, tool_results = edit(spec, ops)
                if original_build and not result.graph.components:
                    raise ValueError("The plan contains no buildable components. Add explicit solids or catalog parts.")
                result.schema_version = 3
                reference_assembly = any(op.tool == "create_pico_temperature_monitor" for op in ops)
                engineering = result.engineering if reference_assembly else spec.engineering
                if decision and decision.engineering and not reference_assembly:
                    engineering = EngineeringSpec.model_validate({
                        **engineering.model_dump(), **decision.engineering.model_dump(exclude_unset=True),
                    })
                result.engineering = engineering.model_copy(deep=True)
                if plan:
                    result.engineering.subsystems = list(dict.fromkeys([*plan.subsystems, *result.engineering.subsystems]))
                result.engineering.profile_id = req.profile_id or result.engineering.profile_id or spec.engineering.profile_id
                if any(p.shape == "hardware" and p.catalog_id != "m3-screw" for p in result.graph.components):
                    progress(job_id, "GENERATING_ELECTRONICS")
                result = ProductSpec.model_validate(result.model_dump())
                permitted_source = job.payload.get("upload")
                authorized_sources = {p.source for p in spec.graph.components if p.source} | {permitted_source}
                if any(p.source and p.source not in authorized_sources for p in result.graph.components):
                    raise ValueError("Import CAD files through the authenticated project upload endpoint.")
                if req.prompt and not req.operations and req.mode == "provider":
                    proposal = proposal_for(spec, result)
                    if proposal and proposal["id"] != job.payload.get("checkpoint", {}).get("approved_digest"):
                        request_approval(job_id, proposal, answer)
                        return
                preview = bool(req.prompt and not req.operations and result.graph.components)
                if preview:
                    checkpoint(job_id, draft_token=artifact_id)
                progress(job_id, "ASSEMBLING", message="Compiling CAD geometry")
                manifest = await compile_revision(result, artifact_id, project.id, base.manifest if base else {}, job_id, preview)
                tool_records.extend({"tool": item.tool, "result": item.detail} for item in tool_results)
                checkpoint(job_id, tool_records=tool_records, usage=usage)
                break
            except ValueError as error:
                if req.operations or req.mode != "provider" or attempt or not plan:
                    raise
                shutil.rmtree(revision_dir(artifact_id), ignore_errors=True)
                shutil.rmtree(draft_dir(artifact_id), ignore_errors=True)
                checkpoint(job_id, draft_token=None)
                artifact_id = uid()
                message = describe_error(error)
                progress(job_id, "Repairing tool execution", message=message[:240])
                repaired, _, _, repair_usage = await bounded(generate({
                    **context, "failed_plan": [op.model_dump(mode="json") for op in ops], "error": message[:900],
                    "repair_instruction": "Repair the tool arguments while preserving the requested requirements.",
                }, name, model), 70, job_id)
                for metric, value in repair_usage.items():
                    usage[metric] = usage.get(metric, 0) + value
                decision = repaired
                ops, answer = repaired.operations, repaired.message
                checkpoint(job_id, decision=repaired.model_dump(mode="json"), usage=usage)
                if not ops:
                    raise ValueError(message)
        directory = revision_dir(artifact_id)
        builds = {}
        if result.engineering.firmware or result.engineering.companion:
            progress(job_id, "GENERATING_SOFTWARE")
            builds = await bounded(geometry({"action": "build", "spec": result.model_dump(mode="json"),
                                             "output": str(directory)}, directory / ".build"), 110, job_id)
        with Session() as db:
            records = [r for r in requirements(db, project.id) if r["status"] != "superseded"]
        progress(job_id, "FINAL_VALIDATION")
        report = validate(result, manifest, records, builds, sources, requested)
        manifest["engineering_report"] = report
        checkpoint(job_id, report=report, usage=usage)
        if any(row["requires_user_approval"] and row["category"] == "requirements" for row in report["findings"]):
            raise ValueError("The draft conflicts with a confirmed requirement. Review the findings and revise the design or explicitly supersede the requirement.")
        if not manifest.get("exports") and not any((directory / path).is_file() for path in (
            "firmware/src/main.c", "software/logger.py",
        )):
            finish(job_id, project.id, base_id, None, f"No prototype artifacts were generated. {answer or 'Review the engineering findings.'}")
            return
        await bounded(asyncio.to_thread(prototype_package, result, manifest, directory, cache_dir() / project.id),
                      JOB_TIMEOUT, job_id)
        instruction = req.prompt or ", ".join(item.tool.replace("_", " ") for item in tool_results) or "Change manufacturing profile"
        revision = Revision(id=uid(), project_id=project.id, parent_id=base_id, artifact_id=artifact_id,
                            instruction=instruction, design=result.model_dump(mode="json"), manifest=manifest,
                            provider=name, model=model, usage=usage, operations=[op.model_dump(mode="json") for op in ops])
        confirmation = ("CAD compiled and revision saved. " if manifest.get("exports") else "Engineering revision saved. ")
        if answer and name not in {"manual", "local"}:
            answer = f"Design notes. See the validation report for verified results. {answer}"
        finish(job_id, project.id, base_id, revision, f"{confirmation}{answer or ''}".strip() if req.prompt else None)
        artifact_id = None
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
        if artifact_id:
            shutil.rmtree(revision_dir(artifact_id), ignore_errors=True)
            shutil.rmtree(draft_dir(artifact_id), ignore_errors=True)


def recover_stale():
    from datetime import timedelta
    with Session.begin() as db:
        jobs = db.scalars(select(Job).where(Job.status == "running", Job.updated_at < now()-timedelta(minutes=8))
                          .with_for_update())
        for job in jobs:
            job.error = "The worker stopped responding. Retry from the last valid revision."
            event_for(job, "Worker timed out", "failed", job.error)


async def worker(stop=None):
    last_recovery = 0
    while stop is None or not stop.is_set():
        try:
            if time.monotonic() - last_recovery > 60:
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

