"""Test defaults. Real accounts start on the Free Pack; most older tests are about alerts, accounts and patterns,
not about plan limits, so new accounts in those tests start on Max. Tests about the Free Pack set it back."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def _default_plan_is_max(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "DEFAULT_PLAN", "max")


# ---------------------------------------------------------------- run the whole suite on PostgreSQL
# TEST_DATABASE_URL=postgresql://user:pass@localhost/pa_test pytest      (an empty database that may be wiped: every test starts clean)
# Without it, every test uses its own SQLite file, as before.
@pytest.fixture(autouse=True)
def _postgres_when_asked(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        yield
        return
    from app import config, db
    from app.models import Base
    monkeypatch.setattr(config, "DATABASE_URL", url)
    db.dispose_all()
    Base.metadata.drop_all(db.engine())
    yield
    db.dispose_all()


def pytest_collection_modifyitems(config, items):
    """The tests that build an OLD SQLite file by hand only make sense on SQLite."""
    if not os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="builds an old SQLite file by hand")
    for item in items:
        if item.name in ("test_alerts_made_before_the_extras_get_the_columns", "test_old_databases_get_the_new_column",
                         "test_older_database_gets_the_new_columns"):
            item.add_marker(skip)
