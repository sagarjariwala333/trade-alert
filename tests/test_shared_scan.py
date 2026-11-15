"""Everybody's pairs and timeframes are scanned once, together; alerts go to the people who watch each one."""
import pytest
from helpers import *
from test_pipeline import FakeBinance
from fakes import FakeNet, new_device
from app import config, data, notify, users, runner as RN


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "s.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(data, "DEFAULT_START_MS", 0)
    return FakeBinance(1_800_000_000_000 + 30 * 60_000)


class Pool:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *a):
        self.jobs.append((fn.__name__, a))


def two_people():
    a = users.create_user("a@x.com", "password1", True)
    b = users.create_user("b@x.com", "password1", True)
    users.save_prefs(a["id"], ["BTCUSDT"], ["1h", "4h"], True, True)
    users.save_prefs(b["id"], ["BTCUSDT", "ETHUSDT"], ["4h"], True, True)
    return a, b


def test_each_combo_is_prepared_once(env):
    two_people()
    rn = RN.Runner(session=env)
    rn.pool = Pool()
    rn.bootstrap_all()
    assert sorted(a for _, a in rn.pool.jobs) == [("BTCUSDT", "1h"), ("BTCUSDT", "4h"), ("ETHUSDT", "4h")]


def test_no_people_nothing_to_scan(env):
    rn = RN.Runner(session=env)
    rn.pool = Pool()
    rn.bootstrap_all()
    rn.tick(now_ms=1_800_000_000_000 + 60_000)
    assert rn.pool.jobs == [] and RN.latest("BTCUSDT", "1h") is None


def test_first_tick_writes_a_started_note_per_combo(env):
    two_people()
    rn = RN.Runner(session=env)
    rn.pool = Pool()
    now = 1_800_000_000_000 + 6000
    rn.tick(now_ms=now)
    for sym, tf in (("BTCUSDT", "1h"), ("BTCUSDT", "4h"), ("ETHUSDT", "4h")):
        assert RN.latest(sym, tf)["status"] == "started", (sym, tf)
    assert RN.latest("ETHUSDT", "1h") is None


def test_new_combo_from_a_new_choice_gets_picked_up(env):
    a, b = two_people()
    rn = RN.Runner(session=env)
    rn.pool = Pool()
    rn.tick(now_ms=1_800_000_000_000 + 6000)
    users.save_prefs(b["id"], ["ETHUSDT"], ["1h", "4h"], True, True)
    rn.tick(now_ms=1_800_000_000_000 + 7000)
    assert RN.latest("ETHUSDT", "1h")["status"] == "started"
    assert ("ETHUSDT", "1h") in users.active_combos()


def test_close_scans_once_and_tells_the_watchers(env):
    fake = env
    a, b = two_people()
    told = []

    def fake_web(symbol, tf, pattern, detail, close_label, session=None):
        return {"status": "ok", "up": 50.0, "down": 30.0, "sideways": 20.0, "basis": "t"}
    rn = RN.Runner(session=fake, web_fn=fake_web, notifier=lambda p: told.append((p["symbol"], p["tf"], p["close_t"])))
    rn.retry_sleep = 0
    rn.now_ms = lambda: fake.now_ms
    step = config.tf_ms("1h")
    last_open = (fake.now_ms // step) * step
    fake2 = FakeBinance(last_open + step + 30 * 60_000, n=3001)
    rn.session = fake2
    rn.now_ms = lambda: fake2.now_ms
    data.sync("BTCUSDT", "1h", session=fake, now_ms=fake.now_ms)
    from app import stats
    stats.update("BTCUSDT", "1h")
    # only people watching BTCUSDT 1h hear about it: a, not b
    out = rn.process("BTCUSDT", "1h", last_open + step)
    assert out["status"] in ("ok", "no_pattern")
    assert all(t[:2] == ("BTCUSDT", "1h") for t in told) and len(told) <= 1


def test_real_dispatch_reaches_only_watchers_of_that_combo(env, monkeypatch):
    a, b = two_people()
    priv, sub, auth = new_device()
    users.add_push(a["id"], "https://push.example/a", sub["p256dh"], sub["auth"])
    users.add_push(b["id"], "https://push.example/b", sub["p256dh"], sub["auth"])
    p = {"symbol": "BTCUSDT", "tf": "1h", "close_t": 7, "close_label": "x", "price": 1.0, "status": "ok",
         "patterns": [{"name": "Doji", "family": "Candlestick", "bias": "neutral", "detail": "", "target": None,
                       "past": {"n": 0}, "web": {"status": "off"}}]}
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:o@example.com")
    push = FakeNet()
    notify.dispatch(p, push, FakeNet())
    assert [x["url"] for x in push.posts] == ["https://push.example/a"]        # b does not watch 1h
    push = FakeNet()
    notify.dispatch({**p, "tf": "4h"}, push, FakeNet())
    assert sorted(x["url"] for x in push.posts) == ["https://push.example/a", "https://push.example/b"]
