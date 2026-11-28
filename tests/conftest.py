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
for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "COMPATIBLE_API_KEY"):
    os.environ.pop(name, None)


@pytest.fixture(scope="session")
def initialized():
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")

