"""Release confidence: how much evidence stands behind a production package.

Confidence is a statement about evidence coverage, not a guarantee. Each area of evidence earns credit only for
checks that actually ran and passed; checks that failed block the release, and checks that cannot run here
(physical tests, supplier confirmation, sign-off) stay pending until someone records them. Computation alone
cannot reach "High": a design is production ready only after its physical tests pass and an engineer approves.
"""

AREAS = (
    # key, title, weight, what passing means
    ("geometry", "CAD geometry", 15, "Every solid compiles; printable meshes are closed and manifold; no parts collide."),
    ("computed", "Computed engineering checks", 20, "Fit, load, snap-fit, thermal, ingress and other verification tests pass."),
    ("documents", "Manufacturing documents", 15, "Drawings, CAD files and checksums agree with the released revision."),
    ("sourcing", "Sourcing and commercial", 10, "Bill of materials, part numbers, prices and purchase orders are complete."),
    ("physical", "Physical test evidence", 30, "Production samples passed every required inspection and physical test."),
    ("approval", "Engineering approval", 10, "A named engineer approved the release and supplier NDAs are signed."),
)
LEVELS = ((85, "High"), (50, "Moderate"), (0, "Low"))


def area(key, credit, status, detail, items=()):
    title, weight, meaning = next((t, w, m) for k, t, w, m in AREAS if k == key)
    return {"key": key, "title": title, "weight": weight, "credit": round(max(0.0, min(1.0, credit)), 3),
            "points": round(weight * max(0.0, min(1.0, credit)), 1), "status": status, "detail": detail,
            "meaning": meaning, "items": list(items)[:12]}


def ratio(rows):
    passed = sum(row["status"] == "PASS" for row in rows)
    counted = sum(row["status"] in {"PASS", "FAIL", "PENDING", "UNKNOWN"} for row in rows)
    return passed, counted


