"""Plans (Free / Basic / Max), the signals a Free person picks, what each person may see, ads, and alerts per person."""
import json
import os
import shutil

import pytest
from helpers import *
from fakes import FakeNet, new_device, decrypt_push
import dbq
from app import access, ads, config, i18n, notify, plans, telegram, users


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "p.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    monkeypatch.setattr(config, "VAPID_SUBJECT", "mailto:owner@example.com")
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setattr(config, "TELEGRAM_BOT_USERNAME", "trade_alert_bot")
    monkeypatch.setattr(config, "DEFAULT_PLAN", "free")
    monkeypatch.setattr(config, "AD_SECONDS", 15)
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    monkeypatch.setattr(notify, "RETRY_SLEEP", 0)
    monkeypatch.setattr(users, "_DUMMY_HASH", None)


def mk(email="f@x.com", plan=None):
    u = users.create_user(email, "password1", True)
    return users.set_plan(u["id"], plan) if plan else u


def pat(name, family, **kw):
    p = {"name": name, "family": family, "bias": "bullish", "detail": "d " + name, "target": None,
         "past": {"n": 40, "up": 55.0, "down": 20.0, "sideways": 25.0, "few": False, "candles": 3000, "counts": {}}}
    p.update(kw)
    return p


DIV = pat("Bullish RSI Divergence", "Indicators")
HIDDEN_DIV = pat("Bearish Hidden MACD hist Divergence", "Indicators")
GART = pat("Bullish Gartley", "Harmonic")
HAM = pat("Hammer", "Candlestick")
IND = pat("RSI Overbought", "Indicators")


def analysis(pats, close_t=10_000, tf="1h", sym="BTCUSDT", status="ok"):
    return {"symbol": sym, "tf": tf, "close_t": close_t, "close_label": "L", "next_close_label": "N", "price": 123.4,
            "atr": 5.0, "candles_read": 1500, "status": status, "patterns": pats}


# ---------------------------------------------------------------- the plans themselves
def test_three_plans_and_free_is_the_default():
    assert list(plans.PLANS) == ["free", "basic", "max"]
    assert mk()["plan"] == "free"
    assert plans.PLANS["free"]["ads"] is True and plans.PLANS["max"]["ads"] is False and plans.PLANS["basic"]["ads"] is False
    assert plans.PLANS["free"]["max_tf"] == "1h" and plans.PLANS["free"]["history_items"] == 2


