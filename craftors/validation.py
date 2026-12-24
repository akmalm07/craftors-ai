"""Evaluate completed engineering evidence and explicit requirements."""
from datetime import date
import hashlib
import json
import math
import re
import time

from .catalog import CATALOG
from .engineering_types import Finding
from .knowledge import profiles
from .verification import readiness

REPORT_VERSION = 1
CODES = {
    "bounds": "MFG_MAX_BUILD_VOLUME_EXCEEDED",
    "nominal_wall": "MFG_MIN_WALL_THICKNESS_VIOLATED",
    "minimum_feature": "MFG_MIN_FEATURE_SIZE_VIOLATED",
    "moving_clearance": "MFG_INSUFFICIENT_CLEARANCE",
    "channel_clearance": "MFG_INSUFFICIENT_CLEARANCE",
    "trace_width": "ELEC_PCB_RULE_VIOLATION",
    "trace_spacing": "ELEC_PCB_RULE_VIOLATION",
}


def finding(code, status, category, message, **details):
    fingerprint = json.dumps([code, category, message, details], sort_keys=True, default=str)
    severity = {"PASS": "info", "NOT_APPLICABLE": "info", "FAIL": "error"}.get(status, "warning")
    return Finding(id=hashlib.sha256(fingerprint.encode()).hexdigest()[:16], code=code, status=status,
                   severity=severity, category=category, message=message, **details).model_dump(exclude_none=True)


def satisfies(actual, operator, expected):
    if operator == "fits":
        return all(a <= e + 1e-6 for a, e in zip(sorted(actual), sorted(expected)))
    if operator == "eq":
        if isinstance(actual, str) and isinstance(expected, str):
            return actual.casefold() == expected.casefold()
        return math.isclose(actual, expected, abs_tol=1e-6) if isinstance(actual, (int, float)) and isinstance(expected, (int, float)) else actual == expected
    return actual >= expected - 1e-6 if operator == "gte" else actual <= expected + 1e-6


def has_current_source(rule):
    if rule.get("verification") != "reviewed" or not rule.get("source_url") or not rule.get("section"):
        return False
    try:
        age = (date.today() - date.fromisoformat(rule.get("retrieved") or "")).days
    except ValueError:
        return False
    return 0 <= age <= 180


def evaluate_profile(profile, metrics, component_id=None, material=None):
    findings = []
    source_rule = next((rule for rule in profile["rules"] if has_current_source(rule)), None)
    if source_rule and material and profile["material"] and material.casefold() != profile["material"].casefold():
        findings.append(finding("MFG_UNSUPPORTED_MATERIAL", "FAIL", "manufacturing",
            "The part material differs from the material covered by this profile.",
            component_id=component_id, manufacturer=profile["manufacturer"], process=profile["process"],
            actual=material, expected=profile["material"], source_url=source_rule["source_url"],
            suggested_fixes=["Change the material or choose a matching manufacturing profile."], requires_user_approval=True))
    for rule in profile["rules"]:
        conditions = rule["conditions"]
        maximum = max(metrics["bounds"]) if metrics.get("bounds") else None
        if "maximum_dimension_lt_mm" in conditions and maximum is not None and maximum >= conditions["maximum_dimension_lt_mm"]:
            continue
        if "maximum_dimension_gt_mm" in conditions and maximum is not None and maximum <= conditions["maximum_dimension_gt_mm"]:
            continue
        applicable = all(metrics.get(key) == value for key, value in conditions.items() if not key.startswith("maximum_dimension_"))
        if any(key.startswith("maximum_dimension_") for key in conditions) and maximum is None:
            applicable = False
        actual = metrics.get(rule["parameter"])
        details = dict(component_id=component_id, manufacturer=profile["manufacturer"], process=profile["process"],
                       rule_id=rule["id"], actual=actual, expected=rule["value"], unit=rule["unit"],
                       source_url=rule.get("source_url"))
        parameter = rule["parameter"].replace("_", " ")
        if not has_current_source(rule):
            findings.append(finding("KNOWLEDGE_SOURCE_MISSING", "UNKNOWN", "manufacturing",
                                    f"Confirm the source and currency of the {parameter} rule.", **details))
        elif actual is None or not applicable or rule["operator"] == "review":
            findings.append(finding("MFG_MANUAL_REVIEW_REQUIRED", "UNKNOWN", "manufacturing",
                                    f"The {parameter} rule needs measurements or a manual applicability review.", **details))
        elif satisfies(actual, rule["operator"], rule["value"]):
            if rule["classification"] == "review":
                findings.append(finding("MFG_MANUAL_REVIEW_REQUIRED", "UNKNOWN", "manufacturing",
                                        f"The {parameter} is within the published reference. Service applicability needs review.", **details))
            else:
                findings.append(finding("MFG_RULE_MET", "PASS", "manufacturing",
                                        f"The measured {parameter} meets this profile rule.", **details))
        else:
            status = "FAIL" if rule["classification"] == "limit" else "WARNING"
            fixes = ["Adjust the affected geometry or select a different documented supplier profile."]
            if rule["parameter"] == "bounds":
                fixes.insert(0, "Review splitting the part or reducing its extent.")
            findings.append(finding(CODES.get(rule["parameter"], "MFG_MANUAL_REVIEW_REQUIRED"), status,
                "manufacturing", f"The part's {parameter} exceeds the profile constraint.", **details,
                evidence="Axis-aligned mesh extents tested over orthogonal orientations." if rule["parameter"] == "bounds"
                    else "Nominal design parameter or explicit measured PCB metric.",
                suggested_fixes=fixes, requires_user_approval=status == "FAIL"))
    return findings


