"""LangGraph engineering process: understand, research, design, apply, plan tests, compile, verify, repair.

The graph never executes provider output. Each node validates bounded Pydantic records and dispatches the
same design operations as the manual controls. Compile and verify run in the timed CAD subprocess.
"""
import hashlib
import re
import shutil
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from . import agent
from .approval import hand_edits, proposal_for
from .catalog import CATALOG
from .db import Revision, Session, uid
from .designs import CASE_WORDS, ELECTRONICS_WORDS, edit, environment_from_text, local_plan, modules_in
from .devices import resolve as resolve_device, summary as device_summary
from .drafts import draft_dir
from .engineering_types import EngineeringPlan, EngineeringSpec
from .knowledge import profiles, search
from .memory import context_memory, requirements
from .policy import refusal_for
from .providers import web_research, web_search_enabled
from .schema import CaseSpec, CaseUpdate, Decision, Operation, ProductSpec
from .validation import validate
from .verification import failing, merge, readiness, repair_operations

MAX_COMPILES = 5
MAX_AI_REPAIRS = 3
# A provider call may include one schema-repair retry, so its budget covers two model responses.
PROVIDER_TIMEOUT = 150
PROVIDER_LATE = "The AI provider did not respond in time. Retry the request."
MATERIAL_WORDS = r"\b(?:pla|petg|abs|tpu|pa12|nylon|resin|aluminum|aluminium|steel)\b"
REUSE_WORDS = r"\b(?:existing|library|previous|reuse|re-use|based on|similar to|same as|like the|variant|version of)\b"


class State(TypedDict, total=False):
    # Inputs supplied by the worker.
    job: Any
    req: Any
    spec: ProductSpec
    snapshot: dict
    base: Any
    settings: dict
    requested: list
    hooks: Any
    # Engineering record.
    plan: EngineeringPlan | None
    decision: Decision | None
    ops: list
    answer: str | None
    name: str
    model: str | None
    usage: dict
    sources: list
    tool_records: list
    context: dict
    device_id: str | None
    device_note: str | None
    ai_tests: list | None
    result: ProductSpec | None
    tool_results: list
    manifest: dict | None
    report: dict | None
    builds: dict
    builds_key: str | None
    artifact_id: str | None
    refused: bool
    compiles: int
    ai_repairs: int
    iterations: list
    repair_notes: list
    pending_approval: dict | None
    good: dict | None
    library: list
    error: str | None
    outcome: str


def add_usage(state, extra):
    usage = dict(state.get("usage") or {})
    for metric, value in (extra or {}).items():
        usage[metric] = usage.get(metric, 0) + value
    return usage


def provider_mode(state):
    req = state["req"]
    return bool(req.prompt and not req.operations and req.mode == "provider")


def tokens_used(state):
    usage = state.get("usage") or {}
    return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)


def within_budget(state):
    """True while the job may make another AI call. Deterministic repairs continue past the limit."""
    limit = state["job"].payload.get("token_limit")
    return limit is None or tokens_used(state) < limit


def is_case_request(state):
    plan = state.get("plan")
    text = " ".join(filter(None, [state["req"].prompt, plan.summary if plan else ""]))
    return bool(state.get("device_id")) and bool(re.search(CASE_WORDS, text.casefold()))


def records_for(project_id):
    with Session() as db:
        return [row for row in requirements(db, project_id) if row["status"] != "superseded"]


async def understand(state):
    job, req, hooks = state["job"], state["req"], state["hooks"]
    out = {"name": "manual", "model": None, "usage": {}, "answer": None, "plan": None, "decision": None,
           "sources": [], "tool_records": [], "context": {}, "ops": list(req.operations), "compiles": 0,
           "ai_repairs": 0, "iterations": [], "ai_tests": None, "builds": {}, "error": None}
    if req.operations or not req.prompt:
        return out
    hooks.progress(job.id, "UNDERSTANDING")
    if refusal := refusal_for(req.prompt):
        # Prohibited items are declined before any provider call, template or library lookup.
        return {**out, "name": "policy", "answer": refusal, "refused": True,
                "decision": Decision(message=refusal, operations=[]), "ops": []}
    if req.mode == "local":
        decision = local_plan(state["spec"], req.prompt)
        device_id, note = resolve_device(req.prompt)
        return {**out, "name": "local", "decision": decision, "ops": decision.operations, "answer": decision.message,
                "device_id": device_id, "device_note": note}
    saved = job.payload.get("checkpoint", {})
    with Session() as db:
        memory = context_memory(db, job.project_id, req.prompt)
    base = state["base"]
    snapshot = state["snapshot"]
    catalog = [{"id": item["id"], "name": item["name"], "dimensions": item["dimensions"],
                "pins": item["pins"], "source": item["datasheet"]} for item in CATALOG.values()]
    context = {"prompt": req.prompt, "design": snapshot, "memory": memory, "catalog": catalog,
               "starting_from_blank": not snapshot["graph"]["components"],
               "openings": named_openings(state["spec"]),
               "system_candidate": system_candidate(state),
               "attached_parts": [part for part in snapshot["graph"]["components"] if part["id"] in req.context_parts],
               "manufacturing_profiles": [{k: p[k] for k in ("id", "manufacturer", "process", "material", "tier")}
                                          for p in profiles()],
               "selected_profile": req.profile_id or snapshot.get("engineering", {}).get("profile_id"),
               "findings": (base.manifest.get("engineering_report") if base else None)
               or (base.manifest.get("checks", []) if base else [])}
    if req.finish:
        context["finish_only"] = True
        context["failing_tests"] = [{k: row.get(k) for k in ("id", "kind", "status", "message", "actual", "expected")}
                                    for row in (base.manifest.get("verification", []) if base else [])
                                    if row.get("status") in {"FAIL", "UNKNOWN"}][:16]
    usage, name, model = dict(saved.get("usage", {})), saved.get("provider"), saved.get("model")
    settings = state["settings"]
    if saved.get("plan"):
        plan = EngineeringPlan.model_validate(saved["plan"])
    else:
        plan, name, model, usage = await hooks.bounded(agent.generate(
            context, settings.get("provider"), req.model or settings.get("model"), planning=True), PROVIDER_TIMEOUT, job.id, PROVIDER_LATE)
        agent.checkpoint(job.id, plan=plan.model_dump(mode="json"), usage=usage, provider=name, model=model)
    agent.plan_memory(job, job.project_id, plan)
    device_id, note = resolve_device(plan.target_device or "")
    if not device_id:
        device_id, prompt_note = resolve_device(req.prompt)
        note = note or prompt_note
    existing = next((part for part in state["spec"].graph.components if part.shape == "device_case"), None)
    if existing and not device_id:
        device_id = existing.case.device_id
    if device_id:
        context["device_profile"] = device_summary(device_id)
        if note:
            context["device_note"] = note
    return {**out, "plan": plan, "name": name, "model": model, "usage": usage, "context": context,
            "device_id": device_id, "device_note": note}