def test_unknown_default_plan_falls_back_to_free(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_PLAN", "gold")
    assert plans.default_name() == "free" and mk()["plan"] == "free"


def test_free_pack_timeframes_stop_at_1h():
    free = plans.PLANS["free"]
    assert [t for t in config.TF_MINUTES if plans.tf_ok(free, t)] == ["1m", "3m", "5m", "15m", "30m", "1h"]
    assert all(plans.tf_ok(plans.PLANS["max"], t) for t in config.TF_MINUTES)
    assert plans.filter_tfs(free, ["4h", "15m", "1d", "1h"]) == ["15m", "1h"]


def test_new_free_account_starts_on_1h_only():
    assert mk()["tfs"] == ["1h"]
    users.create_user("m@x.com", "password1", True)       # still free
    config.DEFAULT_PLAN = "max"
    assert mk("max@x.com")["tfs"] == ["1h", "4h", "12h", "1d"]


def test_free_cannot_save_a_higher_timeframe_but_max_can():
    f, m = mk("f@x.com"), mk("m@x.com", "max")
    users.save_prefs(f["id"], ["BTCUSDT"], ["15m", "1h"], True, True)
    for tfs in (["4h"], ["1h", "1d"], ["12h", "30m"]):
        with pytest.raises(ValueError):
            users.save_prefs(f["id"], ["BTCUSDT"], tfs, True, True)
    assert users.get_user(f["id"])["tfs"] == ["15m", "1h"]
    assert users.save_prefs(m["id"], ["BTCUSDT"], ["4h", "1d"], True, True)["tfs"] == ["4h", "1d"]


def test_moving_to_a_smaller_plan_never_uses_a_blocked_timeframe():
    m = mk("m@x.com", "max")
    users.save_prefs(m["id"], ["BTCUSDT"], ["1h", "4h", "1d"], True, True)
    assert users.get_user(m["id"])["tfs"] == ["1h", "4h", "1d"]
    assert users.set_plan(m["id"], "free")["tfs"] == ["1h"]                      # the allowed one is kept
    users.save_prefs(m["id"], ["BTCUSDT"], ["1h"], True, True)
    users.set_plan(m["id"], "max")
    users.save_prefs(m["id"], ["BTCUSDT"], ["4h", "1d"], True, True)
    assert users.set_plan(m["id"], "free")["tfs"] == ["1h"]                      # none allowed -> the plan's default
    assert ("BTCUSDT", "4h") not in users.active_combos() and ("BTCUSDT", "1h") in users.active_combos()
    assert users.recipients("BTCUSDT", "4h") == [] and len(users.recipients("BTCUSDT", "1h")) == 1


def test_set_plan_checks_the_name():
    u = mk()
    with pytest.raises(ValueError):
        users.set_plan(u["id"], "gold")
    assert users.set_plan(u["id"], "basic")["plan"] == "basic"
    assert users.user_by_email(" F@X.com ")["plan"] == "basic" and users.user_by_email("no@x.com") is None


def test_older_database_gets_the_new_columns(tmp_path, monkeypatch):
    import sqlite3
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("""CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL,
        created INTEGER NOT NULL, pairs TEXT NOT NULL, tfs TEXT NOT NULL, push_on INTEGER NOT NULL DEFAULT 1,
        tg_on INTEGER NOT NULL DEFAULT 1, tg_chat TEXT, accepted INTEGER NOT NULL DEFAULT 0)""")
    con.execute("INSERT INTO users(email,pw,created,pairs,tfs,accepted) VALUES('o@x.com','x',1,'[\"BTCUSDT\"]','[\"1h\",\"4h\"]',1)")
    con.commit(); con.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    u = users.user_by_email("o@x.com")
    assert u["plan"] == "free" and u["lang"] == "" and u["tfs"] == ["1h"]


# ---------------------------------------------------------------- signals
def test_signal_names():
    assert plans.signal_of(DIV) == "Divergence" and plans.signal_of(HIDDEN_DIV) == "Divergence"
    assert plans.signal_of(IND) == "Indicators" and plans.signal_of(GART) == "Harmonic" and plans.signal_of(HAM) == "Candlestick"


def test_every_real_divergence_name_is_the_divergence_signal():
    """The names come from the real detector (6 indicators x regular/hidden x bullish/bearish), not typed here."""
    from app import scan as engine
    from test_divergence import run, INDS, LOWS, HIGHS
    hid_low = [(0, 130), (30, 100), (45, 125), (80, 105), (100, 130)]
    hid_high = [(0, 70), (30, 100), (45, 75), (80, 95), (100, 70)]
    cases = [(LOWS, 'L', 30.0, 40.0), (hid_low, 'L', 40.0, 30.0), (HIGHS, 'H', 70.0, 60.0), (hid_high, 'H', 60.0, 70.0)]
    seen = set()
    for label, attr in INDS:
        for rows, kind, v1, v2 in cases:
            ctx, i, _gap, got = run(path_rows(rows), kind, attr, v1, v2)
            assert len(got) == 1
            dets = [d for d in engine.detect_raw(ctx, i) if d["name"].endswith("Divergence")]
            assert [d["name"] for d in dets] == [got[0][0]] and dets[0]["family"] == "Indicators"
            assert plans.signal_of(dets[0]) == "Divergence"
            seen.add(dets[0]["name"])
    assert len(seen) == 24


def test_catalog_has_divergence_and_every_family_once():
    from app.patterns import load_all
    cat = plans.catalog()
    assert cat[0] == "Divergence" and len(cat) == len(set(cat))
    assert set(cat[1:]) == {f for f, _s, _fn in load_all()} 
    assert "Divergence" not in plans.choosable(plans.PLANS["free"]) and "Harmonic" in plans.choosable(plans.PLANS["free"])
    assert plans.choosable(plans.PLANS["max"]) == []


def test_picking_signals():
    u = mk()
    assert users.chosen_signals(u["id"]) == {}
    assert users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=5000) == {"Harmonic": 5000}
    assert users.save_chosen_signals(u["id"], ["Divergence", "Harmonic"], now_ms=9000) == {"Harmonic": 5000}      # fixed one ignored, start kept
    with pytest.raises(ValueError):
        users.save_chosen_signals(u["id"], ["Harmonic", "Candlestick"], now_ms=9000)                          # one slot only
    with pytest.raises(ValueError):
        users.save_chosen_signals(u["id"], ["Nonsense"], now_ms=9000)
    assert users.chosen_signals(u["id"]) == {"Harmonic": 5000}                                                 # failed saves change nothing
    assert users.save_chosen_signals(u["id"], [], now_ms=9500) == {}
    assert users.save_chosen_signals(u["id"], ["Candlestick"], now_ms=10_000) == {"Candlestick": 10_000}