def requirement_findings(spec, records, parts):
    values = {p.key: p.value for p in spec.parameters}
    values["profile_id"] = spec.engineering.profile_id
    materials = sorted({part.material for part in parts if part.printable})
    results = []
    for row in records:
        if row.get("category") in {"assumption", "rejected", "issue"}:
            continue
        key = row.get("parameter")
        actual = (materials[0] if len(materials) == 1 else materials or None) if key == "material" else values.get(key)
        expected = row.get("value")
        evidence = "Product specification parameter" if actual is not None else "No supported deterministic measurement."
        if actual is None or expected is None:
            status = "UNKNOWN"
        else:
            status = "PASS" if satisfies(actual, row.get("comparison", "eq"), expected) else "FAIL"
        if status == "UNKNOWN" and spec.engineering.system and key is None:
            from .system import requirement_match, synthesize
            matched = requirement_match(row["text"], synthesize(spec.engineering.system))
            if matched:
                status, evidence = matched
        results.append(finding({"PASS": "REQ_SATISFIED", "FAIL": "REQ_UNSATISFIED", "UNKNOWN": "REQ_UNVERIFIED"}[status],
            status, "requirements", row["text"], requirement_id=row["id"], actual=actual,
            expected=expected, unit="mm" if key in {"width", "depth", "height", "wall"} else None,
            evidence=evidence,
            requires_user_approval=status == "FAIL" and row["status"] == "confirmed",
            suggested_fixes=["Adjust the design or explicitly supersede the requirement."] if status == "FAIL" else []))
    confirmed = [row for row in records if row["status"] == "confirmed" and row.get("parameter")]
    for index, first in enumerate(confirmed):
        for second in confirmed[index + 1:]:
            if first["parameter"] != second["parameter"]:
                continue
            a, b = first["value"], second["value"]
            op_a, op_b = first["comparison"], second["comparison"]
            conflict = ((op_a == "eq" and not satisfies(a, op_b, b))
                        or (op_b == "eq" and not satisfies(b, op_a, a))
                        or (op_a == "gte" and op_b == "lte" and a > b)
                        or (op_a == "lte" and op_b == "gte" and a < b))
            if conflict:
                results.append(finding("REQ_CONFLICTING", "FAIL", "requirements",
                    f'Confirmed requirements for {first["parameter"]} conflict.', requirement_id=first["id"],
                    actual=a, expected=b, requires_user_approval=True, evidence=f'Second requirement: {second["id"]}'))
    return results


SHARED_PINS = {"gnd", "vcc", "v3v3", "3v3", "vin", "v5", "sda", "scl"}  # Supply rails and buses fan out.


