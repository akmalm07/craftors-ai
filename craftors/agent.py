"""Bounded provider planning, project retrieval, and engineering tool records."""
import re
from .catalog import CATALOG
from .db import Job, Message, Project, Session
from .engineering_types import EngineeringPlan, RequirementInput
from .knowledge import profiles, search
from .memory import add_requirement, context_memory
from .providers import generate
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


async def plan_job(job, req, snapshot, base, settings, progress, bounded):
    job_id = job.id
    saved = job.payload.get("checkpoint", {})
    with Session() as db:
        memory = context_memory(db, job.project_id, req.prompt)
    previous_report = base.manifest.get("engineering_report") if base else None
    catalog = [{"id": item["id"], "name": item["name"], "dimensions": item["dimensions"],
                "pins": item["pins"], "source": item["datasheet"]} for item in CATALOG.values()]
    context = {"prompt": req.prompt, "design": snapshot, "memory": memory, "catalog": catalog,
               "starting_from_blank": not snapshot["graph"]["components"],
               "attached_parts": [part for part in snapshot["graph"]["components"] if part["id"] in req.context_parts],
               "manufacturing_profiles": [{k: p[k] for k in ("id", "manufacturer", "process", "material", "tier")}
                                          for p in profiles()],
               "selected_profile": req.profile_id or snapshot.get("engineering", {}).get("profile_id"),
               "findings": previous_report or (base.manifest.get("checks", []) if base else [])}
    usage = dict(saved.get("usage", {}))
    name = saved.get("provider")
    model = saved.get("model")
    progress(job_id, "UNDERSTANDING")
    if saved.get("plan"):
        plan = EngineeringPlan.model_validate(saved["plan"])
    else:
        plan, name, model, usage = await bounded(
            generate(context, settings.get("provider"), req.model or settings.get("model"), planning=True), 70, job_id)
        checkpoint(job_id, plan=plan.model_dump(mode="json"), usage=usage, provider=name, model=model)
    plan_memory(job, job.project_id, plan)
    progress(job_id, "RESEARCHING")
    queries = [req.prompt, *plan.research_queries]
    sources = list({item["id"]: item for query in queries for item in search(query, limit=4)}.values())
    tools = [
        {"tool": "retrieve_project_memory", "result": {"requirements": len(memory["requirements"]),
                                                       "episodes": [row["id"] for row in memory["episodes"]]}},
        {"tool": "search_engineering_knowledge", "result": {"queries": queries, "source_ids": [s["id"] for s in sources]}},
        {"tool": "create_engineering_plan", "result": {"subsystems": plan.subsystems, "steps": plan.steps}},
    ]
    checkpoint(job_id, tool_records=tools)
    progress(job_id, "PLANNING")
    context = {**context, "engineering_plan": plan.model_dump(mode="json"), "retrieved_sources": sources}
    reference = pico_reference(plan, req.prompt, snapshot)
    if saved.get("decision"):
        decision = Decision.model_validate(saved["decision"])
    elif reference:
        decision = reference
        checkpoint(job_id, decision=decision.model_dump(mode="json"), usage=usage)
    else:
        decision, name, model, generation_usage = await bounded(generate(context, name, model), 70, job_id)
        for metric, amount in generation_usage.items():
            usage[metric] = usage.get(metric, 0) + amount
        checkpoint(job_id, decision=decision.model_dump(mode="json"), usage=usage, provider=name, model=model)
    return decision, plan, sources, tools, name, model, usage, context