def system_candidate(state):
    """Functions the request names, as create_system_product blocks, for a new product. None otherwise."""
    from .system import request_from_prompt
    if state["spec"].graph.components or is_case_request(state):
        return None
    from .system import missing_inputs
    request = request_from_prompt(state["req"].prompt)
    if not request:
        return None
    candidate = request.model_dump(mode="json", exclude_defaults=True)
    needs = missing_inputs(request, state["req"].prompt)
    if needs:
        # Item sizes and values are never built in: the AI researches them and cites the source in source_url.
        candidate["research_needed"] = needs
    return candidate


def named_openings(spec):
    """Openings the agent can cover with fit_lid, in assembly millimeters."""
    from .openings import openings
    try:
        return [{key: row[key] for key in ("id", "name", "center", "size", "top", "depth")} for row in openings(spec)]
    except (ValueError, KeyError):
        return []


def owner_of(project_id):
    from .db import Project
    with Session() as db:
        project = db.get(Project, project_id)
        return project.owner_id if project else None


def retrieve(state):
    """Hybrid BM25 and pgvector search for verified designs the project owner may open."""
    from .library import search as library_search, summary as library_summary
    job, req = state["job"], state["req"]
    if state["spec"].graph.components or not req.prompt or req.operations:
        return []
    saved = job.payload.get("checkpoint", {}).get("library")
    if saved is not None:
        return saved
    try:
        with Session() as db:
            hits = library_search(db, req.prompt, owner_of(job.project_id), limit=6,
                                  exclude_project=job.project_id)
        # Verified designs, plus openly licensed reference designs, which carry their source and license.
        hits = [hit for hit in hits if hit["verified"] or hit["document"].get("source")][:3]
    except Exception:  # Retrieval is advisory. A library failure never blocks a design.
        hits = []
    matches = [library_summary(hit) for hit in hits]
    agent.checkpoint(job.id, library=matches)
    return matches


async def research(state):
    if state.get("refused") or state["req"].finish:
        return {}  # Finishing repairs the existing design and needs no new research.
    if not provider_mode(state):
        if state["req"].mode == "local" and re.search(REUSE_WORDS, (state["req"].prompt or "").casefold()):
            matches = retrieve(state)
            if matches:
                top = matches[0]
                ops = [Operation(tool="use_library_design", revision_id=top["revision_id"]),
                       *[op for op in state["ops"] if op.tool not in {"create_project_specification",
                                                                      "create_device_case",
                                                                      "create_electronics_enclosure"}]]
                kind = "verified library design" if top["verified"] else "open-source reference design"
                answer = (f"Started from the {kind} \"{top['title']}\" and applied the requested changes. "
                          "Reusing an existing design reduces engineering and validation cost.")
                if top.get("source"):
                    answer += f" Source: {top['source']['url']} ({top['source']['license']})."
                return {"library": matches, "ops": ops[:12], "answer": answer,
                        "decision": Decision(message=answer, operations=ops[:12])}
        return {}
    job, req, plan, hooks = state["job"], state["req"], state["plan"], state["hooks"]
    hooks.progress(job.id, "RESEARCHING")
    saved = job.payload.get("checkpoint", {})
    queries = [req.prompt, *plan.research_queries]
    sources = list({item["id"]: item for query in queries for item in search(query, limit=4)}.values())
    usage = state["usage"]
    web = saved.get("web_sources")
    if web is None and web_search_enabled(state["name"]) and plan.research_queries:
        try:
            web, web_usage = await hooks.bounded(web_research(plan.research_queries, plan.summary), 75, job.id)
        except ValueError:
            # Web search is supplementary evidence. A slow search never blocks the design.
            web, web_usage = [], {}
        usage = add_usage(state, web_usage)
        agent.checkpoint(job.id, web_sources=web, usage=usage)
    sources += web or []
    matches = retrieve(state)
    memory = state["context"]["memory"]
    tools = [
        {"tool": "retrieve_project_memory", "result": {"requirements": len(memory["requirements"]),
                                                       "episodes": [row["id"] for row in memory["episodes"]]}},
        {"tool": "search_engineering_knowledge", "result": {"queries": queries, "source_ids": [s["id"] for s in sources]}},
        {"tool": "create_engineering_plan", "result": {"subsystems": plan.subsystems, "steps": plan.steps}},
    ]
    if web is not None:
        tools.append({"tool": "web_search", "result": {"queries": plan.research_queries[:4],
                                                       "citations": [s["source_url"] for s in web if s.get("source_url")][:8]}})
    if matches:
        tools.append({"tool": "search_design_library", "result": {
            "matches": [{"revision_id": row["revision_id"], "title": row["title"], "score": row["score"]}
                        for row in matches]}})
    if state.get("device_id"):
        tools.append({"tool": "resolve_device_envelope", "result": {"device_id": state["device_id"],
                                                                    "note": state.get("device_note")}})
    agent.checkpoint(job.id, tool_records=tools)
    context = {**state["context"], "engineering_plan": plan.model_dump(mode="json"), "retrieved_sources": sources}
    if matches:
        context["library_matches"] = matches
    from .modules import search as module_search
    modules = module_search(req.prompt, limit=6) if req.prompt else []
    if modules:
        context["module_matches"] = [{k: row[k] for k in ("id", "title", "summary", "host_wall_min_mm", "envelope_mm",
                                                          "cuts_host", "verified")} for row in modules]
        tools.append({"tool": "search_module_library", "result": {"matches": [row["id"] for row in modules]}})
    return {"sources": sources, "tool_records": tools, "context": context, "usage": usage, "library": matches}