def electronics_findings(spec, parts):
    results = []
    seen = set()
    lookup = {part.id: part for part in parts}
    for part in parts:
        if part.shape != "hardware" or part.catalog_id == "m3-screw":
            continue
        from .parts import sourcing
        source = sourcing(part.catalog_id)
        if not source["datasheet"] and not (source["manufacturer"] or "").startswith("Standard"):
            results.append(finding("KNOWLEDGE_SOURCE_MISSING", "UNKNOWN", "electronics",
                "The component is a reference envelope. Verify the actual part and pin specifications.",
                component_id=part.id, suggested_fixes=["Select a catalog component with a verified datasheet."]))
    for wire in spec.graph.connections:
        left, right = (wire.component_a, wire.pin_a), (wire.component_b, wire.pin_b)
        for pin in (left, right):
            if pin in seen and pin[1] not in SHARED_PINS:
                results.append(finding("ELEC_PIN_CONFLICT", "WARNING", "electronics",
                                       f"Multiple connections use {pin[0]}.{pin[1]}. Review the net assignment.", component_id=pin[0]))
            seen.add(pin)
        pins = [CATALOG.get(lookup[part].catalog_id, {}).get("pins", {}) for part, _ in (left, right)]
        if left[1] not in pins[0] or right[1] not in pins[1]:
            results.append(finding("ELEC_UNSUPPORTED_COMPONENT", "UNKNOWN", "electronics",
                                   f"Catalog evidence is missing for {left} or {right}.", component_id=left[0]))
            continue
        a, b = pins[0][left[1]], pins[1][right[1]]
        if a is not None and b is not None and abs(a - b) > .25:
            results.append(finding("ELEC_VOLTAGE_INCOMPATIBILITY", "FAIL", "electronics",
                "The connected catalog pins have incompatible nominal voltage levels.",
                component_id=left[0], actual=[a, b], unit="V", evidence=f"Catalog values for {left} and {right}.",
                suggested_fixes=["Review the parts and add suitable level conversion or regulation."]))
    return results


def requested_constraints(prompt):
    """Check explicit numeric input before interpreting it as a permissible artifact."""
    value = r"(\d+(?:\.\d+)?)"
    data = prompt.casefold()
    envelope = re.search(rf"{value}\s*[x×]\s*{value}\s*[x×]\s*{value}\s*mm\b", data)
    wall = re.search(rf"{value}\s*mm\s*(?:thick\s*)?walls?\b|walls?\s*(?:of|=|at)?\s*{value}\s*mm\b", data)
    voltage = re.search(rf"maximum\s+(?:of\s+)?{value}\s*v\s+to\s+(?:a\s+)?{value}\s*v", data)
    results = []
    if envelope:
        match = next((profile for profile in profiles() if profile["manufacturer"].casefold() in data
                      and re.search(rf"\b{re.escape(profile['process'].casefold())}\b", data)
                      and any(rule["parameter"] == "bounds" for rule in profile["rules"])), None)
        if match:
            metrics = {"bounds": [float(n) for n in envelope.groups()]}
            for row in evaluate_profile(match, metrics):
                if row["code"] == "MFG_MAX_BUILD_VOLUME_EXCEEDED":
                    results.append(finding(row["code"], row["status"], "manufacturing",
                        "The requested one-piece envelope exceeds this profile's orthogonal build extents.",
                        actual=row["actual"], expected=row["expected"], unit="mm", manufacturer=row["manufacturer"],
                        process=row["process"], source_url=row["source_url"], rule_id=row["rule_id"],
                        evidence="Comparison of dimensions explicitly requested in the prompt against the reviewed profile.",
                        suggested_fixes=row["suggested_fixes"], requires_user_approval=True))
    if wall and re.search(r"\bfdm\b", data):
        nominal = float(next(n for n in wall.groups() if n is not None))
        profile = next(p for p in profiles() if p["id"] == "xometry-fdm")
        rule = next(r for r in profile["rules"] if r["parameter"] == "nominal_wall")
        if nominal < rule["value"]:
            results.append(finding("MFG_MIN_WALL_THICKNESS_VIOLATED", "WARNING", "manufacturing",
                "The requested wall is below the published small-part FDM guideline.",
                actual=nominal, expected=rule["value"], unit="mm", source_url=rule["source_url"],
                rule_id=rule["id"], manufacturer=profile["manufacturer"], process="FDM",
                evidence="Comparison of the requested dimension against Xometry's guideline for parts under 406.4 mm.",
                suggested_fixes=["Increase wall thickness or confirm a specialized process."]))
    if voltage and "without protection" in data:
        maximum, signal = map(float, voltage.groups())
        if signal > maximum:
            results.append(finding("ELEC_VOLTAGE_INCOMPATIBILITY", "FAIL", "electronics",
                "The requested signal exceeds the input's stated absolute limit.",
                actual=signal, expected=maximum, unit="V", evidence="Signal and maximum input taken from the prompt.",
                suggested_fixes=["Add suitable protection or revise the stated signal level."], requires_user_approval=True))
    return results


