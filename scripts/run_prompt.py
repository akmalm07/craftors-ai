"""Run one prompt through the full generation pipeline in-process and save every artifact for inspection.

    python scripts/run_prompt.py "a money box ..." --out output/runs/money-box [--mode provider|local]

Uses a throwaway data folder and the provider credentials in .env. Nothing touches the main database.
"""
import argparse
import json
import os
import sys
import tempfile
import time
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_env():
    path = ROOT / ".env"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ[key.strip()] = value.strip().strip('"')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--out", required=True)
    parser.add_argument("--mode", default="provider")
    parser.add_argument("--timeout", type=int, default=1500)
    args = parser.parse_args()
    load_env()
    os.environ["CRAFTORS_DATA"] = tempfile.mkdtemp(prefix="craftors-run-")
    os.environ.pop("DATABASE_URL", None)
    os.environ["CRAFTORS_EMBED_WORKER"] = "1"
    os.environ["CRAFTORS_ENV"] = "development"
    os.environ["CRAFTORS_SEED_LIBRARY"] = "0"
    os.environ["CRAFTORS_PLANS"] = '{"guest": {"projects": 50, "tokens": 1000000000}}'
    from alembic import command
    from alembic.config import Config
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    from fastapi.testclient import TestClient
    from craftors.api import app
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    with TestClient(app) as client:
        client.post("/api/auth/guest")
        project = client.post("/api/projects", json={"name": "Run"}).json()
        path = f"/api/projects/{project['id']}"
        job = client.post(path + "/jobs", json={"prompt": args.prompt, "mode": args.mode})
        job.raise_for_status()
        key = job.json()["id"]
        while True:
            data = client.get(f"/api/jobs/{key}").json()
            if data["status"] == "awaiting_approval" and data.get("approval"):
                print("approving proposal", data["approval"]["id"][:12])
                client.post(f"/api/jobs/{key}/approval", json={"proposal_id": data["approval"]["id"], "approve": True})
                continue
            if data["status"] in {"completed", "failed", "cancelled"}:
                break
            if time.time() - started > args.timeout:
                break
            time.sleep(2)
        (out / "job.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        print("status", data["status"], data.get("error"), f"{time.time() - started:.0f}s")
        if not data.get("revision_id"):
            return 1
        revision = client.get(f"{path}/revisions/{data['revision_id']}").json()
        (out / "revision.json").write_text(json.dumps(revision, indent=2, default=str), encoding="utf-8")
        package = client.get(f"{path}/revisions/{data['revision_id']}/prototype")
        if package.status_code == 200:
            (out / "prototype.zip").write_bytes(package.content)
            with zipfile.ZipFile(BytesIO(package.content)) as archive:
                archive.extractall(out / "prototype")
        project_view = client.get(path).json()
        (out / "messages.json").write_text(json.dumps(project_view["messages"], indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