def complete_case_ops(state, ops):
    """Fill a create_device_case that names no case from the resolved device and any parameter values."""
    if not state.get("device_id"):
        return ops
    fixed = []
    for op in ops:
        if op.tool == "create_device_case" and not (op.case and op.case.device_id):
            values = {key: value for key, value in (op.parameters or {}).items() if key in CaseSpec.model_fields}
            values.update(op.case.model_dump(exclude_none=True) if op.case else {})
            op = op.model_copy(update={"case": CaseUpdate(**{**values, "device_id": state["device_id"]}),
                                       "parameters": None})
        fixed.append(op)
    return fixed


def case_operation(state, ops=None):
    material = next((op.material for op in ops or [] if op.tool == "create_device_case" and op.material), None)
    return Operation(tool="create_device_case", case=CaseUpdate(device_id=state["device_id"]), material=material or "TPU")


async def design(state):
    if state["req"].operations or not state["req"].prompt or state.get("refused"):
        return {}
    if not provider_mode(state):
        return {}
    job, req, hooks, plan = state["job"], state["req"], state["hooks"], state["plan"]
    hooks.progress(job.id, "PLANNING")
    saved = job.payload.get("checkpoint", {})
    usage, name, model = state["usage"], state["name"], state["model"]
    reference = agent.pico_reference(plan, req.prompt, state["snapshot"])
    if plan and plan.intent == "clarify" and not saved.get("decision") and not state.get("device_id") and \
            not local_plan(state["spec"], req.prompt).operations:
        # The plan found no buildable request. Ask instead of inventing a product.
        questions = " ".join(plan.questions[:3]) or ("What would you like to make? For example, a phone stand, "
                                                     "an electronics enclosure or a desk organizer.")
        decision = Decision(message=questions[:1600], operations=[])
        agent.checkpoint(job.id, decision=decision.model_dump(mode="json"), usage=usage)
        return {"decision": decision, "ops": [], "answer": decision.message}
    if saved.get("decision"):
        decision = Decision.model_validate(saved["decision"])
    elif reference:
        decision = reference
        agent.checkpoint(job.id, decision=decision.model_dump(mode="json"), usage=usage)
    else:
        try:
            decision, name, model, extra = await hooks.bounded(agent.generate(state["context"], name, model),
                                                               PROVIDER_TIMEOUT, job.id, PROVIDER_LATE)
        except ValueError as error:
            blank = not state["spec"].graph.components
            fallback = local_plan(state["spec"], req.prompt) if blank else None
            if blank and is_case_request(state):
                # The device envelope fully defines a first fitted case, so a provider failure need not block it.
                decision = Decision(message=f"The AI design step failed ({str(error)[:160]}). Built the case "
                                            "from the reviewed device envelope and default case values.",
                                    operations=[case_operation(state)])
            elif fallback and fallback.operations:
                decision = Decision(message=f"The AI design step failed ({str(error)[:160]}). Built the matching "
                                            f"template instead. {fallback.message}"[:1600],
                                    operations=fallback.operations)
            else:
                raise
            extra = {}
        usage = add_usage(state, extra)
        candidate = state["context"].get("system_candidate") or {}
        if (not decision.operations and candidate.get("research_needed") and plan.intent in {"build", "revise"}
                and within_budget(state)):
            # The request names functions whose inputs research can supply (item sizes, values). One direct retry
            # asks the AI to build with what it found instead of asking the user for public facts.
            retry = {**state["context"], "build_instruction": (
                "Build now with create_system_product. Use the sizes and values your research and the sources found, "
                "cite each in source_url, and state any choice you made in the message. Ask only for facts no "
                "public source gives.")}
            try:
                second, _, _, more = await hooks.bounded(agent.generate(retry, name, model), PROVIDER_TIMEOUT, job.id,
                                                         PROVIDER_LATE)
                usage = add_usage({**state, "usage": usage}, more)
                if second.operations:
                    decision = second
            except ValueError:
                pass
        decision = decision.model_copy(update={"operations": complete_case_ops(state, decision.operations)})
        blank = not state["spec"].graph.components
        records = list(state["tool_records"])
        if blank and is_case_request(state) and plan.intent in {"build", "revise"} and not any(
                op.tool in {"create_device_case", "use_library_design"} for op in decision.operations):
            # A fitted case must come from the device envelope. Primitive approximations are rejected.
            note = state.get("device_note")
            decision = Decision(message=(f"{decision.message} The case is generated from the reviewed device envelope."
                                         + (f" {note}" if note else ""))[:1600],
                                operations=[case_operation(state, decision.operations)])
            records.append({"tool": "device_case_guard", "result": {"device_id": state["device_id"]}})
        decision, guarded = guard_tools(state, decision, blank)
        records += [{"tool": name, "result": detail} for name, detail in guarded]
        if state.get("device_note") and state["device_note"] not in decision.message and not any(
                row["tool"] == "device_case_guard" for row in records):
            decision = decision.model_copy(update={"message": f"{decision.message} {state['device_note']}"[:1600]})
        agent.checkpoint(job.id, decision=decision.model_dump(mode="json"), usage=usage, provider=name, model=model)
        return {"decision": decision, "ops": decision.operations, "answer": decision.message, "name": name,
                "model": model, "usage": usage, "tool_records": records}
    return {"decision": decision, "ops": decision.operations, "answer": decision.message, "name": name,
            "model": model, "usage": usage}


