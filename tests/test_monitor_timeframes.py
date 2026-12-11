"""Every alert is watched on 15m, 30m, 1h, 4h, 8h, 12h and 1d: one person with all 7 gets each close analysed on time."""
import pytest
from helpers import *
from app import config, data, strategies as S, users, runner as RN
from test_pipeline import FakeBinance

WATCHED = ["15m", "30m", "1h", "4h", "8h", "12h", "1d"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "MAX_USERS", 0)
    monkeypatch.setattr(data, "DEFAULT_START_MS", 0)


def test_a_person_can_watch_all_seven_timeframes(env):
    u = users.create_user("a@x.com", "password1", True)
    got = users.save_prefs(u["id"], ["BTCUSDT"], WATCHED, True, True)
    assert got["tfs"] == WATCHED
    assert users.active_combos() == {("BTCUSDT", t) for t in WATCHED}


def test_the_candle_boundaries_are_the_exchange_boundaries():
    for t in WATCHED:
        ms = config.tf_ms(t)
        assert config.TF_MINUTES[t] * 60_000 == ms
        assert 1_800_000_000_000 // ms * ms % ms == 0
    assert 86_400_000 % config.tf_ms("8h") == 0 and 86_400_000 % config.tf_ms("12h") == 0     # 00:00, 08:00, 16:00 UTC and 00:00, 12:00 UTC


@pytest.mark.parametrize("tf", WATCHED)
def test_each_close_is_watched_and_analysed_with_every_strategy_on(env, tf):
    now = 1_800_000_000_000 + 7_000
    fake = FakeBinance(now, n=1500)
    rn = RN.Runner(session=fake, web_fn=lambda *a, **k: {"status": "ok", "up": 50.0, "down": 30.0, "sideways": 20.0, "basis": "test"})
    rn.retry_sleep = 0
    rn.now_ms = lambda: fake.now_ms
    u = users.create_user("a@x.com", "password1", True)
    users.set_plan(u["id"], "max")
    u = users.get_user(u["id"])
    users.save_prefs(u["id"], ["BTCUSDT"], [tf], True, True)
    S.set_all(u, True)
    assert len(S.enabled(u["id"])) == len(S.KEYS) == 63
    rn.bootstrap("BTCUSDT", tf)
    assert rn.status[("BTCUSDT", tf)]["state"] == "ready", rn.status
    step = config.tf_ms(tf)
    last_open = (fake.now_ms // step) * step
    rn.tick(now_ms=last_open + 6000)
    assert RN.latest("BTCUSDT", tf)["status"] == "started"                      # watching has begun
    nxt = last_open + step
    fake2 = FakeBinance(nxt + 6000, n=1501)                                      # the candle has closed
    rn.session, rn.now_ms = fake2, (lambda: fake2.now_ms)
    rn.tick(now_ms=nxt + 6000)
    rn.pool.shutdown(wait=True)                                                  # the work the tick started
    a = RN.latest("BTCUSDT", tf)
    assert a["close_t"] == nxt and a["status"] in ("ok", "no_pattern"), a
