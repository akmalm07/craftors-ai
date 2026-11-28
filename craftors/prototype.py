"""Write revision-scoped prototype handoff artifacts using compiled outputs."""
import csv
import json
from zipfile import ZIP_DEFLATED, ZipFile


def prototype_package(spec, manifest, directory, cache):
    report = manifest["engineering_report"]
    def add_json(archive, name, value):
        archive.writestr(name, json.dumps(value, indent=2, ensure_ascii=False))
    with ZipFile(directory / "prototype.zip", "w", ZIP_DEFLATED) as archive:
        add_json(archive, "product-specification.json", spec.model_dump(mode="json"))
        add_json(archive, "requirements.json", report["requirements"])
        assumptions = [item for item in report["requirements"] if item["category"] == "assumption"]
        if assumptions or spec.assumptions:
            add_json(archive, "assumptions.json", {"records": assumptions, "design": spec.assumptions})
        add_json(archive, "validation/report.json", report)
        archive.writestr("validation/report.md", f'# {report["status"]}\n\n' + "\n".join(
            f'- {entry["status"]} {entry["code"]} — {entry["message"]}' for entry in report["findings"]))
        add_json(archive, "validation/engineering-evidence.json",
                 {"geometry": manifest.get("geometry_evidence", {}), "builds": report["builds"]})
        if report["sources"]:
            add_json(archive, "sources/engineering-references.json", report["sources"])
        if spec.engineering.profile_id:
            add_json(archive, "manufacturing/manufacturing-profile.json", {
                "selected": spec.engineering.profile_id, "evaluations": report["compatibility"]})
        if spec.engineering.assembly_steps:
            archive.writestr("manufacturing/assembly-instructions.md", "# Draft assembly sequence\n\n"
                             + "\n".join(f"{i}. {step}" for i, step in enumerate(spec.engineering.assembly_steps, 1)))
        for extension in manifest["exports"]:
            archive.write(directory / f"assembly.{extension}", f"mechanical/assembly.{extension}")
        components = {part.id: part for part in spec.graph.components}
        for entry in manifest["components"]:
            for extension in ("step", "stl", "3mf"):
                if extension in entry["formats"]:
                    group = "printable" if extension in {"stl", "3mf"} and components[entry["id"]].printable else "parts"
                    archive.write(cache / entry["artifact_key"] / f"model.{extension}",
                                  f'mechanical/{group}/{entry["id"]}.{extension}')
        if spec.graph.connections:
            add_json(archive, "electronics/wiring-diagram.json", [wire.model_dump() for wire in spec.graph.connections])
        if manifest["bom"]:
            from io import StringIO
            buffer = StringIO()
            writer = csv.DictWriter(buffer, fieldnames=list(manifest["bom"][0]))
            writer.writeheader()
            for row in manifest["bom"]:
                writer.writerow({key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                                 else value for key, value in row.items()})
            archive.writestr("electronics/bom.csv", buffer.getvalue())
        for subsystem in ("firmware", "software"):
            for file in sorted((directory / subsystem).rglob("*")):
                if file.is_file():
                    archive.write(file, file.relative_to(directory).as_posix())
        if (directory / "firmware" / "flashing-instructions.md").is_file():
            archive.write(directory / "firmware" / "flashing-instructions.md", "testing/functional-test-plan.md")
            add_json(archive, "testing/test-results.json", report["builds"])