def test_switching_back_never_shows_the_past():
    u = mk()
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=1000)
    users.save_chosen_signals(u["id"], ["Candlestick"], now_ms=2000)
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=3000)                 # toggle back
    assert users.chosen_signals(u["id"]) == {"Harmonic": 3000}                    # starts again from NOW, not from 1000
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=4000)                 # saving the same pick again keeps it
    assert users.chosen_signals(u["id"]) == {"Harmonic": 3000}


def test_plans_without_a_signal_list_have_no_choice():
    m = mk("m@x.com", "max")
    with pytest.raises(ValueError):
        users.save_chosen_signals(m["id"], ["Harmonic"])
    assert users.signal_starts(m) is None
    assert users.signal_starts(mk("f@x.com")) == {"Divergence": 0}


def test_signal_starts_for_free():
    u = mk()
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=7000)
    assert users.signal_starts(users.get_user(u["id"])) == {"Divergence": 0, "Harmonic": 7000}


# ---------------------------------------------------------------- what a person may see
def test_free_sees_divergence_always_and_the_pick_only_from_the_pick_on():
    u = mk()
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=5000)
    u = users.get_user(u["id"])
    both = analysis([DIV, GART, HAM], close_t=6000)
    assert [p["name"] for p in access.entitled(u, both)] == ["Bullish RSI Divergence", "Bullish Gartley"]   # not Hammer
    before = analysis([DIV, GART], close_t=4999)
    assert [p["name"] for p in access.entitled(u, before)] == ["Bullish RSI Divergence"]                     # Harmonic is before the pick
    assert [p["name"] for p in access.entitled(u, analysis([GART], close_t=5000))] == ["Bullish Gartley"]   # the pick's own moment counts
    assert access.entitled(u, analysis([HAM, IND], close_t=9000)) == []


def test_max_sees_everything_untouched():
    m = mk("m@x.com", "max")
    a = analysis([DIV, GART, HAM])
    assert access.entitled(m, a) == a["patterns"]
    assert access.view(m, a, set()) is a
    rows = [analysis([DIV]), analysis([], status="no_pattern")]
    assert access.history(m, rows, set()) == rows


def test_locked_result_says_nothing_about_the_signal():
    u = mk()
    a = analysis([DIV, GART], close_t=6000)
    v = access.view(u, a, set())
    assert v["status"] == "locked" and v["patterns"] == []
    assert set(v) == {"symbol", "tf", "close_t", "close_label", "next_close_label", "status", "patterns", "count"}
    assert v["count"] == 1                                                        # only how many (the Divergence; Gartley is not theirs), not what
    text = json.dumps(v)
    for secret in ("Divergence", "RSI", "Indicators", "123.4", "price", "bias", "Gartley"):
        assert secret not in text, secret


def test_after_the_ad_the_result_opens_but_only_their_own_signals():
    u = mk()
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=1)
    u = users.get_user(u["id"])
    a = analysis([DIV, GART, HAM], close_t=6000)
    v = access.view(u, a, {("1h", 6000)})
    assert v["status"] == "ok" and [p["name"] for p in v["patterns"]] == ["Bullish RSI Divergence", "Bullish Gartley"]
    assert v["price"] == 123.4
    assert access.view(u, a, {("4h", 6000)})["status"] == "locked"               # another timeframe's ad does not open it
    assert access.view(u, a, {("1h", 5999)})["status"] == "locked"


def test_hidden_signals_look_like_no_pattern():
    u = mk()
    v = access.view(u, analysis([HAM, IND]), set())
    assert v["status"] == "no_pattern" and v["patterns"] == []


def test_other_statuses_pass_through():
    u = mk()
    for st in ("no_pattern", "started", "error"):
        a = analysis([], status=st)
        assert access.view(u, a, set()) is a
    assert access.view(u, None, set()) is None