def guard_tools(state, decision, blank):
    """Deterministic corrections where the request clearly calls for a dedicated tool the AI did not use."""
    prompt = state["req"].prompt or ""
    ops, notes, records = list(decision.operations), [], []
    tools = {op.tool for op in ops}
    matches = state.get("library") or []
    if blank and matches and re.search(REUSE_WORDS, prompt.casefold()) and "use_library_design" not in tools:
        ops = [Operation(tool="use_library_design", revision_id=matches[0]["revision_id"]),
               *[op for op in ops if op.tool not in {"create_project_specification", "create_device_case",
                                                     "create_electronics_enclosure", "create_component",
                                                     "create_primitive", "apply_boolean_operation"}]]
        kind = "verified library design" if matches[0].get("verified") else "open-source reference design"
        notes.append(f"Started from the {kind} \"{matches[0]['title']}\".")
        records.append(("library_reuse_guard", {"revision_id": matches[0]["revision_id"]}))
    template = local_plan(state["spec"], prompt) if blank else None
    angled = template and any(op.tool == "set_dimensions" and "angle" in (op.parameters or {})
                              for op in template.operations)
    if angled and "create_project_specification" not in tools and "use_library_design" not in tools:
        # A stand with a stated viewing angle uses the template, whose rest angle is a checked parameter.
        ops = list(template.operations)
        tools = {op.tool for op in ops}
        notes.append("Built the stand from the parametric template so the requested rest angle is exact.")
        records.append(("stand_angle_guard", {"angle": next(op.parameters["angle"] for op in ops
                                                            if op.tool == "set_dimensions")}))
    candidate = system_candidate(state) if blank else None
    merged = proposed = None
    missing = []
    if candidate and not tools & {"use_library_design", "create_device_case"}:
        from .engineering_types import SystemRequest
        proposed = next((op.system for op in ops if op.tool == "create_system_product" and op.system), None)
        merged = SystemRequest.model_validate({k: v for k, v in candidate.items() if k != "research_needed"})
        # A block that still needs researched inputs (item sizes) cannot be added by the guard; coverage reports it.
        ready = [block for block in merged.blocks if not (block.kind == "item_input" and not block.items)]
        missing = []
        if proposed:
            # Keep the AI's choices and add any requested function it left out.
            missing = [block for block in ready if block.kind not in {b.kind for b in proposed.blocks}]
            merged = proposed.model_copy(update={"blocks": [*proposed.blocks, *missing][:10]})
        elif len(ready) < len(merged.blocks):
            # A function still needs researched inputs and the AI did not supply them: building the rest would
            # publish a product without the function. Keep the AI's answer (usually a question) instead.
            merged = None
        elif ready:
            merged = merged.model_copy(update={"blocks": ready})
        else:
            merged = None
    if candidate and merged and not tools & {"use_library_design", "create_device_case"}:
        if not proposed or missing:
            notes.append("Built every requested function from the engineering specification: " +
                         ", ".join(block.kind.replace("_", " ") for block in merged.blocks) + ".")
            records.append(("system_guard", {"blocks": [block.kind for block in merged.blocks],
                                             "ai_tools": [op.tool for op in decision.operations],
                                             "ai_message": (decision.message or "")[:400]}))
        ops = [Operation(tool="create_system_product", system=merged),
               *[op for op in ops if op.tool in {"set_service_environment"}]]
        tools = {op.tool for op in ops}
    modules = modules_in(prompt)
    # A product whose requested functions still need researched inputs is not replaced by a bare enclosure.
    if (blank and modules and not (candidate and candidate.get("research_needed")) and
            re.search(ELECTRONICS_WORDS, prompt.casefold()) and not tools & {
            "create_electronics_enclosure", "use_library_design", "create_device_case",
            "create_pico_temperature_monitor", "create_system_product"} and not is_case_request(state)):
        material = next((op.material for op in ops if op.material), None)
        ops = [Operation(tool="create_electronics_enclosure", modules=modules, material=material),
               *[op for op in ops if op.tool in {"set_service_environment", "set_enclosure_options"}]]
        notes.append("The enclosure is fitted around the catalog modules with port openings and standoffs.")
        records.append(("electronics_enclosure_guard", {"modules": modules}))
    environment = environment_from_text(prompt)
    if environment and "set_service_environment" not in {op.tool for op in ops}:
        ops.insert(1 if ops and ops[0].tool == "use_library_design" else 0,
                   Operation(tool="set_service_environment", environment=environment))
        records.append(("service_environment_guard", environment.model_dump(exclude_none=True)))
    if not records:
        return decision, []
    # When the AI only asked a question, the reply describes the design the guard built instead.
    lead = decision.message if decision.operations else (template.message if template and template.operations
                                                         else "Built a first draft with default values.")
    message = " ".join([lead, *notes])[:1600]
    return decision.model_copy(update={"operations": ops[:12], "message": message}), records


