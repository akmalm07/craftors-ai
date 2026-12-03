"""Openly licensed third-party designs that seed the design library unchanged.

Each design is listed in reference_designs/catalog.json with its source, license, copyright and the SHA-256 of
every file. Files are verified, copied into the project's upload store and compiled as imported parts, so the
library holds the publisher's geometry rather than a recreation.
"""
import hashlib
import json
import shutil
from functools import cache
from pathlib import Path

from sqlalchemy import select

from .db import Project, Revision, Session, uid
from .schema import Component, ProductSpec

ROOT = Path(__file__).parent / "reference_designs"
PREFIX = "ref:"


@cache
def catalog():
    return {row["key"]: row for row in json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))["designs"]}


def reference_for(example_key):
    """The catalog entry for a reference project's example_key, or None."""
    if example_key and example_key.startswith(PREFIX):
        return catalog().get(example_key[len(PREFIX):])
    return None


def provenance(entry):
    """The attribution kept with every library document and shown to users."""
    source = entry["source"]
    return {key: source[key] for key in ("title", "url", "license", "license_url", "copyright", "retrieved")} | {
        "modified": False}


def source_bytes(part):
    data = (ROOT / part["file"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != part["sha256"]:
        raise ValueError(f"{part['file']} does not match its catalog checksum.")
    return data


def spec_for(entry, sources):
    source = entry["source"]
    parts = [Component(id=part["id"], name=part["name"], shape="import", source=sources[part["id"]],
                       material=entry.get("material", "PLA")) for part in entry["parts"]]
    return ProductSpec(
        name=entry["name"][:100], family="custom", description=entry["description"],
        requirements=[f"Reference design: {source['title']}"[:260]],
        assumptions=[f"Source: {source['url']} ({source['license']}). {source['copyright']}"[:260],
                     *[note[:260] for note in entry.get("notes", [])]][:16],
        graph={"components": [part.model_dump(mode="json") for part in parts]})


def stage(entry, project_id):
    """Copy verified files into the project's upload store. Returns {part id: stored source name}."""
    from .runner import project_uploads
    location = project_uploads(project_id)
    location.mkdir(parents=True, exist_ok=True)
    sources = {}
    for part in entry["parts"]:
        data = source_bytes(part)
        name = f"{part['sha256']}.{Path(part['file']).suffix.lower().lstrip('.')}"
        if not (location / name).exists():
            (location / name).write_bytes(data)
        sources[part["id"]] = name
    return sources


async def seed_references():
    """Create one public project per catalog design that is not seeded yet. Returns the number created."""
    from .runner import compile_revision
    created = 0
    for key, entry in catalog().items():
        with Session() as db:
            if db.scalar(select(Project.id).where(Project.example_key == PREFIX + key)):
                continue
        project_id, revision_id = uid(), uid()
        try:
            spec = spec_for(entry, stage(entry, project_id))
            manifest = await compile_revision(spec, revision_id, project_id)
        except Exception:
            from .runner import project_uploads
            shutil.rmtree(project_uploads(project_id), ignore_errors=True)
            raise
        with Session.begin() as db:
            db.add(Project(id=project_id, name=entry["name"][:100], description=entry["description"][:600],
                           example_key=PREFIX + key, head_id=revision_id))
            db.flush()
            db.add(Revision(id=revision_id, project_id=project_id, artifact_id=revision_id,
                            instruction=f"Import {entry['source']['title']} unchanged",
                            design=spec.model_dump(mode="json"), manifest=manifest, operations=[],
                            provider="reference"))
        created += 1
        print(f"Seeded reference design {entry['name']}.", flush=True)
    return created


def copy_sources(source_project_id, target_project_id, design):
    """Copy the uploaded files an imported design needs from its library project into a new project."""
    from .runner import project_uploads
    names = {part.get("source") for part in design.get("graph", {}).get("components", []) if part.get("source")}
    if not names:
        return
    origin, target = project_uploads(source_project_id), project_uploads(target_project_id)
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        if (origin / name).is_file() and not (target / name).exists():
            shutil.copyfile(origin / name, target / name)