def test_history_shows_only_the_last_two_signals_and_no_blank_rows():
    u = mk()
    rows = [analysis([DIV], close_t=t) for t in (9000, 8000, 7000, 6000)]
    rows.insert(1, analysis([], status="no_pattern", close_t=8500))
    rows.insert(2, analysis([HAM], close_t=8200))                                  # not theirs
    h = access.history(u, rows, {("1h", 9000)})
    assert [r["close_t"] for r in h] == [9000, 8000]
    assert h[0]["status"] == "ok" and h[1]["status"] == "locked"
    assert access.history(u, [], set()) == []


# ---------------------------------------------------------------- ads
def test_ad_needs_its_full_time():
    u = mk()
    s = ads.start(u["id"], "BTCUSDT", "1h", 6000, now=1000.0)
    assert s["seconds"] == 15 and s["provider"] == "placeholder" and len(s["token"]) >= 16
    for early in (1000.0, 1010.0, 1014.9):
        with pytest.raises(ValueError, match="not finished"):
            ads.complete(u["id"], s["token"], now=early)
    assert not ads.is_revealed(u["id"], "BTCUSDT", "1h", 6000)
    assert ads.complete(u["id"], s["token"], now=1015.0) == ("BTCUSDT", "1h", 6000)
    assert ads.is_revealed(u["id"], "BTCUSDT", "1h", 6000) and ads.revealed(u["id"], "BTCUSDT") == {("1h", 6000)}
    assert ads.revealed(u["id"], "ETHUSDT") == set()


def test_an_ad_opens_one_result_once():
    u = mk()
    s = ads.start(u["id"], "BTCUSDT", "1h", 6000, now=1000.0)
    ads.complete(u["id"], s["token"], now=1020.0)
    with pytest.raises(ValueError, match="already used"):
        ads.complete(u["id"], s["token"], now=1030.0)
    s2 = ads.start(u["id"], "BTCUSDT", "1h", 7000, now=1030.0)                      # a new result needs a new ad
    assert not ads.is_revealed(u["id"], "BTCUSDT", "1h", 7000)
    ads.complete(u["id"], s2["token"], now=1050.0)
    assert ads.revealed(u["id"], "BTCUSDT") == {("1h", 6000), ("1h", 7000)}


def test_ad_token_belongs_to_one_person_and_must_be_real_and_fresh():
    a, b = mk("a@x.com"), mk("b@x.com")
    s = ads.start(a["id"], "BTCUSDT", "1h", 6000, now=1000.0)
    with pytest.raises(ValueError, match="not started"):
        ads.complete(b["id"], s["token"], now=2000.0)
    for bad in ("", None, "nope", "x" * 500):
        with pytest.raises(ValueError, match="not started"):
            ads.complete(a["id"], bad, now=2000.0)
    with pytest.raises(ValueError, match="too long"):
        ads.complete(a["id"], s["token"], now=1000.0 + config.AD_SESSION_MINUTES * 60 + 1)
    assert not ads.is_revealed(b["id"], "BTCUSDT", "1h", 6000) and not ads.is_revealed(a["id"], "BTCUSDT", "1h", 6000)


def test_too_many_open_ads():
    u = mk()
    for k in range(ads.MAX_OPEN):
        ads.start(u["id"], "BTCUSDT", "1h", 1000 + k, now=1000.0)
    with pytest.raises(ValueError, match="too many"):
        ads.start(u["id"], "BTCUSDT", "1h", 9999, now=1000.0)
    ads.start(u["id"], "BTCUSDT", "1h", 9999, now=1000.0 + config.AD_SESSION_MINUTES * 60 + 5)     # old ones expire


def test_deleting_the_account_removes_everything_new():
    u = mk()
    users.save_chosen_signals(u["id"], ["Harmonic"], now_ms=1)
    users.record_ack(u["id"], "login")
    s = ads.start(u["id"], "BTCUSDT", "1h", 6000, now=1000.0)
    ads.complete(u["id"], s["token"], now=1100.0)
    ads.start(u["id"], "BTCUSDT", "1h", 7000, now=1000.0)
    users.delete_user(u["id"], "password1")
    con = dbq.connect()
    for table in ("user_signals", "acks", "ad_sessions", "reveals", "users"):
        assert con.execute(f"select count(*) from {table}").fetchone()[0] == 0, table


