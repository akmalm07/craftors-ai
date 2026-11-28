"""Verify durable project memory with real workspace API operations."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

import httpx


def wait_job(client, path, payload):
    limit = time.monotonic() + 65
    while time.monotonic() < limit:
        result = client.post(path + "/jobs", json=payload)
        if result.status_code != 429:
            break
        time.sleep(2)
    else:
        raise TimeoutError("The workspace job rate limit did not clear.")
    job_id = result.raise_for_status().json()["id"]
    started = time.monotonic()
    while time.monotonic() - started < 170:
        job = client.get("/api/jobs/" + job_id).raise_for_status().json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        time.sleep(.45)
    raise TimeoutError("The memory check job timed out.")


def verify(client, restart):
    client.post("/api/auth/guest").raise_for_status()
    current = client.post("/api/projects", json={"name": "Engineering memory verification"}).raise_for_status().json()
    path = f'/api/projects/{current["id"]}'
    try:
        first = wait_job(client, path, {"mode": "local", "prompt": "Build a desktop phone stand."})
        original = wait_job(client, path, {"mode": "local", "prompt": "My preferred coating is ocean-blue."})
        assert original["status"] == "completed"
        loaded = client.get(path).raise_for_status().json()
        message = next(m for m in loaded["messages"] if m["content"] == "My preferred coating is ocean-blue.")
        records = [
            {"text": "Prototype budget is $75 maximum", "category": "budget"},
            {"text": "Use PLA for all printed parts", "category": "material", "parameter": "material", "value": "PLA"},
            {"text": "Keep the width at 80 mm", "category": "dimension", "parameter": "width", "value": 80},
        ]
        confirmed = [client.post(path + "/requirements", json=row).raise_for_status().json() for row in records]
        for index in range(31):
            result = wait_job(client, path, {"mode": "local", "prompt": f"Record unrelated observation {index}."})
            assert result["status"] == "completed"
        package_path = path + f'/revisions/{first["revision_id"]}/prototype'
        checksum = hashlib.sha256(client.get(package_path).raise_for_status().content).hexdigest()
        if restart:
            subprocess.run(["docker", "compose", "restart", "api", "worker"], check=True, timeout=60, capture_output=True)
            for attempt in range(30):
                try:
                    if client.get("/api/health").is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
        retained = client.get(path + "/requirements").raise_for_status().json()
        assert {r["id"] for r in confirmed} <= {r["id"] for r in retained if r["status"] == "confirmed"}
        assert hashlib.sha256(client.get(package_path).raise_for_status().content).hexdigest() == checksum
        recall = wait_job(client, path, {"mode": "provider", "prompt":
                          "What coating color did I prefer? Only answer the question. Keep the current design."})
        retrieved = any(message["id"] in record["result"]["episodes"] for record in recall["tools"]
                        if record["tool"] == "retrieve_project_memory")
        assert retrieved
        reply = client.get(path).raise_for_status().json()["messages"][-1]["content"]
        after = wait_job(client, path, {"operations": [{"tool": "set_dimensions", "parameters": {"width": 100}}]})
        assert after["status"] == "failed" and after["report"]["validation_runs"] == 1
        old_width = confirmed[-1]
        replacement = client.post(path + "/requirements", json={
            **records[-1], "text": "Keep the width at 100 mm", "value": 100, "supersedes": old_width["id"],
        }).raise_for_status().json()
        resumed = client.post(f'/api/jobs/{after["id"]}/resume').raise_for_status().json()
        for attempt in range(120):
            resumed = client.get("/api/jobs/" + resumed["id"]).raise_for_status().json()
            if resumed["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(.45)
        assert resumed["status"] == "completed"
        return {"intermediate_interactions": 31, "confirmed_retained": len(confirmed),
                "older_message_retrieved": retrieved, "live_answer_recalls_color": "ocean-blue" in reply.casefold()
                    or "ocean blue" in reply.casefold(), "live_recall_status": recall["status"],
                "restart_checked": restart, "same_package_bytes": True, "confirmed_conflict_blocked": True,
                "requirement_superseded": replacement["supersedes"] == old_width["id"], "resumed": True}
    finally:
        client.delete(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3010")
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("output/engineering-memory.json"))
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=12) as client:
        report = verify(client, args.restart)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))