def triage(state):
    """Decide whether the request produces a candidate design or only a response."""
    req, plan, decision, spec = state["req"], state.get("plan"), state.get("decision"), state["spec"]
    blocked = any(row["status"] == "FAIL" for row in state["requested"])
    original = plan and plan.intent == "build" and not spec.graph.components and "mechanical" in plan.subsystems
    if req.finish and not blocked:
        return "apply"  # Finishing always re-verifies and repairs the current design, even with no AI edits.
    if blocked or (not original and not state["ops"] and not req.profile_id and not (decision and decision.engineering)):
        return "respond"
    if (not state["ops"] and not req.profile_id and decision is not None and not decision.engineering
            and decision.message):
        return "respond"  # The AI asked a question instead of proposing a design.
    return "apply"


async def respond(state):
    job, plan, spec = state["job"], state.get("plan"), state["spec"]
    answer, report = state.get("answer"), None
    blocked = any(row["status"] == "FAIL" for row in state["requested"])
    if blocked or (plan and plan.subsystems and not state["base"]):
        result = spec.model_copy(deep=True)
        result.engineering.subsystems = plan.subsystems if plan else []
        result.engineering.open_issues = [answer] if answer and len(answer) <= 350 else []
        state["hooks"].progress(job.id, "FINAL_VALIDATION")
        report = validate(result, {"components": []}, records_for(job.project_id), {}, state["sources"],
                          state["requested"])
        agent.checkpoint(job.id, report=report, usage=state["usage"])
    if blocked:
        answer = " ".join(row["message"] for row in state["requested"] if row["status"] == "FAIL")
    return {"outcome": "respond", "answer": answer, "report": report}


async def apply(state):
    job, req, spec, plan, decision, hooks = (state["job"], state["req"], state["spec"], state.get("plan"),
                                             state.get("decision"), state["hooks"])
    hooks.progress(job.id, "GENERATING_MECHANICAL")
    try:
        base_spec, ops, derived = from_library(state, spec, state["ops"])
        result, tool_results = edit(base_spec, ops)
        if derived:
            result.assumptions = [*result.assumptions, f"Derived from library revision {derived}."][-16:]
        original = plan and plan.intent == "build" and not spec.graph.components and "mechanical" in plan.subsystems
        if original and not result.graph.components:
            raise ValueError("The plan contains no buildable components. Add explicit solids or catalog parts.")
        result.schema_version = 4
        # Tools that synthesize a whole product own its engineering specification; keep what they produced.
        reference_assembly = any(op.tool in {"create_pico_temperature_monitor", "create_system_product"}
                                 for op in state["ops"]) or bool(result.engineering.system)
        engineering = result.engineering if reference_assembly else spec.engineering
        if decision and decision.engineering and not reference_assembly:
            engineering = EngineeringSpec.model_validate({
                **engineering.model_dump(), **decision.engineering.model_dump(exclude_unset=True)})
        result.engineering = engineering.model_copy(deep=True)
        if plan and not result.engineering.system:
            # A synthesized system defines its own subsystems (modules on jumpers, no PCB or companion software).
            result.engineering.subsystems = list(dict.fromkeys([*plan.subsystems, *result.engineering.subsystems]))
        if any(part.shape == "device_case" for part in result.graph.components):
            result.engineering.subsystems = list(dict.fromkeys(["mechanical", *result.engineering.subsystems]))
        result.engineering.profile_id = req.profile_id or result.engineering.profile_id or spec.engineering.profile_id
        if any(p.shape == "hardware" and p.catalog_id != "m3-screw" for p in result.graph.components):
            hooks.progress(job.id, "GENERATING_ELECTRONICS")
        result = ProductSpec.model_validate(result.model_dump())
        permitted = job.payload.get("upload")
        # Sources of an accessible library design were authorized by from_library's access check.
        authorized = {p.source for p in [*spec.graph.components, *base_spec.graph.components] if p.source} | {permitted}
        if any(p.source and p.source not in authorized for p in result.graph.components):
            raise ValueError("Import CAD files through the authenticated project upload endpoint.")
    except ValueError as error:
        return {"error": hooks.describe(error)}
    pending = None
    # Finishing was explicitly requested and only repairs the design, so it needs no second consent.
    if provider_mode(state) and not req.finish:
        # Only values the person set by hand need their consent. Everything else applies and can be undone.
        with Session() as db:
            mine = hand_edits(db, job.payload.get("head"))
        proposal = proposal_for(spec, result, mine) if mine else None
        if proposal and proposal["id"] != job.payload.get("checkpoint", {}).get("approved_digest"):
            # The candidate is verified and repaired first. Consent is requested for the final candidate.
            pending = proposal
    return {"result": result, "tool_results": tool_results, "error": None, "pending_approval": pending}


