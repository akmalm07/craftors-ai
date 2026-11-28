import os
from tempfile import TemporaryDirectory

import pytest

storage = TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CRAFTORS_DATA"] = storage.name
os.environ.pop("DATABASE_URL", None)
os.environ["CRAFTORS_EMBED_WORKER"] = "1"
os.environ["CRAFTORS_ENV"] = "development"


@pytest.fixture(scope="session")
def initialized():
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")

