"""Chart tab: the drawn series (Heikin Ashi, Renko), the signal marks, saved layouts, the web calls and the drawing helpers."""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from fakes import FakeNet
from helpers import make_candles
import dbq
from app import access, ads, chart, config, data, plans, runner as RN, users, web
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_strategies import regime_series

STEP = config.tf_ms("1h")
T0 = (1_800_000_000_000 // STEP) * STEP


def put_candles(rows, symbol="BTCUSDT", tf="1h", t0=T0):
    step = config.tf_ms(tf)
    con = dbq.connect()
    for i, r in enumerate(rows):
        con.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", (symbol, tf, t0 + i * step, *[float(x) for x in r]))
    con.commit()
    con.close()


def pat(name, bias):
    return {"family": "F", "scale": "candle", "name": name, "bias": bias, "detail": "", "target": None, "past": {"n": 0}, "web": {"status": "off"}}


def put_analysis(i, pats, symbol="BTCUSDT", tf="1h", t0=T0, status="ok"):
    ct = t0 + (i + 1) * config.tf_ms(tf)
    RN.save_analysis(symbol, tf, ct, {"symbol": symbol, "tf": tf, "close_t": ct, "close_label": "x", "next_close_label": "y", "status": status,
                                     "patterns": pats, "price": 1.0})
    return ct


def person(email="c@x.com", plan="max", pairs=("BTCUSDT",), tfs=("1h",)):
    u = mk(email, plan)
    users.save_prefs(u["id"], list(pairs), list(tfs), False, False)
    return users.get_user(u["id"])


# ---------------------------------------------------------------- Heikin Ashi
def test_heikin_ashi_against_a_plain_loop():
    r = regime_series(300, 2)
    o, h, l, c = (r[:, k] for k in range(4))
    ho, hh, hl, hc = chart.heikin(o, h, l, c)
    po, pc = None, None
    for i in range(len(c)):
        cc = (o[i] + h[i] + l[i] + c[i]) / 4
        oo = (o[0] + c[0]) / 2 if i == 0 else (po + pc) / 2
        assert abs(hc[i] - cc) < 1e-9 and abs(ho[i] - oo) < 1e-9
        assert abs(hh[i] - max(h[i], oo, cc)) < 1e-9 and abs(hl[i] - min(l[i], oo, cc)) < 1e-9
        po, pc = oo, cc
    assert (hh >= np.maximum(ho, hc)).all() and (hl <= np.minimum(ho, hc)).all()


def test_heikin_ashi_by_hand():
    ho, hh, hl, hc = chart.heikin(np.array([10.0, 12.0]), np.array([14.0, 16.0]), np.array([9.0, 11.0]), np.array([13.0, 15.0]))
    assert hc.tolist() == [11.5, 13.5] and ho.tolist() == [11.5, 11.5] and hh.tolist() == [14.0, 16.0] and hl.tolist() == [9.0, 11.0]


# ---------------------------------------------------------------- Renko
def bricks(closes, size):
    return [(o, c) for _, o, c in chart.renko(list(range(len(closes))), closes, size)]


def test_renko_by_hand():
    assert bricks([0, 1, 2, 1, 0, -1, 1], 1) == [(0, 1), (1, 2), (1, 0), (0, -1), (0, 1)]
    assert bricks([0, 3.5], 1) == [(0, 1), (1, 2), (2, 3)]                 # three bricks from one candle
    assert bricks([0, 0.99, 0.5, -0.99], 1) == []                          # not a whole brick yet
    assert bricks([0, -1, -2, -1], 1) == [(0, -1), (-1, -2)]               # back up only one brick: no reversal yet
    assert bricks([0, -1, -2, 0], 1) == [(0, -1), (-1, -2), (-1, 0)]       # two bricks back up: a reversal brick from the last brick's open
    assert bricks([0, 1, 0.99], 1) == [(0, 1)] and bricks([0, 1, 0], 1) == [(0, 1)]     # exactly one brick back is not enough, two are needed
    assert bricks([5], 1) == [] and chart.renko([], [], 1) == [] and chart.renko([1], [1.0, 2.0], 0) == []
    assert chart.renko([7, 8], [0.0, 1.0], 1) == [(8, 0.0, 1.0)]


def test_renko_bricks_follow_the_rules_on_real_looking_data():
    r = regime_series(800, 3)
    c = r[:, 3]
    size = 150.0
    out = chart.renko(list(range(len(c))), c, size)
    assert len(out) > 20
    prev = None
    for t, o, cl in out:
        assert abs(abs(cl - o) - size) < 1e-6                               # every brick is one size
        if prev is not None:
            same = (cl > o) == (prev[2] > prev[1])
            assert abs(o - (prev[2] if same else prev[1])) < 1e-6          # continues from the last close, or turns from the last open
        prev = (t, o, cl)
    ts = [x[0] for x in out]
    assert ts == sorted(ts)


# ---------------------------------------------------------------- the series
def test_series_types():
    rows = regime_series(900, 4)
    cd = make_candles(rows)
    cd.t = (cd.t // 1000 * 1000)
    cs = chart.series(cd, "candles", 100)
    assert len(cs) == 100 and cs[-1] == [int(cd.t[-1] // 1000), cd.o[-1], cd.h[-1], cd.l[-1], cd.c[-1], cd.v[-1]]
    assert cs[0][0] == int(cd.t[-100] // 1000)
    for kind in ("bars", "line", "area"):
        assert chart.series(cd, kind, 100) == cs                               # these only change how it is drawn
    ha = chart.series(cd, "heikin", 100)
    assert len(ha) == 100 and [x[0] for x in ha] == [x[0] for x in cs] and ha != cs and [x[5] for x in ha] == [x[5] for x in cs]
    rk = chart.series(cd, "renko", 100)
    assert 0 < len(rk) <= 100 and all(x[5] == 0.0 and x[2] >= max(x[1], x[4]) and x[3] <= min(x[1], x[4]) for x in rk)
    assert chart.series(make_candles([(1, 1, 1, 1)])[0:0] if False else data.Candles(*(np.zeros(0) for _ in range(6))), "candles", 10) == []


def test_heikin_does_not_look_ahead():
    rows = regime_series(900, 4)
    full = chart.series(make_candles(rows), "heikin", 50)
    cut = chart.series(make_candles(rows[:-10]), "heikin", 50)
    shared = {x[0]: x for x in cut}
    for x in full:
        if x[0] in shared:
            assert x == shared[x[0]]


def test_n_is_kept_inside_its_limits():
    assert chart.clean_n(None) == chart.DEFAULT_N and chart.clean_n("x") == chart.DEFAULT_N and chart.clean_n([]) == chart.DEFAULT_N
    assert chart.clean_n(5) == 20 and chart.clean_n(10 ** 9) == chart.MAX_N and chart.clean_n("250") == 250 and chart.clean_n(-3) == 20


# ---------------------------------------------------------------- the marks
def test_a_mark_per_close():
    m = chart.marker_of({"close_t": T0 + 5 * STEP, "status": "ok", "patterns": [pat("Hammer", "bullish")]}, STEP // 1000)
    assert m == {"t": T0 // 1000 + 4 * 3600, "close_t": T0 + 5 * STEP, "bias": "bullish", "n": 1, "name": "Hammer"}
    assert chart.marker_of({"close_t": T0, "status": "ok", "patterns": [pat("A", "bearish"), pat("B", "bearish")]}, 3600)["bias"] == "bearish"
    two = chart.marker_of({"close_t": T0, "status": "ok", "patterns": [pat("A", "bearish"), pat("B", "bullish")]}, 3600)
    assert two["bias"] == "mixed" and two["n"] == 2 and two["name"] == ""
    assert chart.marker_of({"close_t": T0, "status": "ok", "patterns": [pat("A", "neutral")]}, 3600)["bias"] == "mixed"
    assert chart.marker_of({"close_t": T0, "status": "ok", "patterns": [pat("A", "neutral"), pat("B", "bullish")]}, 3600)["bias"] == "bullish"
    lk = chart.marker_of({"close_t": T0, "status": "locked", "count": 3, "patterns": []}, 3600)
    assert lk["bias"] == "locked" and lk["n"] == 3
    for bad in ({"close_t": T0, "status": "locked", "count": 0}, {"close_t": T0, "status": "no_pattern", "patterns": []}, {"close_t": T0, "status": "ok", "patterns": []},
                {"close_t": T0, "status": "error", "patterns": [pat("A", "bullish")]}):
        assert chart.marker_of(bad, 3600) is None


def test_marks_on_the_chart_follow_the_plan():
    put_candles(regime_series(200, 1))
    put_analysis(150, [pat("Hammer", "bullish")])
    put_analysis(180, [pat("A", "bullish"), pat("B", "bearish")])
    put_analysis(190, [], status="no_pattern")
    u = person()
    got = chart.build(u, "BTCUSDT", "1h", "candles")
    assert [(m["bias"], m["n"]) for m in got["markers"]] == [("bullish", 1), ("mixed", 2)]
    assert got["markers"][0]["t"] == T0 // 1000 + 150 * 3600 and got["markers"][0]["name"] == "Hammer"
    # a plan with ads and a signal list: only its own signals, and only as "locked" with a count
    put_analysis(170, [dict(pat("Bullish RSI Divergence", "bullish"), family="Divergence"), pat("Hammer", "bullish")])
    f = person("f@x.com", "free")
    got = chart.build(f, "BTCUSDT", "1h", "candles")
    assert [(m["bias"], m["n"], m["name"]) for m in got["markers"]] == [("locked", 1, "")]          # the Hammer is not on its list
    ct = T0 + 171 * STEP
    old = ads.revealed
    ads.revealed = lambda uid, sym: {("1h", ct)}
    try:
        got = chart.build(f, "BTCUSDT", "1h", "candles")
    finally:
        ads.revealed = old
    assert [(m["bias"], m["n"], m["name"]) for m in got["markers"]] == [("bullish", 1, "Bullish RSI Divergence")]


def test_marks_before_the_first_shown_candle_are_left_out():
    put_candles(regime_series(400, 1))
    put_analysis(50, [pat("Old", "bullish")])
    put_analysis(390, [pat("New", "bearish")])
    got = chart.build(person(), "BTCUSDT", "1h", "candles", 100)
    assert [m["name"] for m in got["markers"]] == ["New"]


def test_a_pair_or_timeframe_without_candles_gives_an_empty_chart():
    got = chart.build(person(), "BTCUSDT", "1h", "candles")
    assert got["bars"] == [] and got["markers"] == [] and got["type"] == "candles" and got["step"] == 3600


# ---------------------------------------------------------------- what a person may ask for
def test_build_refuses_what_the_plan_or_the_list_does_not_allow(monkeypatch):
    put_candles(regime_series(100, 1))
    u = person(pairs=("BTCUSDT",), tfs=("1h",))
    for args in (("XYZUSDT", "1h", "candles"), ("BTCUSDT", "15m", "candles"), ("BTCUSDT", "1h", "nope"), ("BTCUSDT", "1h", None), ("", "", "")):
        with pytest.raises(ValueError):
            chart.build(u, *args)
    # with the Market tab on, any pair on the list opens on the Market timeframes; with it off, only the person's own list
    chart.build(u, "ETHUSDT", "1h", "candles")
    monkeypatch.setitem(plans.PLANS["max"], "market", False)
    for args in (("ETHUSDT", "1h", "candles"), ("BTCUSDT", "4h", "candles")):
        with pytest.raises(ValueError):
            chart.build(u, *args)
    monkeypatch.setitem(plans.PLANS["max"], "market", True)
    monkeypatch.setitem(plans.PLANS["max"], "chart", False)
    with pytest.raises(ValueError, match="plan"):
        chart.build(u, "BTCUSDT", "1h", "candles")
    monkeypatch.setitem(plans.PLANS["max"], "chart", True)
    monkeypatch.setitem(plans.PLANS["max"], "chart_types", ["candles", "line"])
    assert chart.types_of(u) == ["candles", "line"]
    chart.build(u, "BTCUSDT", "1h", "line")
    with pytest.raises(ValueError, match="type"):
        chart.build(u, "BTCUSDT", "1h", "renko")


def test_every_chart_type_builds():
    put_candles(regime_series(600, 6))
    u = person()
    assert chart.types_of(u) == chart.TYPES
    for kind in chart.TYPES:
        got = chart.build(u, "BTCUSDT", "1h", kind, 200)
        assert got["bars"] and got["types"] == chart.TYPES and got["step"] == 3600
        json.dumps(got)


def test_the_number_of_candles_asked_for_is_what_comes_back():
    put_candles(regime_series(600, 6))
    u = person()
    assert len(chart.build(u, "BTCUSDT", "1h", "candles", 120)["bars"]) == 120
    assert len(chart.build(u, "BTCUSDT", "1h", "candles")["bars"]) == chart.DEFAULT_N
    assert len(chart.build(u, "BTCUSDT", "1h", "candles", 5)["bars"]) == 20
    assert len(chart.build(u, "BTCUSDT", "1h", "candles", 99999)["bars"]) == 600


# ---------------------------------------------------------------- saved layouts
def test_layouts_save_replace_limit_and_delete(monkeypatch):
    u = person(pairs=("BTCUSDT", "ETHUSDT"), tfs=("1h", "4h"))
    assert chart.layouts(u["id"]) == []
    got = chart.save_layout(u, "  My   view ", "BTCUSDT", "1h", "heikin")
    assert got == [{"id": got[0]["id"], "name": "My view", "symbol": "BTCUSDT", "tf": "1h", "type": "heikin", "ind": []}]
    again = chart.save_layout(u, "my VIEW", "ETHUSDT", "4h", "renko")                  # the same name (any case): replaced, not added
    assert len(again) == 1 and again[0]["id"] == got[0]["id"] and again[0]["symbol"] == "ETHUSDT" and again[0]["type"] == "renko" and again[0]["name"] == "my VIEW"
    for k in range(chart.max_layouts(u) - 1):
        chart.save_layout(u, f"L{k}", "BTCUSDT", "1h", "candles")
    assert len(chart.layouts(u["id"])) == 10
    with pytest.raises(ValueError, match="10 layouts"):
        chart.save_layout(u, "one more", "BTCUSDT", "1h", "candles")
    assert len(chart.save_layout(u, "L0", "ETHUSDT", "1h", "line")) == 10              # changing one is still fine when full
    lid = chart.layouts(u["id"])[0]["id"]
    assert len(chart.delete_layout(u, lid)) == 9
    assert len(chart.delete_layout(u, lid)) == 9                                         # twice is fine
    assert len(chart.save_layout(u, "one more", "BTCUSDT", "1h", "candles")) == 10
    monkeypatch.setitem(plans.PLANS["max"], "chart_layouts", 0)
    with pytest.raises(ValueError, match="plan"):
        chart.save_layout(u, "x", "BTCUSDT", "1h", "candles")


def test_layout_input_is_checked():
    u = person(pairs=("BTCUSDT",), tfs=("1h",))
    for name in ("", "   ", None, 5, ["a"], "x" * 31, "a\x00b", "a\x07b"):
        with pytest.raises(ValueError):
            chart.save_layout(u, name, "BTCUSDT", "1h", "candles")
    chart.save_layout(u, "x" * 30, "BTCUSDT", "1h", "candles")
    for sym, tf, kind in (("XYZUSDT", "1h", "candles"), ("BTCUSDT", "15m", "candles"), ("BTCUSDT", "1h", "nope"), (None, "1h", "candles"), ("BTCUSDT", None, "candles")):
        with pytest.raises(ValueError):
            chart.save_layout(u, "ok", sym, tf, kind)
    assert [l["name"] for l in chart.layouts(u["id"])] == ["x" * 30]
    for bad in (None, "1", 1.5, True, [1], {}):
        with pytest.raises(ValueError):
            chart.delete_layout(u, bad)


def test_layouts_are_private_and_go_with_the_account():
    a, b = person("a@x.com"), person("b@x.com")
    chart.save_layout(a, "mine", "BTCUSDT", "1h", "candles")
    lid = chart.layouts(a["id"])[0]["id"]
    assert chart.layouts(b["id"]) == []
    chart.delete_layout(b, lid)                                                         # somebody else's: nothing happens
    assert len(chart.layouts(a["id"])) == 1
    chart.save_layout(b, "mine", "BTCUSDT", "1h", "bars")                              # the same name for another person is fine
    assert len(chart.layouts(a["id"])) == 1 and chart.layouts(a["id"])[0]["type"] == "candles"
    users.delete_user(a["id"], "password1")
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM user_chart_layouts WHERE user_id=?", (a["id"],)).fetchone()[0]) == 0
    assert len(chart.layouts(b["id"])) == 1


# ---------------------------------------------------------------- the web
def web_person(email="c@x.com", plan="max", pairs=("BTCUSDT",), tfs=("1h",)):
    cl = client(email, plan)
    u = users.user_by_email(email)
    users.save_prefs(u["id"], list(pairs), list(tfs), False, False)
    return cl, users.user_by_email(email)


def test_web_chart_answer():
    put_candles(regime_series(400, 1))
    put_analysis(390, [pat("Hammer", "bullish")])
    cl, u = web_person()
    r = cl.get("/api/chart?symbol=BTCUSDT&tf=1h&type=heikin&n=100")
    got = r.get_json()
    assert r.status_code == 200 and got["type"] == "heikin" and len(got["bars"]) == 100 and got["types"] == chart.TYPES and got["max_layouts"] == 10
    assert got["markers"][0]["name"] == "Hammer" and got["layouts"] == [] and got["symbol"] == "BTCUSDT" and got["tf"] == "1h"
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["type"] == "candles"          # the default type
    for q in ("symbol=XYZUSDT&tf=1h", "symbol=BTCUSDT&tf=15m", "symbol=BTCUSDT&tf=1h&type=nope", "tf=1h", "symbol=BTCUSDT"):
        r = cl.get("/api/chart?" + q)
        assert r.status_code == 400 and r.get_json()["error"], q
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h&n=abc").status_code == 200


def test_web_needs_a_login_and_the_notice():
    app = web.create_app(FR(), FakeNet(), FakeNet())
    cl = app.test_client()
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").status_code == 401
    assert cl.post("/api/chart/layout", json={}).status_code == 401
    assert cl.post("/api/chart/layout/delete", json={"id": 1}).status_code == 401


def test_web_every_plan_has_the_chart_for_now_and_the_plan_says_so():
    for plan in ("free", "basic", "max"):
        cl, u = web_person(f"{plan}@x.com", plan)
        me = cl.get("/api/me").get_json()["plan"]
        assert me["chart"] is True and me["chart_types"] == chart.TYPES and me["chart_layouts"] == 10, plan
        assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").status_code == 200, plan


def test_web_layouts():
    cl, u = web_person()
    r = cl.post("/api/chart/layout", json={"name": "A", "symbol": "BTCUSDT", "tf": "1h", "type": "renko"})
    assert r.status_code == 200 and r.get_json()["layouts"][0]["name"] == "A"
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["layouts"][0]["type"] == "renko"
    for bad in ({}, {"name": "", "symbol": "BTCUSDT", "tf": "1h", "type": "line"}, {"name": "B", "symbol": "XRPUSDT", "tf": "1h", "type": "line"},
                {"name": "B", "symbol": "BTCUSDT", "tf": "1h", "type": "nope"}, {"name": 5, "symbol": "BTCUSDT", "tf": "1h", "type": "line"}):
        assert cl.post("/api/chart/layout", json=bad).status_code == 400, bad
    lid = chart.layouts(u["id"])[0]["id"]
    assert cl.post("/api/chart/layout/delete", json={"id": "x"}).status_code == 400
    assert cl.post("/api/chart/layout/delete", json={"id": lid}).get_json()["layouts"] == []


def test_web_is_slowed_down_after_many_calls():
    cl, u = web_person()
    codes = [cl.get("/api/chart?symbol=BTCUSDT&tf=1h").status_code for _ in range(125)]
    assert codes[:120] == [200] * 120 and 429 in codes[120:]
    cl2, u2 = web_person("d@x.com")
    codes = [cl2.post("/api/chart/layout", json={"name": f"n{k % 3}", "symbol": "BTCUSDT", "tf": "1h", "type": "line"}).status_code for k in range(35)]
    assert codes[:30] == [200] * 30 and 429 in codes[30:]


def test_the_chart_file_is_served_and_loaded():
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    r = cl.get("/chart.js")
    assert r.status_code == 200 and r.mimetype == "text/javascript" and b"TAChart" in r.data
    page = cl.get("/").data
    assert b'src="/chart.js"' in page and page.index(b"/chart.js") < page.index(b"/app.js")


# ---------------------------------------------------------------- the screen
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_app_screen_has_the_chart_tab():
    js = open(os.path.join(ROOT, "app", "static", "app.js"), encoding="utf-8").read()
    for needle in ("items.push(['chart', 'nav.chart'])", "async function chartView()", "function mountChart()", "TAChart.create", "/api/chart?symbol=", "/api/chart/layout",
                   "chart-tf", "chart-type", "chart-open", "chart-layout", "chart-save", "chart-layout-del", "S.tab === 'chart'", "chart.disclaimer", "chartBtn("):
        assert needle in js, needle
    en = json.load(open(os.path.join(ROOT, "app", "static", "i18n", "en.json"), encoding="utf-8"))
    assert en["nav.chart"] == "Chart" and "responsibility" in en["chart.disclaimer"]
    for t in chart.TYPES:
        assert en["chart.type." + t]


def test_the_alert_link_opens_the_chart():
    js = open(os.path.join(ROOT, "app", "static", "app.js"), encoding="utf-8").read()
    i = js.index("async function openClose")
    body = js[i:js.index("async function reloadPage")]
    assert "S.tab = 'chart'" in body and "focus" in body and "S.tab = 'now'" in body            # the chart when the plan has it, the signal page otherwise


# ---------------------------------------------------------------- the drawing helpers (run in node when it is there)
NODE = shutil.which("node")
NODE_SCRIPT = r"""
const root = {};
const src = require('fs').readFileSync(process.argv[1], 'utf8');
new Function('globalThis', src.replace("typeof window !== 'undefined' ? window : globalThis", 'globalThis'))(root);
const T = root.TAChart._t, out = [];
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) { out.push(m + ' got ' + JSON.stringify(a) + ' want ' + JSON.stringify(b)); } };
eq(T.niceStep(100, 5), 20, 'step100'); eq(T.niceStep(7, 5), 2, 'step7'); eq(T.niceStep(0.3, 5), 0.1, 'step.3'); eq(T.niceStep(0, 5), 1, 'step0'); eq(T.niceStep(10, 0), 1, 'step c0');
eq(T.niceTicks(0, 100, 5), [0, 20, 40, 60, 80, 100], 'ticks'); eq(T.niceTicks(3, 3, 5), [3], 'ticks flat'); eq(T.niceTicks(17010, 19100, 5), [17500, 18000, 18500, 19000], 'ticks big');
const bars = [[10], [20], [30], [40]];
eq([T.indexAt(bars, 5), T.indexAt(bars, 10), T.indexAt(bars, 25), T.indexAt(bars, 40), T.indexAt(bars, 99), T.indexAt([], 5)], [-1, 0, 1, 3, 3, -1], 'indexAt');
eq([T.clampOff(5, 100, 40), T.clampOff(50, 100, 40), T.clampOff(-5, 100, 40), T.clampOff(-500, 100, 40)], [5, 35, -5, -95], 'clamp');
eq(T.clampOff(3, 3, 3), 0, 'clamp small');
const vr = T.visibleRange(100, 462, 4, 0); eq([vr.first, vr.last, vr.count], [2, 99, 98], 'visible all');
const v2 = T.visibleRange(1000, 462, 4, -10); eq([v2.first, v2.last], [892, 989], 'visible back');
eq([T.fmtPrice(18000.456), T.fmtPrice(1.23456), T.fmtPrice(0.000123456), T.fmtPrice(-250)], ['18000.46', '1.2346', '0.000123', '-250.00'], 'price');
const d = new Date(2026, 10, 2, 9, 5, 0).getTime() / 1000, e = new Date(2026, 10, 2, 10, 5, 0).getTime() / 1000;
eq([T.fmtTime(d, 3600, null), T.fmtTime(e, 3600, d), T.fmtTime(d, 86400, null)], ['11-02', '10:05', '11-02'], 'time');
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_drawing_helpers():
    r = subprocess.run([NODE, "-e", NODE_SCRIPT, os.path.join(ROOT, "app", "static", "chart.js")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [], r.stdout


def test_the_renko_brick_is_the_last_atr():
    from app import indicators as I
    cd = make_candles(regime_series(500, 8))
    rk = chart.series(cd, "renko", 1000)
    size = float(I.atr(cd.h, cd.l, cd.c, 14)[-1])
    assert rk and all(abs(abs(x[4] - x[1]) - size) < 1e-6 for x in rk)
    few = make_candles([(100.0, 100.0, 100.0, 100.0)] * 9 + [(100.0, 105.0, 100.0, 105.0)])      # too few candles for an ATR: a brick of 0.1% of the price
    got = chart.series(few, "renko", 100)
    assert len(got) == 47 and all(abs(x[4] - x[1]) == pytest.approx(0.105) for x in got)


def test_an_empty_chart_has_no_marks_even_when_signals_exist():
    put_analysis(10, [pat("Hammer", "bullish")])
    got = chart.build(person(), "BTCUSDT", "1h", "candles")
    assert got["bars"] == [] and got["markers"] == []
