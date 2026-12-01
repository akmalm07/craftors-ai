"""AI engineering evaluation: fixed scenarios with expected outcomes, scored through the real API and pipeline.

  python -m benchmarks.eval --mode local            # deterministic planner, no provider cost (CI)
  python -m benchmarks.eval --mode provider         # the configured AI provider (needs a key in .env)
  python -m benchmarks.eval --mode provider --only case-iphone-18,box-outdoor-esp32

Each scenario runs in its own project in a temporary data directory. Metrics per run:
  outcome_accuracy   share of scenarios whose verified result matches expect_pass (null = not scored)
  expectation_rate   share of scenarios whose expected operations, tests and material all appear
  mean_compiles      CAD builds per scenario, a proxy for repair rounds
  mean_seconds       wall-clock time per scenario
  cost_usd           provider cost reported by the runs
The report is written to output/eval/<mode>-<timestamp>.json. --check compares the run with
benchmarks/eval_thresholds.json and exits with status 1 when any metric regresses.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
TERMINAL = {"completed", "failed", "cancelled", "awaiting_approval"}


def environment(mode):
    os.environ["CRAFTORS_DATA"] = tempfile.mkdtemp(prefix="craftors-eval-")
    os.environ.pop("DATABASE_URL", None)
    os.environ["CRAFTORS_EMBED_WORKER"] = "1"
    os.environ.setdefault("CRAFTORS_EMBEDDINGS", "hash")
    if mode == "provider" and (ROOT.parent / ".env").is_file():
        for line in (ROOT.parent / ".env").read_text(encoding="utf-8").splitlines():
            key, _, value = line.strip().partition("=")
            value = value.strip().strip('"').strip("'")
            if key and not key.startswith("#") and value:
                os.environ[key] = value
    sys.path.insert(0, str(ROOT.parent))


def wait(client, job_id, limit):
    started = time.monotonic()
    while time.monotonic() - started < limit:
        row = client.get(f"/api/jobs/{job_id}").json()
        if row["status"] in TERMINAL:
            return row
        time.sleep(0.3)
    return {"status": "timeout", "events": []}


def score(scenario, row, revision, mode="local"):
    report = (revision or {}).get("manifest", {}).get("engineering_report", {})
    verification = report.get("verification") or {}
    tests = {test["id"]: test for test in (revision or {}).get("manifest", {}).get("verification", [])}
    ops = [op["tool"] for op in (revision or {}).get("operations", [])]
    materials = {part["material"] for part in (revision or {}).get("design", {}).get("graph", {}).get("components", [])
                 if part.get("printable", True)}
    passed = bool(verification.get("computational_checks_passed"))
    missing = ([f"op:{op}" for op in scenario.get("expect_ops", []) if op not in ops]
               + [f"test:{key}" for key in scenario.get("expect_tests", []) if key not in tests]
               + ([f"material:{scenario['expect_material']}"] if scenario.get("expect_material")
                  and scenario["expect_material"] not in materials else []))
    expected = scenario.get(f"expect_pass_{mode}", scenario.get("expect_pass"))
    return {
        "id": scenario["id"], "status": row["status"], "passed": passed, "expected_pass": expected,
        "outcome_match": None if expected is None else passed == expected,
        "missing": missing, "failed_tests": [key for key, test in tests.items() if test["status"] == "FAIL"],
        "tests": len(tests), "ai_tests": verification.get("ai_generated", 0),
        "compiles": len(verification.get("iterations", [])) or (1 if revision else 0),
        "operations": ops, "cost_usd": (revision or {}).get("usage", {}).get("cost_usd", 0.0),
        "known_conflict": scenario.get("known_conflict"), "error": row.get("error"),
    }


def run(mode, only=None, timeout=420):
    environment(mode)
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config(str(ROOT.parent / "alembic.ini")), "head")
    from fastapi.testclient import TestClient
    from craftors.api import app

    scenarios = json.loads((ROOT / "eval_scenarios.json").read_text(encoding="utf-8"))
    if mode == "local":
        scenarios = [row for row in scenarios if row.get("local")]
    if only:
        wanted = set(only)
        scenarios = [row for row in scenarios if row["id"] in wanted or any(
            other["id"] in wanted and other.get("after") == row["id"] for other in scenarios)]
    # Scenarios that reuse a library design run after the design they depend on.
    scenarios.sort(key=lambda row: bool(row.get("after")))
    results = []
    with TestClient(app) as client:
        client.post("/api/auth/guest")
        for scenario in scenarios:
            project = client.post("/api/projects", json={"name": f"Eval {scenario['id']}"[:100]}).json()
            started = time.monotonic()
            job = client.post(f"/api/projects/{project['id']}/jobs",
                              json={"prompt": scenario["prompt"], "mode": mode}).json()
            row = wait(client, job["id"], timeout)
            if row["status"] == "awaiting_approval":
                row = client.post(f"/api/jobs/{row['id']}/approval",
                                  json={"proposal_id": row["approval"]["id"], "approve": True}).json()
                row = wait(client, row["id"], timeout)
            revision = None
            if row.get("revision_id"):
                revision = client.get(f"/api/projects/{project['id']}/revisions/{row['revision_id']}").json()
            result = score(scenario, row, revision, mode)
            result["seconds"] = round(time.monotonic() - started, 1)
            results.append(result)
            print(f"{result['id']:28} {result['status']:10} pass={result['passed']!s:5} "
                  f"expected={result['expected_pass']!s:5} missing={result['missing']} "
                  f"failed={result['failed_tests'][:4]} {result['seconds']}s", flush=True)
    scored = [row for row in results if row["outcome_match"] is not None]
    metrics = {
        "scenarios": len(results),
        "completed_rate": round(sum(row["status"] == "completed" for row in results) / max(len(results), 1), 3),
        "outcome_accuracy": round(sum(row["outcome_match"] for row in scored) / max(len(scored), 1), 3),
        "expectation_rate": round(sum(not row["missing"] for row in results) / max(len(results), 1), 3),
        "mean_compiles": round(sum(row["compiles"] for row in results) / max(len(results), 1), 2),
        "mean_seconds": round(sum(row["seconds"] for row in results) / max(len(results), 1), 1),
        "cost_usd": round(sum(row["cost_usd"] or 0 for row in results), 4),
    }
    return {"mode": mode, "metrics": metrics, "results": results}


def regressions(report, thresholds):
    limits = thresholds.get(report["mode"], {})
    problems = []
    for key, minimum in limits.get("minimum", {}).items():
        if report["metrics"][key] < minimum:
            problems.append(f"{key} {report['metrics'][key]} is below {minimum}")
    for key, maximum in limits.get("maximum", {}).items():
        if report["metrics"][key] > maximum:
            problems.append(f"{key} {report['metrics'][key]} is above {maximum}")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["local", "provider"], default="local")
    parser.add_argument("--only", default="")
    parser.add_argument("--check", action="store_true", help="Fail when a metric regresses past the thresholds.")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    report = run(args.mode, [key for key in args.only.split(",") if key] or None)
    target = ROOT.parent / "output" / "eval"
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{args.mode}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["metrics"], indent=2))
    print(f"Report: {path}")
    if args.check:
        problems = regressions(report, json.loads((ROOT / "eval_thresholds.json").read_text(encoding="utf-8")))
        for problem in problems:
            print(f"REGRESSION: {problem}")
        raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()
