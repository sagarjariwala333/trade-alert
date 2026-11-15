"""Chart drawings: what may be stored, whose they are, the limits, the web calls, and the screen helpers (run in node when it is there)."""
import json
import os
import shutil
import subprocess

import pytest

from fakes import FakeNet
import dbq
from app import chart, drawings, plans, users, web
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_chart_tab import web_person, person, ROOT

T1, T2 = 1_800_000_000, 1_800_003_600


def pts2(a=100.0, b=110.0):
    return [[T1, a], [T2, b]]


def test_every_kind_is_saved_and_given_back():
    u = person()
    need = {"trend": pts2(), "ray": pts2(), "hline": [[T1, 5.5]], "vline": [[T1, 5.5]], "rect": pts2(), "fib": pts2(), "text": [[T1, 5.5]]}
    assert set(need) == set(drawings.KINDS)
    for k, p in need.items():
        out = drawings.save(u, "BTCUSDT", k, p, "hello" if k == "text" else None, "red")
    got = drawings.listing(u, "BTCUSDT")
    assert [g["kind"] for g in got] == list(need) and out == got
    assert all(g["color"] == "red" and g["pts"] == need[g["kind"]] for g in got)
    assert [g["text"] for g in got] == ["", "", "", "", "", "", "hello"]


def test_the_number_of_points_must_match_the_kind():
    u = person()
    for k, n in drawings.KINDS.items():
        for bad in (n - 1, n + 1):
            with pytest.raises(ValueError):
                drawings.save(u, "BTCUSDT", k, [[T1, 1.0]] * bad, "x")
    assert drawings.listing(u, "BTCUSDT") == []


@pytest.mark.parametrize("pts", [
    None, "x", {}, [[T1]], [[T1, 1, 2], [T1, 1]], [[True, 1], [T1, 1]], [[T1, True], [T1, 1]], [["1", 1], [T1, 1]], [[float("nan"), 1], [T1, 1]],
    [[float("inf"), 1], [T1, 1]], [[T1, float("nan")], [T1, 1]], [[T1, 0], [T1, 1]], [[T1, -5], [T1, 1]], [[T1, 1e13], [T1, 1]],
    [[1, 1], [T1, 1]], [[5_000_000_000, 1], [T1, 1]], [[None, 1], [T1, 1]]])
def test_bad_points_are_refused(pts):
    u = person()
    with pytest.raises(ValueError):
        drawings.save(u, "BTCUSDT", "trend", pts)
    assert drawings.listing(u, "BTCUSDT") == []


def test_edges_of_the_numbers_are_allowed_and_rounded():
    u = person()
    out = drawings.save(u, "BTCUSDT", "trend", [[drawings.T_MIN, 1e-8], [drawings.T_MAX, drawings.P_MAX]])
    assert out[0]["pts"] == [[drawings.T_MIN, 1e-8], [drawings.T_MAX, drawings.P_MAX]]
    out = drawings.save(u, "BTCUSDT", "hline", [[T1 + 0.4, 1.123456789012]])
    assert out[1]["pts"] == [[T1, 1.12345679]]
    assert drawings.save(u, "BTCUSDT", "vline", [[T1 + 0.6, 5.0]])[2]["pts"] == [[T1 + 1, 5.0]]
    for bad in ([[drawings.T_MIN - 1, 1], [T1, 1]], [[drawings.T_MAX + 1, 1], [T1, 1]], [[T1, 1], [T1, drawings.P_MAX * 1.01]]):
        with pytest.raises(ValueError):
            drawings.save(u, "BTCUSDT", "trend", bad)


def test_text_rules():
    u = person()
    assert drawings.save(u, "BTCUSDT", "text", [[T1, 1.0]], "  two   words ")[0]["text"] == "two words"
    assert drawings.save(u, "BTCUSDT", "text", [[T1, 1.0]], "x" * drawings.TEXT_MAX)[1]["text"] == "x" * 60
    for bad in (None, 5, "", "   ", "x" * 61, "a\x01b", ["a"]):
        with pytest.raises(ValueError):
            drawings.save(u, "BTCUSDT", "text", [[T1, 1.0]], bad)
    assert len(drawings.listing(u, "BTCUSDT")) == 2
    # a line has no words: any text sent with it is dropped
    assert drawings.save(u, "BTCUSDT", "trend", pts2(), "ignored")[2]["text"] == ""