def from_library(state, spec, ops):
    """Replace a leading use_library_design with the referenced design. Returns (spec, remaining ops, revision)."""
    from .library import library_design
    reuse = [op for op in ops if op.tool == "use_library_design"]
    if not reuse:
        return spec, ops, None
    if len(reuse) > 1 or ops[0].tool != "use_library_design" or not ops[0].revision_id:
        raise ValueError("Use one use_library_design operation, first, with the library revision_id.")
    if spec.graph.components:
        raise ValueError("Start from a library design in an empty project.")
    with Session() as db:
        design = library_design(db, ops[0].revision_id, owner_of(state["job"].project_id))
    if design is None:
        raise ValueError("That library design is not available. Choose a revision from library_matches.")
    from .reference import copy_sources
    with Session() as db:
        origin = db.get(Revision, ops[0].revision_id)
    copy_sources(origin.project_id, state["job"].project_id, design)  # Imported parts need their files.
    derived = ProductSpec.model_validate(design)
    derived.engineering.verification_tests = []  # Tests are re-planned for the adapted design.
    return derived, ops[1:], ops[0].revision_id


def after_apply(state):
    return "repair" if state.get("error") else "plan_tests"


async def plan_tests(state):
    """Default tests plus AI-proposed tests. The AI plan is generated once and reused across repairs."""
    result, job, hooks = state["result"], state["job"], state["hooks"]
    ai_tests = state.get("ai_tests")
    usage, records = state["usage"], list(state["tool_records"])
    defaults = merge(result, [])
    mechanical = bool(result.graph.components)
    if ai_tests is None:
        saved = job.payload.get("checkpoint", {}).get("verification_plan")
        ai_tests = []
        if saved is not None:
            from .engineering_types import VerificationTest
            ai_tests = [VerificationTest.model_validate(row) for row in saved]
        elif provider_mode(state) and mechanical and within_budget(state) and not state["req"].finish:
            # Finishing keeps the existing tests: the goal is to pass them, not to add new ones.
            context = {"prompt": state["req"].prompt, "requirements": state["context"].get("memory", {}).get("requirements", []),
                       "engineering_plan": state["plan"].model_dump(mode="json") if state.get("plan") else None,
                       "design": {"components": [{k: v for k, v in part.model_dump(mode="json").items()
                                                  if k in {"id", "name", "shape", "material", "dimensions", "case"}}
                                                 for part in result.graph.components],
                                  "parameters": [p.model_dump(mode="json") for p in result.parameters]},
                       "default_tests": [row.model_dump(mode="json") for row in defaults],
                       "fabrication": result.fabrication.model_dump(mode="json"),
                       "environment": result.environment.model_dump(mode="json"),
                       "device_profile": state["context"].get("device_profile"),
                       "retrieved_sources": [{k: s.get(k) for k in ("title", "source_url", "text")}
                                             for s in state["sources"][:6]]}
            try:
                plan, _, _, extra = await hooks.bounded(agent.generate(context, state["name"], state["model"],
                                                                       stage="tests"), PROVIDER_TIMEOUT, job.id, PROVIDER_LATE)
                ai_tests = plan.tests
                usage = add_usage(state, extra)
                records.append({"tool": "create_verification_plan", "result": {
                    "summary": plan.summary, "tests": [row.id for row in plan.tests]}})
            except ValueError as error:
                records.append({"tool": "create_verification_plan", "result": {"error": str(error)[:200]}})
            agent.checkpoint(job.id, verification_plan=[row.model_dump(mode="json") for row in ai_tests], usage=usage)
    tests = merge(result, ai_tests)
    if tests != result.engineering.verification_tests:
        result = result.model_copy(deep=True)
        result.engineering.verification_tests = tests
        result = ProductSpec.model_validate(result.model_dump())
    return {"result": result, "ai_tests": ai_tests, "usage": usage, "tool_records": records}


async def compile_step(state):
    job, req, hooks, result = state["job"], state["req"], state["hooks"], state["result"]
    previous = state.get("artifact_id")
    if previous and previous != (state.get("good") or {}).get("artifact_id"):
        # The last verified candidate's artifacts are kept so a failed repair can fall back to them.
        shutil.rmtree(hooks.revision_dir(previous), ignore_errors=True)
        shutil.rmtree(draft_dir(previous), ignore_errors=True)
    artifact_id = uid()
    preview = bool(req.prompt and not req.operations and result.graph.components and not state.get("pending_approval"))
    agent.checkpoint(job.id, draft_token=artifact_id if preview else None)
    hooks.progress(job.id, "ASSEMBLING", message="Compiling CAD geometry and running verification tests")
    base = state["base"]
    try:
        manifest = await hooks.compile(result, artifact_id, job.project_id, base.manifest if base else {}, job.id, preview)
    except ValueError as error:
        shutil.rmtree(hooks.revision_dir(artifact_id), ignore_errors=True)
        shutil.rmtree(draft_dir(artifact_id), ignore_errors=True)
        return {"artifact_id": None, "error": hooks.describe(error), "compiles": state["compiles"] + 1}
    return {"artifact_id": artifact_id, "manifest": manifest, "error": None, "compiles": state["compiles"] + 1}


