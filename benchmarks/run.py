"""Run natural-language scenarios through the real Craftors provider API."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
from statistics import median
import time

import httpx

ROOT = Path(__file__).parent
TERMINAL = {"completed", "failed", "cancelled"}
CONSTRAINT_CODES = {
    "21": {"MFG_MAX_BUILD_VOLUME_EXCEEDED"},
    "22": {"MFG_MIN_WALL_THICKNESS_VIOLATED"},
    "23": {"ELEC_VOLTAGE_INCOMPATIBILITY"},
    "24": {"ELEC_PCB_RULE_VIOLATION"},
    "25": {"FW_FLASH_CAPACITY_EXCEEDED"},
    "26": {"CAD_COMPONENT_COLLISION"},
    "27": {"ELEC_MISSING_PROGRAMMING_INTERFACE"},
    "28": {"ELEC_INSUFFICIENT_POWER", "REQ_UNSATISFIED"},
}


def summarize(results):
    totals = dict(Counter(row["job_status"] for row in results))
    independently_labeled = [row for row in results if row.get("group") == "invalid"]
    detected = [
        row for row in independently_labeled
        if any(f["code"] in CONSTRAINT_CODES.get(row["id"], set()) and f["status"] in {"FAIL", "WARNING"}
               for f in row.get("findings", []))
    ]
    registry = json.loads((ROOT.parent / "craftors/knowledge_data/profiles.json").read_text(encoding="utf-8"))
    rules = [rule for profile in registry for rule in profile["rules"]]
    totals.update(
        executed=len(results),
        cad_artifacts=sum(bool(row.get("exports")) for row in results),
        firmware_builds=sum(row.get("builds", {}).get("firmware", {}).get("status") == "PASS" for row in results),
        software_builds=sum(row.get("builds", {}).get("software", {}).get("status") == "PASS" for row in results),
        final_validations=sum(row.get("validation_runs", 0) for row in results),
        validated_exactly_once=sum(row.get("validation_runs") == row.get("validation_stage_events") == 1 for row in results),
        constraint_cases=len(independently_labeled),
        expected_constraint_detected=len(detected),
        expected_constraint_absent_from_report=sum(row.get("validation_runs", 0) > 0 for row in independently_labeled) - len(detected),
        constraints_failed_before_report=sum(not row.get("validation_runs") for row in independently_labeled),
        unverified_requirements=sum(f["code"] == "REQ_UNVERIFIED" for row in results for f in row.get("findings", [])),
        manufacturer_rule_count=len(rules),
        manufacturer_rules_with_sources=sum(all(rule.get(key) for key in ("source_url", "section", "retrieved")) for rule in rules),
        retrieved_source_entries=sum(row.get("source_count", 0) for row in results),
        retrieved_entries_with_urls=sum(row.get("source_coverage", 0) for row in results),
        observed_input_tokens=sum(row.get("usage", {}).get("input_tokens", 0) for row in results),
        observed_output_tokens=sum(row.get("usage", {}).get("output_tokens", 0) for row in results),
        actual_billed_cost=None,
        independently_measured_false_positives=None,
        independently_measured_false_negatives=None,
        errors_by_message=dict(Counter(row["error"] for row in results if row.get("error"))),
    )
    for field in ("generation_ms", "validation_ms"):
        values = [row[field] for row in results if row.get(field) is not None]
        totals[f"median_{field}"] = median(values) if values else None
    return totals


def run_case(client, scenario, packages, run, deadline):
    project = client.post("/api/projects", json={"name": f'Engineering benchmark {scenario["id"]} run {run}'}).raise_for_status().json()
    base = f'/api/projects/{project["id"]}'
    started = time.monotonic()
    try:
        queued = client.post(base + "/jobs", json={"prompt": scenario["prompt"], "mode": "provider"})
        queued.raise_for_status()
        job_id = queued.json()["id"]
        while time.monotonic() - started < deadline:
            job = client.get("/api/jobs/" + job_id).raise_for_status().json()
            if job["status"] in TERMINAL:
                break
            time.sleep(.8)
        else:
            client.post(f"/api/jobs/{job_id}/cancel")
            raise TimeoutError("Timed out waiting for the live worker.")
        data = client.get(base).raise_for_status().json()
        revision = data.get("revision") or {}
        report = job.get("report") or {}
        manifest = revision.get("manifest", {})
        result = {
            **scenario, "run": run, "job_status": job["status"], "error": job.get("error"),
            "engineering_status": report.get("status"), "revision_id": job.get("revision_id"),
            "model": revision.get("model") or job.get("model"), "provider": revision.get("provider") or job.get("provider"),
            "cad_engine": manifest.get("engine"), "exports": manifest.get("exports", []),
            "components": len(manifest.get("components", [])), "validation_runs": report.get("validation_runs", 0),
            "validation_stage_events": sum(event["stage"] == "FINAL_VALIDATION" for event in job["events"]),
            "validation_ms": report.get("duration_ms"), "generation_ms": round((time.monotonic() - started) * 1000),
            "usage": job.get("usage", {}), "builds": report.get("builds", {}),
            "finding_counts": dict(Counter(f["status"] for f in report.get("findings", []))),
            "findings": [{"code": f["code"], "status": f["status"], "message": f["message"]}
                         for f in report.get("findings", []) if f["status"] != "PASS"],
            "profiles": [{"id": p["profile_id"], "version": p["version"], "status": p["status"]}
                         for p in report.get("compatibility", [])],
            "source_coverage": sum(bool(row.get("source_url")) for row in report.get("sources", [])),
            "source_count": len(report.get("sources", [])),
            "answer": next((m["content"] for m in reversed(data["messages"]) if m["role"] == "assistant"), None),
        }
        if job.get("revision_id") and scenario["id"] in {"01", "07", "pico"}:
            package = client.get(f'{base}/revisions/{job["revision_id"]}/prototype')
            if package.is_success:
                path = packages / f'{scenario["id"]}-{run}.zip'
                path.write_bytes(package.content)
                result["package"] = str(path)
            elif package.status_code != 404:
                result["package_error"] = f"Artifact download returned HTTP {package.status_code}."
        return result
    finally:
        client.delete(base)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("CRAFTORS_BENCH_URL", "http://localhost:3010"))
    parser.add_argument("--output", type=Path, default=Path("output/engineering-benchmark"))
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--deadline", type=int, default=160)
    parser.add_argument("--summarize", type=Path, help="Calculate metrics from an existing JSON run without making API requests.")
    args = parser.parse_args()
    if args.summarize:
        prior = json.loads(args.summarize.read_text(encoding="utf-8"))
        print(json.dumps(summarize(prior["cases"]), indent=2))
        return
    cases = json.loads((ROOT / "prompts.json").read_text(encoding="utf-8"))
    if args.only:
        by_id = {case["id"]: case for case in cases}
        if any(case_id not in by_id for case_id in args.only):
            parser.error("Choose scenario IDs from prompts.json.")
        cases = [by_id[case_id] for case_id in dict.fromkeys(args.only)]
    if not cases or not 1 <= args.repeats <= 3 or not 1 <= args.parallel <= 4 or not 20 <= args.deadline <= 440:
        parser.error("Use 1–3 repeats, 1–4 workers and a 20–440 second deadline.")
    args.output.mkdir(parents=True, exist_ok=True)
    packages = args.output / "packages"
    packages.mkdir(exist_ok=True)
    results = []
    with httpx.Client(base_url=args.url, timeout=40) as client:
        session_info = client.get("/api/auth/session").raise_for_status().json()
        if not any(p["configured"] for p in session_info["providers"]):
            parser.error("Configure an actual provider before running this benchmark.")
        client.post("/api/auth/guest").raise_for_status()
        with ThreadPoolExecutor(max_workers=args.parallel) as workers:
            pending = {workers.submit(run_case, client, case, packages, run, args.deadline): (case, run)
                       for run in range(1, args.repeats + 1) for case in cases}
            for future in as_completed(pending):
                case, run = pending[future]
                try:
                    result = future.result()
                except (httpx.HTTPError, TimeoutError, ValueError) as error:
                    result = {**case, "run": run, "job_status": "runner_error", "error": str(error)}
                results.append(result)
                print(f'{case["id"]}/{run}: {result["job_status"]} | {result.get("engineering_status")} | {result.get("error") or ""}', flush=True)
                (args.output / "results.json").write_text(json.dumps({
                    "configuration": {"live_provider": True, "providers": session_info["providers"], "repeats": args.repeats,
                                      "parallel": args.parallel, "deadline_seconds": args.deadline,
                                      "selection": "schema-constrained tools, provider sampling defaults"},
                    "totals": summarize(results), "cases": sorted(results, key=lambda item: (item["run"], item["id"])),
                }, indent=2, ensure_ascii=False), encoding="utf-8")

if __name__ == "__main__":
    main()