def test_colour_rules():
    u = person()
    assert drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]])[0]["color"] == "blue"
    assert drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]], None, "")[1]["color"] == "blue"
    for c in drawings.COLORS:
        assert drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]], None, c)[-1]["color"] == c
    for bad in ("pink", 5, ["red"], "RED"):
        with pytest.raises(ValueError):
            drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]], None, bad)


@pytest.mark.parametrize("kind", [None, 5, "", "TREND", "measure", ["trend"], "__class__"])
def test_unknown_kinds_are_refused(kind):
    u = person()
    with pytest.raises(ValueError):
        drawings.save(u, "BTCUSDT", kind, pts2())


def test_only_pairs_on_the_list_or_the_catalog_with_the_market():
    u = person(pairs=("BTCUSDT",))
    with pytest.raises(ValueError):
        drawings.save(u, "XYZUSDT", "hline", [[T1, 1.0]])
    for bad in (None, 5, ["BTCUSDT"]):
        with pytest.raises(ValueError):
            drawings.save(u, bad, "hline", [[T1, 1.0]])
    from app import config
    other = next(s for s in config.PAIR_CATALOG if s != "BTCUSDT")
    assert drawings.save(u, other, "hline", [[T1, 1.0]])[0]["symbol"] == other          # the Market tab opens the catalog
    plans.PLANS["max"]["market"] = False
    try:
        with pytest.raises(ValueError):
            drawings.save(person("m2@x.com"), other, "hline", [[T1, 1.0]])
    finally:
        plans.PLANS["max"]["market"] = True


def test_update_changes_only_the_own_drawing_of_the_same_kind_and_pair():
    a, b = person("a@x.com"), person("b@x.com")
    out = drawings.save(a, "BTCUSDT", "trend", pts2())
    did = out[0]["id"]
    drawings.save(b, "BTCUSDT", "trend", pts2(1.0, 2.0))
    # another person cannot change it
    with pytest.raises(ValueError):
        drawings.save(b, "BTCUSDT", "trend", pts2(7.0, 8.0), None, "red", did)
    assert drawings.listing(a, "BTCUSDT")[0]["pts"] == pts2()
    # a different kind with the same id is refused
    with pytest.raises(ValueError):
        drawings.save(a, "BTCUSDT", "ray", pts2(7.0, 8.0), None, "red", did)
    # another pair is refused
    with pytest.raises(ValueError):
        drawings.save(a, "ETHUSDT", "trend", pts2(7.0, 8.0), None, "red", did)
    for bad in (True, "1", 1.5, [1], 99999):
        with pytest.raises(ValueError):
            drawings.save(a, "BTCUSDT", "trend", pts2(), None, None, bad)
    # the own one changes, keeps its id, and makes no new row
    out = drawings.save(a, "BTCUSDT", "trend", pts2(7.0, 8.0), None, "green", did)
    assert len(out) == 1 and out[0] == {"id": did, "symbol": "BTCUSDT", "kind": "trend", "pts": pts2(7.0, 8.0), "text": "", "color": "green"}
    assert drawings.listing(b, "BTCUSDT")[0]["pts"] == pts2(1.0, 2.0)


def test_each_person_sees_only_their_own_and_each_pair_its_own():
    a, b = person("a@x.com", pairs=("BTCUSDT", "ETHUSDT")), person("b@x.com", pairs=("BTCUSDT", "ETHUSDT"))
    drawings.save(a, "BTCUSDT", "hline", [[T1, 1.0]])
    drawings.save(a, "ETHUSDT", "hline", [[T1, 2.0]])
    drawings.save(b, "BTCUSDT", "hline", [[T1, 3.0]])
    assert [d["pts"][0][1] for d in drawings.listing(a, "BTCUSDT")] == [1.0]
    assert [d["pts"][0][1] for d in drawings.listing(a, "ETHUSDT")] == [2.0]
    assert [d["pts"][0][1] for d in drawings.listing(b, "BTCUSDT")] == [3.0]
    assert drawings.listing(b, "ETHUSDT") == []