async def verify(state):
    job, hooks, result, manifest = state["job"], state["hooks"], state["result"], state["manifest"]
    # Builds belong to one design: a repair that changes the specification must not reuse an earlier build.
    key = hashlib.sha256(result.model_dump_json().encode()).hexdigest()
    builds = (state.get("builds") or {}) if state.get("builds_key") == key else {}
    if (result.engineering.firmware or result.engineering.companion or result.engineering.system) and not builds:
        hooks.progress(job.id, "GENERATING_SOFTWARE")
        builds = await hooks.build(result, state["artifact_id"], job.id)
    hooks.progress(job.id, "VERIFYING_PROPOSAL" if state.get("pending_approval") else "FINAL_VALIDATION")
    report = validate(result, manifest, records_for(job.project_id), builds, state["sources"], state["requested"],
                      prompt=state["req"].prompt)
    report["verification"] = {**readiness(manifest.get("verification", [])), "iterations": [
        *state["iterations"], summary(state, report)]}
    records = list(state["tool_records"])
    records.extend({"tool": item.tool, "result": item.detail} for item in state.get("tool_results", []))
    records.append({"tool": "run_verification_tests", "result": {
        key: report["verification"][key] for key in ("tests", "passed", "failed", "unverified", "ai_generated")}})
    agent.checkpoint(job.id, report=report, usage=state["usage"], tool_records=records)
    earlier = (state.get("good") or {}).get("artifact_id")
    if earlier and earlier != state["artifact_id"]:
        shutil.rmtree(hooks.revision_dir(earlier), ignore_errors=True)
        shutil.rmtree(draft_dir(earlier), ignore_errors=True)
    good = {"ops": state["ops"], "result": result, "manifest": manifest, "report": report,
            "answer": state.get("answer"), "decision": state.get("decision"), "artifact_id": state["artifact_id"]}
    return {"report": report, "builds": builds, "builds_key": key, "iterations": report["verification"]["iterations"],
            "tool_records": records, "tool_results": [], "good": good}


def summary(state, report):
    failures = failing(report)
    return {"compile": state["compiles"], "status": report["status"],
            "failed": [row.get("rule_id") or row["code"] for row in failures][:12],
            "operations": [op.tool for op in state["ops"]][:12]}


def can_repair(state):
    return bool(state["req"].prompt and not state["req"].operations and state["compiles"] < MAX_COMPILES)


def after_verify(state):
    if failing(state["report"]) and can_repair(state):
        return "repair"
    return "approve" if state.get("pending_approval") else "finish"


async def approve(state):
    """Ask once before overwriting hand edits, with the verification result of the candidate."""
    from .runner import verification_note
    note = verification_note(state["report"])
    summary = " ".join(filter(None, [state.get("answer"), note]))[:1600]
    proposal = {**state["pending_approval"], "verification": state["report"].get("verification")}
    state["hooks"].request_approval(state["job"].id, proposal, summary)
    return {"outcome": "approval"}


def after_compile(state):
    return "repair" if state.get("error") else "verify"