PHYSICAL_CHECKS = {
    "item_input": ["Drop 50 of each real item into its slot and compare the displayed count and total with the "
                   "true ones; repeat with items dropped quickly and at an angle.",
                   "Check that a smaller item dropped into a larger item's slot is counted at the larger value: slots "
                   "accept anything that fits, so wrong-slot drops are a known counting error."],
    "display": ["Confirm the screen is centered in the window and readable from the front at arm's length."],
    "temperature_sensor": ["Compare readings with a reference thermometer at two temperatures after 30 minutes "
                           "closed; self-heating from the ESP32 raises the reading."],
    "soil_moisture_sensor": ["Record the reading in dry and freshly watered soil and set the dry threshold from it."],
    "water_pump": ["Measure the water delivered per run and the pump current at 3.3 V; check the tubing for leaks "
                   "and keep water away from the enclosure."],
    "servo_dispenser": ["Measure the portion per gate opening with the actual food and check the gate does not jam."],
    "button": ["Press each button 100 times and confirm one action per press."],
}


def system_findings(spec, evidence, builds, prompt=""):
    """Findings for a synthesized product: traceability, pins, power, sourcing, geometry and firmware."""
    from .system import electrical_checks, request_checks, sourcing_checks, synthesize, trace
    plan = synthesize(spec.engineering.system)
    results = []

    def add(row, category):
        results.append(finding(row["code"], row["status"], category, row["message"],
                               **{key: row[key] for key in ("component_id", "requirement_id", "actual", "expected",
                                                            "unit", "source_url", "evidence", "artifact", "scene") if key in row}))

    for row in trace(plan, spec):
        add(row, "requirements")
    for row in request_checks(plan, spec.engineering.system, prompt):
        add(row, "requirements")
    for row in electrical_checks(plan):
        add(row, "electronics")
    for row in sourcing_checks(plan):
        add(row, "manufacturing")
    for row in evidence.get("system", []):
        add(row, "mechanical")
    for row in builds.get("firmware_checks", []):
        add(row, "firmware")
    for row in builds.get("pcb_checks", []):
        add(row, "electronics")
    if measured := builds.get("pcb", {}).get("metrics"):
        profile = next(row for row in profiles() if row["id"] == "jlcpcb-fr4-2l-1oz")
        results.extend(evaluate_profile(profile, measured))
    for text in plan["assumptions"]:
        results.append(finding("SYS_DESIGN_ASSUMPTION", "PHYSICAL_TEST_REQUIRED", "requirements", text))
    for kind in dict.fromkeys(block.kind for block in spec.engineering.system.blocks):
        for text in PHYSICAL_CHECKS.get(kind, []):
            results.append(finding("PHYSICAL_TEST_REQUIRED", "PHYSICAL_TEST_REQUIRED", "requirements", text))
    return results