def test_the_limit_is_per_pair_and_a_change_does_not_count():
    u = person(pairs=("BTCUSDT", "ETHUSDT"))
    plans.PLANS["max"]["chart_drawings"] = 3
    try:
        for k in range(3):
            out = drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0 + k]])
        with pytest.raises(ValueError, match="3 drawings"):
            drawings.save(u, "BTCUSDT", "hline", [[T1, 9.0]])
        assert len(drawings.save(u, "BTCUSDT", "hline", [[T1, 9.0]], None, None, out[0]["id"])) == 3      # changing one is fine at the limit
        assert len(drawings.save(u, "ETHUSDT", "hline", [[T1, 9.0]])) == 1                                # another pair has its own room
        drawings.delete(u, "BTCUSDT", out[0]["id"])
        assert len(drawings.save(u, "BTCUSDT", "hline", [[T1, 9.0]])) == 3                                # deleting makes room
    finally:
        plans.PLANS["max"]["chart_drawings"] = 50


def test_a_plan_with_no_drawings_has_none_and_shows_none():
    u = person()
    drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]])
    plans.PLANS["max"]["chart_drawings"] = 0
    try:
        assert drawings.allowed(u) is False and drawings.listing(u, "BTCUSDT") == []
        with pytest.raises(ValueError):
            drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]])
        assert chart.build(u, "BTCUSDT", "1h", "candles")["max_drawings"] == 0
    finally:
        plans.PLANS["max"]["chart_drawings"] = 50
    assert len(drawings.listing(u, "BTCUSDT")) == 1                      # they come back with the plan


def test_a_plan_with_no_chart_has_no_drawings():
    u = person()
    plans.PLANS["max"]["chart"] = False
    try:
        assert drawings.allowed(u) is False and drawings.listing(u, "BTCUSDT") == []
    finally:
        plans.PLANS["max"]["chart"] = True


def test_delete_and_clear():
    a, b = person("a@x.com", pairs=("BTCUSDT", "ETHUSDT")), person("b@x.com")
    drawings.save(a, "BTCUSDT", "hline", [[T1, 1.0]])
    out = drawings.save(a, "BTCUSDT", "hline", [[T1, 2.0]])
    drawings.save(a, "ETHUSDT", "hline", [[T1, 3.0]])
    drawings.save(b, "BTCUSDT", "hline", [[T1, 4.0]])
    for bad in (True, "1", None, 1.5):
        with pytest.raises(ValueError):
            drawings.delete(a, "BTCUSDT", bad)
    assert len(drawings.delete(b, "BTCUSDT", out[0]["id"])) == 1          # b's call does not touch a's drawing
    assert len(drawings.listing(a, "BTCUSDT")) == 2
    assert len(drawings.delete(a, "ETHUSDT", out[0]["id"])) == 1          # wrong pair: nothing removed
    assert len(drawings.listing(a, "BTCUSDT")) == 2
    assert len(drawings.delete(a, "BTCUSDT", out[0]["id"])) == 1
    assert drawings.clear(a, "BTCUSDT") == [] and len(drawings.listing(a, "ETHUSDT")) == 1 and len(drawings.listing(b, "BTCUSDT")) == 1
    with pytest.raises(ValueError):
        drawings.clear(a, None)


def test_they_go_when_the_account_goes_and_a_broken_row_is_survived():
    u = person()
    drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]])
    dbq.run(lambda c: c.execute("UPDATE user_drawings SET pts='not json'"))
    assert drawings.listing(u, "BTCUSDT")[0]["pts"] == []
    dbq.run(lambda c: c.execute("DELETE FROM users WHERE id=?", (u["id"],)))
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM user_drawings").fetchone()[0]) == 0


