"""Project-scoped requirement records and retrieval over engineering history."""

from sqlalchemy import func, select

from .db import Job, Message, ProjectRequirement, Revision
from .engineering_types import RequirementInput
from .knowledge import ranked


def requirement_record(row, replaced=()):
    return {
        **row.data, "id": row.id, "status": "superseded" if row.id in replaced else row.status,
        "supersedes": row.supersedes, "source_message_id": row.source_message_id,
        "revision_id": row.revision_id, "created_at": row.created_at.isoformat(),
    }


def requirements(db, project_id):
    rows = list(db.scalars(select(ProjectRequirement).where(ProjectRequirement.project_id == project_id)
                          .order_by(ProjectRequirement.created_at, ProjectRequirement.id)))
    replaced = {row.supersedes for row in rows}
    return [requirement_record(row, replaced) for row in rows]


def add_requirement(db, project, data: RequirementInput, *, status="confirmed", source_message_id=None):
    if not data.text.strip():
        raise ValueError("Enter a requirement.")
    if data.supersedes:
        previous = db.get(ProjectRequirement, data.supersedes)
        if not previous or previous.project_id != project.id:
            raise ValueError("The requirement to supersede is missing.")
        already_replaced = db.scalar(select(ProjectRequirement.id).where(ProjectRequirement.supersedes == previous.id))
        if already_replaced:
            raise ValueError("This requirement was already superseded. Refresh and edit the current requirement.")
        if status != "confirmed":
            raise ValueError("Only a user can supersede a requirement.")
    source_id = source_message_id or data.source_message_id
    if source_id:
        source = db.get(Message, source_id)
        if not source or source.project_id != project.id or source.role != "user":
            raise ValueError("The source must be a user message in this project.")
    body = data.model_dump(exclude={"supersedes", "source_message_id"})
    body["text"] = body["text"].strip()
    if data.parameter and data.value is None:
        raise ValueError("A typed requirement needs a value.")
    if data.parameter in {"width", "depth", "height", "wall"} and (
        isinstance(data.value, bool) or not isinstance(data.value, (int, float)) or not 0 < data.value <= 2000
    ):
        raise ValueError("Enter a dimension in millimeters between 0 and 2,000.")
    if data.parameter in {"material", "profile_id"} and (
        not isinstance(data.value, str) or not data.value.strip() or data.comparison != "eq"
    ):
        raise ValueError("Material and manufacturer requirements need an exact text value.")
    if status != "confirmed":
        for existing in db.scalars(select(ProjectRequirement).where(ProjectRequirement.project_id == project.id)):
            if existing.data["text"].casefold() == body["text"].casefold():
                return existing
    row = ProjectRequirement(project_id=project.id, status=status, data=body, source_message_id=source_id,
                             supersedes=data.supersedes, revision_id=project.head_id)
    db.add(row)
    db.flush()
    return row


def context_memory(db, project_id, prompt):
    all_requirements = requirements(db, project_id)
    query = select(Message).where(Message.project_id == project_id)
    recent = list(db.scalars(query.order_by(Message.created_at.desc(), Message.id.desc()).limit(12)))
    candidates = []
    recent_ids = {m.id for m in recent}
    messages = query
    if db.bind.dialect.name == "postgresql" and prompt.strip():
        terms = func.plainto_tsquery("simple", prompt)
        vector = func.to_tsvector("simple", Message.content)
        matching = messages.where(vector.op("@@")(terms)).order_by(func.ts_rank_cd(vector, terms).desc()).limit(120)
        candidates.extend({"id": m.id, "kind": "message", "text": m.content[:2000]} for m in db.scalars(matching)
                          if m.id not in recent_ids)
    existing_ids = recent_ids | {item["id"] for item in candidates}
    candidates.extend({"id": m.id, "kind": "message", "text": m.content[:2000]}
                      for m in db.scalars(messages.order_by(Message.created_at.desc()).limit(1500)) if m.id not in existing_ids)
    revisions = db.scalars(select(Revision).where(Revision.project_id == project_id)
                           .order_by(Revision.created_at.desc()).limit(100))
    for revision in revisions:
        candidates.append({"id": revision.id, "kind": "revision", "text": revision.instruction[:2000]})
        for finding in revision.manifest.get("engineering_report", {}).get("findings", []):
            candidates.append({"id": finding["id"], "kind": "finding", "revision_id": revision.id,
                               "text": f'{finding["code"]} {finding["message"]}'})
    jobs = db.scalars(select(Job).where(Job.project_id == project_id).order_by(Job.created_at.desc()).limit(50))
    for job in jobs:
        for record in job.payload.get("checkpoint", {}).get("tool_records", []):
            candidates.append({"id": job.id, "kind": "tool", "text": f'{record["tool"]} {record["result"]}'[:1600]})
    return {
        "requirements": [item for item in all_requirements if item["status"] != "superseded"],
        "conversation": [{"id": m.id, "role": m.role, "content": m.content[:3000]} for m in reversed(recent)],
        "episodes": ranked(prompt, candidates, limit=8),
    }