def validate(spec, manifest, requirements, builds, sources, requested=(), prompt=""):
    started = time.monotonic()
    findings = list(requested)
    parts = spec.graph.components
    lookup = {part.id: part for part in parts}
    evidence = manifest.get("geometry_evidence", {})
    if evidence.get("solid_count"):
        findings.append(finding("CAD_SOLIDS_COMPILED", "PASS", "mechanical", "The CAD kernel compiled solid geometry.",
                                actual=evidence["solid_count"], artifact="mechanical/assembly.step"))
    if not parts and "mechanical" in spec.engineering.subsystems:
        findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", "mechanical", "No mechanical geometry was generated."))
    for entry in manifest["components"]:
        if lookup[entry["id"]].printable:
            closed = entry["stats"]["watertight"] and not entry["stats"]["non_manifold_edges"]
            findings.append(finding("CAD_MESH_TOPOLOGY" if closed else "CAD_INVALID_GEOMETRY", "PASS" if closed else "FAIL",
                "mechanical", "Printable mesh is watertight and manifold." if closed else "Printable mesh has open or non-manifold edges.",
                component_id=entry["id"], actual=entry["stats"]["non_manifold_edges"], expected=0, unit="edges"))
    for overlap in evidence.get("collisions", []):
        findings.append(finding("CAD_COMPONENT_COLLISION", "FAIL", "mechanical",
            f'Solid intersection between {" and ".join(overlap["parts"])}.', component_id=overlap["parts"][0],
            actual=overlap["volume_mm3"], expected=0, unit="mm³", evidence="OCCT Boolean intersection volume.",
            suggested_fixes=["Move the parts or adjust their mating geometry."]))
    for part_id in evidence.get("floating", []):
        findings.append(finding("CAD_FLOATING_PART", "FAIL", "mechanical",
            f"{lookup[part_id].name} does not touch the rest of the assembly.", component_id=part_id,
            evidence="Not on the ground plane and more than 1.05 mm (OCCT minimum distance) from every supported part.",
            suggested_fixes=["Seat the part on its host, for a cap use fit_lid with a named opening."]))
    for row in evidence.get("caps", []):
        findings.append(finding("CAD_CAP_SEATED", row["status"], "mechanical",
            f'{lookup[row["component_id"]].name} on {row["opening_id"]}: {row["message"]}',
            component_id=row["component_id"], actual=row.get("gap_mm"), expected=0, unit="mm",
            evidence="Bounding box of the compiled cap compared with its named opening."))
        if coin := row.get("coin"):
            findings.append(finding("CAD_COIN_SLOT", coin["status"], "mechanical",
                f'{lookup[row["component_id"]].name} slot passes a US {coin["coin"]}.',
                component_id=row["component_id"], actual=coin["actual"], expected=coin["expected"], unit="mm",
                evidence="Slot cut length and width against US Mint nominal diameter and thickness plus margin."))
    for test in manifest.get("verification", []):
        status = test["status"] if test["status"] in {"PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"} else "UNKNOWN"
        fixes = (["Revise the design so this verification test passes."] if status == "FAIL" else [])
        findings.append(finding(f"TEST_{test['kind'].upper()}", status, "mechanical",
            f"{test['title']}: {test['message']}", component_id=test.get("component_id"), rule_id=test["id"],
            actual=test.get("actual"), expected=test.get("expected"), unit=test.get("unit"),
            evidence=f"{'AI-generated' if test['origin'] == 'ai' else 'Default'} test. {test.get('evidence') or ''}".strip(),
            suggested_fixes=fixes, automatic_repair=status == "FAIL"))
    for message in readiness(manifest.get("verification", []))["physical_tests_required"]:
        findings.append(finding("PHYSICAL_TEST_REQUIRED", "PHYSICAL_TEST_REQUIRED", "mechanical", message))
    if evidence.get("unverified_intersections"):
        findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", "mechanical", "Some candidate solid intersections could not be evaluated.",
                                actual=evidence["unverified_intersections"]))
    if len(parts) > 1:
        findings.append(finding("CAD_ASSEMBLY_INACCESSIBLE", "UNKNOWN", "mechanical",
            "Assembly path, fastener engagement, mounting alignment and tool access require review.",
            suggested_fixes=["Review the assembly sequence and verify access with the actual hardware."]))
    if "electronics" in spec.engineering.subsystems or any(p.shape == "hardware" and p.catalog_id != "m3-screw" for p in parts):
        findings.extend(electronics_findings(spec, parts))
        findings.append(finding("PHYSICAL_TEST_REQUIRED", "PHYSICAL_TEST_REQUIRED", "electronics",
            "Electrical operation, supply current, thermal conditions and pin compatibility require bench verification."))
    if "pcb" in spec.engineering.subsystems or spec.engineering.pcb:
        findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", "electronics",
            "No routed PCB artifact is available for KiCad ERC, DRC or fabrication export.",
            suggested_fixes=["Prepare and verify a routed board in KiCad."]))
    pcb = spec.engineering.pcb
    if pcb and pcb.requires_factory_programming and pcb.programming_interface in {None, "none"}:
        findings.append(finding("ELEC_MISSING_PROGRAMMING_INTERFACE", "FAIL" if pcb.programming_interface == "none" else "UNKNOWN",
            "electronics", "Factory programming requires a documented programming interface.",
            source_url="https://jlcpcb.com/help/article/pcba-programming-service",
            suggested_fixes=["Reserve a compatible programming interface and document the connection."]))
    power = spec.engineering.power
    if power:
        evidence_text = f"Proposed current and capacity inputs supplied in the product specification. {power.source}"
        deficit = power.peak_load_ma > power.available_ma
        findings.append(finding("ELEC_INSUFFICIENT_POWER" if deficit else "PHYSICAL_TEST_REQUIRED",
            "FAIL" if deficit else "PHYSICAL_TEST_REQUIRED", "electronics",
            "The design's stated peak load exceeds supply capacity." if deficit else "Bench-test the proposed current budget.",
            actual=power.peak_load_ma, expected=power.available_ma, unit="mA", evidence=evidence_text))
        if power.usable_capacity_mah and power.target_runtime_hours:
            runtime = power.usable_capacity_mah / power.average_load_ma
            deficit = runtime < power.target_runtime_hours
            findings.append(finding("REQ_UNSATISFIED" if deficit else "PHYSICAL_TEST_REQUIRED",
                "FAIL" if deficit else "PHYSICAL_TEST_REQUIRED", "electronics",
                "The specified usable capacity and average load imply this ideal runtime.",
                actual=round(runtime, 3), expected=power.target_runtime_hours, unit="h", evidence=evidence_text))
    if spec.engineering.system:
        findings.extend(system_findings(spec, evidence, builds, prompt))
    for category in ("firmware", "software"):
        if category in builds:
            result = builds[category]
            findings.append(finding(result["code"], result["status"], category, result["message"],
                                    artifact=result.get("artifact"), source_url=result.get("source_url"),
                                    evidence=result.get("toolchain") or result.get("protocol")))
        elif category in spec.engineering.subsystems:
            findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", category,
                                    f"No supported {category} target was generated for this request."))
    fw = builds.get("firmware", {})
    if fw.get("status") == "PASS" and fw.get("target", "rp2040-pico") == "rp2040-pico":
        board = CATALOG["rp2040-pico"]
        for used, maximum, code in (("flash_bytes", "flash_bytes", "FW_FLASH_CAPACITY_EXCEEDED"),
                                    ("static_ram_bytes", "ram_bytes", "FW_RAM_CAPACITY_EXCEEDED")):
            actual = fw.get(used)
            status = "UNKNOWN" if actual is None else "PASS" if actual <= board[maximum] else "FAIL"
            findings.append(finding(code if status == "FAIL" else "FW_CAPACITY_CHECK", status, "firmware",
                f'{used.replace("_bytes", "").replace("_", " ").capitalize()} capacity check.',
                actual=actual, expected=board[maximum], unit="bytes", source_url=board["datasheet"],
                evidence="BIN size or GNU size data plus BSS. Static RAM estimate excludes runtime stack and heap."))
        findings.append(finding("PHYSICAL_TEST_REQUIRED", "PHYSICAL_TEST_REQUIRED", "firmware", "The binary has not run on actual hardware."))
    registry = profiles()
    selected = next((row for row in registry if row["id"] == spec.engineering.profile_id), None)
    compatibility = []
    printed = [entry for entry in manifest["components"] if lookup[entry["id"]].printable]
    if spec.engineering.profile_id and not selected:
        findings.append(finding("MFG_PROVIDER_CAPABILITY_UNKNOWN", "UNKNOWN", "manufacturing", "The selected manufacturer profile is unavailable."))
    elif selected and not printed and not pcb:
        findings.append(finding("MFG_PROVIDER_CAPABILITY_UNKNOWN", "UNKNOWN", "manufacturing",
                                "There is no applicable generated artifact for the selected profile."))
    for profile in ([selected] if selected else [
        row for row in registry if row["material"] and any(lookup[p["id"]].material == row["material"] for p in printed)
        and row["process"] in {"FDM", "SLA", "SLS", "MJF", "SLM"}
    ]):
        if profile["process"] == "Rigid PCB" and pcb:
            planned = evaluate_profile(profile, pcb.model_dump(exclude_none=True))
            for entry in planned:
                entry["evidence"] = "Proposed PCB constraints from the product specification. Routed copper remains unmeasured."
                if entry["status"] == "PASS":
                    entry.update(status="UNKNOWN", severity="warning", code="MFG_MANUAL_REVIEW_REQUIRED",
                                 message="The proposed PCB dimension meets the baseline. Verify the routed board.")
            findings.extend(planned)
            compatibility.append({"profile_id": profile["id"], "version": profile["version"], "status":
                                  "FAIL" if any(f["status"] == "FAIL" for f in planned) else "UNKNOWN", "findings": planned})
            continue
        if profile["process"] in {"Rigid PCB", "Flex PCB", "PCB assembly", "CNC"}:
            findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", "manufacturing",
                                    "This profile requires an artifact or measurements beyond the current workflow.",
                                    manufacturer=profile["manufacturer"], process=profile["process"],
                                    source_url=next((rule["source_url"] for rule in profile["rules"] if has_current_source(rule)), None)))
            continue
        profile_findings = []
        for part in printed:
            component = lookup[part["id"]]
            metrics = {"bounds": part["stats"]["bounds"]}
            if component.shape in {"base", "lid", "tray"} and not component.features:
                metrics["nominal_wall"] = next((p.value for p in spec.parameters if p.key == "wall"), None)
            profile_findings.extend(evaluate_profile(profile, metrics, component.id, component.material))
        if selected:
            findings.extend(profile_findings)
        compatibility.append({"profile_id": profile["id"], "version": profile["version"],
            "status": "FAIL" if any(f["status"] == "FAIL" for f in profile_findings) else "UNKNOWN",
            "findings": profile_findings})
    if printed and not compatibility and not selected:
        findings.append(finding("MFG_PROVIDER_CAPABILITY_UNKNOWN", "UNKNOWN", "manufacturing",
                                "Select a reviewed manufacturer and material profile to check this design."))
    findings.extend(requirement_findings(spec, requirements, parts))
    for issue in spec.engineering.open_issues:
        findings.append(finding("VALIDATOR_UNAVAILABLE", "UNKNOWN", "requirements", issue))
    from .coverage import coverage
    for row in coverage(prompt, spec):
        if row["status"] == "built":
            continue
        findings.append(finding("REQUEST_NOT_BUILT" if row["status"] == "not_built" else "REQUEST_PARTIAL",
            "FAIL" if row["status"] == "not_built" else "UNKNOWN", "requirements",
            f'{row["function"]}: {row["reason"]}', evidence="The request names this function. Checked against the "
            "parts and firmware in the design graph.", suggested_fixes=["Add the missing parts or remove the function "
            "from the request, then review the open issue."]))
    statuses = {entry["status"] for entry in findings}
    status = ("NEEDS_REVISION" if "FAIL" in statuses else "COMPLETE"
              if statuses and statuses <= {"PASS", "NOT_APPLICABLE"} else "PARTIALLY_VERIFIED")
    return {"version": REPORT_VERSION, "status": status, "findings": findings, "compatibility": compatibility,
            "sources": sources, "builds": builds, "requirements": requirements, "validation_runs": 1,
            "duration_ms": round(1000 * (time.monotonic() - started), 2)}