def test_the_chart_answer_carries_the_drawings_of_that_pair_only():
    u = person(pairs=("BTCUSDT", "ETHUSDT"), tfs=("1h", "4h"))
    drawings.save(u, "BTCUSDT", "hline", [[T1, 1.0]])
    drawings.save(u, "ETHUSDT", "hline", [[T1, 2.0]])
    for tf in ("1h", "4h"):                                              # shown on every timeframe of the pair
        got = chart.build(u, "BTCUSDT", tf, "candles")
        assert [d["pts"][0][1] for d in got["drawings"]] == [1.0]
        assert got["max_drawings"] == 50 and got["draw_kinds"] == list(drawings.KINDS) and got["draw_colors"] == drawings.COLORS and got["draw_text_max"] == 60


# ---------------------------------------------------------------- the web calls
def test_web_needs_a_login():
    cl = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert cl.post("/api/chart/drawing", json={}).status_code == 401
    assert cl.post("/api/chart/drawing/delete", json={}).status_code == 401


def test_web_save_change_delete_clear():
    cl, u = web_person()
    r = cl.post("/api/chart/drawing", json={"symbol": "BTCUSDT", "kind": "trend", "pts": pts2(), "color": "green"})
    assert r.status_code == 200
    d = r.get_json()["drawings"][0]
    assert d["kind"] == "trend" and d["color"] == "green"
    r = cl.post("/api/chart/drawing", json={"symbol": "BTCUSDT", "id": d["id"], "kind": "trend", "pts": pts2(5.0, 6.0), "color": "red"})
    assert r.get_json()["drawings"][0]["pts"] == pts2(5.0, 6.0) and len(r.get_json()["drawings"]) == 1
    me = cl.get("/api/me").get_json()["plan"]
    assert me["chart_drawings"] == 50
    assert len(cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["drawings"]) == 1
    cl.post("/api/chart/drawing", json={"symbol": "BTCUSDT", "kind": "hline", "pts": [[T1, 1.0]]})
    assert len(cl.post("/api/chart/drawing/delete", json={"symbol": "BTCUSDT", "id": d["id"]}).get_json()["drawings"]) == 1
    assert cl.post("/api/chart/drawing/delete", json={"symbol": "BTCUSDT", "all": True}).get_json()["drawings"] == []


def test_web_bad_calls_are_400_and_change_nothing():
    cl, u = web_person()
    bad = [{}, {"symbol": "BTCUSDT"}, {"symbol": "BTCUSDT", "kind": "trend"}, {"symbol": "BTCUSDT", "kind": "trend", "pts": [[1, 2]]},
           {"symbol": "XYZUSDT", "kind": "hline", "pts": [[T1, 1.0]]}, {"symbol": "BTCUSDT", "kind": "text", "pts": [[T1, 1.0]]},
           {"symbol": "BTCUSDT", "kind": "hline", "pts": [[T1, 1.0]], "color": "pink"}, {"symbol": "BTCUSDT", "id": 99, "kind": "hline", "pts": [[T1, 1.0]]}]
    for b in bad:
        assert cl.post("/api/chart/drawing", json=b).status_code == 400, b
    assert cl.post("/api/chart/drawing", data="not json", content_type="application/json").status_code == 400
    for b in ({}, {"symbol": "BTCUSDT"}, {"symbol": "BTCUSDT", "id": "x"}, {"all": True}, {"symbol": 5, "all": True}):
        assert cl.post("/api/chart/drawing/delete", json=b).status_code == 400, b
    assert drawings.listing(u, "BTCUSDT") == []


def test_web_is_slowed_down_after_many_calls():
    cl, u = web_person()
    codes = [cl.post("/api/chart/drawing", json={"symbol": "BTCUSDT", "kind": "hline", "pts": [[T1, 1.0]], "id": 1}).status_code for _ in range(125)]
    assert 400 in codes[:120] and codes[:120].count(429) == 0 and codes[120:] == [429] * 5
    cl2, u2 = web_person("d@x.com")
    codes = [cl2.post("/api/chart/drawing/delete", json={"symbol": "BTCUSDT", "all": True}).status_code for _ in range(125)]
    assert codes[:120] == [200] * 120 and codes[120:] == [429] * 5