async def repair(state):
    """Repair kernel errors or failed tests with the AI, then with deterministic engineering rules."""
    job, hooks = state["job"], state["hooks"]
    error = state.get("error")
    report = state.get("report") if not error else None
    failures = failing(report) if report else []
    restored = {}
    if error and (not provider_mode(state) or not state.get("plan") or state["compiles"] >= MAX_COMPILES
                  or state["ai_repairs"] >= MAX_AI_REPAIRS):
        state = restore_good(state, error)
        restored = {key: state.get(key) for key in GOOD_KEYS}
        error, failures = None, failing(state["report"])
    if not error and not failures:
        return restored
    hooks.progress(job.id, "Repairing design", message=(error or "; ".join(
        f"{row.get('rule_id') or row['code']}: {row['message']}" for row in failures))[:240])
    ops, answer, usage = list(state["ops"]), state.get("answer"), state["usage"]
    new_ops, used_ai = None, False
    geometry_never_compiled = bool(error) and not state.get("good") and not state["spec"].graph.components
    if provider_mode(state) and state["ai_repairs"] < MAX_AI_REPAIRS and within_budget(state) and not (
            geometry_never_compiled and state["ai_repairs"] >= 1):
        used_ai = True
        context = {**state["context"], "failed_plan": [op.model_dump(mode="json") for op in ops],
                   "current_design": state["result"].model_dump(mode="json") if state.get("result") and not error else None}
        if error:
            context.update(error=error[:900], repair_instruction="Repair the tool arguments while preserving the requested requirements.")
        else:
            context.update(failed_tests=[{k: row.get(k) for k in ("rule_id", "code", "message", "actual", "expected", "unit")}
                                         for row in failures][:12],
                           repair_instruction="Return the complete operation list for the original request, "
                                              "changed so every failed verification test passes.")
        try:
            repaired, _, _, extra = await hooks.bounded(agent.generate(context, state["name"], state["model"]), PROVIDER_TIMEOUT, job.id, PROVIDER_LATE)
            usage = add_usage(state, extra)
            guarded, _ = guard_tools(state, repaired, not state["spec"].graph.components)
            candidate = composed(state, ops, complete_case_ops(state, list(guarded.operations)))
            if candidate and any(op.tool == "create_system_product" for op in ops) and not any(
                    op.tool == "create_system_product" for op in candidate):
                # A repair may change the synthesized product but never drop it: that removes requested functions.
                candidate = None
            if candidate and [op.model_dump() for op in candidate] != [op.model_dump() for op in ops]:
                new_ops, answer = candidate, repaired.message
        except ValueError:
            pass
    if new_ops is None and error and not state.get("good") and not state["spec"].graph.components:
        # The AI's own geometry never compiled. A supported template for the request is a sound starting point.
        fallback = local_plan(state["spec"], state["req"].prompt)
        if fallback.operations and can_repair(state):
            new_ops = fallback.operations
            answer = ("My custom geometry for this did not form a valid solid, so I started from the closest "
                      f"proven template instead. {fallback.message}")
    if new_ops is None and error:
        # The AI could not produce a valid plan. Continue from the last compiled candidate instead of failing.
        state = restore_good(state, error)
        restored = {key: state.get(key) for key in GOOD_KEYS}
        ops, answer = list(state["ops"]), state.get("answer")
    if new_ops is None:
        locked = bool(re.search(MATERIAL_WORDS, (state["req"].prompt or "").casefold()))
        fixed = repair_operations(state["result"], state["manifest"].get("verification", []), lock_material=locked)
        if not fixed:
            return {**restored, "usage": usage, "outcome": "exhausted"}
        repairs, notes, replaced = fixed
        candidate = [op for op in ops if op.tool not in replaced or op.tool == "set_dimensions"] + repairs
        try:
            # A repair that no longer changes the design ends the loop instead of recompiling the same candidate.
            unchanged = trial_edit(state, candidate)[0].model_dump(exclude={"engineering", "schema_version", "assumptions"}) ==                 state["result"].model_dump(exclude={"engineering", "schema_version", "assumptions"})
        except ValueError:
            unchanged = True
        if unchanged or len(candidate) > 12:
            return {**restored, "usage": usage, "outcome": "exhausted"}
        new_ops = candidate
        base = (answer or "").split(" Verification repair:")[0]
        notes = list(dict.fromkeys([*state.get("repair_notes", []), *notes]))
        answer = f"{base} Verification repair: {' '.join(notes)}".strip()[:1600]
        state = {**state, "repair_notes": notes}
    decision = Decision(message=(answer or "Repaired design.")[:1600], operations=new_ops[:12],
                        engineering=state["decision"].engineering if state.get("decision") else None)
    agent.checkpoint(job.id, decision=decision.model_dump(mode="json"), usage=usage)
    return {"ops": decision.operations, "decision": decision, "answer": decision.message, "usage": usage,
            "ai_repairs": state["ai_repairs"] + used_ai, "repair_notes": state.get("repair_notes", []),
            "error": None}


# Fields of the last verified candidate. A repair that gives up publishes these instead of the failed attempt.
GOOD_KEYS = ("ops", "result", "manifest", "report", "answer", "decision", "artifact_id", "error")


def restore_good(state, error):
    """Return to the last candidate that compiled and verified, or fail with the kernel error."""
    good = state.get("good")
    if not good or not can_repair(state):
        raise ValueError(error)
    return {**state, **good, "error": None}


def trial_edit(state, ops):
    base, rest, _ = from_library(state, state["spec"], ops)
    return edit(base, rest)


def composed(state, previous, candidate):
    """Use the repair as a complete plan when it applies. Otherwise apply it on top of the previous plan."""
    if not candidate:
        return candidate
    try:
        trial_edit(state, candidate)
        return candidate
    except ValueError:
        pass
    keep = [op for op in previous if not (op.tool == "set_case_parameters" and any(
        new.tool == "set_case_parameters" for new in candidate))]
    combined = [*keep, *[op for op in candidate if not (op.tool == "use_library_design" and keep
                                                        and keep[0].tool == "use_library_design")]]
    if len(combined) > 12:
        return candidate
    try:
        trial_edit(state, combined)
        return combined
    except ValueError:
        return candidate


def after_repair(state):
    if state.get("outcome") == "exhausted":
        return "approve" if state.get("pending_approval") else "finish"
    return "apply"


async def finish(state):
    return {"outcome": "built"}


def build_graph():
    graph = StateGraph(State)
    for name, node in (("understand", understand), ("research", research), ("design", design), ("respond", respond),
                       ("apply", apply), ("plan_tests", plan_tests), ("compile", compile_step), ("verify", verify),
                       ("repair", repair), ("approve", approve), ("finish", finish)):
        graph.add_node(name, node)
    graph.add_edge(START, "understand")
    graph.add_edge("understand", "research")
    graph.add_edge("research", "design")
    graph.add_conditional_edges("design", triage, {"respond": "respond", "apply": "apply"})
    graph.add_edge("respond", END)
    graph.add_conditional_edges("apply", after_apply, {"repair": "repair", "plan_tests": "plan_tests"})
    graph.add_edge("plan_tests", "compile")
    graph.add_conditional_edges("compile", after_compile, {"repair": "repair", "verify": "verify"})
    graph.add_conditional_edges("verify", after_verify, {"repair": "repair", "finish": "finish", "approve": "approve"})
    graph.add_edge("approve", END)
    graph.add_conditional_edges("repair", after_repair, {"apply": "apply", "finish": "finish", "approve": "approve"})
    graph.add_edge("finish", END)
    return graph.compile()


GRAPH = build_graph()


async def run(**inputs):
    return await GRAPH.ainvoke(inputs, {"recursion_limit": 60})