def assess(design, manifest, tests, physical_required=(), physical=None, approval=None, purpose="production",
           released=False):
    """Score the evidence for one release. tests are the release's document tests."""
    physical = physical or {}
    areas, blockers, next_steps = [], [], []
    printable = {part["id"] for part in design.get("graph", {}).get("components", []) if part.get("printable", True)}
    evidence = manifest.get("geometry_evidence") or {}
    open_meshes = [row["id"] for row in manifest.get("components", []) if row["id"] in printable
                   and (not row["stats"].get("watertight") or row["stats"].get("non_manifold_edges"))]
    collisions = evidence.get("collisions", [])
    geometry_problems = [f"{part} mesh is not closed" for part in open_meshes] + [
        f"{' and '.join(row['parts'])} intersect ({row['volume_mm3']:g} mm³)" for row in collisions] + [
        f"{part} does not touch the assembly" for part in evidence.get("floating", [])] + [
        f"{row['component_id']} does not sit on {row['opening_id']}" for row in evidence.get("caps", [])
        if row["status"] != "PASS"]
    if evidence.get("unverified_intersections"):
        geometry_problems.append(f"{evidence['unverified_intersections']} part pairs could not be checked for collisions")
    if geometry_problems:
        blockers += geometry_problems
        areas.append(area("geometry", 0, "FAIL", "; ".join(geometry_problems)))
    else:
        areas.append(area("geometry", 1, "PASS", f"{evidence.get('solid_count', 0)} solids, "
                      f"{evidence.get('intersection_checks', 0)} intersection checks, every printable mesh closed."))

    verification = manifest.get("verification", [])
    failed = [row for row in verification if row["status"] == "FAIL"]
    unknown = [row for row in verification if row["status"] == "UNKNOWN"]
    passed = [row for row in verification if row["status"] == "PASS"]
    if failed:
        blockers += [f"{row['title']}: {row['message']}"[:200] for row in failed]
        areas.append(area("computed", 0, "FAIL", f"{len(failed)} computed checks fail.",
                          [row["title"] for row in failed]))
    elif not verification:
        areas.append(area("computed", 0.4, "PENDING", "Only geometry was checked. Add verification tests for the "
                                                      "loads, fits and environment this product must survive."))
        next_steps.append("Run Verify with the product's loads and service environment so its checks are computed.")
    else:
        credit = len(passed) / len(verification)
        areas.append(area("computed", credit, "PASS" if not unknown else "PENDING",
                          f"{len(passed)} of {len(verification)} computed checks pass" + (
                              f"; {len(unknown)} could not be evaluated." if unknown else "."),
                          [f"{row['title']}: {row['status']}" for row in verification]))
        if unknown:
            next_steps.append("Resolve the checks the verifier could not evaluate.")

    groups = {"documents": ("C", "D", "X"), "sourcing": ("B", "P", "W")}
    for key, prefixes in groups.items():
        rows = [row for row in tests if row["id"][:1] in prefixes]
        if purpose == "first_article" and key == "sourcing":
            rows = [row for row in tests if row["id"][:1] == "W"]
        fails = [row for row in rows if row["status"] == "FAIL"]
        done, counted = ratio(rows)
        if not rows:
            areas.append(area(key, 0, "PENDING", "No checks have run for this area yet."))
            continue
        if fails:
            (blockers if key == "documents" else next_steps).extend(
                f"{row['id']} {row['title']}: {row['message']}"[:200] for row in fails)
        status = "FAIL" if fails and key == "documents" else "PENDING" if fails or done < counted else "PASS"
        areas.append(area(key, done / max(counted, 1), status, f"{done} of {counted} checks pass.",
                          [f"{row['id']} {row['title']}" for row in fails]))

    required = list(physical_required)
    results = {key: row for key, row in physical.items()}
    physical_fail = [row for row in required if results.get(row["id"], {}).get("result") == "FAIL"]
    physical_pass = [row for row in required if results.get(row["id"], {}).get("result") == "PASS"]
    if physical_fail:
        blockers += [f"Physical test failed: {row['characteristic']}" for row in physical_fail]
        areas.append(area("physical", 0, "FAIL", f"{len(physical_fail)} physical results fail.",
                          [row["characteristic"] for row in physical_fail]))
    elif required:
        credit = len(physical_pass) / len(required)
        areas.append(area("physical", credit, "PASS" if credit == 1 else "PENDING",
                          f"{len(physical_pass)} of {len(required)} physical inspections recorded as passing.",
                          [row["characteristic"] for row in required if row not in physical_pass]))
        if credit < 1:
            next_steps.append(f"Print {max(row['sample_size'] for row in required)} samples and record the "
                              f"{len(required) - len(physical_pass)} outstanding physical inspections.")
    else:
        areas.append(area("physical", 0, "PENDING", "First-article samples have not been inspected yet. Print the "
                                                    "first articles and measure them against the drawings."))
        next_steps.append("Order first articles, then measure them against the drawing's critical dimensions.")

    signed = [row for row in tests if row["id"] == "N4"]
    nda_done = bool(signed) and signed[0]["status"] == "PASS"
    approved = bool(approval) and released
    credit = (0.6 if approved else 0) + (0.4 if nda_done else 0)
    areas.append(area("approval", credit, "PASS" if credit == 1 else "PENDING",
                      ("Approved by " + approval.get("approver", "") + ". " if approved else "Not approved yet. ")
                      + ("Supplier NDAs signed." if nda_done else "Supplier NDAs await signatures.")))
    if not approved:
        next_steps.append("Have an engineer review the package and approve the release.")

    score = round(sum(row["points"] for row in areas), 1)
    if blockers:
        level = "Not ready"
    else:
        level = next(name for floor, name in LEVELS if score >= floor)
        if level == "High" and not (required and len(physical_pass) == len(required) and approved):
            level = "Moderate"  # Computation alone never earns high confidence.
    summary = {
        "Not ready": "Blocking problems must be fixed before anything is made.",
        "Low": "The design is drafted but much of its evidence is missing.",
        "Moderate": "Computed evidence is complete or nearly so; physical tests and sign-off remain.",
        "High": "Computed checks, documents, physical tests and approval all agree.",
    }[level]
    return {"level": level, "score": score, "summary": summary, "areas": areas, "blockers": blockers[:20],
            "next_steps": list(dict.fromkeys(next_steps))[:10],
            "basis": "Weighted evidence coverage. Credit is given only for checks that ran and passed. Computed "
                     "checks are first-order engineering models; they screen designs and never replace physical "
                     "testing or an engineer's approval."}
