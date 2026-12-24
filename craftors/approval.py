"""Ask before an AI change overwrites something a person edited by hand, and only then.

Every revision stores its parent, its author and its operations. Walking that lineage gives the last author of each
value, so nothing extra has to be tracked. An edit made with the Manual tools belongs to the person until another
change they allowed replaces it. Typed chat commands and starting a design from a template are not hand edits.
"""
import hashlib
import json

from sqlalchemy import select

from .db import Revision
from .schema import Component, ProductSpec

FIELDS = {
    "name": "name", "shape": "geometry type", "material": "material", "color": "color",
    "position": "position", "rotation": "rotation", "dimensions": "dimensions",
    "catalog_id": "catalog part", "source": "imported geometry", "printable": "printable setting",
}
OPTIONS = {"mounts": "Mounting holes", "ventilation": "Ventilation", "connector_side": "Connector side"}
# Tools that lay out a whole product. Their values come from the template and not from the person.
TEMPLATES = {"create_project_specification", "create_pico_temperature_monitor", "create_device_case",
             "create_electronics_enclosure", "create_system_product", "use_library_design"}
# Tools that put a new part in the assembly. Other tools may add parts such as screws as a side effect.
ADDS = {"create_component", "create_primitive", "place_hardware_component", "add_module", "fit_lid"}
# On a part added by hand these are the tool's starting values, not choices.
STARTING = {"name", "color", "printable"}


def values(spec):
    """Every value a person can edit, by key. Features and wires are counted one by one, so adding one leaves the rest."""
    out = {}
    for part in spec.graph.components:
        out["part", part.id, "present"] = True
        for field in FIELDS:
            out["part", part.id, field] = getattr(part, field)
        if part.case:
            out.update({("part", part.id, f"case.{key}"): value for key, value in part.case.model_dump().items()})
        for feature in part.features:
            key = "feature", part.id, feature.model_dump_json()
            out[key] = out.get(key, 0) + 1
    for row in spec.parameters:
        out["size", row.key] = row.value
    for field in OPTIONS:
        out["option", field] = getattr(spec, field)
    for link in spec.graph.connections:
        out["wire", *(str(value) for value in link.model_dump().values())] = True
    for study in spec.motion_studies:
        out["study", study.component_id, study.kind] = study.model_dump_json()
    return out


def differences(before, after):
    return {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}


def words(value):
    if isinstance(value, dict):
        return set().union(*map(words, value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*map(words, value)) if value else set()
    return {value} if isinstance(value, str) else set()


def edited_by_hand(operations, before, after):
    """The changed keys the person set, without the side effects on parts they did not touch."""
    tools = {op.get("tool") for op in operations}
    if not operations or tools & TEMPLATES:
        return set()
    named, chosen = words(operations), set()
    for key in differences(before, after):
        if key[0] not in {"part", "feature"}:
            chosen.add(key)
            continue
        present = "part", key[1], "present"
        if present not in before:
            starting = key[0] == "part" and (key[2] in STARTING or
                                             key[2] in Component.model_fields and
                                             after[key] == Component.model_fields[key[2]].default)
            if tools & ADDS and not starting:
                chosen.add(key)
        elif key[1] in named:
            chosen.add(key)
    return chosen


def hand_edits(db, revision_id):
    """Keys whose current value a person set by hand, at this revision."""
    chain, seen = [], set()
    while revision_id and revision_id not in seen:
        seen.add(revision_id)
        row = db.execute(select(Revision.parent_id, Revision.provider, Revision.operations, Revision.design)
                         .where(Revision.id == revision_id)).first()
        if row is None:
            break
        chain.append((revision_id, row))
        revision_id = row.parent_id
    if not chain:
        return set()
    # A copied project starts with one revision, which carries the edits made before the copy.
    manifest = db.scalar(select(Revision.manifest).where(Revision.id == chain[-1][0])) or {}
    mine, before = {tuple(key) for key in manifest.get("hand_edits", [])}, {}
    for _, row in reversed(chain):
        after = values(ProductSpec.model_validate(row.design))
        mine -= differences(before, after) if before else set()
        if row.provider == "manual":
            mine |= edited_by_hand(row.operations, before, after)
        before = after
    return mine


def text(value):
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return " × ".join(text(item) for item in value)
    return str(value)


def edit_summary(before, after, operations):
    """A history entry for a manual edit, such as "Width: 95 → 100 mm". Falls back to the tool names."""
    old, new = values(before), values(after)
    names, rows = {part.id: part.name for part in after.graph.components}, []
    for key in sorted(edited_by_hand(operations, old, new)):
        change = f"{text(old.get(key))} → {text(new.get(key))}"
        if key[0] == "size":
            rows.append(f"{key[1].replace('_', ' ').capitalize()}: {change} mm")
        elif key[0] == "option":
            rows.append(f"{OPTIONS[key[1]]}: {change}")
        elif key[0] == "part" and key[2] in FIELDS and ("part", key[1], "present") in old and key[1] in names:
            rows.append(f"{names[key[1]]} {FIELDS[key[2]]}: {change}")
    tools = list(dict.fromkeys(op["tool"].replace("_", " ") for op in operations))
    return ("; ".join(rows) or ", ".join(tools).capitalize())[:300]


def proposal_for(before, after, mine):
    """What the change would overwrite among the person's own edits, or None when it touches none of them."""
    old, new = values(before), values(after)
    names = {part.id: part.name for part in [*after.graph.components, *before.graph.components]}
    conflicts = sorted(mine & differences(old, new))
    groups = {}

    def note(key, name, change):
        rows = groups.setdefault(key, {"id": key, "name": name, "changes": []})["changes"]
        if change not in rows:
            rows.append(change)

    for key in conflicts:
        kind, was, now = key[0], old.get(key), new.get(key)
        if kind == "size":
            note("dimensions", "Dimensions", f"{key[1].replace('_', ' ').capitalize()}: {text(was)} → {text(now)} mm")
        elif kind == "option":
            note("options", "Enclosure options", f"{OPTIONS[key[1]]}: {text(was)} → {text(now)}")
        elif kind == "wire":
            note("wiring", "Wiring", "Puts back a wire you removed" if now else "Removes or changes a wire you set")
        elif kind == "study":
            note(key[1], names.get(key[1], key[1]), "Changes the motion study you saved")
        elif kind == "feature":
            if ("part", key[1], "present") in old and ("part", key[1], "present") in new:
                note(key[1], names[key[1]], "Changes a hole, cut or shape you edited")
        elif key[2] == "present":
            note(key[1], names[key[1]], "Puts back a part you deleted" if now else "Removes this part")
        elif ("part", key[1], "present") in old and ("part", key[1], "present") in new:
            label = FIELDS.get(key[2]) or key[2].removeprefix("case.").replace("_", " ")
            note(key[1], names[key[1]], f"{label.capitalize()}: {text(was)} → {text(now)}")
    # Edits to a part that is now removed are covered by its own row.
    for key in conflicts:
        if key[0] in {"part", "feature"} and ("part", key[1], "present") not in new and key[1] in names:
            note(key[1], names[key[1]], "Removes this part")
    if not groups:
        return None
    # Consent covers exactly the values shown, so a later repair elsewhere does not ask again.
    shown = json.dumps([[*key, text(old.get(key)), text(new.get(key))] for key in conflicts], ensure_ascii=False)
    return {"id": hashlib.sha256(shown.encode()).hexdigest(), "parts": list(groups.values())}
