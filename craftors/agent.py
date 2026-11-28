"""Bounded provider planning, project retrieval, and engineering tool records."""
import re
from .db import Job, Message, Project, Session
from .engineering_types import RequirementInput
from .memory import add_requirement
from .providers import generate  # noqa: F401  The engineering graph resolves agent.generate at call time.
from .schema import Decision, Operation


def checkpoint(job_id, **updates):
    with Session.begin() as db:
        job = db.get(Job, job_id, with_for_update=True)
        if not job or job.status != "running":
            return
        state = {**job.payload.get("checkpoint", {}), **updates}
        job.payload = {**job.payload, "checkpoint": state}


def plan_memory(job, project_id, plan):
    from pydantic import ValidationError
    with Session.begin() as db:
        project = db.get(Project, project_id, with_for_update=True)
        source = db.get(Message, job.payload.get("message_id")) if job.payload.get("message_id") else None
        for item in [*plan.requirements, *(RequirementInput(text=text, category="assumption")
                      for text in plan.assumptions if 0 < len(text.strip()) <= 500)]:
            if item.supersedes or not source:
                continue
            try:
                with db.begin_nested():
                    add_requirement(db, project, item,
                                    status="assumed" if item.category == "assumption" else "proposed",
                                    source_message_id=source.id)
            except (ValueError, ValidationError):
                continue


def pico_reference(plan, prompt, snapshot):
    """Dispatch the supported reference tool for an explicitly requested hardware contract."""
    text = prompt.casefold()
    if (plan.intent != "build" or snapshot["graph"]["components"] or "firmware" not in plan.subsystems
            or not re.search(r"\b(?:raspberry pi )?pico\b(?!\s*(?:2|w)\b)", text)
            or not re.search(r"\b(?:die|on-chip|internal) temperature\b", text)
            or not re.search(r"\busb(?:\s+cdc|-cdc)\b", text)
            or re.search(r"\b(?:bluetooth|wifi|wi-fi|humidity|ambient)\b", text)):
        return None
    dimensions = re.search(r"(\d+(?:\.\d+)?)\s*[×x]\s*(\d+(?:\.\d+)?)\s*mm\s+(?:printed\s+)?(?:mounting|support) plate", text)
    size = (*map(float, dimensions.groups()), 3) if dimensions else None
    if size and any(not 0.05 <= value <= 1000 for value in size):
        return None
    operation = Operation(tool="create_pico_temperature_monitor", dimensions=size, enabled="logger" in text)
    return Decision(message="Build the Pico die-temperature reference design with USB telemetry.", operations=[operation])
