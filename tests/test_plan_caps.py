"""How many pairs and timeframes each plan may watch (the numbers are placeholders; the rules are what is tested)."""
import pytest
from helpers import *
from fakes import FakeNet
from app import config, plans, users, web

PAIRS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LTCUSDT"]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "c.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", PAIRS)
    monkeypatch.setattr(config, "DEFAULT_PLAN", "free")
    monkeypatch.setattr(config, "MAX_PAIRS_PER_USER", 8)
    monkeypatch.setattr(config, "MAX_TFS_PER_USER", 6)
    monkeypatch.setattr(config, "COOKIE_SECURE", False)
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(users, "_DUMMY_HASH", None)


def mk(plan, email="p@x.com"):
    u = users.create_user(email, "password1", True)
    return users.set_plan(u["id"], plan)


def save(u, pairs, tfs):
    return users.save_prefs(u["id"], pairs, tfs, True, True)


def test_cap_function():
    assert plans.cap({"max_pairs": 2}, "max_pairs", 10) == 2
    assert plans.cap({"max_pairs": 20}, "max_pairs", 10) == 10          # the server's own limit is never passed
    assert plans.cap({"max_pairs": None}, "max_pairs", 7) == 7
    assert plans.cap({}, "max_pairs", 7) == 7


@pytest.mark.parametrize("plan,pairs,tfs", [("free", 2, 2), ("basic", 8, 4), ("max", 8, 6)])
def test_the_most_each_plan_may_save(plan, pairs, tfs):
    u = mk(plan)
    tf_pool = ["15m", "30m", "1h", "2h", "4h", "1d"] if plan != "free" else ["5m", "15m", "30m", "1h"]
    ok = save(u, PAIRS[:pairs], tf_pool[:tfs])
    assert len(ok["pairs"]) == pairs and len(ok["tfs"]) == tfs
    if pairs < len(PAIRS):
        with pytest.raises(ValueError, match=f"at most {pairs} pairs"):
            save(u, PAIRS[:pairs + 1], tf_pool[:1])
    if plan != "max":
        with pytest.raises(ValueError, match=f"at most {tfs} timeframes"):
            save(u, PAIRS[:1], tf_pool[:tfs + 1])
    else:
        with pytest.raises(ValueError, match="at most 6 timeframes"):
            save(u, PAIRS[:1], ["5m", "15m", "30m", "1h", "2h", "4h", "1d"][:7])
    assert len(users.get_user(u["id"])["pairs"]) == pairs                # a refused save changes nothing


def test_free_message_names_the_plan():
    u = mk("free")
    with pytest.raises(ValueError, match="in the Free Pack"):
        save(u, PAIRS[:3], ["1h"])
    with pytest.raises(ValueError, match="in the Free Pack"):
        save(u, PAIRS[:1], ["5m", "15m", "30m"])


def test_a_move_down_to_a_smaller_plan_cuts_the_list_without_deleting_it():
    u = mk("max")
    save(u, PAIRS[:6], ["15m", "30m", "1h", "2h", "4h", "1d"])
    d = users.set_plan(u["id"], "basic")
    assert d["pairs"] == PAIRS[:6] and d["tfs"] == ["15m", "30m", "1h", "2h"]
    d = users.set_plan(u["id"], "free")
    assert d["pairs"] == PAIRS[:2] and d["tfs"] == ["15m", "30m"]
    d = users.set_plan(u["id"], "max")                                   # and back up: the old choice is still there
    assert d["pairs"] == PAIRS[:6] and len(d["tfs"]) == 6
    assert [u2["pairs"] for u2 in users.all_users()] == [PAIRS[:6]]


def test_all_users_also_obeys_the_cap():
    a, b = mk("max", "a@x.com"), mk("max", "b@x.com")
    save(a, PAIRS[:6], ["1h"])
    save(b, PAIRS[:6], ["1h"])
    users.set_plan(b["id"], "free")
    got = {u["email"]: u["pairs"] for u in users.all_users()}
    assert got == {"a@x.com": PAIRS[:6], "b@x.com": PAIRS[:2]}


def test_the_server_limit_still_applies_to_every_plan(monkeypatch):
    monkeypatch.setattr(config, "MAX_PAIRS_PER_USER", 3)
    u = mk("max")
    with pytest.raises(ValueError):
        save(u, PAIRS[:4], ["1h"])
    assert len(save(u, PAIRS[:3], ["1h"])["pairs"]) == 3
    b = mk("basic", "b@x.com")
    assert plans.cap(plans.PLANS["basic"], "max_pairs", config.MAX_PAIRS_PER_USER) == 3
    with pytest.raises(ValueError, match="at most 3 pairs"):
        save(b, PAIRS[:4], ["1h"])


def test_free_still_cannot_pick_a_long_timeframe():
    u = mk("free")
    with pytest.raises(ValueError, match="not in the Free Pack"):
        save(u, PAIRS[:1], ["4h"])


def test_web_shows_and_enforces_the_caps():
    app = web.create_app(type("R", (), {"status": {}, "bootstrap_all": lambda s: None})(), FakeNet(), FakeNet())
    cl = app.test_client()
    cl.post("/api/signup", json={"email": "w@x.com", "password": "password1", "accept": True})
    me = cl.get("/api/me").get_json()
    assert me["config"]["max_pairs"] == 2 and me["config"]["max_tfs"] == 2
    r = cl.post("/api/prefs", json={"pairs": PAIRS[:3], "tfs": ["1h"]})
    assert r.status_code == 400 and "at most 2 pairs" in r.get_json()["error"]
    r = cl.post("/api/prefs", json={"pairs": PAIRS[:2], "tfs": ["15m", "1h"]})
    assert r.status_code == 200
    users.set_plan(users.user_by_email("w@x.com")["id"], "basic")
    me = cl.get("/api/me").get_json()
    assert me["config"]["max_pairs"] == 8 and me["config"]["max_tfs"] == 4
    assert cl.post("/api/prefs", json={"pairs": PAIRS[:8], "tfs": ["15m", "1h", "2h", "4h"]}).status_code == 200
    assert cl.post("/api/prefs", json={"pairs": PAIRS[:8], "tfs": ["15m", "1h", "2h", "4h", "1d"]}).status_code == 400
    users.set_plan(users.user_by_email("w@x.com")["id"], "max")
    me = cl.get("/api/me").get_json()
    assert me["config"]["max_pairs"] == 8 and me["config"]["max_tfs"] == 6
