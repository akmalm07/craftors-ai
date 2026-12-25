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
        for subsystem in ("firmware", "software", "electronics"):
            for file in sorted((directory / subsystem).rglob("*")):
                if file.is_file():
                    archive.write(file, file.relative_to(directory).as_posix())
        if spec.engineering.system:
            system_files(archive, spec, report, add_json)
        if (directory / "firmware" / "flashing-instructions.md").is_file():
            archive.write(directory / "firmware" / "flashing-instructions.md", "testing/functional-test-plan.md")
            add_json(archive, "testing/test-results.json", report["builds"])



SECTIONS = [("FAIL", "Failed: must be fixed"), ("PASS", "Verified by computation"),
            ("UNKNOWN", "Not verified here"), ("WARNING", "Warnings"),
            ("PHYSICAL_TEST_REQUIRED", "Assumptions and physical tests required before production")]


def feasibility(report):
    """Separate what the software proved from what it assumed and what only a bench test can show."""
    lines = [f"# Engineering feasibility: {report['status']}", "",
             "Computational checks prove geometry, wiring, budgets and logic against stated part data. They do not "
             "prove the physical product works: every item in the last section needs a bench test.", ""]
    for status, title in SECTIONS:
        rows = [row for row in report["findings"] if row["status"] == status]
        if not rows:
            continue
        lines += [f"## {title} ({len(rows)})", ""]
        for row in rows:
            extra = " ".join(part for part in (
                f"Measured {row['actual']}{(' ' + row['unit']) if row.get('unit') else ''}." if "actual" in row and
                not isinstance(row["actual"], (dict, list)) else "",
                f"Evidence: {row['evidence']}" if row.get("evidence") else "",
                f"Source: {row['source_url']}" if row.get("source_url") else "") if part)
            lines.append(f"- **{row['code']}** {row['message']} {extra}".rstrip())
        lines.append("")
    return "\n".join(lines)


def system_files(archive, spec, report, add_json):
    import csv as csvlib
    from io import StringIO
    from .system import pin_rows, synthesize
    plan = synthesize(spec.engineering.system)
    add_json(archive, "engineering-specification.json", {
        "request": spec.engineering.system.model_dump(mode="json"),
        **{key: plan[key] for key in ("requirements", "parts", "pins", "nets", "i2c", "power", "firmware", "layout",
                                      "assumptions")}})
    rows = pin_rows(plan)
    buffer = StringIO()
    writer = csvlib.DictWriter(buffer, fieldnames=["net", "from", "to", "mode"])
    writer.writeheader()
    writer.writerows(rows)
    archive.writestr("electronics/pin-map.csv", buffer.getvalue())
    nets = {}
    for row in rows:
        nets.setdefault(row["net"], set()).update({row["from"], row["to"]})
    carrier = plan["layout"].get("carrier")
    archive.writestr("electronics/wiring.md", "\n".join(
        ["# Wiring", "", "Generated from the engineering specification. The firmware's config.h uses the same pins.",
         "", "| Net | Connects |", "|---|---|"] +
        [f"| {net} | {', '.join(sorted(points))} |" for net, points in sorted(nets.items())] +
        (["", "The carrier board in electronics/pcb/ makes these connections in copper. Its cables.csv lists the wire from "
              "each header pin to its module."] if carrier else []) +
        ["", "Supply: USB 5 V into the DevKitC Micro-USB port. 3V3 loads draw from the board regulator; the servo "
             "(if any) from the 5V pin.", "",
         f"Power budget: USB peak {plan['power']['usb_peak_ma']} mA of {plan['power']['usb_limit_ma']:g} mA; "
         f"3V3 peak {plan['power']['rail_3v3_peak_ma']} mA of {plan['power']['rail_3v3_limit_ma']:g} mA. "
         f"{plan['power']['method']}"]))
    archive.writestr("validation/feasibility.md", feasibility(report))
    archive.writestr("README.md", "\n".join([
        f"# {spec.name}", "", spec.description, "",
        "| Folder | Contents |", "|---|---|",
        "| engineering-specification.json | The single source: requirements, parts, pins, nets, power, layout |",
        "| mechanical/ | STEP for CAD, STL and 3MF for printing, the assembly |",
        "| electronics/ | bom.csv with suppliers, pin-map.csv, wiring.md |",
        *(["| electronics/pcb/ | Carrier board: KiCad project, fabrication.zip, cables.csv, previews. Read its README first |"]
          if carrier else []),
        "| firmware/ | PlatformIO project for the ESP32, host tests, build report |",
        "| manufacturing/ | Assembly instructions |",
        "| validation/ | feasibility.md: verified, unverified, assumptions and bench tests |", ""]))
