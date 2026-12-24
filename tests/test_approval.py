"""An AI change asks for consent only when it overwrites something a person edited by hand."""
import pytest
from sqlalchemy import select

from craftors.approval import edit_summary, hand_edits, proposal_for
from craftors.db import Project, Revision, Session, User, uid
from craftors.designs import edit
from craftors.schema import Operation, ProductSpec


class Lineage:
    """Saved revisions without compiling CAD: each step stores its design, author and operations like a worker does."""

    def __init__(self):
        self.head, self.spec = None, ProductSpec(name="Lineage")
        with Session.begin() as db:
            owner, self.project = uid(), uid()
            db.add(User(id=owner))
            db.flush()
            db.add(Project(id=self.project, owner_id=owner, name="Lineage"))

    def change(self, *operations):
        return edit(self.spec, [Operation(**op) for op in operations])[0]

    def save(self, provider, *operations):
        self.spec = self.change(*operations)
        with Session.begin() as db:
            row = Revision(id=uid(), project_id=self.project, parent_id=self.head, artifact_id=uid(), instruction="step",
                           design=self.spec.model_dump(mode="json"), manifest={}, provider=provider,
                           operations=[Operation(**op).model_dump(mode="json") for op in operations])
            db.add(row)
            self.head = row.id
        return self

    def ask(self, *operations):
        with Session() as db:
            return proposal_for(self.spec, self.change(*operations), hand_edits(db, self.head))


STAND = {"tool": "create_project_specification", "family": "stand"}
HOLE = {"tool": "apply_boolean_operation", "component_id": "block",
        "feature": {"operation": "hole", "combine": "difference", "radius": 2, "dimensions": [10, 10, 40]}}
BLOCK = {"tool": "create_component", "component": {"id": "block", "name": "Block", "shape": "custom",
                                                   "features": [{"operation": "box", "dimensions": [40, 30, 20]}]}}


def width(value):
    return {"tool": "set_dimensions", "parameters": {"width": value}}


def paint(color):
    return {"tool": "set_part_color", "component_id": "stand", "color": color}


@pytest.fixture
def line(initialized):
    return Lineage()


@pytest.mark.parametrize("author", ["openai", "local", "manual"])
def test_a_design_nobody_edited_never_asks(line, author):
    line.save(author, STAND)
    assert line.ask(width(120), paint("#ff0000")) is None


def test_only_the_edited_value_is_protected(line):
    line.save("openai", STAND).save("manual", width(100))
    assert line.ask(paint("#ff0000")) is None
    assert line.ask(width(100)) is None
    proposal = line.ask(width(120), paint("#ff0000"))
    assert [row["changes"] for row in proposal["parts"]] == [["Width: 100 → 120 mm"]]


def test_an_allowed_change_is_not_asked_about_again(line):
    line.save("openai", STAND).save("manual", width(100)).save("openai", width(120))
    assert line.ask(width(130)) is None
    line.save("manual", width(110))
    assert line.ask(width(130))


def test_typed_commands_are_not_hand_edits(line):
    line.save("openai", STAND).save("local", width(100))
    assert line.ask(width(120)) is None


def test_adding_a_feature_keeps_the_hand_made_one_and_does_not_ask(line):
    line.save("openai", BLOCK).save("manual", HOLE)
    other = {**HOLE, "feature": {**HOLE["feature"], "at": [10, 0, 0]}}
    assert line.ask(other) is None
    index = len(line.spec.graph.components[0].features) - 1
    removed = line.ask({"tool": "delete_feature", "component_id": "block", "feature_index": index})
    assert "hole, cut or shape you edited" in removed["parts"][0]["changes"][0]


def test_removing_or_restoring_a_part_asks(line):
    line.save("manual", BLOCK)
    removal = line.ask({"tool": "delete_component", "component_id": "block"})
    assert removal["parts"][0]["name"] == "Block" and "Removes this part" in removal["parts"][0]["changes"]
    line.save("manual", {"tool": "delete_component", "component_id": "block"})
    assert line.ask(BLOCK)["parts"][0]["changes"] == ["Puts back a part you deleted"]


def test_consent_covers_the_shown_values_only(line):
    """A repair elsewhere keeps the consent; a different overwrite needs a new one."""
    line.save("openai", STAND).save("manual", width(100))
    first = line.ask(width(120))["id"]
    assert line.ask(width(120), paint("#00ff00"))["id"] == first
    assert line.ask(width(121))["id"] != first


def test_a_copied_project_remembers_hand_edits(line):
    line.save("openai", STAND).save("manual", width(100))
    with Session.begin() as db:
        source = db.scalar(select(Revision).where(Revision.id == line.head))
        copy = Revision(id=uid(), project_id=line.project, artifact_id=uid(), instruction="Copied", design=source.design,
                        manifest={"hand_edits": sorted(map(list, hand_edits(db, source.id)))}, operations=[], provider="manual")
        db.add(copy)
        line.head = copy.id
    assert line.ask(width(120)) and line.ask(paint("#ff0000")) is None


def test_history_says_what_a_manual_edit_changed(line):
    line.save("openai", STAND)
    old = next(row for row in line.spec.parameters if row.key == "width")
    after = line.change(width(100))
    assert edit_summary(line.spec, after, [width(100)]) == f"{old.key.capitalize()}: {old.value:g} → 100 mm"
    assert edit_summary(line.spec, line.change(BLOCK), [BLOCK]) == "Create component"