def test_ack_record():
    u = mk()
    users.record_ack(u["id"], "signup", now=100)
    users.record_ack(u["id"], "login", now=200)
    assert users.acks(u["id"]) == [{"at": 100, "kind": "signup", "version": config.ACK_VERSION}, {"at": 200, "kind": "login", "version": config.ACK_VERSION}]


# ---------------------------------------------------------------- alerts per person
def payload(pats, tf="1h", close_t=6000):
    return {"symbol": "BTCUSDT", "tf": tf, "close_t": close_t, "close_label": "2026-10-31 08:00 SGT", "price": 135.4,
            "status": "ok", "patterns": pats}


def with_devices(*us):
    priv, sub, auth = new_device()
    for k, u in enumerate(us):
        users.add_push(u["id"], f"https://push.example/{u['email']}", sub["p256dh"], sub["auth"])
        users.link_telegram(users.new_tg_token(u["id"]), 100 + k)
    return priv, auth


def test_free_person_is_told_only_that_a_signal_was_found():
    f, m = mk("f@x.com"), mk("m@x.com", "max")
    priv, auth = with_devices(f, m)
    push, tg = FakeNet(), FakeNet()
    out = notify.dispatch(payload([DIV, GART]), push, tg)
    assert out == {"people": 2, "push": 2, "telegram": 2}
    by_url = {p["url"]: json.loads(decrypt_push(p["data"], priv, auth)) for p in push.posts}
    free_push = by_url["https://push.example/f@x.com"]
    assert free_push == {"title": "1 Signal Identified", "body": "BTCUSDT 1h. Open the app to see it.", "tag": "BTCUSDT-1h",
                         "url": "/?s=BTCUSDT&tf=1h&c=6000"}
    text = [p["json"]["text"] for p in tg.posts if p["json"]["chat_id"] == "100"][0]
    assert text == f"1 Signal Identified\nBTCUSDT 1h. Open the app to see it.\n{config.NOTICE}"          # 1 = the Divergence only; Gartley is not theirs
    for leak in ("Divergence", "RSI", "Gartley", "135.4", "%"):
        assert leak not in json.dumps(free_push) and leak not in text, leak
    max_push = by_url["https://push.example/m@x.com"]
    assert max_push["title"] == "BTCUSDT 1h: 2 patterns formed"
    max_text = [p["json"]["text"] for p in tg.posts if p["json"]["chat_id"] == "101"][0]
    assert "Bullish RSI Divergence" in max_text and "Bullish Gartley" in max_text


def test_a_signal_the_person_does_not_have_sends_nothing_and_is_not_counted_as_sent():
    f = mk("f@x.com")
    with_devices(f)
    push, tg = FakeNet(), FakeNet()
    assert notify.dispatch(payload([GART, HAM]), push, tg) == {"people": 0, "push": 0, "telegram": 0}
    assert push.posts == [] and tg.posts == []
    assert users.claim_alert(f["id"], "BTCUSDT", "1h", 6000) is True              # still unclaimed


def test_the_pick_only_alerts_from_its_start():
    f = mk("f@x.com")
    with_devices(f)
    users.save_chosen_signals(f["id"], ["Harmonic"], now_ms=5000)
    assert notify.dispatch(payload([GART], close_t=4000), FakeNet(), FakeNet())["people"] == 0
    assert notify.dispatch(payload([GART], close_t=6000), FakeNet(), FakeNet())["people"] == 1


def test_free_person_is_told_once_per_close():
    f = mk("f@x.com")
    with_devices(f)
    assert notify.dispatch(payload([DIV]), FakeNet(), FakeNet())["people"] == 1
    assert notify.dispatch(payload([DIV]), FakeNet(), FakeNet())["people"] == 0


def test_free_person_does_not_get_other_timeframes():
    f = mk("f@x.com")
    with_devices(f)
    assert notify.dispatch(payload([DIV], tf="4h"), FakeNet(), FakeNet())["people"] == 0


def test_telegram_alert_carries_the_site_address_when_set(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_URL", "https://alert.example")
    f = mk("f@x.com")
    with_devices(f)
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([DIV]), push, tg)
    assert tg.posts[0]["json"]["text"] == f"1 Signal Identified\nBTCUSDT 1h. Open the app to see it.\nhttps://alert.example/?s=BTCUSDT&tf=1h&c=6000\n{config.NOTICE}"


