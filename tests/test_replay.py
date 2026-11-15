"""Replay on the Chart tab: the plan switch, what the server tells the app, and the cut of the chart data at a point (run in node when it is there)."""
import json
import os
import shutil
import subprocess

import pytest

from app import chart, chart_ind, plans
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)
from test_chart_tab import web_person, person, ROOT


def test_replay_is_in_every_plan_for_now():
    for name in ("free", "basic", "max"):
        assert plans.PLANS[name]["replay"] is True


def test_replay_follows_the_plan_switch_and_the_chart_switch():
    u = person()
    assert chart.chart_allowed_replay(u) is True
    assert chart.build(u, "BTCUSDT", "1h", "candles")["replay"] is True
    plans.PLANS["max"]["replay"] = False
    try:
        assert chart.chart_allowed_replay(u) is False
        assert chart.build(u, "BTCUSDT", "1h", "candles")["replay"] is False
    finally:
        plans.PLANS["max"]["replay"] = True
    plans.PLANS["max"]["chart"] = False
    try:
        assert chart.chart_allowed_replay(u) is False
    finally:
        plans.PLANS["max"]["chart"] = True


def test_the_app_is_told_in_the_plan_fields_and_in_the_chart_answer():
    cl, u = web_person()
    assert cl.get("/api/me").get_json()["plan"]["replay"] is True
    assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["replay"] is True
    plans.PLANS["max"]["replay"] = False
    try:
        assert cl.get("/api/me").get_json()["plan"]["replay"] is False
        assert cl.get("/api/chart?symbol=BTCUSDT&tf=1h").get_json()["replay"] is False
    finally:
        plans.PLANS["max"]["replay"] = True


NODE = shutil.which("node")
SCRIPT = r"""
const root = {};
const src = require('fs').readFileSync(process.argv[1], 'utf8');
new Function('globalThis', src.replace("typeof window !== 'undefined' ? window : globalThis", 'globalThis'))(root);
const T = root.TAChart._t, out = [];
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) out.push(m + ' got ' + JSON.stringify(a) + ' want ' + JSON.stringify(b)); };
const N = 20, bars = [];
for (let i = 0; i < N; i++) bars.push([1000 + 60 * i, 10 + i, 12 + i, 9 + i, 11 + i, 5]);
const ind = (key, kind, k) => ({ key, kind, label: key, levels: [1], fixed: null, fill: [], lines: [{ id: 'a', v: bars.map((b, i) => i + k) }, { id: 'b', v: bars.map((b, i) => (i % 3 ? null : i)) }] });
const marks = [{ t: 1000, n: 1 }, { t: 1000 + 60 * 5, n: 2 }, { t: 1000 + 60 * 5 + 30, n: 1 }, { t: 1000 + 60 * 19, n: 1 }];
const full = { bars, marks, over: [ind('ema', 'overlay', 0), ind('zigzag', 'overlay', 100), ind('avwap', 'overlay', 200)], panels: [ind('rsi', 'panel', 300), ind('fractals', 'panel', 400)] };
const snap = JSON.stringify(full);
[1, 2, 5, 6, 10, 19, 20].forEach(n => {
  const c = T.cutAt(full, n), last = bars[n - 1][0];
  eq(c.bars, bars.slice(0, n), 'bars ' + n);
  eq(c.marks.map(m => m.t), marks.map(m => m.t).filter(t => t <= last), 'marks ' + n);
  eq(c.over.map(k => k.key), ['ema'], 'over keys ' + n); eq(c.panels.map(k => k.key), ['rsi'], 'panel keys ' + n); eq(c.hidden, 3, 'hidden ' + n);
  c.over.concat(c.panels).forEach(k => {
    const orig = (k.kind === 'overlay' ? full.over : full.panels).filter(x => x.key === k.key)[0];
    eq(k.lines.map(l => l.v.length), [n, n], 'v length ' + k.key + n);
    eq(k.lines.map((l, j) => l.v), orig.lines.map(l => l.v.slice(0, n)), 'v values ' + k.key + n);
    eq([k.label, k.levels, k.fixed, k.fill, k.kind], [orig.label, orig.levels, orig.fixed, orig.fill, orig.kind], 'rest ' + k.key);
  });
});
eq(JSON.stringify(full), snap, 'the full data is not changed');
eq(T.cutAt(full, 50).bars.length, N, 'n past the end'); eq(T.cutAt(full, 0).bars.length, 0, 'n zero'); eq(T.cutAt(full, 0).marks, [], 'n zero marks');
eq(T.cutAt({ bars: [], marks: [], over: [], panels: [] }, 3), { bars: [], marks: [], over: [], panels: [], hidden: 0 }, 'empty');
eq(T.RP_HIDE, JSON.parse(process.argv[2]), 'the hidden list is the server list of look-back indicators');
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_cut_of_the_chart_data():
    r = subprocess.run([NODE, "-e", SCRIPT, os.path.join(ROOT, "app", "static", "chart.js"), json.dumps(list(chart_ind.REPAINT))], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [], r.stdout


def test_a_real_chart_answer_is_cut_without_changing_the_numbers():
    """The indicator lines the server sends are cut at a point and equal the same lines worked out on the shorter history (they only look back)."""
    import numpy as np
    from app import data
    from test_strategies import regime_series
    rows = regime_series(300, 5)
    t = np.arange(300) * 3600 * 1000 + 1_700_000_000_000
    o, h, l, c, v = (np.array([r[k] for r in rows], dtype=float) for k in range(5))
    items = [{"key": k, "params": chart_ind.defaults(k)} for k in ("ema", "rsi", "macd", "supertrend", "ichimoku", "vwap", "obv", "cmf", "adx")]
    n = 200
    full = chart_ind.compute(items, t, o, h, l, c, v, 300)
    short = chart_ind.compute(items, t[:n], o[:n], h[:n], l[:n], c[:n], v[:n], n)
    for f, s in zip(full, short):
        for lf, ls in zip(f["lines"], s["lines"]):
            a, b = lf["v"][:n], ls["v"]
            assert len(a) == len(b) == n
            assert all((x is None and y is None) or (x is not None and y is not None and abs(x - y) < 1e-6 * max(1, abs(x))) for x, y in zip(a, b)), (f["key"], lf["id"])
