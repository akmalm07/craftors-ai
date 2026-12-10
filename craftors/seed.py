import asyncio
import os

from sqlalchemy import select

from .db import Project, Revision, Session, uid
from .designs import EXAMPLES, template
from .runner import compile_revision
from .schema import Operation
from .designs import edit


async def seed():
    for key, (name, description) in EXAMPLES.items():
        with Session() as db:
            if db.scalar(select(Project.id).where(Project.example_key == key)):
                continue
        project_id, first, second = uid(), uid(), uid()
        spec = template(key)
        manifest = await compile_revision(spec, first, project_id)
        width = next(p.value for p in spec.parameters if p.key == "width")
        ops = [Operation(tool="set_dimensions", parameters={"width": width+4})]
        updated, _ = edit(spec, ops)
        latest = await compile_revision(updated, second, project_id, manifest)
        with Session.begin() as db:
            db.add(Project(id=project_id, name=name, description=description, example_key=key, head_id=second))
            db.flush()
            db.add(Revision(id=first, project_id=project_id, artifact_id=first, instruction="Compile initial example",
                            design=spec.model_dump(mode="json"), manifest=manifest, operations=[], provider="example"))
            db.add(Revision(id=second, project_id=project_id, parent_id=first, artifact_id=second,
                            instruction="Increase width by 4 mm", design=updated.model_dump(mode="json"),
                            manifest=latest, operations=[op.model_dump(mode="json") for op in ops], provider="example"))
        print(f"Seeded {name}.", flush=True)
    await seed_showcase()
    from .reference import seed_references
    await seed_references()
    if os.getenv("CRAFTORS_SEED_LIBRARY", "1") != "0":
        from .blueprints import publish
        created = await publish()
        if created:
            print(f"Published {created} verified library product(s).", flush=True)
    from .library import index_heads
    with Session.begin() as db:
        count = index_heads(db)
    if count:
        print(f"Indexed {count} design(s) in the library.", flush=True)


def same_design(stored, design):
    """True when a stored design matches, after filling in fields that later schema versions added."""
    from .schema import ProductSpec
    try:
        return ProductSpec.model_validate(stored).model_dump(mode="json") == design
    except ValueError:
        return False


async def seed_showcase():
    """Seed the multi-part showcase products (a quadcopter and a refractor) as public examples."""
    from .showcase import SHOWCASE, SPECS
    for key, make in SPECS.items():
        spec = make()
        design = spec.model_dump(mode="json")
        name, description = SHOWCASE[key]
        with Session() as db:
            project = db.scalar(select(Project).where(Project.example_key == key))
            head = db.get(Revision, project.head_id) if project and project.head_id else None
            if head and same_design(head.design, design):
                continue
            project_id = project.id if project else uid()
        # A changed showcase becomes a new immutable revision; the head advances only after it compiles.
        revision_id = uid()
        manifest = await compile_revision(spec, revision_id, project_id)
        with Session.begin() as db:
            if project is None:
                db.add(Project(id=project_id, name=name, description=description, example_key=key, head_id=None))
                db.flush()
            db.add(Revision(id=revision_id, project_id=project_id, artifact_id=revision_id,
                            instruction=f"Compile the {name.lower()} showcase", design=design,
                            manifest=manifest, operations=[], provider="example"))
            db.flush()
            row = db.get(Project, project_id)
            row.name, row.description, row.head_id = name, description, revision_id
        print(f"{'Updated' if project else 'Seeded'} {name}.", flush=True)


if __name__ == "__main__":
    asyncio.run(seed())