def test_alert_words_follow_the_persons_language(tmp_path, monkeypatch):
    d = tmp_path / "i18n"
    d.mkdir()
    shutil.copy(os.path.join(i18n.DIR, "en.json"), d / "en.json")
    (d / "zz.json").write_text(json.dumps({"lang.name": "Zed", "server.signals_identified": "ZZ found {n}"}), encoding="utf-8")
    monkeypatch.setattr(i18n, "DIR", str(d))
    f, g = mk("f@x.com"), mk("g@x.com")
    users.save_prefs(f["id"], ["BTCUSDT"], ["1h"], True, True, lang="zz")
    with pytest.raises(ValueError):
        users.save_prefs(g["id"], ["BTCUSDT"], ["1h"], True, True, lang="qq")
    priv, auth = with_devices(f, g)
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([DIV]), push, tg)
    got = {p["url"]: json.loads(decrypt_push(p["data"], priv, auth)) for p in push.posts}
    assert got["https://push.example/f@x.com"]["title"] == "ZZ found 1"
    assert got["https://push.example/f@x.com"]["body"] == "BTCUSDT 1h. Open the app to see it."          # missing key -> English
    assert got["https://push.example/g@x.com"]["title"] == "1 Signal Identified"


def test_language_choice_is_kept_and_checked(tmp_path, monkeypatch):
    f = mk()
    assert f["lang"] == ""
    assert users.save_prefs(f["id"], ["BTCUSDT"], ["1h"], True, True, lang="en")["lang"] == "en"
    assert users.save_prefs(f["id"], ["BTCUSDT"], ["1h"], True, True)["lang"] == "en"           # not given -> kept
    assert users.save_prefs(f["id"], ["BTCUSDT"], ["1h"], True, True, lang="")["lang"] == ""    # back to automatic
    for bad in ("xx", "../en", "EN", 5):
        with pytest.raises(ValueError):
            users.save_prefs(f["id"], ["BTCUSDT"], ["1h"], True, True, lang=bad)


def test_one_message_per_group_not_per_person():
    """People with the same signals and plan get the very same text object (no per-person rebuild)."""
    a, b = mk("a@x.com", "max"), mk("b@x.com", "max")
    with_devices(a, b)
    seen = []
    orig = notify.build
    notify.build = lambda p: (seen.append(1), orig(p))[1]
    try:
        notify.dispatch(payload([DIV]), FakeNet(), FakeNet())
    finally:
        notify.build = orig
    assert len(seen) == 1


# ---------------------------------------------------------------- the small tool that moves an account to a plan
def test_set_plan_tool(capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("set_plan_tool", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "set_plan.py"))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    u = mk("t@x.com")
    assert tool.main(["x", "t@x.com", "MAX"]) == 0 and users.get_user(u["id"])["plan"] == "max"
    assert "free -> max" in capsys.readouterr().out
    assert tool.main(["x", "t@x.com", "gold"]) == 1 and users.get_user(u["id"])["plan"] == "max"
    assert tool.main(["x", "nobody@x.com", "free"]) == 1
    assert tool.main(["x", "t@x.com"]) == 2


def test_the_count_in_the_alert_is_only_what_the_person_has():
    f = mk("f@x.com")
    users.save_chosen_signals(f["id"], ["Harmonic"], now_ms=1)
    with_devices(f)
    push, tg = FakeNet(), FakeNet()
    notify.dispatch(payload([DIV, GART, HAM]), push, tg)                       # 3 formed; Divergence + Harmonic are theirs
    assert tg.posts[0]["json"]["text"].startswith("2 Signal Identified\nBTCUSDT 1h.")
    assert "Hammer" not in tg.posts[0]["json"]["text"]


def test_the_starting_numbers():
    """Alerts at once (a signal + a timeframe each): Free 2, Basic 6 (a placeholder), Max 24. Only Max changes the numbers of indicators."""
    assert [plans.PLANS[n]["alert_slots"] for n in ("free", "basic", "max")] == [2, 6, 24]
    assert all(plans.PLANS[n]["signals"] is None for n in plans.PLANS)
    assert [plans.PLANS[n]["edit_params"] for n in ("free", "basic", "max")] == [False, False, True]
