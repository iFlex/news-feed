import os
import tempfile

# Must run before `app` is imported: point the app at a throwaway database.
os.environ["NEWSFEED_DATA_DIR"] = tempfile.mkdtemp(prefix="newsfeed-test-")
os.environ["NEWSFEED_DATABASE_URL"] = ""
os.environ["NEWSFEED_SCHEDULER_ENABLED"] = "false"
os.environ["NEWSFEED_SEED_ON_EMPTY"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client():
    from app.db import Base, engine
    from app.main import app

    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:  # the search index isn't part of the ORM metadata
        conn.exec_driver_sql("DROP TABLE IF EXISTS items_fts")
