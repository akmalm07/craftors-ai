"""Run the 100 real-query benchmark against a running API and the local planner.

    python scripts/benchmark_queries.py [--api http://127.0.0.1:8787] [--out output/benchmark.json]

An expected value may list several families when more than one is a correct answer.
Product queries pass when a verified design from the expected family is in the top 3 library hits.
Module queries pass when the expected module kind is in the top 3 module hits, and the local planner
turns "add <query>" on a hinged box into an add_module operation of that kind.
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def get(api, path):
    with urllib.request.urlopen(api + path, timeout=60) as response:
        return json.loads(response.read())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8787")
    parser.add_argument("--out", default=str(ROOT / "output" / "benchmark.json"))
    args = parser.parse_args()
    from craftors.blueprints import design
    from craftors.designs import local_plan
    from craftors.modules import catalog
    queries = json.loads((ROOT / "tests" / "data" / "queries.json").read_text(encoding="utf-8"))
    host = design("hinged-box-w100-d70-h40")
    rows = []
    accepts = lambda expected: set(expected) if isinstance(expected, list) else {expected}
    for query, family in queries["products"]:
        started = time.perf_counter()
        hits = get(args.api, f"/api/library/search?q={urllib.parse.quote(query)}&limit=3")
        found = [hit.get("blueprint") for hit in hits]
        rank = next((index + 1 for index, hit in enumerate(hits) if hit.get("blueprint") in accepts(family) and hit["verified"]), None)
        rows.append({"kind": "product", "query": query, "expected": family, "found": found, "rank": rank,
                     "pass": rank is not None, "ms": round((time.perf_counter() - started) * 1000)})
    for query, kind in queries["modules"]:
        started = time.perf_counter()
        hits = get(args.api, f"/api/modules?q={urllib.parse.quote(query)}&limit=3")
        rank = next((index + 1 for index, hit in enumerate(hits) if hit["kind"] in accepts(kind)), None)
        plan = local_plan(host, f"add a {query}")
        placed = next((op.module_id for op in plan.operations if op.tool == "add_module"), None)
        planned = bool(placed) and catalog()[placed]["kind"] in accepts(kind)
        rows.append({"kind": "module", "query": query, "expected": kind, "found": [hit["id"] for hit in hits],
                     "rank": rank, "planned": placed, "pass": rank is not None and planned,
                     "ms": round((time.perf_counter() - started) * 1000)})
    passed = sum(row["pass"] for row in rows)
    summary = {"queries": len(rows), "passed": passed,
               "products": sum(row["pass"] for row in rows if row["kind"] == "product"),
               "modules": sum(row["pass"] for row in rows if row["kind"] == "module"),
               "top1": sum(row["rank"] == 1 for row in rows), "median_ms": sorted(row["ms"] for row in rows)[len(rows) // 2]}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary))
    for row in rows:
        if not row["pass"]:
            print(f"FAIL {row['kind']}: {row['query']!r} expected {row['expected']} got {row['found']} {row.get('planned', '')}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
