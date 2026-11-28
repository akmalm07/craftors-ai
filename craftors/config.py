import os
from pathlib import Path

ROOT = Path(os.environ.get("CRAFTORS_DATA", "data")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(ROOT / 'craftors.db').as_posix()}")
ENV = os.environ.get("CRAFTORS_ENV", "development")
MAX_UPLOAD = 8 * 1024 * 1024
JOB_TIMEOUT = 105

