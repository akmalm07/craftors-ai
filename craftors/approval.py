"""Describe an AI change to a saved assembly and bind consent to its candidate."""
import hashlib
import json


def proposal_for(before, after):
    original = {part.id: part for part in before.graph.components}
    updated = {part.id: part for part in after.graph.components}
    if not original:
        return None
    fields = {
        "name": "name", "shape": "geometry type", "material": "material", "color": "color",
        "position": "position", "rotation": "rotation", "dimensions": "dimensions",
        "catalog_id": "catalog part", "source": "imported geometry", "dependencies": "dependencies",
        "features": "solid features", "printable": "printable setting", "case": "case parameters",
    }
    changes = {}
    for key, part in original.items():
        if key not in updated:
            changes[key] = ["Remove component"]
            continue
        labels = []
        for field, label in fields.items():
            old, new = getattr(part, field), getattr(updated[key], field)
            if old == new:
                continue
            if field in {"features", "dependencies", "source"}:
                labels.append(f"Change {label}")
            elif field == "case" and old is not None and new is not None:
                labels.extend(f"Case {key.replace('_', ' ')}: {value} → {getattr(new, key)}"
                              for key, value in old.model_dump().items() if value != getattr(new, key))
            else:
                labels.append(f"{label.capitalize()}: {old if old is not None else 'default'} → {new if new is not None else 'default'}")
        if labels:
            changes[key] = labels

    old_params = {parameter.key: parameter.value for parameter in before.parameters}
    new_params = {parameter.key: parameter.value for parameter in after.parameters}
    dimensions = [f"{key.capitalize()}: {old_params.get(key, 'unset')} → {new_params.get(key, 'unset')} mm"
                  for key in sorted(old_params.keys() | new_params.keys()) if old_params.get(key) != new_params.get(key)]
    for key, part in original.items():
        attached_screw = part.catalog_id == "m3-screw" and part.id in {"screw-1", "screw-2", "screw-3", "screw-4"}
        if key in updated and (part.shape in {"stand", "base", "lid", "tray"} or attached_screw) and dimensions:
            changes.setdefault(key, []).extend(dimensions)
        if key in updated and part.shape in {"base", "lid"} and (
            (before.mounts, before.ventilation, before.connector_side) !=
            (after.mounts, after.ventilation, after.connector_side)
        ):
            changes.setdefault(key, []).append("Change enclosure features")

    def mounts(spec):
        return [(part.catalog_id, part.position, part.rotation) for part in spec.graph.components if part.catalog_id]

    if (before.mounts or after.mounts) and mounts(before) != mounts(after):
        for key, part in original.items():
            if part.shape == "base" and key in updated:
                changes.setdefault(key, []).append("Update mounting geometry for the hardware")
    old_links = {tuple(link.model_dump().values()) for link in before.graph.connections}
    new_links = {tuple(link.model_dump().values()) for link in after.graph.connections}
    for key in {endpoint for a, _, b, _ in old_links ^ new_links for endpoint in (a, b)} & original.keys():
        changes.setdefault(key, []).append("Change wiring")
    old_studies = {(study.component_id, study.kind): study for study in before.motion_studies}
    new_studies = {(study.component_id, study.kind): study for study in after.motion_studies}
    for (key, kind), study in old_studies.items():
        if study != new_studies.get((key, kind)) and key in updated:
            changes.setdefault(key, []).append(f"Change saved {'animation' if kind == 'animation' else 'gravity study'}")
    configuration = [label for field, label in {
        "firmware": "firmware target", "companion": "companion software", "protocol": "communication protocol",
        "pcb": "PCB specification", "power": "power budget",
    }.items() if getattr(before.engineering, field) != getattr(after.engineering, field)]
    if not changes and not configuration:
        return None
    candidate = json.dumps(after.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return {
        "id": hashlib.sha256(candidate.encode()).hexdigest(),
        "parts": [{"id": key, "name": part.name, "changes": changes[key]} for key, part in original.items() if key in changes],
        "configuration": configuration,
        "added": [part.name for key, part in updated.items() if key not in original],
    }
