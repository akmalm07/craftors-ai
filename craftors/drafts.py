"""Short-lived, job-scoped CAD preview files and their ordered frame index."""
import json
import shutil
import time

from .config import ROOT

DRAFT_TTL = 300


def draft_dir(token):
    return ROOT / "drafts" / token


def draft_index(token):
    try:
        return json.loads((draft_dir(token) / "frames.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def reap_drafts():
    root = ROOT / "drafts"
    if not root.is_dir():
        return
    cutoff = time.time() - DRAFT_TTL
    for path in root.iterdir():
        try:
            if path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except FileNotFoundError:
            continue