# ---------------------------------------------------------------- the screen helpers, in node
NODE = shutil.which("node")
SCRIPT = r"""
const root = {};
const src = require('fs').readFileSync(process.argv[1], 'utf8');
new Function('globalThis', src.replace("typeof window !== 'undefined' ? window : globalThis", 'globalThis'))(root);
const T = root.TAChart._t, out = [];
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) out.push(m + ' got ' + JSON.stringify(a) + ' want ' + JSON.stringify(b)); };
const near = (a, b, m) => { if (!(Math.abs(a - b) < 1e-9)) out.push(m + ' got ' + a + ' want ' + b); };
const bars = [[1000], [1060], [1120], [1180], [1300], [1360]];          // a gap: 1180 -> 1300 is two steps
// time -> position -> time comes back, inside, on a bar, in a gap, and outside both ends
[900, 940, 1000, 1030, 1060, 1100, 1180, 1240, 1300, 1330, 1360, 1400, 1480].forEach(t => eq(T.timeAt(bars, 60, T.fidx(bars, 60, t)), t, 'round ' + t));
eq([T.fidx(bars, 60, 1000), T.fidx(bars, 60, 1060), T.fidx(bars, 60, 1360)], [0, 1, 5], 'on bars');
near(T.fidx(bars, 60, 1240), 3.5, 'gap middle'); near(T.fidx(bars, 60, 1030), 0.5, 'between');
near(T.fidx(bars, 60, 880), -2, 'before'); near(T.fidx(bars, 60, 1480), 7, 'after');
eq([T.timeAt(bars, 60, -2), T.timeAt(bars, 60, 7), T.timeAt(bars, 60, 3.5)], [880, 1480, 1240], 'timeAt');
eq([T.fidx([], 60, 5), T.timeAt([], 60, 2), T.fidx(bars, 0, 5), T.timeAt(bars, 0, 2)], [0, 0, 0, 0], 'empty and bad step');
// distance of a point to a line piece against a plain brute force
function brute(px, py, x1, y1, x2, y2) { let best = Infinity; for (let i = 0; i <= 2000; i++) { const u = i / 2000; best = Math.min(best, Math.hypot(px - (x1 + u * (x2 - x1)), py - (y1 + u * (y2 - y1)))); } return best; }
[[5, 5, 0, 0, 10, 0], [-3, 4, 0, 0, 10, 0], [13, -4, 0, 0, 10, 0], [5, 5, 3, 3, 3, 3], [2, 9, 1, 1, 8, 7], [0, 0, 0, 0, 0, 10], [7, 2, 0, 10, 10, 0]].forEach(a => {
  if (Math.abs(T.distSeg.apply(null, a) - brute.apply(null, a)) > 0.01) out.push('dist ' + JSON.stringify(a));
});
eq(T.distSeg(5, 5, 0, 0, 10, 0), 5, 'dist simple'); eq(T.distSeg(5, 5, 3, 3, 3, 3), Math.hypot(2, 2), 'dist point');
// measure
const m = T.measureOf([1000, 100], [1600, 110], 60);
near(m.dp, 10, 'dp'); near(m.pct, 10, 'pct'); eq([m.bars, m.secs], [10, 600], 'bars secs');
const m2 = T.measureOf([1600, 110], [1000, 99], 60); near(m2.dp, -11, 'dp neg'); near(m2.pct, -10, 'pct neg'); eq(m2.bars, -10, 'bars neg');
eq(T.measureOf([1, 0], [2, 5], 60).pct, 0, 'zero start');
eq(T.FIB, [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1], 'fib');
eq(Object.keys(T.DCOL).sort(), JSON.parse(process.argv[2]).sort(), 'colours match the server');
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_screen_helpers():
    r = subprocess.run([NODE, "-e", SCRIPT, os.path.join(ROOT, "app", "static", "chart.js"), json.dumps(drawings.COLORS)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [], r.stdout


def test_the_swatch_colours_in_the_style_sheet_are_the_chart_colours():
    css = open(os.path.join(ROOT, "app", "static", "app.css"), encoding="utf-8").read()
    js = open(os.path.join(ROOT, "app", "static", "chart.js"), encoding="utf-8").read()
    for k in drawings.COLORS:
        hexc = __import__("re").search(r"\b%s: '(#[0-9a-f]{6})'" % k, js).group(1)
        assert ".sw-%s span{background:%s}" % (k, hexc) in css, k
