'use strict';
/* Trade Alert chart: a small canvas chart (no outside code). Show-only.
   TAChart.create(box, opts) draws bars of [t_seconds, o, h, l, c, v] as candles, bars, line, area (Heikin Ashi and Renko come ready from the server
   as candles), with volume, the signals marked on their candles, a crosshair readout, drag to move, pinch / wheel to zoom.
   Indicators come ready from the server too (lines of numbers, one per bar): overlays are drawn on the price chart, panels under it.
   It has no words of its own: everything shown comes from the caller (an indicator's name and numbers come from the server). */
(function (root) {
  var AXIS_W = 62, TIME_H = 22, PAD = 8, MIN_SP = 2, MAX_SP = 40, PANEL_H = 110;
  var PAL = ['#2563eb', '#d97706', '#7c3aed', '#0d9488', '#db2777', '#65a30d', '#0891b2', '#b45309'];      // the colours an indicator's lines take, one set per indicator

  /* ---- pure helpers (tested on their own) ---- */
  function niceStep(range, count) {
    if (!(range > 0) || !(count > 0)) return 1;
    var raw = range / count, p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
    return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
  }
  function niceTicks(lo, hi, count) {
    if (!(hi > lo)) return [lo];
    var step = niceStep(hi - lo, count), out = [];
    for (var v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.round(v / step) * step);
    return out;
  }
  function indexAt(bars, t) {                       // the last bar whose time is <= t, or -1
    var a = 0, b = bars.length - 1, r = -1;
    while (a <= b) {
      var m = (a + b) >> 1;
      if (bars[m][0] <= t) { r = m; a = m + 1; } else b = m - 1;
    }
    return r;
  }
  function clampOff(off, n, visible) {              // off = how many bars the right edge is moved past the last bar (negative = back in time)
    var minOff = -(n - Math.min(n, 5)), maxOff = Math.max(0, visible - 5);
    return Math.max(minOff, Math.min(maxOff, off));
  }
  function visibleRange(n, width, sp, off) {        // [first, last] bar index (inclusive) shown, as floats clipped to the data
    var plot = Math.max(1, width - AXIS_W - PAD), count = plot / sp, last = n - 1 + off, first = last - count + 1;
    return { first: Math.max(0, Math.floor(first)), last: Math.min(n - 1, Math.ceil(last)), count: count };
  }
  function fmtPrice(x) {
    var a = Math.abs(x);
    return a >= 100 ? x.toFixed(2) : a >= 1 ? x.toFixed(4) : x.toFixed(6);
  }
  function fmtNum(x) {                              // a value of an indicator
    var a = Math.abs(x);
    return a >= 1000 ? x.toFixed(0) : a >= 100 ? x.toFixed(1) : a >= 1 ? x.toFixed(2) : a >= 0.01 ? x.toFixed(4) : x.toFixed(6);
  }
  function toneColor(inst, tone, c) {               // tone a b c = this indicator's own colours; up / down = the chart's green / red
    return tone === 'up' ? c.up : tone === 'down' ? c.down : PAL[(inst + (tone === 'b' ? 1 : tone === 'c' ? 2 : 0)) % PAL.length];
  }
  function isHist(ln) { return ln.style === 'hist' || ln.style === 'histrise'; }
  function panelRange(ind, first, last) {           // the lowest and highest value a panel shows
    var lo = Infinity, hi = -Infinity, i, take = function (x) { if (x < lo) lo = x; if (x > hi) hi = x; };
    if (ind.fixed) { lo = ind.fixed[0]; hi = ind.fixed[1]; var pf = (hi - lo) * 0.04; return { lo: lo - pf, hi: hi + pf }; }
    ind.lines.forEach(function (ln) {
      for (i = first; i <= last; i++) { var x = ln.v[i]; if (x != null) take(x); }
      if (isHist(ln)) take(0);
    });
    (ind.levels || []).forEach(take);
    if (lo === Infinity) { lo = 0; hi = 1; }
    if (!(hi > lo)) { lo -= 1; hi += 1; }
    var pad = (hi - lo) * 0.08;
    return { lo: lo - pad, hi: hi + pad };
  }
  /* drawings: a point is a time (seconds) and a price. The bar position of a time may fall between bars or past the ends. */
  var DCOL = { blue: '#2563eb', green: '#16a34a', red: '#dc2626', orange: '#ea580c', purple: '#7c3aed', grey: '#6b7280' };
  var FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  function fidx(bars, step, t) {                    // the (fractional) bar position of time t
    var n = bars.length;
    if (!n || !(step > 0)) return 0;
    if (t <= bars[0][0]) return (t - bars[0][0]) / step;
    if (t >= bars[n - 1][0]) return n - 1 + (t - bars[n - 1][0]) / step;
    var i = indexAt(bars, t), t0 = bars[i][0], t1 = bars[i + 1][0];
    return i + (t - t0) / (t1 - t0);
  }
  function timeAt(bars, step, f) {                  // the time (seconds) at a bar position
    var n = bars.length;
    if (!n || !(step > 0)) return 0;
    if (f <= 0) return Math.round(bars[0][0] + f * step);
    if (f >= n - 1) return Math.round(bars[n - 1][0] + (f - (n - 1)) * step);
    var i = Math.floor(f), fr = f - i;
    return Math.round(bars[i][0] + fr * (bars[i + 1][0] - bars[i][0]));
  }
  function distSeg(px, py, x1, y1, x2, y2) {        // the distance of a point to a line piece
    var dx = x2 - x1, dy = y2 - y1, l2 = dx * dx + dy * dy;
    if (!l2) return Math.hypot(px - x1, py - y1);
    var u = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2));
    return Math.hypot(px - (x1 + u * dx), py - (y1 + u * dy));
  }
  function measureOf(a, b, step) {                  // a, b = [t, price]: the change, the percent, the bars and the seconds between
    var dp = b[1] - a[1];
    return { dp: dp, pct: a[1] ? dp / a[1] * 100 : 0, bars: Math.round((b[0] - a[0]) / step), secs: b[0] - a[0] };
  }
  /* replay: the chart shows only the first n candles, with the signals and indicator lines cut at the same place.
     Zig Zag, Fractals and Anchored VWAP look back from the newest candle, so up to n they would show what came later: they are left out. */
  var RP_HIDE = ['zigzag', 'fractals', 'avwap'];
  function cutAt(full, n) {
    var bars = full.bars.slice(0, n), last = bars.length ? bars[bars.length - 1][0] : -1;
    function cutInd(k) {
      return RP_HIDE.indexOf(k.key) >= 0 ? null : Object.assign({}, k, { lines: k.lines.map(function (ln) { return Object.assign({}, ln, { v: ln.v.slice(0, n) }); }) });
    }
    function some(list) { return list.map(cutInd).filter(function (x) { return x; }); }
    return { bars: bars, marks: full.marks.filter(function (m) { return m.t <= last; }), over: some(full.over), panels: some(full.panels),
             hidden: full.over.concat(full.panels).filter(function (k) { return RP_HIDE.indexOf(k.key) >= 0; }).length };
  }
  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function fmtTime(t, step, prevT) {
    var d = new Date(t * 1000);
    if (step >= 86400) return pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
    var newDay = prevT == null || new Date(prevT * 1000).getDate() !== d.getDate();
    return newDay ? pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) : pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  /* ---- the chart ---- */
  function create(box, opts) {
    opts = opts || {};
    var cv = document.createElement('canvas');
    cv.style.cssText = 'width:100%;height:' + (opts.height || 380) + 'px;display:block;touch-action:pan-y;user-select:none;-webkit-user-select:none';
    cv.setAttribute('role', 'img');
    if (opts.label) cv.setAttribute('aria-label', opts.label);
    box.appendChild(cv);
    var ctx = cv.getContext('2d');
    var st = { type: 'candles', bars: [], marks: [], over: [], panels: [], base: opts.height || 380, step: 60, sp: 8, off: 0, cross: null, W: 0, H: 0, dpr: 1,
               full: null, rp: null, picking: false, draws: [], tool: null, sel: null, pend: null, prev: null, meas: null, tdown: null, lo: 0, hi: 1 };
    var ptrs = {}, drag = null, pinch = null, moved = false, dd = null, api = { onPick: null, onMark: null, onHover: null, onDraw: null, onEdit: null, onSelect: null, fmtMeasure: null };

    function colors() {
      var cs = getComputedStyle(document.documentElement), g = function (n, d) { return (cs.getPropertyValue(n) || d).trim() || d; };
      return { up: g('--up', '#1f9d55'), down: g('--down', '#d64545'), ink: g('--ink', '#14171c'), mute: g('--mute', '#657080'),
               line: g('--line', '#e2e6ec'), accent: g('--accent', '#2563eb'), card: g('--card', '#fff'), side: g('--side', '#8a94a3') };
    }
    function resize() {
      var r = cv.getBoundingClientRect();
      st.dpr = root.devicePixelRatio || 1;
      st.W = Math.max(120, Math.round(r.width)); st.H = Math.round(r.height);
      cv.width = Math.round(st.W * st.dpr); cv.height = Math.round(st.H * st.dpr);
      ctx.setTransform(st.dpr, 0, 0, st.dpr, 0, 0);
    }
    function geo() {
      var base = st.base, volH = st.type === 'renko' ? 0 : Math.round((base - TIME_H) * 0.18), volBot = base - TIME_H;
      var panels = st.panels.map(function (p, k) { return { top: volBot + k * PANEL_H + 4, bot: volBot + (k + 1) * PANEL_H - 2 }; });
      return { x0: 0, x1: st.W - AXIS_W, top: PAD, priceBot: base - TIME_H - volH - 4, volTop: volBot - volH, volBot: volBot, volH: volH, panels: panels, bottom: volBot + st.panels.length * PANEL_H };
    }
    function xOf(i, g) { return g.x1 - PAD - (st.bars.length - 1 + st.off - i) * st.sp - st.sp / 2; }
    function iOfX(x, g) { return Math.round(st.bars.length - 1 + st.off - (g.x1 - PAD - st.sp / 2 - x) / st.sp); }

    function atIdx() { return st.cross != null && st.cross >= 0 && st.cross < st.bars.length ? st.cross : st.bars.length - 1; }
    function drawFill(ind, y, g, vr, c) {
      (ind.fill || []).forEach(function (f) {
        var A = null, B = null, i, j;
        ind.lines.forEach(function (ln) { if (ln.id === f.a) A = ln; if (ln.id === f.b) B = ln; });
        if (!A || !B) return;
        if (f.mode === 'cloud') {                                       // green where the first line is above the second, red where below
          for (i = Math.max(vr.first, 1); i <= vr.last; i++) {
            if (A.v[i - 1] == null || A.v[i] == null || B.v[i - 1] == null || B.v[i] == null) continue;
            ctx.fillStyle = (A.v[i] >= B.v[i] ? c.up : c.down) + '33';
            ctx.beginPath(); ctx.moveTo(xOf(i - 1, g), y(A.v[i - 1])); ctx.lineTo(xOf(i, g), y(A.v[i])); ctx.lineTo(xOf(i, g), y(B.v[i])); ctx.lineTo(xOf(i - 1, g), y(B.v[i - 1])); ctx.closePath(); ctx.fill();
          }
          return;
        }
        var start = -1, col = toneColor(ind.id, A.tone, c) + '22';
        var flush = function (end) {
          ctx.beginPath();
          for (j = start; j <= end; j++) { if (j === start) ctx.moveTo(xOf(j, g), y(A.v[j])); else ctx.lineTo(xOf(j, g), y(A.v[j])); }
          for (j = end; j >= start; j--) ctx.lineTo(xOf(j, g), y(B.v[j]));
          ctx.closePath(); ctx.fillStyle = col; ctx.fill();
        };
        for (i = vr.first; i <= vr.last; i++) {
          var both = A.v[i] != null && B.v[i] != null;
          if (both && start < 0) start = i;
          if (!both && start >= 0) { flush(i - 1); start = -1; }
        }
        if (start >= 0) flush(vr.last);
      });
    }
    function drawLine(ind, ln, y, g, vr, c) {
      var col = toneColor(ind.id, ln.tone, c), v = ln.v, i;
      if (ln.style === 'dots') {
        ctx.fillStyle = col;
        for (i = vr.first; i <= vr.last; i++) { if (v[i] == null) continue; ctx.beginPath(); ctx.arc(xOf(i, g), y(v[i]), 2, 0, 6.2832); ctx.fill(); }
        return;
      }
      if (isHist(ln)) {
        var zy = y(0), w = Math.max(1, st.sp * 0.7);
        for (i = vr.first; i <= vr.last; i++) {
          if (v[i] == null) continue;
          var up = ln.style === 'hist' ? v[i] >= 0 : !(i > 0 && v[i - 1] != null && v[i] < v[i - 1]), yy = y(v[i]);
          ctx.fillStyle = (up ? c.up : c.down) + 'aa';
          ctx.fillRect(xOf(i, g) - w / 2, Math.min(yy, zy), w, Math.max(1, Math.abs(yy - zy)));
        }
        return;
      }
      ctx.strokeStyle = col; ctx.lineWidth = 1.5; ctx.beginPath();
      var pen = false;
      for (i = vr.first; i <= vr.last; i++) {
        if (v[i] == null) { pen = false; continue; }
        if (ln.style === 'seg' && pen && v[i] !== v[i - 1]) pen = false;     // a level that jumps (a new day) is not joined to the one before
        if (pen) ctx.lineTo(xOf(i, g), y(v[i])); else ctx.moveTo(xOf(i, g), y(v[i]));
        pen = true;
      }
      ctx.stroke();
    }
    function legend(ind, x, yy, idx, c) {                              // the name, the numbers and the value at the crosshair (or the newest bar)
      var segs = [{ t: ind.label, col: c.ink }];
      ind.lines.forEach(function (ln) {
        var val = ln.v[idx];
        if (val != null) segs.push({ t: fmtNum(val), col: isHist(ln) ? c.mute : toneColor(ind.id, ln.tone, c) });
      });
      var wsum = 12 + segs.reduce(function (a, s) { return a + ctx.measureText(s.t).width + 8; }, 0);
      ctx.globalAlpha = 0.75; ctx.fillStyle = c.card; ctx.fillRect(x - 3, yy - 8, wsum, 16); ctx.globalAlpha = 1;
      ctx.textAlign = 'left'; ctx.fillStyle = toneColor(ind.id, 'a', c); ctx.fillRect(x, yy - 4, 8, 8);
      var px = x + 12;
      segs.forEach(function (s) { ctx.fillStyle = s.col; ctx.fillText(s.t, px, yy); px += ctx.measureText(s.t).width + 8; });
    }
    function drawPanel(ind, k, g, vr, c, idx) {
      var pg = g.panels[k], top = pg.top + 14, bot = pg.bot - 4, rg = panelRange(ind, vr.first, vr.last);
      var y = function (p) { return top + (rg.hi - p) / (rg.hi - rg.lo) * (bot - top); };
      ctx.strokeStyle = c.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, pg.top - 2.5); ctx.lineTo(g.x1 + AXIS_W, pg.top - 2.5); ctx.stroke();
      ctx.fillStyle = c.mute; ctx.textAlign = 'left';
      niceTicks(rg.lo, rg.hi, 3).forEach(function (v) {
        var yy = Math.round(y(v)) + 0.5;
        if (yy < top - 2 || yy > bot + 2) return;
        ctx.strokeStyle = c.line; ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(g.x1, yy); ctx.stroke();
        ctx.fillText(fmtNum(v), g.x1 + 4, yy);
      });
      ctx.save(); ctx.beginPath(); ctx.rect(0, top - 2, g.x1, bot - top + 4); ctx.clip();
      ctx.setLineDash([3, 3]); ctx.strokeStyle = c.mute;
      (ind.levels || []).forEach(function (v) { var yy = Math.round(y(v)) + 0.5; ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(g.x1, yy); ctx.stroke(); });
      ctx.setLineDash([]);
      drawFill(ind, y, g, vr, c);
      ind.lines.forEach(function (ln) { drawLine(ind, ln, y, g, vr, c); });
      ctx.restore();
      legend(ind, 6, pg.top + 7, idx, c);
    }


    /* ---- drawings (lines, shapes, notes, the measure): only drawn, never an order ---- */
    var TOOLN = { trend: 2, ray: 2, hline: 1, vline: 1, rect: 2, fib: 2, text: 1, measure: 2 };
    function canDraw() { return st.bars.length > 0 && st.type !== 'renko'; }
    function px(q, g, y) { return { x: xOf(fidx(st.bars, st.step, q[0]), g), y: y(q[1]) }; }
    function shapeOf(d, g, y) {                               // where a drawing is on the screen: its points, its handles and its line pieces
      var P = d.pts.map(function (q) { return px(q, g, y); }), a = P[0], b = P[1], k = d.kind, segs = [], H = P;
      if (k === 'trend') segs.push([a.x, a.y, b.x, b.y]);
      else if (k === 'ray') { var dx = b.x - a.x, dy = b.y - a.y, f = 6000 / (Math.hypot(dx, dy) || 1); segs.push([a.x, a.y, a.x + dx * f, a.y + dy * f]); }
      else if (k === 'hline') { segs.push([0, a.y, g.x1, a.y]); H = [{ x: g.x1 - 30, y: a.y }]; }
      else if (k === 'vline') { segs.push([a.x, g.top, a.x, g.priceBot]); H = [{ x: a.x, y: g.top + 30 }]; }
      else if (k === 'rect') segs.push([a.x, a.y, b.x, a.y], [b.x, a.y, b.x, b.y], [b.x, b.y, a.x, b.y], [a.x, b.y, a.x, a.y]);
      else if (k === 'fib') {
        var x1 = Math.min(a.x, b.x), x2 = Math.max(a.x, b.x);
        FIB.forEach(function (L) { var yy = y(d.pts[1][1] + (d.pts[0][1] - d.pts[1][1]) * L); segs.push([x1, yy, x2, yy]); });
      }
      return { P: P, H: H, segs: segs };
    }
    function textBox(d, P) { var w = ctx.measureText(d.text || '').width + 10; return { x: P.x, y: P.y - 10, w: w, h: 20 }; }
    function drawShape(d, g, y, c, sel) {
      var o = shapeOf(d, g, y), col = DCOL[d.color] || DCOL.blue, k = d.kind, a = o.P[0], b = o.P[1];
      ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = sel ? 2.5 : 1.5; ctx.setLineDash([]); ctx.textAlign = 'left';
      if (k === 'rect') { ctx.globalAlpha = 0.12; ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y)); ctx.globalAlpha = 1; }
      if (k === 'text') {
        var bx = textBox(d, a);
        ctx.fillStyle = c.card; ctx.fillRect(bx.x, bx.y, bx.w, bx.h); ctx.strokeRect(bx.x + 0.5, bx.y + 0.5, bx.w, bx.h);
        ctx.fillStyle = col; ctx.fillText(d.text || '', bx.x + 5, a.y);
      } else {
        o.segs.forEach(function (sg) { ctx.beginPath(); ctx.moveTo(sg[0], sg[1]); ctx.lineTo(sg[2], sg[3]); ctx.stroke(); });
      }
      if (k === 'fib') {
        ctx.setLineDash([4, 4]); ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); ctx.setLineDash([]);
        FIB.forEach(function (L, i) { ctx.fillText(L + '  ' + fmtPrice(d.pts[1][1] + (d.pts[0][1] - d.pts[1][1]) * L), o.segs[i][0] + 4, o.segs[i][1] - 7); });
      }
      if (sel) { ctx.fillStyle = c.card; ctx.lineWidth = 2; o.H.forEach(function (h) { ctx.beginPath(); ctx.arc(h.x, h.y, 5, 0, 6.2832); ctx.fill(); ctx.stroke(); }); }
    }
    function drawMeasure(pts, g, y, c) {
      var a = px(pts[0], g, y), b = px(pts[1], g, y), m = measureOf(pts[0], pts[1], st.step), col = m.dp >= 0 ? c.up : c.down;
      ctx.fillStyle = col; ctx.globalAlpha = 0.15; ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y)); ctx.globalAlpha = 1;
      ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      var txt = api.fmtMeasure ? api.fmtMeasure(m) : (m.dp >= 0 ? '+' : '') + fmtPrice(m.dp) + '  ' + m.pct.toFixed(2) + '%  ' + m.bars;
      var w = ctx.measureText(txt).width + 12, mx = (a.x + b.x) / 2 - w / 2, my = Math.min(a.y, b.y) - 24;
      if (my < g.top) my = Math.max(a.y, b.y) + 6;
      ctx.fillStyle = col; ctx.fillRect(mx, my, w, 18); ctx.fillStyle = '#fff'; ctx.textAlign = 'left'; ctx.fillText(txt, mx + 6, my + 9);
    }
    function drawDrawings(g, y, c) {
      if (!canDraw()) return;
      st.draws.forEach(function (d) { drawShape(d, g, y, c, d.id === st.sel); });
      if (st.meas) drawMeasure(st.meas.pts, g, y, c);
      if (st.pend && st.prev) {
        if (st.tool === 'measure') drawMeasure([st.pend.first, st.prev], g, y, c);
        else drawShape({ kind: st.tool, pts: [st.pend.first, st.prev], color: st.toolColor || 'blue', text: '' }, g, y, c, false);
      }
    }
    function dataAt(p, g) {                                   // [time, price] under a screen point
      var f = st.bars.length - 1 + st.off - (g.x1 - PAD - st.sp / 2 - p.x) / st.sp;
      return [timeAt(st.bars, st.step, f), Math.max(1e-8, st.hi - (p.y - g.top) / (g.priceBot - g.top) * (st.hi - st.lo))];
    }
    function inPrice(p, g) { return p.x >= 0 && p.x < g.x1 && p.y >= g.top && p.y <= g.priceBot; }
    function hitDraw(p, g, only) {                            // the drawing under a screen point (or only this one)
      var y = st.yfn, best = null, bd = 10;
      if (!canDraw() || !y) return null;
      st.draws.forEach(function (d) {
        if (only != null && d.id !== only) return;
        var o = shapeOf(d, g, y), dist = Infinity;
        if (d.kind === 'text') { var bx = textBox(d, o.P[0]); if (p.x >= bx.x && p.x <= bx.x + bx.w && p.y >= bx.y && p.y <= bx.y + bx.h) dist = 0; }
        else o.segs.forEach(function (sg) { dist = Math.min(dist, distSeg(p.x, p.y, sg[0], sg[1], sg[2], sg[3])); });
        if (dist < bd) { bd = dist; best = d; }
      });
      return best;
    }
    function updateTouch() { cv.style.touchAction = (st.tool || st.sel != null) ? 'none' : 'pan-y'; }
    function fire(pts) {
      var tool = st.tool;
      st.pend = null; st.prev = null;
      if (tool === 'measure') { st.meas = { pts: pts }; draw(); return; }
      if (api.onDraw) api.onDraw({ kind: tool, pts: pts });
      draw();
    }
    function toolUp(p) {
      var g = geo();
      if (!inPrice(p, g)) { st.pend = null; st.prev = null; draw(); return; }
      var q = dataAt(p, g), need = TOOLN[st.tool];
      if (need === 1) { fire([q]); return; }
      if (!st.pend) { st.pend = { first: q, p: p }; st.prev = q; draw(); return; }
      if (Math.hypot(p.x - st.pend.p.x, p.y - st.pend.p.y) < 3) return;       // the same spot: keep waiting for the second point
      fire([st.pend.first, q]);
    }
    function dragDraw(p) {                                    // moving a selected drawing: one point (a handle) or all of it
      var g = geo(), d = st.draws.filter(function (x) { return x.id === dd.id; })[0];
      if (!d) return;
      var now = dataAt(p, g);
      if (dd.k >= 0) d.pts[dd.k] = now;
      else {
        var dt = now[0] - dd.from[0], dp = now[1] - dd.from[1];
        d.pts = dd.orig.map(function (q) { return [q[0] + dt, Math.max(1e-8, q[1] + dp)]; });
      }
      draw();
    }

    function draw() {
      var c = colors(), g = geo(), n = st.bars.length;
      ctx.clearRect(0, 0, st.W, st.H);
      ctx.font = '11px system-ui, sans-serif'; ctx.textBaseline = 'middle';
      if (!n) return;
      var vr = visibleRange(n, st.W, st.sp, st.off), lo = Infinity, hi = -Infinity, vmax = 0, i;
      for (i = vr.first; i <= vr.last; i++) {
        var b = st.bars[i];
        if (st.type === 'line' || st.type === 'area') { lo = Math.min(lo, b[4]); hi = Math.max(hi, b[4]); } else { lo = Math.min(lo, b[3]); hi = Math.max(hi, b[2]); }
        vmax = Math.max(vmax, b[5]);
      }
      if (!(hi > lo)) { hi = lo + 1; lo = lo - 1; }
      var padv = (hi - lo) * 0.08; lo -= padv; hi += padv;
      var y = function (p) { return g.top + (hi - p) / (hi - lo) * (g.priceBot - g.top); };
      st.yfn = y; st.lo = lo; st.hi = hi;
      // grid and price axis
      ctx.strokeStyle = c.line; ctx.fillStyle = c.mute; ctx.lineWidth = 1; ctx.textAlign = 'left';
      niceTicks(lo, hi, 5).forEach(function (v) {
        var yy = Math.round(y(v)) + 0.5;
        ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(g.x1, yy); ctx.stroke();
        ctx.fillText(fmtPrice(v), g.x1 + 4, yy);
      });
      // time axis
      ctx.textAlign = 'center'; var lastLabelX = -999, prevT = null;
      for (i = vr.first; i <= vr.last; i++) {
        var xx = xOf(i, g);
        if (xx >= 26 && xx <= g.x1 - 26 && xx - lastLabelX >= 74) { ctx.fillText(fmtTime(st.bars[i][0], st.step, prevT), xx, st.H - TIME_H / 2); lastLabelX = xx; prevT = st.bars[i][0]; }
      }
      // volume
      if (g.volH && vmax > 0) {
        for (i = vr.first; i <= vr.last; i++) {
          var vb = st.bars[i], hh = vb[5] / vmax * (g.volH - 2);
          ctx.fillStyle = (vb[4] >= vb[1] ? c.up : c.down) + '55';
          ctx.fillRect(xOf(i, g) - Math.max(1, st.sp * 0.35), g.volBot - hh, Math.max(1, st.sp * 0.7), hh);
        }
      }
      // the bars
      ctx.save(); ctx.beginPath(); ctx.rect(0, g.top - 2, g.x1, g.priceBot - g.top + 4); ctx.clip();
      var half = Math.max(1, Math.floor(st.sp * 0.35));
      if (st.type === 'line' || st.type === 'area') {
        ctx.beginPath();
        for (i = vr.first; i <= vr.last; i++) { var px = xOf(i, g), py = y(st.bars[i][4]); if (i === vr.first) ctx.moveTo(px, py); else ctx.lineTo(px, py); }
        ctx.strokeStyle = c.accent; ctx.lineWidth = 2; ctx.stroke();
        if (st.type === 'area') {
          ctx.lineTo(xOf(vr.last, g), g.priceBot); ctx.lineTo(xOf(vr.first, g), g.priceBot); ctx.closePath();
          ctx.fillStyle = c.accent + '22'; ctx.fill();
        }
      } else {
        for (i = vr.first; i <= vr.last; i++) {
          var k = st.bars[i], cx = Math.round(xOf(i, g)) + 0.5, col = k[4] >= k[1] ? c.up : c.down;
          ctx.strokeStyle = col; ctx.fillStyle = col; ctx.lineWidth = 1;
          if (st.type === 'bars') {
            ctx.beginPath(); ctx.moveTo(cx, y(k[2])); ctx.lineTo(cx, y(k[3]));
            ctx.moveTo(cx - half, y(k[1])); ctx.lineTo(cx, y(k[1])); ctx.moveTo(cx, y(k[4])); ctx.lineTo(cx + half, y(k[4])); ctx.stroke();
          } else {
            ctx.beginPath(); ctx.moveTo(cx, y(k[2])); ctx.lineTo(cx, y(k[3])); ctx.stroke();
            var top = y(Math.max(k[1], k[4])), bh = Math.max(1, Math.abs(y(k[1]) - y(k[4])));
            ctx.fillRect(cx - half, top, half * 2, bh);
          }
        }
      }
      st.over.forEach(function (ind) { drawFill(ind, y, g, vr, c); ind.lines.forEach(function (ln) { drawLine(ind, ln, y, g, vr, c); }); });
      drawDrawings(g, y, c);
      // last price line
      var lastC = st.bars[n - 1][4], ly = Math.round(y(lastC)) + 0.5;
      if (ly > g.top && ly < g.priceBot) {
        ctx.setLineDash([4, 4]); ctx.strokeStyle = c.mute; ctx.beginPath(); ctx.moveTo(0, ly); ctx.lineTo(g.x1, ly); ctx.stroke(); ctx.setLineDash([]);
      }
      ctx.restore();
      if (canDraw()) st.draws.forEach(function (d) {
        if (d.kind !== 'hline') return;
        var hy = y(d.pts[0][1]);
        if (hy < g.top || hy > g.priceBot) return;
        ctx.fillStyle = DCOL[d.color] || DCOL.blue; ctx.fillRect(g.x1, hy - 8, AXIS_W, 16); ctx.fillStyle = '#fff'; ctx.textAlign = 'left'; ctx.fillText(fmtPrice(d.pts[0][1]), g.x1 + 4, hy);
      });
      if (ly > g.top && ly < g.priceBot) {
        ctx.fillStyle = c.ink; ctx.fillRect(g.x1, ly - 8, AXIS_W, 16); ctx.fillStyle = c.card; ctx.textAlign = 'left'; ctx.fillText(fmtPrice(lastC), g.x1 + 4, ly);
      }
      // the signals marked
      st.hit = [];
      st.marks.forEach(function (m) {
        var j = indexAt(st.bars, m.t);
        if (j < vr.first || j > vr.last) return;
        var bx = xOf(j, g), bar = st.bars[j], s = 6, col = m.bias === 'bullish' ? c.up : m.bias === 'bearish' ? c.down : m.bias === 'locked' ? c.side : c.accent, my;
        ctx.fillStyle = col;
        ctx.beginPath();
        if (m.bias === 'bullish') { my = y(bar[3]) + 12; ctx.moveTo(bx, my - s); ctx.lineTo(bx - s, my + s); ctx.lineTo(bx + s, my + s); }
        else if (m.bias === 'bearish') { my = y(bar[2]) - 12; ctx.moveTo(bx, my + s); ctx.lineTo(bx - s, my - s); ctx.lineTo(bx + s, my - s); }
        else if (m.bias === 'mixed') { my = y(bar[2]) - 12; ctx.moveTo(bx, my - s); ctx.lineTo(bx + s, my); ctx.lineTo(bx, my + s); ctx.lineTo(bx - s, my); }
        else { my = y(bar[2]) - 12; ctx.arc(bx, my, s, 0, 6.2832); }
        ctx.closePath(); ctx.fill();
        if (m.n > 1) { ctx.fillStyle = c.ink; ctx.textAlign = 'center'; ctx.fillText(String(m.n), bx, my + (m.bias === 'bullish' ? s + 9 : -s - 8)); }
        st.hit.push({ x: bx, y: my, m: m });
      });
      // the indicators: names and numbers on the price chart, and the panels under it
      var idx = atIdx();
      st.over.forEach(function (ind, k) { legend(ind, 6, g.top + 8 + k * 17, idx, c); });
      st.panels.forEach(function (ind, k) { drawPanel(ind, k, g, vr, c, idx); });
      // crosshair
      if (st.cross != null && st.cross >= 0 && st.cross < n) {
        var cxh = xOf(st.cross, g);
        ctx.strokeStyle = c.mute; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(Math.round(cxh) + 0.5, g.top); ctx.lineTo(Math.round(cxh) + 0.5, g.bottom); ctx.stroke(); ctx.setLineDash([]);
      }
    }

    function setCross(i) {
      st.cross = i;
      if (api.onHover) api.onHover(i != null && i >= 0 && i < st.bars.length ? { bar: st.bars[i], index: i } : null);
      draw();
    }
    function pos(e) { var r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
    function clamp() { st.off = clampOff(st.off, st.bars.length, visibleRange(st.bars.length, st.W, st.sp, 0).count); }

    cv.addEventListener('pointerdown', function (e) {
      ptrs[e.pointerId] = pos(e); moved = false; dd = null;
      try { cv.setPointerCapture(e.pointerId); } catch (_) { /* not supported: still works */ }
      var ids = Object.keys(ptrs);
      if (ids.length === 1 && st.tool && canDraw()) { st.tdown = ptrs[e.pointerId]; drag = null; pinch = null; return; }
      if (ids.length === 1 && st.sel != null && canDraw() && st.yfn) {          // a selected drawing: its handles or its body move it, not the chart
        var g0 = geo(), sd = st.draws.filter(function (x) { return x.id === st.sel; })[0];
        if (sd) {
          var so = shapeOf(sd, g0, st.yfn), pp = ptrs[e.pointerId], hk = -1;
          so.H.forEach(function (h, k) { if (Math.hypot(h.x - pp.x, h.y - pp.y) < 14 && hk < 0) hk = k; });
          if (hk >= 0 || hitDraw(pp, g0, sd.id)) { dd = { id: sd.id, k: hk, from: dataAt(pp, g0), from_px_x: pp.x, from_px_y: pp.y, orig: sd.pts.map(function (q) { return q.slice(); }) }; drag = null; return; }
        }
      }
      if (ids.length === 2) { pinch = { d: Math.abs(ptrs[ids[0]].x - ptrs[ids[1]].x) || 1, sp: st.sp }; drag = null; }
      else drag = { x: ptrs[e.pointerId].x, off: st.off };
    });
    cv.addEventListener('pointermove', function (e) {
      var p = pos(e), g = geo();
      if (!ptrs[e.pointerId]) {
        if (e.pointerType === 'mouse') { if (st.tool && st.pend && inPrice(p, g)) { st.prev = dataAt(p, g); draw(); } else setCross(iOfX(p.x, g)); }
        return;
      }
      ptrs[e.pointerId] = p;
      var ids = Object.keys(ptrs);
      if (st.tdown && ids.length === 1) {
        if (Math.hypot(p.x - st.tdown.x, p.y - st.tdown.y) > 6) {
          moved = true;
          if (!st.pend && TOOLN[st.tool] === 2 && inPrice(st.tdown, g)) st.pend = { first: dataAt(st.tdown, g), p: st.tdown };
        }
        if (st.pend && inPrice(p, g)) { st.prev = dataAt(p, g); draw(); }
        return;
      }
      if (dd && ids.length === 1) {
        if (Math.hypot(p.x - dd.from_px_x, p.y - dd.from_px_y) > 3 || moved) { moved = true; dragDraw(p); }
        return;
      }
      if (pinch && ids.length === 2) {
        var d = Math.abs(ptrs[ids[0]].x - ptrs[ids[1]].x) || 1;
        st.sp = Math.max(MIN_SP, Math.min(MAX_SP, pinch.sp * d / pinch.d)); moved = true; clamp(); draw();
      } else if (drag) {
        var dx = p.x - drag.x;
        if (Math.abs(dx) > 4) moved = true;
        if (moved) { st.off = drag.off - dx / st.sp; clamp(); draw(); }
      }
    });
    function up(e) {
      var p = ptrs[e.pointerId]; delete ptrs[e.pointerId];
      if (Object.keys(ptrs).length < 2) pinch = null;
      if (Object.keys(ptrs).length === 0) {
        if (st.tdown) { st.tdown = null; drag = null; if (p) toolUp(p); return; }
        if (dd) {
          var did = dd; dd = null; drag = null;
          if (moved) { var ed = st.draws.filter(function (x) { return x.id === did.id; })[0]; if (ed && api.onEdit) api.onEdit({ id: ed.id, kind: ed.kind, pts: ed.pts, text: ed.text, color: ed.color }); return; }
        }
        if (!moved && p) {                                    // a tap: a marked signal if one is near, else the crosshair
          var best = null, bd = 22;
          (st.hit || []).forEach(function (h) { var dd = Math.hypot(h.x - p.x, h.y - p.y); if (dd < bd) { bd = dd; best = h; } });
          if (st.picking && st.bars.length && api.onPick) { st.picking = false; var pi = Math.max(0, Math.min(st.bars.length - 1, iOfX(p.x, geo()))); api.onPick(pi); draw(); return; }
          var gg = geo(), hd = best ? null : hitDraw(p, gg);
          if (best && api.onMark) api.onMark(best.m);
          else if (hd) { st.sel = hd.id; updateTouch(); draw(); if (api.onSelect) api.onSelect(hd); }
          else { if (st.sel != null) { st.sel = null; updateTouch(); if (api.onSelect) api.onSelect(null); } setCross(iOfX(p.x, gg)); }
        }
        drag = null;
      }
    }
    cv.addEventListener('pointerup', up);
    cv.addEventListener('pointercancel', function (e) { delete ptrs[e.pointerId]; pinch = null; drag = null; dd = null; st.tdown = null; });
    cv.addEventListener('wheel', function (e) {
      e.preventDefault();
      st.sp = Math.max(MIN_SP, Math.min(MAX_SP, st.sp * (e.deltaY < 0 ? 1.12 : 1 / 1.12))); clamp(); draw();
    }, { passive: false });
    root.addEventListener('resize', function () { if (cv.isConnected) { resize(); draw(); } });
    resize();

    api.set = function (d) {
      st.type = d.type || 'candles'; st.bars = d.bars || []; st.marks = d.markers || []; st.step = d.step || 60;
      var inds = d.indicators || [];
      st.over = inds.filter(function (k) { return k.kind === 'overlay'; }); st.panels = inds.filter(function (k) { return k.kind === 'panel'; });
      st.full = { bars: st.bars, marks: st.marks, over: st.over, panels: st.panels }; st.rp = null; st.picking = false;
      cv.style.height = (st.base + st.panels.length * PANEL_H) + 'px'; resize();
      st.draws = (d.drawings || []).map(function (x) { return { id: x.id, kind: x.kind, pts: x.pts.map(function (q) { return q.slice(); }), text: x.text, color: x.color }; });
      if (st.sel != null && !st.draws.some(function (x) { return x.id === st.sel; })) st.sel = null;
      st.cross = null; st.off = 0; st.sp = Math.max(MIN_SP, Math.min(MAX_SP, (st.W - AXIS_W - PAD) / Math.min(Math.max(st.bars.length, 1), 90)));
      draw();
    };
    api.focus = function (t) {                                // bring this candle into the middle of the chart
      var i = indexAt(st.bars, t);
      if (i < 0) return false;
      var count = visibleRange(st.bars.length, st.W, st.sp, 0).count;
      st.off = i - (st.bars.length - 1) + Math.floor(count / 2); clamp(); st.cross = i; draw();
      if (api.onHover) api.onHover({ bar: st.bars[i], index: i });
      return true;
    };
    api.setTool = function (k, color) {                       // k = a drawing kind, 'measure', or null for none
      st.tool = k && TOOLN[k] ? k : null; st.toolColor = color || 'blue'; st.pend = null; st.prev = null; st.tdown = null;
      if (st.tool) st.sel = null;
      updateTouch(); draw();
    };
    api.setDrawings = function (list) {                       // new drawings from the server, without moving the view
      st.draws = (list || []).map(function (x) { return { id: x.id, kind: x.kind, pts: x.pts.map(function (q) { return q.slice(); }), text: x.text, color: x.color }; });
      if (st.sel != null && !st.draws.some(function (x) { return x.id === st.sel; })) st.sel = null;
      updateTouch(); draw();
    };
    api.replay = function (n) {                               // show only the first n candles (null = back to all of them); gives how many were left out
      if (!st.full) return 0;
      if (n == null || st.type === 'renko') { st.rp = null; st.bars = st.full.bars; st.marks = st.full.marks; st.over = st.full.over; st.panels = st.full.panels; st.off = 0; st.cross = null; draw(); return 0; }
      st.rp = Math.max(1, Math.min(st.full.bars.length, Math.floor(n)));
      var c = cutAt(st.full, st.rp);
      st.bars = c.bars; st.marks = c.marks; st.over = c.over; st.panels = c.panels; st.off = 0; st.cross = null; st.picking = false;
      draw();
      return c.hidden;
    };
    api.pick = function (on) { st.picking = !!on; draw(); };       // the next tap on the chart gives the candle to start from (api.onPick)
    api.select = function (id) { st.sel = id == null ? null : id; updateTouch(); draw(); };
    api.clearMeasure = function () { st.meas = null; draw(); };
    api.state = st;
    create.last = api;                                        // the newest chart (for tests)
    api.redraw = function () { resize(); draw(); };
    return api;
  }

  root.TAChart = { create: create, _t: { cutAt: cutAt, RP_HIDE: RP_HIDE, fidx: fidx, timeAt: timeAt, distSeg: distSeg, measureOf: measureOf, FIB: FIB, DCOL: DCOL, fmtNum: fmtNum, toneColor: toneColor, panelRange: panelRange, PAL: PAL, niceStep: niceStep, niceTicks: niceTicks, indexAt: indexAt, clampOff: clampOff, visibleRange: visibleRange, fmtPrice: fmtPrice, fmtTime: fmtTime } };
})(typeof window !== 'undefined' ? window : globalThis);
