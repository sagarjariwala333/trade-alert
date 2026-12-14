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


@pytest.fixture(autouse=True)
def _old_signal_numbers(request, monkeypatch):
    """Many older tests are about HOW the Free pick works, written with the first numbers (Divergence always on + 1 pick; Basic sees
    everything). The starting numbers have changed (Free: any, 2; Basic: any, 6). The pick rules do not depend on the numbers, so those tests
    keep the first ones. test_admin_plans.py and test_the_starting_numbers use the real ones."""
    if request.node.fspath.basename in ("test_admin_plans.py", "test_my_alerts.py") or request.node.name == "test_the_starting_numbers":
        return
    from app import plans
    monkeypatch.setitem(plans.PLANS["free"], "signals", {"fixed": ["Divergence"], "slots": 1})
    monkeypatch.setitem(plans.PLANS["basic"], "signals", None)
    for name in ("free", "basic", "max"):                  # the alert limit (a signal + a timeframe each) has its own tests: test_my_alerts.py
        monkeypatch.setitem(plans.PLANS[name], "alert_slots", None)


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
