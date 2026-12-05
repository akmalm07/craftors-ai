import os
from tempfile import TemporaryDirectory

import pytest

storage = TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CRAFTORS_DATA"] = storage.name
os.environ.pop("DATABASE_URL", None)
os.environ["CRAFTORS_EMBED_WORKER"] = "1"
os.environ["CRAFTORS_ENV"] = "development"
# Tests never reach live providers. Fixtures set their own placeholder credentials.
os.environ["CRAFTORS_WEB_SEARCH"] = "0"
# Older suites build several projects per guest and many AI jobs. Plan limits are tested with the real defaults in
# test_accounts.py, which clears this override.
os.environ["CRAFTORS_PLANS"] = '{"guest": {"projects": 500, "tokens": 1000000000}}'

for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "COMPATIBLE_API_KEY"):
    os.environ.pop(name, None)


@pytest.fixture(scope="session")
def initialized():
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")

