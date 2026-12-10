"""Build, verify and publish the parametric design library and the engineering module catalog.

    python -m craftors.library_seed modules [--jobs N]    verify every module variant, write module_evidence.json
    python -m craftors.library_seed products [--jobs N]   verify every product blueprint, write product_evidence.json
    python -m craftors.library_seed publish               publish verified products as public library projects

Verification compiles each design with the production CAD compiler, runs its verification tests and the
validator, and accepts it only when every printable mesh is closed and manifold, no solids intersect, every
computed test passes and every design rule holds. Nothing here is a physical test; the evidence says so.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).parent
MODULE_EVIDENCE = ROOT / "module_evidence.json"
PRODUCT_EVIDENCE = ROOT / "product_evidence.json"
HOST_MATERIAL = "PETG"


def module_spec(module_id):
    from .modules import build, catalog, place
    from .schema import Component, DesignGraph, Feature, ProductSpec
    entry = catalog()[module_id]
    built = build(module_id)
    parts = []
    if built["host"]:
        w, d, _ = entry["envelope"]
        hw = built["host_wall"]
        parts.append(Component(id="host", name="Reference host wall", shape="custom", material=HOST_MATERIAL,
                               features=[Feature(operation="box", dimensions=(w + 16, d + 16, hw))],
                               dimensions=(w + 16, d + 16, hw)))
    spec = ProductSpec(name=entry["title"][:100], description=entry["summary"][:1800], graph=DesignGraph(components=parts))
    spec, _ = place(spec, module_id, "host" if built["host"] else None, (0, 0, 0), (0, 0, 0), instance="m")
    return spec


def check(spec, rules=()):
    """Compile and verify one design in this process. Returns an evidence record."""
    from .geometry import compile_design
    from .validation import validate
    from .verification import merge, readiness
    from .schema import ProductSpec
    started = time.monotonic()
    spec = spec.model_copy(deep=True)
    spec.engineering.verification_tests = merge(spec, [])
    spec = ProductSpec.model_validate(spec.model_dump())
    work = Path(tempfile.mkdtemp(prefix="craftors-verify-"))
    try:
        manifest = compile_design(spec, work / "out", work / "uploads", work / "cache", {})
        report = validate(spec, manifest, [], {}, [])
    except Exception as error:  # A design that does not compile is rejected, with the reason.
        return {"ok": False, "reasons": [f"compile: {str(error)[:200]}"], "seconds": round(time.monotonic() - started, 2)}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    reasons = []
    printable = {part.id for part in spec.graph.components if part.printable}
    for row in manifest["components"]:
        stats = row["stats"]
        if row["id"] in printable and (not stats["watertight"] or stats["non_manifold_edges"]):
            reasons.append(f"{row['id']}: mesh not closed")
        if row["id"] in printable and not stats["bed_fit"]:
            reasons.append(f"{row['id']}: exceeds a 220 mm print bed")
    evidence = manifest.get("geometry_evidence", {})
    for overlap in evidence.get("collisions", []):
        reasons.append(f"collision {'/'.join(overlap['parts'])} {overlap['volume_mm3']:g} mm³")
    if evidence.get("unverified_intersections"):
        reasons.append("intersection check incomplete")
    tests = manifest.get("verification", [])
    for row in tests:
        if row["status"] in {"FAIL", "UNKNOWN"}:
            reasons.append(f"test {row['id']}: {row['status']} {row['message'][:120]}")
    for row in rules:
        if not row["pass"]:
            reasons.append(f"rule {row['rule']}: {row['value']} {row['limit']}")
    summary = readiness(tests)
    return {"ok": not reasons, "reasons": reasons, "seconds": round(time.monotonic() - started, 2),
            "parts": len(manifest["components"]), "solids": evidence.get("solid_count"),
            "intersection_checks": evidence.get("intersection_checks"),
            "mass_g": round(sum((row["stats"].get("solid_mass_g") or 0) for row in manifest["components"]
                                if row["id"] in printable), 2),
            "printed_g": round(sum((row["stats"].get("material_g") or 0) for row in manifest["components"]
                                   if row["id"] in printable), 2),
            "tests": [{k: row.get(k) for k in ("id", "kind", "status", "actual", "expected", "unit", "message")}
                      for row in tests],
            "physical_tests_required": summary["physical_tests_required"], "status": report["status"]}


def verify_module(module_id):
    from .modules import catalog
    try:
        spec = module_spec(module_id)
    except Exception as error:
        return module_id, {"ok": False, "reasons": [f"place: {str(error)[:200]}"]}
    return module_id, check(spec, catalog()[module_id]["rules"])


def verify_product(key):
    from .blueprints import catalog, design
    try:
        spec = design(key)
    except Exception as error:
        return key, {"ok": False, "reasons": [f"build: {str(error)[:200]}"]}
    return key, check(spec, catalog()[key].get("rules", []))


def run(kind, jobs, only=None):
    if kind == "modules":
        from .modules import catalog
        keys, worker, target = list(catalog()), verify_module, MODULE_EVIDENCE
    else:
        from .blueprints import catalog
        keys, worker, target = list(catalog()), verify_product, PRODUCT_EVIDENCE
    if only:
        keys = [key for key in keys if any(part in key for part in only)]
    previous = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    results = dict(previous.get("results", {}))
    started = time.monotonic()
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(worker, key): key for key in keys}
        for index, future in enumerate(as_completed(futures), 1):
            key = futures[future]
            try:
                _, record = future.result()
            except Exception as error:
                record = {"ok": False, "reasons": [f"worker: {str(error)[:200]}"]}
            results[key] = record
            if not record["ok"]:
                print(f"FAIL {key}: {'; '.join(record['reasons'])[:300]}", flush=True)
            if index % 25 == 0:
                print(f"{index}/{len(keys)} checked, {time.monotonic() - started:.0f} s", flush=True)
    from .geometry import ENGINE
    current = set((catalog() if kind == "products" else __import__("craftors.modules", fromlist=["catalog"]).catalog()))
    results = {key: value for key, value in results.items() if key in current}
    passed = sum(1 for row in results.values() if row["ok"])
    target.write_text(json.dumps({"engine": ENGINE, "generated": time.strftime("%Y-%m-%d"),
                                  "method": "Compiled with the production CAD compiler; closed manifold meshes, OCCT "
                                            "solid intersection, verification tests and design rules. Computational "
                                            "evidence only; no physical testing.",
                                  "passed": passed, "total": len(results), "results": results},
                                 indent=1, sort_keys=True), encoding="utf-8")
    print(f"{passed}/{len(results)} {kind} verified in {time.monotonic() - started:.0f} s", flush=True)
    return passed, len(results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["modules", "products", "publish", "reindex"])
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args()
    if args.action == "reindex":
        from .blueprints import reindex
        print(f"Reindexed {reindex()} library design(s).")
        return
    if args.action == "publish":
        import asyncio
        from .blueprints import publish
        print(f"Published {asyncio.run(publish())} library design(s).")
        return
    passed, total = run(args.action, args.jobs, args.only)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
