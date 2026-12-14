'use strict';
/* Trade Alert front end. No inline scripts or handlers (the page runs under a strict security policy).
   All words come from /i18n/<language>.json through tx() / th(). English is the fallback. */
var S = { me: null, pub: null, tab: 'now', pair: null, latest: null, authMode: 'login', installEvt: null, pushLocal: null,
          ackUntil: 0, lang: 'en', adBusy: false, page: null, open: null, seen: {} };
var I18N = { en: {}, cur: {} };
var $ = function (s) { return document.querySelector(s); };
var esc = function (s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
};

/* ---------------------------------------------------------------- words */
function tx(key, vars) {            // plain text
  var s = I18N.cur[key];
  if (s == null) s = I18N.en[key];
  if (s == null) s = key;
  Object.keys(vars || {}).forEach(function (k) { s = s.split('{' + k + '}').join(String(vars[k])); });
  return s;
}
function th(key, vars) { return esc(tx(key, vars)); }      // safe to put into HTML

/* info icons: a small "i" button; tapping it shows a short note (texts: tip.* in the language file) */
var TIPMAP = { 'bt.stop': 'stop', 'bt.target': 'target', 'bt.trail': 'trail', 'bt.hold': 'hold', 'mock.hold': 'hold_mock',
  'bt.fee': 'feeslip', 'bt.slip': 'feeslip', 'bt.compound': 'compound', 'bt.split': 'split', 'bt.s.win_rate': 'win_rate',
  'bt.s.pf': 'pf', 'bt.s.max_dd': 'max_dd', 'bt.s.expect_r': 'expect_r', 'mock.margin': 'margin', 'mock.lev': 'lev',
  'mock.liq': 'liq', 'mock.share': 'share', 'bt.size': 'atr_r', 'metric.open_interest': 'oi', 'metric.funding_rate': 'funding',
  'metric.long_short_ratio': 'ls', 'metric.cvd_1h': 'cvd' };
var TIPKEY = { now: 'tip.now', history: 'tip.history', chart: 'tip.chart', alerts: 'tip.alerts', settings: 'tip.settings', stop: 'tip.stop', target: 'tip.target', trail: 'tip.trail', atr_r: 'tip.atr_r', hold: 'tip.hold', feeslip: 'tip.feeslip', compound: 'tip.compound', win_rate: 'tip.win_rate', pf: 'tip.pf', max_dd: 'tip.max_dd', expect_r: 'tip.expect_r', split: 'tip.split', slot: 'tip.slot', margin: 'tip.margin', lev: 'tip.lev', liq: 'tip.liq', hold_mock: 'tip.hold_mock', share: 'tip.share', pairs_tfs: 'tip.pairs_tfs', signals: 'tip.signals', oi: 'tip.oi', funding: 'tip.funding', ls: 'tip.ls', cvd: 'tip.cvd', liqd: 'tip.liqd', edu: 'tip.edu' };   // each note's word-file key, written out so the language check can see it
function tip(k) {
  return '<button type="button" class="tip" data-act="tip" data-tip="' + esc(k) + '" aria-label="' + th('tip.aria') + '" aria-expanded="false">i</button>';
}
function thl(key) { return th(key) + (TIPMAP[key] ? tip(TIPMAP[key]) : ''); }   // a label with its icon
function tabHead(k) { return '<div class="tabhead"><span>' + th('nav.' + k) + '</span>' + tip(k) + '</div>'; }
function tipClose() {
  var b = document.getElementById('tipbox');
  if (b) b.remove();
  Array.prototype.forEach.call(document.querySelectorAll('button.tip[aria-expanded="true"]'), function (x) { x.setAttribute('aria-expanded', 'false'); });
}
function tipToggle(btn) {
  var was = btn.getAttribute('aria-expanded') === 'true';
  tipClose();
  if (was) return;
  var box = document.createElement('div');
  box.id = 'tipbox'; box.className = 'tipbox'; box.setAttribute('role', 'note');
  box.textContent = tx(TIPKEY[btn.dataset.tip]);
  document.body.appendChild(box);
  var r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, w = Math.min(280, vw - 24);
  box.style.width = w + 'px';
  var left = Math.max(12, Math.min(r.left + window.pageXOffset - w / 2 + r.width / 2, vw - w - 12));
  box.style.left = left + 'px';
  box.style.top = (r.bottom + window.pageYOffset + 6) + 'px';
  btn.setAttribute('aria-expanded', 'true');
}

async function loadDict(code) {
  var r = await fetch('/i18n/' + encodeURIComponent(code) + '.json', { credentials: 'same-origin' });
  if (!r.ok) throw new Error('no language file');
  return r.json();
}
function symLabel(s) {
  s = String(s == null ? '' : s);
  if (s.slice(-5) === '.SPOT') return s.slice(0, -5) + ' (' + tx('pair.spot') + ')';
  var mine = (S.me && S.me.pairs) || [];
  return mine.indexOf(s + '.SPOT') >= 0 ? s + ' (' + tx('pair.futures') + ')' : s;
}
function hasFutures() { var p = (S.me && S.me.pairs) || []; return p.some(function (x) { return x.slice(-5) !== '.SPOT'; }); }
var SIMPLE_TABS = ['now', 'chart', 'history', 'alerts', 'settings'];
function viewNow() {
  try { return localStorage.getItem('ta_view') === 'simple' ? 'simple' : 'full'; } catch (_) { return 'full'; }
}
function setView(v) { try { localStorage.setItem('ta_view', v); } catch (_) { /* no storage */ } }
function viewRow() {
  var cur = viewNow();
  var opt = function (v, k) { return '<option value="' + v + '"' + (cur === v ? ' selected' : '') + '>' + th(k) + '</option>'; };
  return '<label class="sub" for="view">' + th('settings.view') + '</label><select id="view" data-act="view">' +
    opt('simple', 'settings.view.simple') + opt('full', 'settings.view.full') + '</select>';
}

/* The guided start: three plain questions, then the first alert is set up. */
var GUIDE_TFS = [['1h', 'guide.tf.1h'], ['4h', 'guide.tf.4h'], ['1d', 'guide.tf.1d']];
var GUIDE_KINDS = [['Candlestick', 'guide.kind.candle'], ['Chart Pattern', 'guide.kind.chart'], ['Indicators', 'guide.kind.ind']];
function guideTfOk(t) {
  var p = (S.me && S.me.plan) || {}, order = ['1m', '3m', '5m', '15m', '30m', '1h', '2h', '4h', '6h', '8h', '12h', '1d', '3d', '1w'];
  var i = order.indexOf(t);
  if (p.min_tf && i < order.indexOf(p.min_tf)) return false;
  if (p.max_tf && i > order.indexOf(p.max_tf)) return false;
  return true;
}
function guideView() {
  var g = S.guide = S.guide || { step: 0, market: '', coin: 'BTCUSDT', tf: '', kind: '' };
  var c = S.me.config, h = '<div class="card guide"><p class="gstep">' + th('guide.step', { n: g.step + 1, m: 6 }) + '</p>';
  var back = g.step > 0 ? '<button class="btn alt" data-act="guide-back">' + th('guide.back') + '</button> ' : '';
  var skip = '<button class="btn alt" data-act="guide-skip">' + th('guide.skip') + '</button>';
  var big = function (act, key, val, text) { return '<button class="btn big" data-act="' + act + '" data-v="' + esc(val) + '">' + th(text) + '</button>'; };
  if (g.step === 0) {
    h += '<h2>' + th('guide.welcome') + '</h2><p>' + th('guide.what') + '</p><p>' + th('guide.never') + '</p>' +
      '<div class="btns"><button class="btn" data-act="guide-next">' + th('guide.start') + '</button> ' + skip + '</div>';
  } else if (g.step === 1) {
    h += '<h2>' + th('guide.q1') + '</h2><div class="gbig">' + big('guide-market', 'market', 'spot', 'guide.q1.invest') + big('guide-market', 'market', 'futures', 'guide.q1.trade') + '</div><p class="note">' + th('guide.q1.note') + '</p><div class="btns">' + back + skip + '</div>';
  } else if (g.step === 2) {
    var list = c.catalog.filter(function (p) { return g.market !== 'spot' || (c.spot || []).indexOf(p) >= 0; });
    h += '<h2>' + th('guide.q2') + '</h2><select id="guide-coin" data-act="guide-coin">' + list.map(function (p) {
      return '<option value="' + esc(p) + '"' + (g.coin === p ? ' selected' : '') + '>' + esc(p) + '</option>'; }).join('') + '</select>' +
      '<div class="btns"><button class="btn" data-act="guide-next">' + th('guide.next') + '</button> ' + back + skip + '</div>';
  } else if (g.step === 3) {
    var tfs = GUIDE_TFS.filter(function (t) { return guideTfOk(t[0]); });
    if (!tfs.length) tfs = GUIDE_TFS;
    h += '<h2>' + th('guide.q3') + '</h2><div class="gbig">' + tfs.map(function (t) { return big('guide-tf', 'tf', t[0], t[1]); }).join('') + '</div><div class="btns">' + back + skip + '</div>';
  } else if (g.step === 4) {
    h += '<h2>' + th('guide.q4') + '</h2><div class="gbig">' + GUIDE_KINDS.map(function (k) { return big('guide-kind', 'kind', k[0], k[1]); }).join('') + '</div><p class="note">' + th('guide.q4.note') + '</p><div class="btns">' + back + skip + '</div>';
  } else {
    var tfName = (GUIDE_TFS.filter(function (t) { return t[0] === g.tf; })[0] || [g.tf, ''])[0];
    var kindName = (GUIDE_KINDS.filter(function (k) { return k[0] === g.kind; })[0] || ['', ''])[1];
    var pair = g.coin + (g.market === 'spot' ? '.SPOT' : '');
    h += '<h2>' + th('guide.done.title') + '</h2><p>' + th('guide.done.text', { what: tx(kindName), pair: symLabel(pair), tf: tfName }) + '</p><p class="note">' + th('guide.done.also') + ' ' + th('guide.done.change') + '</p>' +
      '<div class="btns"><button class="btn" data-act="guide-done">' + th('guide.done.go') + '</button> ' + back + skip + '</div><div id="msg" role="status"></div>';
  }
  return h + '</div>';
}

/* ---------------------------------------------------------------- Referral ID, affiliate program, notices */
function noticesHtml() {
  var list = (S.me && S.me.notices) || [];
  return list.map(function (n) {
    var key = n.kind === 'aff_left_you' ? 'notice.aff_left_you' : n.kind === 'aff_left_ref' ? 'notice.aff_left_ref' : n.kind === 'aff_chosen' ? 'notice.aff_chosen' : n.kind === 'aff_lapsed' ? 'notice.aff_lapsed' : '';
    if (!key) return '';
    return '<div class="card notice-card" role="status"><p>' + th(key, n.data || {}) + '</p><div class="btns"><button class="btn alt" data-act="notice-x" data-id="' + Number(n.id) + '">' + th('notice.dismiss') + '</button></div></div>';
  }).join('');
}
function money(c, cur) { return esc(cur || 'USD') + ' ' + (Number(c || 0) / 100).toFixed(2); }
function dayText(t) { return t ? new Date(t * 1000).toLocaleDateString() : ''; }
function bpShow(bp) { return bp === null || bp === undefined ? tx('aff.notset') : (bp / 100) + '%'; }
function bpIn(bp) { return bp === null || bp === undefined ? '' : String(bp / 100); }
function ownShow(bp) { return bp === null || bp === undefined ? tx('aff.own.default') : (bp / 100) + '%'; }
function monthsShow(m) { return m === null || m === undefined ? tx('aff.noend') : String(m); }
function affCard() {
  var a = S.aff;
  if (!a) return '';
  var h = '<div class="card"><h2>' + th('aff.title') + '</h2><p class="note">' + th('aff.id_note') + '</p>' +
    '<p>' + th('aff.your_id') + ' <b class="affid">' + esc(a.ref_id) + '</b></p>';
  if (a.referred_by) h += '<p class="note">' + th('aff.referred_by', { code: esc(a.referred_by.code), date: dayText(a.referred_by.at) }) + '</p>';
  if (!a.active) {
    if (a.ever && a.left_at) h += '<p class="note">' + th('aff.left_on', { date: dayText(a.left_at), owed: money(a.owed, a.currency) }) + '</p>';
    h += a.can_join ? '<p class="note">' + th('aff.join_note') + '</p><div class="btns"><button class="btn" data-act="aff-join">' + th('aff.join') + '</button></div>' : '<p class="note">' + th('aff.paying_only') + '</p>';
  } else {
    h += '<p class="note">' + th('aff.active_note') + '</p>' + (a.granted_until && !a.paying ? '<p class="note">' + th('aff.free_until', { date: dayText(a.granted_until) }) + '</p>' : '') +
      '<label class="sub" for="aff-link">' + th('aff.link') + '</label><input id="aff-link" type="text" readonly value="' + esc(a.link) + '">' +
      '<div class="btns"><button class="btn alt" data-act="aff-copy">' + th('aff.copy') + '</button></div>' +
      '<p class="note">' + th('aff.qr_note') + '</p><img class="aff-qr" src="/api/affiliate/qr.svg" alt="' + th('aff.qr_alt') + '">' +
      '<p>' + th('aff.count', { n: a.count }) + '</p>' +
      '<p>' + th('aff.totals2', { owed: money(a.owed, a.currency), ready: money(a.ready, a.currency), paid: money(a.paid, a.currency) }) + '</p>' + moneyRules(a);
    if (a.referrals.length) h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.person') + '</th><th>' + th('aff.date') + '</th></tr>' +
      a.referrals.map(function (r) { return '<tr><td>' + esc(r.who) + '</td><td>' + esc(dayText(r.at)) + '</td></tr>'; }).join('') + '</table></div>';
    if (a.payments.length) h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.date') + '</th><th>' + th('aff.paid_in') + '</th><th>%</th><th>' + th('aff.bonus') + '</th><th>' + th('aff.status') + '</th></tr>' +
      a.payments.map(function (p) {
        var st = p.status === 'owed' ? 'aff.st.owed' : p.status === 'paid' ? 'aff.st.paid' : p.status === 'norate' ? 'aff.st.norate' : p.status === 'refunded' ? 'aff.st.refunded' : 'aff.st.none';
        return '<tr><td>' + esc(dayText(p.at)) + '</td><td>' + money(p.amount, a.currency) + '</td><td>' + (p.pct === null ? '' : esc(String(p.pct))) + '</td><td>' + money(p.commission, a.currency) + '</td><td>' + th(st) + '</td></tr>';
      }).join('') + '</table></div>';
    if (S.affLeave) {
      h += '<p class="err">' + th('aff.leave_ask') + '</p><div class="btns"><button class="btn" data-act="aff-leave-yes">' + th('aff.leave_yes') + '</button> <button class="btn alt" data-act="aff-leave-no">' + th('aff.leave_no') + '</button></div>';
    } else {
      h += '<div class="btns"><button class="btn alt" data-act="aff-leave">' + th('aff.leave') + '</button></div>';
    }
  }
  return h + '<div id="affmsg" role="status"></div></div>';
}

function admPriceHtml() {
  var v = adm().price;
  if (!v) return '';
  var cur = v.currency, inp = function (id, val, w, mode) { return '<input type="text" inputmode="' + (mode || 'decimal') + '" id="' + id + '" value="' + esc(val) + '" size="' + (w || 8) + '">'; };
  var cent = function (c) { return c === null || c === undefined ? '' : String(c / 100); };
  var plans = [['basic', 'Pro'], ['max', 'Pro Max']];
  var h = '<div class="card"><h2>' + th('price.admin.title') + '</h2><p class="note">' + th('price.admin.intro') + '</p>';
  h += '<div class="adm-promo"><label>' + th('price.admin.currency') + ' ' + inp('pr-cur', cur, 4, 'text') + '</label> ' + plans.map(function (p) { return '<label>' + esc(p[1]) + ' ' + th('price.admin.normal') + ' ' + inp('pr-' + p[0], cent(v.list[p[0]])) + '</label> '; }).join('') +
    '<button class="btn" data-act="adm-price-list">' + th('admin.save') + '</button></div>';
  h += '<h3>' + th('price.admin.offers') + '</h3><p class="note">' + th('price.admin.offer_note') + '</p>';
  if (v.promos.length) h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.admin.name') + '</th><th>' + th('price.admin.plan') + '</th><th>' + th('price.admin.offer_price') + '</th><th>' + th('price.admin.months') + '</th><th>' + th('admin.promo_from') + '</th><th>' + th('admin.promo_to') + '</th><th>Stripe</th><th>' + th('aff.status') + '</th><th></th></tr>' +
    v.promos.map(function (p) {
      var st = !p.live ? th('price.admin.not_live') : (p.shown ? th('price.admin.shown') : '<span class="err">' + th('price.admin.need_coupon') + '</span>');
      return '<tr><td>' + esc(p.name) + '</td><td>' + esc(p.plan === 'max' ? 'Pro Max' : 'Pro') + '</td><td>' + money(p.price_cents, cur) + '</td><td>' + p.months + '</td><td>' + esc(p.start) + '</td><td>' + esc(p.end) + '</td><td>' + esc(p.coupon || '-') + '</td><td>' + st + '</td><td><button class="btn alt" data-act="adm-price-del" data-id="' + p.id + '">' + th('admin.delete') + '</button></td></tr>';
    }).join('') + '</table></div>';
  h += '<div class="adm-promo"><label>' + th('aff.admin.name') + ' <input type="text" id="pr-pn" maxlength="80"></label> <label>' + th('price.admin.plan') + ' <select id="pr-pp"><option value="basic">Pro</option><option value="max" selected>Pro Max</option></select></label> ' +
    '<label>' + th('price.admin.offer_price') + ' ' + inp('pr-pv', '') + '</label> <label>' + th('price.admin.months') + ' ' + inp('pr-pm', '', 4, 'numeric') + '</label> <label>' + th('price.admin.signup_from') + ' <input type="date" id="pr-ps" value="' + esc(v.today) + '"></label> <label>' + th('price.admin.signup_to') + ' <input type="date" id="pr-pe"></label> ' +
    '<label>' + th('price.admin.coupon') + ' ' + inp('pr-pc', '', 14, 'text') + '</label> <button class="btn" data-act="adm-price-add">' + th('admin.promo_add') + '</button></div><p class="note" id="pr-msg" role="status"></p>';
  if (v.log.length) h += '<ul class="adm-log">' + v.log.map(function (l) { return '<li>' + esc(new Date(l.t * 1000).toLocaleString()) + ' · ' + esc(l.who) + ' · ' + esc(l.what) + '</li>'; }).join('') + '</ul>';
  return h + '</div>';
}
async function admPriceAct(name, el) {
  var a = adm(), msg = $('#pr-msg'), val = function (id) { var e = $('#' + id); return e ? e.value : ''; };
  try {
    if (name === 'adm-price-list') a.price = await api('/api/admin/pricing/list', { body: { currency: val('pr-cur'), basic: val('pr-basic'), max: val('pr-max') } });
    else if (name === 'adm-price-add') a.price = await api('/api/admin/pricing/promo', { body: { name: val('pr-pn'), plan: val('pr-pp'), price: val('pr-pv'), months: val('pr-pm'), start: val('pr-ps'), end: val('pr-pe'), coupon: val('pr-pc') } });
    else if (name === 'adm-price-del') a.price = await api('/api/admin/pricing/promo/delete', { body: { id: Number(el.dataset.id) } });
    setMain(admHtml()); say(tx('admin.saved'), true);
  } catch (e) { if (msg) msg.textContent = e.message; else say(e.message); }
}
function planPriceText(B, p) {
  var pp = B.pricing && B.pricing.plans[p];
  if (!pp || pp.list_cents === null) return B.prices[p] || '';
  var cur = B.pricing.currency;
  return money(pp.offer ? pp.offer.price_cents : pp.list_cents, cur) + ' / ' + tx('price.month');
}
function pricesBlock(B) {
  var P = B.pricing;
  if (!P) return '';
  var rows = ['basic', 'max'].map(function (p) {
    var pp = P.plans[p], name = p === 'max' ? 'Pro Max' : 'Pro';
    if (pp.list_cents === null) return '';
    var cur = P.currency, h = '<div class="pricebox"><b>' + esc(name) + '</b> ';
    if (pp.offer) {
      h += '<s>' + money(pp.list_cents, cur) + '</s> <b class="offerprice">' + money(pp.offer.price_cents, cur) + '</b> / ' + th('price.month') + ' <span class="offertag">-' + pp.offer.discount_pct + '%</span>' +
        '<div class="note">' + th('price.offer_terms', { months: pp.offer.months, list: money(pp.list_cents, cur), ends: pp.offer.ends }) + '</div>';
    } else {
      h += money(pp.list_cents, cur) + ' / ' + th('price.month');
    }
    return h + '</div>';
  }).join('');
  var lk = B.lock ? '<p class="note">' + th('price.locked', { price: money(B.lock.price_cents, B.lock.currency), until: dayText(B.lock.until), list: money(B.lock.list_cents, B.lock.currency) }) + '</p>' : '';
  return rows + lk;
}
function moneyRules(a) {
  var mo = a.money || {}, l = [];
  if (mo.hold_days) l.push(th('aff.rule.hold', { n: mo.hold_days }));
  if (mo.min_cents) l.push(th('aff.rule.min', { amount: money(mo.min_cents, a.currency) }));
  if (mo.payout_day) l.push(th('aff.rule.day', { n: mo.payout_day }));
  l.push(th('aff.rule.refund'));
  return '<p class="note">' + l.join(' ') + '</p>';
}
function admAffHtml() {
  var v = adm().aff;
  if (!v) return '';
  var cur = v.currency, d = v.default;
  var inp = function (id, val, w) { return '<input type="text" inputmode="decimal" id="' + id + '" value="' + esc(val) + '" size="' + (w || 6) + '">'; };
  var h = '<div class="card"><h2>' + th('aff.admin.title') + '</h2><p class="note">' + th('aff.admin.intro') + '</p>';
  h += '<h3>' + th('aff.admin.default') + '</h3><div class="adm-promo"><label>' + th('aff.admin.signup') + ' ' + inp('aff-ds', bpIn(d.signup_bp)) + '</label> <label>' + th('aff.admin.ongoing') + ' ' + inp('aff-do', bpIn(d.ongoing_bp)) + '</label> <label>' + th('aff.admin.months') + ' ' + inp('aff-dm', d.months === null ? '' : d.months, 4) + '</label> ' +
    '<button class="btn" data-act="adm-aff-default">' + th('admin.save') + '</button></div><p class="note">' + th('aff.admin.blank') + '</p>';
  var mo = v.money || {};
  h += '<h3>' + th('aff.admin.money') + '</h3><p class="note">' + th('aff.admin.money_note') + '</p><div class="adm-promo"><label>' + th('aff.admin.hold') + ' ' + inp('aff-mh', mo.hold_days === null || mo.hold_days === undefined ? '' : mo.hold_days, 4) + '</label> <label>' + th('aff.admin.min', { cur: esc(cur) }) + ' ' + inp('aff-mm', bpIn(mo.min_cents)) + '</label> <label>' + th('aff.admin.day') + ' ' + inp('aff-md', mo.payout_day === null || mo.payout_day === undefined ? '' : mo.payout_day, 4) + '</label> <button class="btn" data-act="adm-aff-money">' + th('admin.save') + '</button></div>';
  h += '<h3>' + th('aff.admin.promos') + '</h3><p class="note">' + th('aff.admin.promo_note') + '</p>';
  if (v.promos.length) h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.admin.name') + '</th><th>' + th('admin.promo_from') + '</th><th>' + th('admin.promo_to') + '</th><th>' + th('aff.admin.signup') + '</th><th>' + th('aff.admin.ongoing') + '</th><th>' + th('aff.admin.months') + '</th><th></th></tr>' +
    v.promos.map(function (p) { return '<tr><td>' + esc(p.name) + '</td><td>' + esc(p.start) + '</td><td>' + esc(p.end) + '</td><td>' + esc(bpShow(p.signup_bp)) + '</td><td>' + esc(bpShow(p.ongoing_bp)) + '</td><td>' + esc(monthsShow(p.months)) + '</td><td><button class="btn alt" data-act="adm-aff-promo-del" data-id="' + p.id + '">' + th('admin.delete') + '</button></td></tr>'; }).join('') + '</table></div>';
  h += '<div class="adm-promo"><label>' + th('aff.admin.name') + ' <input type="text" id="aff-pn" maxlength="80"></label> <label>' + th('admin.promo_from') + ' <input type="date" id="aff-ps" value="' + esc(v.today) + '"></label> <label>' + th('admin.promo_to') + ' <input type="date" id="aff-pe"></label> ' +
    '<label>' + th('aff.admin.signup') + ' ' + inp('aff-pgs', '') + '</label> <label>' + th('aff.admin.ongoing') + ' ' + inp('aff-pgo', '') + '</label> <label>' + th('aff.admin.months') + ' ' + inp('aff-pgm', '', 4) + '</label> <button class="btn" data-act="adm-aff-promo">' + th('admin.promo_add') + '</button></div>';
  h += '<h3>' + th('aff.admin.own') + '</h3><p class="note">' + th('aff.admin.own_note') + '</p><div class="adm-promo"><label>' + th('aff.admin.who') + ' <input type="text" id="aff-ow" maxlength="120"></label> <label>' + th('aff.admin.signup') + ' ' + inp('aff-os', '') + '</label> <label>' + th('aff.admin.ongoing') + ' ' + inp('aff-oo', '') + '</label> <label>' + th('aff.admin.months') + ' ' + inp('aff-om', '', 4) + '</label> <label class="line"><input type="checkbox" id="aff-onl"><span>' + th('aff.admin.nolimit') + '</span></label> <button class="btn" data-act="adm-aff-own">' + th('admin.save') + '</button></div>';
  h += '<h3>' + th('aff.admin.appoint') + '</h3><p class="note">' + th('aff.admin.appoint_note') + '</p><div class="adm-promo"><label>' + th('aff.admin.who') + ' <input type="text" id="aff-cw" maxlength="120"></label> <label>' + th('aff.admin.free_months') + ' ' + inp('aff-cm', '12', 4) + '</label> <button class="btn" data-act="adm-aff-appoint">' + th('aff.admin.appoint_btn') + '</button></div>';
  h += '<h3>' + th('aff.admin.members') + '</h3>';
  h += v.members.length ? '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.person') + '</th><th>ID</th><th>' + th('aff.status') + '</th><th>' + th('aff.admin.referrals') + '</th><th>' + th('aff.admin.owed') + '</th><th>' + th('aff.admin.ready') + '</th><th>' + th('aff.admin.paid') + '</th><th>' + th('aff.admin.own_col') + '</th><th>' + th('aff.admin.how') + '</th><th></th></tr>' +
    v.members.map(function (m) { return '<tr><td>' + esc(m.email) + '</td><td>' + esc(m.ref_id) + '</td><td>' + th(m.active ? 'aff.admin.in' : 'aff.admin.left', { date: dayText(m.left_at) }) + '</td><td>' + m.referrals + '</td><td>' + money(m.owed, cur) + '</td><td>' + money(m.ready, cur) + (m.ready > 0 ? ' <button class="btn alt" data-act="adm-aff-payout" data-uid="' + m.id + '">' + th('aff.admin.payout') + '</button>' : '') + '</td><td>' + money(m.paid, cur) + '</td><td>' + (m.own ? esc(ownShow(m.own.signup_bp) + ' / ' + ownShow(m.own.ongoing_bp) + ' / ' + (m.own.months === 0 ? tx('aff.own.nolimit') : m.own.months === null ? tx('aff.own.default') : String(m.own.months))) : '') + '</td><td>' + (m.via === 'admin' ? th('aff.admin.chosen', { date: m.free_until ? dayText(m.free_until) : '-' }) : th('aff.admin.self')) + (m.paying ? ' · ' + th('aff.admin.paying') : '') + '</td><td>' + (m.active ? '<button class="btn alt" data-act="adm-aff-remove" data-uid="' + m.id + '">' + th('aff.admin.remove') + '</button>' : '') + '</td></tr>'; }).join('') + '</table></div>' : '<p class="note">' + th('aff.admin.no_members') + '</p>';
  h += '<h3>' + th('aff.admin.pay_title') + '</h3><p class="note">' + th('aff.admin.pay_note') + '</p><div class="adm-promo"><label>' + th('aff.admin.who_paid') + ' <input type="text" id="aff-yw" maxlength="120"></label> <label>' + th('aff.admin.amount', { cur: esc(cur) }) + ' ' + inp('aff-ya', '', 8) + '</label> <label>' + th('aff.date') + ' <input type="date" id="aff-yd" value="' + esc(v.today) + '"></label> <label>' + th('aff.admin.note') + ' <input type="text" id="aff-yn" maxlength="120"></label> <button class="btn" data-act="adm-aff-pay">' + th('admin.save') + '</button></div>' +
    '<div class="btns"><button class="btn alt" data-act="adm-aff-recalc">' + th('aff.admin.recalc') + '</button></div><p class="note" id="aff-amsg" role="status"></p>';
  if (v.payments.length) h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.date') + '</th><th>' + th('aff.admin.referred') + '</th><th>' + th('aff.admin.referrer') + '</th><th>' + th('aff.paid_in') + '</th><th>' + th('aff.admin.kind') + '</th><th>%</th><th>' + th('aff.bonus') + '</th><th>' + th('aff.status') + '</th><th></th></tr>' +
    v.payments.map(function (p) {
      var st = p.status === 'owed' ? 'aff.st.owed' : p.status === 'paid' ? 'aff.st.paid' : p.status === 'norate' ? 'aff.st.norate' : p.status === 'refunded' ? 'aff.st.refunded' : 'aff.st.none';
      return '<tr><td>' + esc(dayText(p.at)) + '</td><td>' + esc(p.referred) + '</td><td>' + esc(p.referrer) + '</td><td>' + money(p.amount, cur) + '</td><td>' + th(p.kind === 'signup' ? 'aff.admin.kind_signup' : p.kind === 'refund' ? 'aff.admin.kind_refund' : 'aff.admin.kind_ongoing') + '</td><td>' + (p.pct === null ? '' : esc(String(p.pct))) + '</td><td>' + money(p.commission, cur) + '</td><td>' + th(st) + (p.note ? ' <span class="note">' + esc(p.note) + '</span>' : '') + '</td><td>' + (p.status === 'owed' ? (p.hold_until > Math.floor(Date.now() / 1000) ? '<span class="note">' + th('aff.admin.holding', { date: dayText(p.hold_until) }) + '</span> ' : '<button class="btn alt" data-act="adm-aff-paid" data-id="' + p.id + '">' + th('aff.admin.mark_paid') + '</button> ') : '') + (p.kind !== 'refund' && p.status !== 'refunded' ? '<button class="btn alt" data-act="adm-aff-refund" data-id="' + p.id + '">' + th('aff.admin.refund') + '</button>' : '') + '</td></tr>';
    }).join('') + '</table></div>';
  h += '<h3>' + th('aff.admin.refs') + '</h3>';
  h += v.referrals.length ? '<div class="tablewrap"><table class="mk"><tr><th>' + th('aff.date') + '</th><th>' + th('aff.admin.referred') + '</th><th>' + th('aff.admin.referrer') + '</th><th>ID</th><th>' + th('aff.admin.signup') + '</th></tr>' +
    v.referrals.map(function (r) { return '<tr><td>' + esc(dayText(r.at)) + '</td><td>' + esc(r.referred) + '</td><td>' + esc(r.referrer) + '</td><td>' + esc(r.code) + '</td><td>' + esc(bpShow(r.signup_bp)) + '</td></tr>'; }).join('') + '</table></div>' : '<p class="note">' + th('aff.admin.no_refs') + '</p>';
  if (v.events.length) h += '<h3>' + th('aff.admin.events') + '</h3><ul class="adm-log">' + v.events.map(function (e) { return '<li>' + esc(new Date(e.at * 1000).toLocaleString()) + ' · ' + esc(e.who) + ' · ' + th(e.kind === 'join' ? 'aff.admin.ev_join' : 'aff.admin.ev_leave') + '</li>'; }).join('') + '</ul>';
  if (v.log.length) h += '<h3>' + th('admin.log_title') + '</h3><ul class="adm-log">' + v.log.map(function (l) { return '<li>' + esc(new Date(l.t * 1000).toLocaleString()) + ' · ' + esc(l.who) + ' · ' + esc(l.what) + '</li>'; }).join('') + '</ul>';
  return h + '</div>';
}
async function admAffAct(name, el) {
  var a = adm(), msg = $('#aff-amsg'), val = function (id) { var e = $('#' + id); return e ? e.value : ''; };
  try {
    if (name === 'adm-aff-default') a.aff = await api('/api/admin/affiliate/default', { body: { signup: val('aff-ds'), ongoing: val('aff-do'), months: val('aff-dm') } });
    else if (name === 'adm-aff-promo') a.aff = await api('/api/admin/affiliate/promo', { body: { name: val('aff-pn'), start: val('aff-ps'), end: val('aff-pe'), signup: val('aff-pgs'), ongoing: val('aff-pgo'), months: val('aff-pgm') } });
    else if (name === 'adm-aff-promo-del') a.aff = await api('/api/admin/affiliate/promo/delete', { body: { id: Number(el.dataset.id) } });
    else if (name === 'adm-aff-own') a.aff = await api('/api/admin/affiliate/own', { body: { who: val('aff-ow'), signup: val('aff-os'), ongoing: val('aff-oo'), months: val('aff-om'), nolimit: document.getElementById('aff-onl').checked } });
    else if (name === 'adm-aff-pay') a.aff = await api('/api/admin/affiliate/payment', { body: { who: val('aff-yw'), amount: val('aff-ya'), date: val('aff-yd'), note: val('aff-yn') } });
    else if (name === 'adm-aff-paid') a.aff = await api('/api/admin/affiliate/paid', { body: { id: Number(el.dataset.id) } });
    else if (name === 'adm-aff-appoint') a.aff = await api('/api/admin/affiliate/appoint', { body: { who: val('aff-cw'), months: val('aff-cm') } });
    else if (name === 'adm-aff-remove') a.aff = await api('/api/admin/affiliate/remove', { body: { user_id: Number(el.dataset.uid) } });
    else if (name === 'adm-aff-money') a.aff = await api('/api/admin/affiliate/money', { body: { hold: val('aff-mh'), min: val('aff-mm'), day: val('aff-md') } });
    else if (name === 'adm-aff-refund') a.aff = await api('/api/admin/affiliate/refund', { body: { id: Number(el.dataset.id) } });
    else if (name === 'adm-aff-payout') a.aff = await api('/api/admin/affiliate/payout', { body: { user_id: Number(el.dataset.uid) } });
    else if (name === 'adm-aff-recalc') a.aff = await api('/api/admin/affiliate/recalc', { body: {} });
    setMain(admHtml()); say(tx('admin.saved'), true);
  } catch (e) { if (msg) msg.textContent = e.message; else say(e.message); }
}
function themeNow() {
  try { var t = localStorage.getItem('ta_theme'); if (t === 'light' || t === 'auto' || t === 'dark') return t; } catch (_) { /* no storage */ }
  return 'dark';
}
function applyTheme(t) { document.documentElement.setAttribute('data-theme', t); }
applyTheme(themeNow());
function themeRow() {
  var cur = themeNow();
  var opt = function (v, k) { return '<option value="' + v + '"' + (cur === v ? ' selected' : '') + '>' + th(k) + '</option>'; };
  return '<label class="sub" for="theme">' + th('settings.theme') + '</label><select id="theme" data-act="theme">' +
    opt('dark', 'settings.theme.dark') + opt('light', 'settings.theme.light') + opt('auto', 'settings.theme.auto') + '</select>';
}
function langCodes() { return ((S.pub && S.pub.languages) || [{ code: 'en' }]).map(function (l) { return l.code; }); }
function pickLang() {
  var codes = langCodes(), want = [];
  if (S.me && S.me.lang) want.push(S.me.lang);
  try { var saved = localStorage.getItem('ta_lang'); if (saved) want.push(saved); } catch (_) { /* no storage */ }
  (navigator.languages || [navigator.language || '']).forEach(function (l) {
    l = String(l || '').toLowerCase();
    want.push(l); want.push(l.split('-')[0]);
  });
  if (S.pub && S.pub.default_lang) want.push(S.pub.default_lang);
  for (var i = 0; i < want.length; i++) { if (codes.indexOf(want[i]) >= 0) return want[i]; }
  return 'en';
}
async function setupLang() {
  var code = pickLang();
  try { if (!Object.keys(I18N.en).length) I18N.en = await loadDict('en'); } catch (_) { I18N.en = {}; }
  try { I18N.cur = code === 'en' ? I18N.en : await loadDict(code); } catch (_) { I18N.cur = {}; code = 'en'; }
  S.lang = code;
  document.documentElement.lang = code;
}

/* The page's security policy blocks inline style attributes, so bar widths are set here after drawing. */
function setMain(html) {
  var el = $('#main');
  if (!el) return;
  var ob = document.querySelector('button.tip[aria-expanded="true"]'), ok = null, oi = 0;   // keep an open note open through a redraw
  if (ob) { ok = ob.dataset.tip; oi = Array.prototype.indexOf.call(document.querySelectorAll('button.tip[data-tip="' + ok + '"]'), ob); }
  tipClose();
  el.innerHTML = html;
  if (ok) { var again = document.querySelectorAll('button.tip[data-tip="' + ok + '"]')[oi]; if (again) tipToggle(again); }
  startSlider();
  eduWire();
  Array.prototype.forEach.call(el.querySelectorAll('.bar i[data-w]'), function (i) {
    var w = parseFloat(i.getAttribute('data-w'));
    i.style.width = Math.max(0, Math.min(100, isNaN(w) ? 0 : w)) + '%';
  });
}

function px(x) { var a = Math.abs(x); return a >= 100 ? x.toFixed(2) : a >= 1 ? x.toFixed(4) : x.toFixed(6); }

async function api(path, opt) {
  opt = opt || {};
  var o = { method: opt.method || 'GET', credentials: 'same-origin', headers: {} };
  if (opt.body !== undefined) {
    o.method = opt.method || 'POST';
    o.headers['content-type'] = 'application/json';
    o.body = JSON.stringify(opt.body);
  }
  var r = await fetch(path, o);
  var j = {};
  try { j = await r.json(); } catch (_) { /* no body */ }
  if (r.status === 401 && S.me && path !== '/api/login') { S.me = null; render(); }
  if (r.status === 403 && j.ack_needed && S.me) {            // the server wants the disclaimer accepted again
    S.me.ack = { needed: true, seconds_left: 0 };
    showGate();
    var quiet = new Error(j.error || 'ack'); quiet.silent = true; throw quiet;
  }
  if (!r.ok) { throw new Error(j.error || tx('err.generic', { status: r.status })); }
  return j;
}

function say(text, ok) {
  var m = $('#msg');
  if (m) { m.className = ok ? 'ok' : 'err'; m.textContent = text || ''; }
}

/* ---------------------------------------------------------------- disclaimer gate */
function gateHtml() {
  return '<div class="gate" id="gate" role="dialog" aria-modal="true" aria-labelledby="gate-t"><div class="box">' +
    '<h2 id="gate-t">' + th('ack.title') + '</h2><p>' + th('ack.text') + '</p><p class="note">' + th('auth.adult') + '</p>' +
    '<div class="btns"><button class="btn" id="gate-btn" data-act="ack">' + th('ack.button') + '</button></div>' +
    '<div id="gmsg" class="err" role="alert"></div></div></div>';
}
function showGate() {
  if ($('#gate')) return;
  $('#app').insertAdjacentHTML('beforeend', gateHtml());
  var b = $('#gate-btn'); if (b) b.focus();
}
function hideGate() { var g = $('#gate'); if (g) g.remove(); }
function armAck() {
  S.ackUntil = (S.me && S.me.ack && !S.me.ack.needed) ? Date.now() + S.me.ack.seconds_left * 1000 : 0;
}
function checkAck() {
  if (!S.me || !S.me.ack || S.me.ack.needed) return;
  if (Date.now() >= S.ackUntil) { S.me.ack.needed = true; showGate(); }
}
async function accept() {
  try {
    S.me.ack = await api('/api/ack', { body: {} });
    armAck(); hideGate();
    await loadLatest();
    if (S.tab !== 'now') renderMain();
    afterReady();
  } catch (e) { var g = $('#gmsg'); if (g) g.textContent = e.message; }
}

/* ---------------------------------------------------------------- ads */
function adHtml(sec) {
  return '<div class="gate" id="adbox" role="dialog" aria-modal="true"><div class="box"><h2>' + th('ad.title') + '</h2>' +
    '<p id="adtext">' + th('ad.placeholder', { s: sec }) + '</p></div></div>';
}
function wait(ms) { return new Promise(function (res) { setTimeout(res, ms); }); }

/* An ad network plugs in here: the phone app (store version) defines window.TradeAlertNative.showRewardedAd(),
   which shows a real ad and resolves true when it was watched to the end. Without it, a placeholder countdown runs. */
function hasNativeAd() { var nat = window.TradeAlertNative; return !!(nat && typeof nat.showRewardedAd === 'function'); }

/* For a real ad the app is given user_id and custom_data: it passes them to AdMob as the server-side-verification options,
   and Google sends them back to /api/ad/ssv. The result opens only after that call came. */
async function runAd(seconds, start) {
  if (hasNativeAd()) {
    var ok = await window.TradeAlertNative.showRewardedAd({ user_id: start.user_id, custom_data: start.custom_data });
    if (!ok) throw new Error(tx('ad.not_finished'));
    return;
  }
  $('#app').insertAdjacentHTML('beforeend', adHtml(seconds));
  var end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    var left = Math.ceil((end - Date.now()) / 1000);
    var el = $('#adtext'); if (el) el.textContent = tx('ad.placeholder', { s: left });
    await wait(250);
  }
  await wait(300);
}

async function watchAd(sym, tf, closeT) {
  if (S.adBusy) return;
  S.adBusy = true;
  try {
    var s = await api('/api/ad/start', { body: { symbol: sym, tf: tf, close_t: Number(closeT), native: hasNativeAd() } });
    try { await runAd(s.seconds, s); }
    finally { var b = $('#adbox'); if (b) b.remove(); }
    for (var tries = 0; ; tries++) {          // Google's confirmation can come a moment after the ad closes
      try { await api('/api/ad/complete', { body: { token: s.token } }); break; }
      catch (e) { if (!s.native || tries >= 8 || e.silent) throw e; await wait(1000); }
    }
    await loadLatest();
    await reloadPage();
    if (S.tab !== 'now' || S.page) renderMain();
  } catch (e) { if (!e.silent) say(e.message); }
  finally { S.adBusy = false; }
}

/* ---------------------------------------------------------------- pieces */
function past(p) {
  if (!p || !p.n) return '<div class="blk"><h3>' + th('past.title', { n: 0 }) + '</h3><div class="note">' + th('past.none') + '</div></div>';
  var parts = ['up', 'down', 'sideways'].map(function (k) { return th('dir.' + k) + ' ' + (p[k] == null ? '-' : p[k].toFixed(0) + '%'); }).join(' · ');
  return '<div class="blk"><h3>' + th('past.title', { n: p.n }) + (p.few ? '<span class="badge">' + th('past.few') + '</span>' : '') + '</h3><div class="pastline">' + parts + '</div>' +
    (p.few ? '<div class="note">' + th('past.short', { n: p.candles }) + '</div>' : '') + '</div>';
}
function lockedTitle(a) { return a.count ? tx('sig.count', { n: a.count }) : tx('locked.title'); }
function watchBtn(a, cls) {
  return '<button class="btn' + (cls || '') + '" data-act="watch" data-sym="' + esc(a.symbol) + '" data-tf="' + esc(a.tf) + '" data-ct="' + esc(a.close_t) + '">' +
    th('locked.button') + '</button>';
}
function card(sym, tf, a, st) {
  var h = '<div class="card"><h2><span>' + esc(tf) + '</span><span class="sub">' + esc(symLabel(sym)) + '</span></h2>';
  if (!a) {
    var m = st && st.state === 'loading' ? th('card.loading_history', { msg: st.msg }) :
      st && st.state === 'error' ? '<span class="err">' + esc(st.msg) + '</span>' : th('card.waiting');
    return h + '<div class="meta">' + m + '</div></div>';
  }
  if (a.status === 'locked') {
    return h + '<div class="meta">' + th('card.meta', { closed: a.close_label, next: a.next_close_label }) + '</div>' +
      '<div class="locked"><div class="n">' + esc(lockedTitle(a)) + '</div><div class="note">' + th('locked.text') + '</div>' +
      '<div class="btns">' + watchBtn(a) + '</div></div></div>';
  }
  h += '<div class="meta">' + (a.price != null ? th('card.meta_price', { closed: a.close_label, price: a.price, next: a.next_close_label })
    : th('card.meta', { closed: a.close_label, next: a.next_close_label })) + '</div>';
  if (a.status === 'no_pattern') h += '<div class="note">' + th('card.no_pattern') + '</div>';
  else if (a.status === 'started' || a.status === 'error') h += '<div class="' + (a.status === 'error' ? 'err' : 'note') + '">' + esc(a.message) + '</div>';
  var pats = a.patterns || [];
  if (pats.length) {
    S.seen[a.symbol + '|' + a.tf + '|' + a.close_t] = a;
    h += '<div class="n count">' + th('sig.count', { n: pats.length }) + '</div>';
  }
  pats.forEach(function (p, k) {
    h += '<button class="pat sigrow" data-act="sig" data-k="' + k + '" data-sym="' + esc(a.symbol) + '" data-tf="' + esc(a.tf) + '" data-ct="' + esc(a.close_t) + '">' +
      '<span class="n">' + esc(p.name) + '</span><span class="fam">' + esc(p.family) + '</span>' +
      (p.detail ? '<span class="det">' + esc(p.detail) + '</span>' : '') + '</button>';
  });
  return h + '</div>';
}

/* One signal on its own page, and the list of signals of one close (where an alert tap goes). */
function backBtn() { return '<div class="btns top"><button class="btn alt" data-act="back">' + th('common.back') + '</button></div>'; }
function detailView(a, k) {
  var p = (a.patterns || [])[k];
  if (!p) return backBtn();
  return backBtn() + chartBtn(a) + '<div class="card"><h2><span>' + esc(p.name) + '</span><span class="sub">' + esc(a.tf) + ' · ' + esc(symLabel(a.symbol)) + '</span></h2>' +
    '<div class="meta">' + (a.price != null ? th('card.meta_price', { closed: a.close_label, price: a.price, next: a.next_close_label })
      : th('card.meta', { closed: a.close_label, next: a.next_close_label })) + '</div>' +
    '<div><span class="fam">' + esc(p.family) + '</span></div>' +
    (p.detail ? '<div class="det">' + esc(p.detail) + '</div>' : '') + (p.writeup ? '<p class="wu">' + esc(p.writeup) + '</p><p class="note wuf">' + th('writeup.footer') + '</p>' : '') +
    '<div class="cols">' + past(p.past) + '</div></div>';
}
function chartBtn(a) {
  if (!S.me.plan || !S.me.plan.chart || S.me.tfs.indexOf(a.tf) < 0) return '';
  return '<div class="btns"><button class="btn alt" data-act="chart-open" data-sym="' + esc(a.symbol) + '" data-tf="' + esc(a.tf) + '" data-ct="' + esc(a.close_t) + '">' + th('chart.open') + '</button></div>';
}
function pageView() {
  var g = S.page;
  if (g.idx != null) return detailView(g.a, g.idx);
  return backBtn() + chartBtn(g.a) + card(g.a.symbol, g.a.tf, g.a, null);
}
function guideOn() { return !!(S.me && S.me.guide && !S.guideOff); }
function drawNow() { if (guideOn()) { setMain(guideView()); return; } setMain(S.page ? pageView() : tabHead('now') + nowView()); }
async function openClose(sym, tf, ct) {
  if (!S.me || (S.me.ack && S.me.ack.needed) || S.me.pairs.indexOf(sym) < 0) return;
  try {
    var a = await api('/api/analysis?symbol=' + encodeURIComponent(sym) + '&tf=' + encodeURIComponent(tf) + '&close_t=' + encodeURIComponent(ct));
    if (S.me.plan && S.me.plan.chart && S.me.tfs.indexOf(tf) >= 0) {        // an alert tap: the chart, with that signal marked and its text under it
      S.pair = sym; S.tab = 'chart'; S.page = null; S.chart = S.chart || { type: 'candles' };
      S.chart.tf = tf; S.chart.focus = { sym: sym, tf: tf, ct: ct };
      render(); return;
    }
    S.pair = sym; S.tab = 'now'; S.page = { a: a, idx: null, from: 'link' };
    render();
  } catch (_) { /* not available: stay where we are */ }
}
async function reloadPage() {
  var g = S.page;
  if (!g) return;
  try {
    var a = await api('/api/analysis?symbol=' + encodeURIComponent(g.a.symbol) + '&tf=' + encodeURIComponent(g.a.tf) + '&close_t=' + encodeURIComponent(g.a.close_t));
    g.a = a;
    if (g.idx != null && !(a.patterns || [])[g.idx]) g.idx = null;
  } catch (_) { /* keep what is shown */ }
}
function parseLink(href) {
  try {
    var q = new URL(href, location.origin);
    if (q.origin !== location.origin) return null;
    var s = q.searchParams.get('s'), tf = q.searchParams.get('tf'), c = q.searchParams.get('c'), tab = q.searchParams.get('tab');
    if (!s && !tf && !c && (tab === 'live' || tab === 'whales' || tab === 'news' || tab === 'calendar' || tab === 'rules' || tab === 'strategy' || tab === 'chart' || tab === 'market' || tab === 'backtest' || tab === 'mock')) return { tab: tab };
    if (!s || !tf || !/^\d{1,16}$/.test(c || '')) return null;
    return { sym: s, tf: tf, ct: c };
  } catch (_) { return null; }
}
function afterReady() {
  var o = S.open;
  if (!o || !S.me || (S.me.ack && S.me.ack.needed)) return;
  S.open = null;
  if (o.tab) { if (S.me.plan && (o.tab === 'whales' ? S.me.plan.whales : o.tab === 'news' ? S.me.plan.news : o.tab === 'calendar' ? S.me.plan.calendar : o.tab === 'rules' ? S.me.plan.custom_rules > 0 : o.tab === 'strategy' ? true : o.tab === 'chart' ? !!S.me.plan.chart : o.tab === 'market' ? !!S.me.plan.market : o.tab === 'backtest' ? !!S.me.plan.backtest : o.tab === 'mock' ? S.me.plan.mock > 0 : S.me.plan.live_alerts > 0)) { S.tab = o.tab; S.page = null; render(); } return; }
  openClose(o.sym, o.tf, o.ct);
}

/* ---------------------------------------------------------------- install + push helpers */
function isIOS() { return /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1); }
function standalone() { return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true; }
function b64uToBytes(s) {
  var p = (s + '='.repeat((4 - s.length % 4) % 4)).replace(/-/g, '+').replace(/_/g, '/');
  var raw = atob(p), out = new Uint8Array(raw.length);
  for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}
function pushSupported() { return 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window; }

async function refreshPushLocal() {
  S.pushLocal = { supported: pushSupported(), permission: pushSupported() ? Notification.permission : 'denied', subscribed: false };
  if (!S.pushLocal.supported) return;
  try {
    var reg = await navigator.serviceWorker.ready;
    var sub = await reg.pushManager.getSubscription();
    S.pushLocal.subscribed = !!sub;
    if (sub && S.me && Notification.permission === 'granted') {      // keep the server's copy in step
      api('/api/push/subscribe', { body: sub.toJSON() }).catch(function () {});
    }
  } catch (_) { /* no service worker yet */ }
}

async function enablePush() {
  if (!pushSupported()) { return say(isIOS() && !standalone() ? tx('alerts.ios_help') : tx('alerts.no_push')); }
  if (!S.me.config.push_ready) { return say(tx('alerts.not_ready')); }
  var perm = await Notification.requestPermission();
  if (perm !== 'granted') { return say(tx('alerts.blocked')); }
  var reg = await navigator.serviceWorker.ready;
  var sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64uToBytes(S.me.config.vapid_public) });
  }
  await api('/api/push/subscribe', { body: sub.toJSON() });
  await loadMe();
  say(tx('alerts.now_on'), true);
}

async function disablePush() {
  var reg = await navigator.serviceWorker.ready;
  var sub = await reg.pushManager.getSubscription();
  if (sub) {
    var ep = sub.endpoint;
    await sub.unsubscribe();
    await api('/api/push/unsubscribe', { body: { endpoint: ep } });
  }
  await loadMe();
  say(tx('alerts.now_off'), true);
}

/* ---------------------------------------------------------------- views */
function authView() {
  var login = S.authMode === 'login';
  return '<div class="auth"><img class="logo" src="/icons/icon-192.png" alt="">' +
    '<h1>' + esc(window.APP_NAME || 'Trade Alert') + '</h1><div class="sub">' + th('app.tagline') + '</div>' +
    '<div class="card"><div class="tabs"><button class="chip' + (login ? ' on' : '') + '" data-act="mode" data-mode="login">' + th('auth.login') + '</button>' +
    '<button class="chip' + (!login ? ' on' : '') + '" data-act="mode" data-mode="signup">' + th('auth.signup') + '</button></div>' +
    '<form data-form="' + (login ? 'login' : 'signup') + '">' +
    '<label class="sub" for="email">' + th('auth.email') + '</label><input id="email" type="email" autocomplete="email" required>' +
    '<label class="sub" for="pw">' + th(login ? 'auth.password' : 'auth.password_new') + '</label>' +
    '<input id="pw" type="password" autocomplete="' + (login ? 'current-password' : 'new-password') + '" required minlength="' + (login ? 1 : 8) + '">' +
    (login ? '' : '<label class="sub" for="ref">' + th('auth.ref') + '</label><input id="ref" type="text" autocomplete="off" autocapitalize="characters" maxlength="20" placeholder="TA-XXXXXX" value="' + esc(S.ref || '') + '"><p class="note">' + th('auth.ref_note') + '</p>') +
    (login ? '' : '<label class="line"><input id="accept" type="checkbox"><span>' + th('auth.accept') + ' <a href="/terms" target="_blank" rel="noopener">' + th('auth.read_notice') + '</a></span></label><p class="note">' + th('auth.adult') + '</p>') +
    '<div id="msg" class="err" role="alert"></div>' +
    '<div class="btns"><button class="btn" type="submit">' + th(login ? 'auth.login' : 'auth.create') + '</button></div></form></div>' +
    '<div class="notice">' + th('notice.short') + ' <a href="/terms">' + th('notice.link') + '</a></div></div>';
}

function shell() {
  var m = S.me, items = [['now', 'nav.now'], ['history', 'nav.history']];
  if (m.plan && m.plan.chart) items.push(['chart', 'nav.chart']);
  if (m.plan && m.plan.market) items.push(['market', 'nav.market']);
  if (m.plan && m.plan.backtest) items.push(['backtest', 'nav.backtest']);
  if (m.plan && m.plan.mock > 0) items.push(['mock', 'nav.mock']);
  if (m.plan && m.plan.news) items.push(['news', 'nav.news']);
  if (m.plan && m.plan.calendar) items.push(['calendar', 'nav.calendar']);
  if (m.plan && m.plan.custom_rules > 0) items.push(['rules', 'nav.rules']);
  items.push(['strategy', 'nav.strategy']);
  if (m.plan && m.plan.live_alerts > 0) items.push(['live', 'nav.live']);
  if (m.plan && m.plan.futures && hasFutures()) items.push(['futures', 'nav.futures']);      // futures numbers exist only for futures pairs
  if (m.plan && m.plan.whales && hasFutures()) items.push(['whales', 'nav.whales']);
  if (m.plan && m.plan.requests) items.push(['request', 'nav.request']);
  items.push(['alerts', 'nav.alerts'], ['settings', 'nav.settings']);
  if (m.admin) items.push(['admin', 'nav.admin']);
  if (viewNow() === 'simple') items = items.filter(function (it) { return SIMPLE_TABS.indexOf(it[0]) >= 0; });
  var GROUPS = [['nav.g.watch', ['now', 'history', 'chart', 'live']], ['nav.g.test', ['backtest', 'mock', 'rules', 'strategy']],
    ['nav.g.info', ['market', 'futures', 'whales', 'news', 'calendar']], ['nav.g.me', ['alerts', 'request', 'settings', 'admin']]];
  var byKey = {}, curLabel = '';
  items.forEach(function (it) { byKey[it[0]] = it[1]; if (S.tab === it[0]) curLabel = th(it[1]); });
  var nav = '<details class="menu"><summary><span>' + th('nav.menu') + ' \u00B7 <b>' + curLabel + '</b></span></summary><div class="menubody">' +
    GROUPS.map(function (g) {
      var here = g[1].filter(function (k) { return byKey[k]; });
      if (!here.length) return '';
      return '<div class="mgrp"><div class="mhead">' + th(g[0]) + '</div>' + here.map(function (k) {
        return '<button class="' + (S.tab === k ? 'on' : '') + '" data-act="tab" data-tab="' + k + '">' + th(byKey[k]) + '</button>';
      }).join('') + '</div>';
    }).join('') + (viewNow() === 'simple' ? '<div class="mgrp"><button class="btn alt" data-act="view-full">' + th('guide.show_all') + '</button></div>' : '') + '</div></details>';
  var pairs = (m.pairs.length > 1) ? m.pairs.map(function (p) {
    return '<button class="chip' + (S.pair === p ? ' on' : '') + '" data-act="pair" data-pair="' + esc(p) + '">' + esc(symLabel(p)) + '</button>';
  }).join('') : '';
  return '<header><div><h1>' + esc(m.config.app_name) + '</h1><div class="sub" id="now"></div></div>' +
    '<button class="chip" data-act="logout">' + th('nav.logout') + '</button></header><nav>' + nav + pairs + '</nav>' +
    '<div id="notices">' + noticesHtml() + '</div><main id="main"></main><div class="notice">' + th('notice.short') + ' <a href="/terms">' + th('notice.link') + '</a></div>';
}

/* What Max has, as pictures and key words. Shown to people who do not have Max. It slides by itself and can be swiped. */
var MAX_SLIDES = [
  ['\u23F1', 'max.s1.t', 'max.s1.a', 'max.s1.b', 'max.s1.c'],
  ['\uD83D\uDCC8', 'max.s2.t', 'max.s2.a', 'max.s2.b', 'max.s2.c'],
  ['\uD83D\uDD14', 'max.s3.t', 'max.s3.a', 'max.s3.b', 'max.s3.c'],
  ['\uD83D\uDCCA', 'max.s4.t', 'max.s4.a', 'max.s4.b', 'max.s4.c'],
  ['\uD83D\uDC0B', 'max.s5.t', 'max.s5.a', 'max.s5.b', 'max.s5.c'],
  ['\uD83D\uDCA1', 'max.s6.t', 'max.s6.a', 'max.s6.b', 'max.s6.c'],
  ['\uD83D\uDEAB', 'max.s7.t', 'max.s7.a', 'max.s7.b', 'max.s7.c']
];
function maxSlider() {
  if (!S.me || !S.me.plan || S.me.plan.name === 'max') return '';
  return '<div class="maxhead">' + th('max.title') + '</div><div class="slider" id="slider">' + MAX_SLIDES.map(function (s) {
    return '<div class="slide"><div class="pic" aria-hidden="true">' + s[0] + '</div><div class="st">' + th(s[1]) + '</div>' +
      '<div class="kw"><span>' + th(s[2]) + '</span><span>' + th(s[3]) + '</span><span>' + th(s[4]) + '</span></div></div>';
  }).join('') + '</div>';
}
function startSlider() {
  if (S.sliderT) { clearInterval(S.sliderT); S.sliderT = null; }
  var el = $('#slider');
  if (!el) return;
  var hold = 0;
  ['touchstart', 'pointerdown', 'wheel'].forEach(function (ev) { el.addEventListener(ev, function () { hold = Date.now() + 10000; }, { passive: true }); });
  S.sliderT = setInterval(function () {
    var box = $('#slider');
    if (!box) { clearInterval(S.sliderT); S.sliderT = null; return; }
    if (Date.now() < hold || document.hidden) return;
    var kids = box.children, w = kids.length ? kids[0].offsetWidth + 10 : 0;
    box.scrollTo({ left: box.scrollLeft + w >= box.scrollWidth - 4 ? 0 : box.scrollLeft + w, behavior: 'smooth' });
  }, 3500);
}
var EDU_LABEL = { candle: 'edu.candle', pattern: 'edu.pattern', indicator: 'edu.indicator', extra: 'edu.news' };
function eduBody(it) {
  return '<div class="etxt"><h3>' + th(EDU_LABEL[it.kind] || 'edu.news') + '</h3><div class="eduname">' + esc(it.name) + '</div><p class="note">' + esc(it.text) + '</p></div>';
}
function eduImg(it, small) {
  return it.img ? '<div class="eimg' + (small ? ' sm' : '') + '">' + it.img + '</div>' : '';      // the drawing is made by our own server code
}
function eduSlide(it) {
  return '<div class="eslide' + (it.img ? ' withimg' : '') + '">' + eduImg(it, false) + eduBody(it) + '</div>';
}
function eduRow(it) {
  return '<div class="eduq' + (it.img ? ' withimg' : '') + '">' + eduImg(it, true) + eduBody(it) + '</div>';
}
function eduBlock() {
  var e = S.edu;
  if (!e || !e.slides || !e.slides.length) return '';
  var slides = e.slides.filter(function (x) { return x.name; }).map(eduSlide);
  slides.push('<div class="eslide"><div class="etxt"><h3>' + th('edu.past') + '</h3><p class="note">' + th('edu.past_note') + '</p><div class="btns"><button class="btn alt" data-act="edu-past">' + th('edu.past') + '</button></div></div></div>');
  var dots = slides.map(function (_, i) {
    return '<button type="button" class="edot" data-act="edu-go" data-i="' + i + '" aria-label="' + th('edu.go', { n: i + 1 }) + '"></button>';
  }).join('');
  return '<div class="edubox"><div class="tabhead"><span>' + th('edu.title') + ' · ' + th('edu.week', { n: e.week }) + '</span>' + tip('edu') + '</div>' +
    '<div class="card"><div class="eslider" id="eduslider">' + slides.join('') + '</div><div class="edots">' + dots + '</div></div>' +
    '<p class="note">' + th('edu.disclaimer') + '</p></div>';
}
function eduPastView() {
  var list = S.eduPast || [];
  var h = '<div class="btns top"><button class="btn alt" data-act="edu-back">' + th('edu.back') + '</button></div><h2>' + th('edu.past') + '</h2>';
  if (!list.length) return h + '<div class="card"><p class="note">' + th('edu.empty') + '</p></div>';
  return h + list.map(function (w) {
    return '<div class="card"><h3>' + th('edu.week', { n: w.week }) + ' · ' + esc(w.starts) + '</h3>' + w.slides.map(eduRow).join('') + '</div>';
  }).join('') + '<p class="note">' + th('edu.disclaimer') + '</p>';
}
async function loadEdu() {
  if (S.edu && Date.now() - S.eduAt < 3600000) return;
  try { S.edu = await api('/api/edu'); S.eduAt = Date.now(); } catch (_) { /* the tips are only extra: the alerts do not wait for them */ }
}
function eduWire() {
  var el = $('#eduslider');
  if (!el) return;
  var dots = el.parentNode.querySelectorAll('.edot');
  function mark() { Array.prototype.forEach.call(dots, function (d, i) { d.className = 'edot' + (i === (S.eduIdx || 0) ? ' on' : ''); }); }
  el.scrollLeft = (S.eduIdx || 0) * el.clientWidth;          // the page redraws every 15 seconds: stay on the slide the person was reading
  mark();
  el.addEventListener('scroll', function () {
    var i = el.clientWidth ? Math.round(el.scrollLeft / el.clientWidth) : 0;
    if (i !== S.eduIdx) { S.eduIdx = i; mark(); }
  }, { passive: true });
}
function nowView() {
  var d = S.latest, h = '';
  if (!d) return '<p class="note">' + th('common.loading') + '</p>';
  if (S.eduView === 'past') return eduPastView();
  h += eduBlock();
  if (S.me.plan && S.me.plan.alerts && S.me.plan.alerts.count === 0) h += '<div class="card"><p class="note">' + th('now.no_alerts', { n: S.me.plan.alerts.slots }) + '</p><div class="btns"><button class="btn" data-act="tab" data-tab="settings">' + th('now.no_alerts_go') + '</button></div></div>';
  h += maxSlider();
  h += '<div class="grid">' + d.timeframes.map(function (tf) {
    return card(S.pair, tf, (d.items[S.pair] || {})[tf], (d.status[S.pair] || {})[tf]);
  }).join('') + '</div>';
  return h;
}

async function historyView() {
  var H = await api('/api/history?symbol=' + encodeURIComponent(S.pair));
  if (!H.length) return '<div class="card"><p class="note">' + th('hist.empty') + '</p></div>';
  var rows = H.map(function (a) {
    if (a.status === 'locked') {
      return '<tr><td>' + esc(a.close_label) + '</td><td>' + esc(a.tf) + '</td><td colspan="2"><span class="n">' + esc(lockedTitle(a)) + '</span> ' + watchBtn(a, ' alt') + '</td></tr>';
    }
    if (!a.patterns || !a.patterns.length) {
      return '<tr><td>' + esc(a.close_label) + '</td><td>' + esc(a.tf) + '</td><td class="note" colspan="2">' +
        (a.status === 'no_pattern' ? th('hist.no_pattern') : esc(a.message || a.status)) + '</td></tr>';
    }
    return a.patterns.map(function (p) {
      var pa = p.past && p.past.n ? [p.past.up, p.past.down, p.past.sideways].map(function (x) { return x.toFixed(0); }).join(' / ') + ' (n=' + p.past.n + ')' : '-';
      return '<tr><td>' + esc(a.close_label) + '</td><td>' + esc(a.tf) + '</td><td>' + esc(p.name) + '</td><td>' + pa + '</td></tr>';
    }).join('');
  }).join('');
  return '<div class="card tablewrap"><table><tr><th>' + th('hist.closed') + '</th><th>' + th('hist.tf') + '</th><th>' + th('hist.pattern') + '</th><th>' +
    th('hist.past') + '</th></tr>' + rows + '</table></div>';
}

function alertsView() {
  var m = S.me, c = m.config, pl = S.pushLocal || { supported: false, permission: 'default', subscribed: false };
  var h = '';
  if (!standalone()) {
    if (isIOS()) {
      h += '<div class="banner">' + th('install.ios') + '</div>';
    } else if (S.installEvt) {
      h += '<div class="banner">' + th('install.prompt') + ' <div class="btns"><button class="btn" data-act="install">' + th('install.button') + '</button></div></div>';
    } else {
      h += '<div class="banner">' + th('install.tip') + '</div>';
    }
  }
  h += '<div class="card"><h2>' + th('alerts.phone.title') + '</h2>';
  if (!c.push_ready) {
    h += '<p class="note">' + th('alerts.phone.off_server') + '</p>';
  } else {
    var state = pl.subscribed && pl.permission === 'granted' ? tx('alerts.phone.on') : pl.permission === 'denied' ? tx('alerts.phone.blocked') : tx('alerts.phone.off');
    h += '<label class="line"><input type="checkbox" data-act="pref" data-key="push_on"' + (m.push_on ? ' checked' : '') + '><span>' + th('alerts.phone.send') + '</span></label>' +
      '<p class="note">' + th('alerts.phone.state', { state: state, n: m.devices }) + '</p><div class="btns">' +
      (pl.subscribed && pl.permission === 'granted' ? '<button class="btn alt" data-act="push-off">' + th('alerts.phone.turn_off') + '</button>' :
        '<button class="btn" data-act="push-on">' + th('alerts.phone.turn_on') + '</button>') + '</div>';
  }
  h += '</div><div class="card"><h2>' + th('alerts.tg.title') + '</h2>';
  if (!c.telegram_ready) {
    h += '<p class="note">' + th('alerts.tg.off_server') + '</p>';
  } else {
    h += '<label class="line"><input type="checkbox" data-act="pref" data-key="tg_on"' + (m.tg_on ? ' checked' : '') + '><span>' + th('alerts.tg.send') + '</span></label>' +
      '<p class="note">' + th(m.tg_linked ? 'alerts.tg.linked' : 'alerts.tg.not_linked') + '</p><div class="btns">' +
      (m.tg_linked ? '<button class="btn alt" data-act="tg-unlink">' + th('alerts.tg.unlink') + '</button>' : '<button class="btn" data-act="tg-link">' + th('alerts.tg.link') + '</button>') + '</div>';
  }
  h += '</div>' + emailBox() + '<div class="card"><h2>' + th('alerts.test.title') + '</h2><p class="note">' + th('alerts.test.text') + '</p>' +
    '<div class="btns"><button class="btn alt" data-act="test">' + th('alerts.test.button') + '</button></div></div><div id="msg" role="status"></div>';
  return h;
}

/* A number typed by a person: spaces dropped; "70,000" is 70000, "0,5" is 0.5, "1.234,5" is 1234.5, "1,234.5" is 1234.5. */
function numText(t) {
  t = String(t == null ? '' : t).replace(/[\s']/g, '');
  var lc = t.lastIndexOf(','), ld = t.lastIndexOf('.');
  if (lc >= 0 && ld >= 0) {
    return lc > ld ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '');
  }
  if (lc >= 0) return /^\d{1,3}(,\d{3})+$/.test(t) ? t.replace(/,/g, '') : t.replace(',', '.');
  return t;
}
var TERMS_KEYS = ['terms.c1', 'terms.c2', 'terms.c3', 'terms.c4', 'terms.c5', 'terms.c6', 'terms.c7', 'terms.c8', 'terms.c9', 'terms.c10', 'terms.c11'];
var IMG_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
function requestView() {
  var law = S.me.config.terms_law ? '<li>' + esc(S.me.config.terms_law) + '</li>' : '';
  var clauses = TERMS_KEYS.map(function (k) { return '<li>' + th(k) + '</li>'; }).join('') + law;
  return '<div class="card"><h2>' + th('req.title') + '</h2><p class="note">' + th('req.help') + '</p>' +
    '<form data-form="request"><label class="sub" for="rq-text">' + th('req.text') + '</label><textarea id="rq-text" rows="6" maxlength="2000" required></textarea>' +
    '<label class="sub" for="rq-img">' + th('req.image') + '</label><input id="rq-img" type="file" accept="image/png,image/jpeg,image/webp,image/gif">' +
    '<h3>' + th('req.terms_title') + '</h3><ol class="terms">' + clauses + '</ol>' +
    '<label class="line"><input id="rq-ok" type="checkbox"><span>' + th('req.accept') + '</span></label>' +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('req.send') + '</button></div></form></div>';
}
function readPicture(file) {
  return new Promise(function (resolve, reject) {
    if (!file) return resolve('');
    if (IMG_TYPES.indexOf(file.type) < 0) return reject(new Error(tx('req.bad_type')));
    if (file.size > 3 * 1024 * 1024) return reject(new Error(tx('req.too_big')));
    var r = new FileReader();
    r.onload = function () { var s = String(r.result || ''); resolve(s.slice(s.indexOf(',') + 1)); };
    r.onerror = function () { reject(new Error(tx('req.read_failed'))); };
    r.readAsDataURL(file);
  });
}
var LIVE_OPS = ['cross_up', 'cross_down', 'move_up', 'move_down', 'enter_range', 'exit_range'];
var LIVE_ROW = { cross_up: 'live.row.cross_up', cross_down: 'live.row.cross_down', move_up: 'live.row.move_up', move_down: 'live.row.move_down', enter_range: 'live.row.enter_range', exit_range: 'live.row.exit_range' };
var LIVE_OPNAME = { cross_up: 'live.op.cross_up', cross_down: 'live.op.cross_down', move_up: 'live.op.move_up', move_down: 'live.op.move_down', enter_range: 'live.op.enter_range', exit_range: 'live.op.exit_range' };
var LIVE_WIN = { 5: 'window.5', 15: 'window.15', 60: 'window.60', 240: 'window.240', 1440: 'window.1440' };
var METRIC_NAME = { price: 'metric.price', open_interest: 'metric.open_interest', funding_rate: 'metric.funding_rate',
  long_short_ratio: 'metric.long_short_ratio', top_trader_ratio: 'metric.top_trader_ratio', taker_ratio: 'metric.taker_ratio',
  cvd_1h: 'metric.cvd_1h', liq_long: 'metric.liq_long', liq_short: 'metric.liq_short' };
/* A market number as short text: money as 1.20M / 3.40B, funding with %, ratios with 2 decimals, price as before. */
function mval(m, x) {
  if (x == null) return tx('fut.na');
  if (m === 'funding_rate') return x.toFixed(4) + '%';
  if (m === 'long_short_ratio' || m === 'top_trader_ratio' || m === 'taker_ratio') return x.toFixed(2);
  if (m === 'price') return px(x);
  var a = Math.abs(x);
  return a >= 1e9 ? (x / 1e9).toFixed(2) + 'B' : a >= 1e6 ? (x / 1e6).toFixed(2) + 'M' : a >= 1e3 ? (x / 1e3).toFixed(1) + 'K' : x.toFixed(2);
}
function metricName(m) { return tx(METRIC_NAME[m] || 'metric.price'); }
var EXP_NAME = { 3600: 'extras.exp.1h', 14400: 'extras.exp.4h', 86400: 'extras.exp.1d', 604800: 'extras.exp.7d', 2592000: 'extras.exp.30d' };
/* The three extras of a Live or Market alert (own note, end time, silent), shown only when the plan has them. */
function extrasForm(p, L) {
  if (!S.me.plan.alert_extras) return '';
  return '<label class="sub" for="' + p + '-note">' + th('extras.note') + ' <span class="note">(' + th('extras.note_max', { n: L.note_max }) + ')</span></label>' +
    '<input id="' + p + '-note" type="text" maxlength="' + L.note_max + '" autocomplete="off">' +
    '<label class="sub" for="' + p + '-exp">' + th('extras.expiry') + '</label><select id="' + p + '-exp"><option value="0">' + th('extras.exp.none') + '</option>' +
    L.expiries.map(function (e) { return '<option value="' + e + '">' + th(EXP_NAME[e]) + '</option>'; }).join('') + '</select>' +
    '<label class="line"><input type="checkbox" id="' + p + '-silent"> ' + th('extras.silent') + '</label>';
}
function extrasBody(p, body) {
  if (!$('#' + p + '-note')) return body;
  body.note = $('#' + p + '-note').value;
  body.expire_s = Number($('#' + p + '-exp').value);
  body.silent = $('#' + p + '-silent').checked;
  return body;
}
function extrasLines(a) {
  var out = '';
  if (a.note) out += '<div class="det">' + th('extras.note_is', { note: a.note }) + '</div>';
  if (a.active && a.expires) out += '<div class="note">' + th('extras.ends', { time: new Date(a.expires * 1000).toLocaleString() }) + '</div>';
  if (a.silent) out += '<div class="note">' + th('extras.silent_on') + '</div>';
  return out;
}
function liveOps(moves, range) {
  return LIVE_OPS.filter(function (o) { return o.indexOf('move') === 0 ? moves : o.indexOf('range') > 0 ? range : true; })
    .map(function (o) { return '<option value="' + o + '">' + th(LIVE_OPNAME[o]) + '</option>'; }).join('');
}
function liveRow(a) {
  var what = a.op.indexOf('cross') === 0 ? { level: mval(a.metric, a.level) } : a.op.indexOf('range') > 0 ? { level: mval(a.metric, a.level), level2: mval(a.metric, a.level2) } : { level: String(a.level), window: tx(LIVE_WIN[a.window_min] || 'window.60') };
  what.sym = a.symbol; what.metric = metricName(a.metric);
  var state = a.active ? tx('live.waiting') : a.expired ? tx('extras.expired') : tx('live.fired', { time: new Date(a.fired_at * 1000).toLocaleString(), value: mval(a.metric, a.fired_value) });
  return '<div class="pat"><div><span class="n">' + esc(tx(LIVE_ROW[a.op], what)) + '</span></div><div class="det">' + esc(state) + '</div>' + extrasLines(a) +
    '<div class="btns"><button class="btn alt" data-act="live-del" data-id="' + esc(a.id) + '">' + th('live.delete') + '</button></div></div>';
}
async function liveView() {
  var L = await api('/api/live');
  var pairs = L.symbols.map(function (s) { return '<option value="' + esc(s) + '">' + esc(symLabel(s)) + '</option>'; }).join('');
  var mets = Object.keys(METRIC_NAME).filter(function (k) { return L.metrics[k]; }).map(function (k) { return '<option value="' + esc(k) + '">' + th(METRIC_NAME[k] || 'metric.price') + '</option>'; }).join('');
  var ops = liveOps(true, !!(S.me.plan.live_range && L.range_metrics.indexOf('price') >= 0));
  S.liveMetrics = L.metrics; S.liveRange = S.me.plan.live_range ? L.range_metrics : [];
  var wins = L.windows.map(function (w) { return '<option value="' + w + '">' + th(LIVE_WIN[w]) + '</option>'; }).join('');
  var prices = Object.keys(L.prices).map(function (s) { return esc(tx('live.price_now', { sym: s, value: px(L.prices[s]) })); }).join(' · ');
  var active = L.alerts.filter(function (a) { return a.active; }).length;
  return '<div class="card"><h2>' + th('live.title') + '</h2><p class="note">' + th('live.help') + '</p>' +
    (prices ? '<p class="note">' + prices + '</p>' : '') +
    '<form data-form="live"><label class="sub" for="lv-sym">' + th('live.pair') + '</label><select id="lv-sym">' + pairs + '</select>' +
    '<label class="sub" for="lv-metric">' + th('live.metric') + '</label><select id="lv-metric" data-act="live-metric">' + mets + '</select>' +
    '<label class="sub" for="lv-op">' + th('live.type') + '</label><select id="lv-op" data-act="live-type">' + ops + '</select>' +
    '<div id="lv-cross"><label class="sub" for="lv-level" id="lv-level-l">' + th('live.level') + '</label><input id="lv-level" type="text" inputmode="decimal" autocomplete="off"></div>' +
    '<div id="lv-high" class="hide"><label class="sub" for="lv-level2">' + th('live.high') + '</label><input id="lv-level2" type="text" inputmode="decimal" autocomplete="off"></div>' +
    '<div id="lv-move" class="hide"><label class="sub" for="lv-pct">' + th('live.pct') + '</label><input id="lv-pct" type="text" inputmode="decimal" autocomplete="off">' +
    '<label class="sub" for="lv-win">' + th('live.window') + '</label><select id="lv-win">' + wins + '</select></div>' +
    extrasForm('lv', L) +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('live.add') + '</button></div></form>' +
    '<p class="note">' + th('live.count', { n: active, max: L.max }) + '</p></div>' +
    (L.alerts.length ? '<div class="card"><h2>' + th('live.yours') + '</h2>' + L.alerts.map(liveRow).join('') + '</div>' : '');
}

/* One bar for "this side vs that side" from a ratio long/short: share of the first side in %. */
function sideBar(label1, label2, ratio) {
  if (ratio == null || !(ratio > 0)) return '<div class="det">' + th('fut.na') + '</div>';
  var p = Math.round(ratio / (1 + ratio) * 100);
  return '<div class="det">' + esc(label1) + ' ' + p + '% · ' + esc(label2) + ' ' + (100 - p) + '%</div><meter min="0" max="100" value="' + p + '"></meter>';
}
function futRow(name, body) { return '<div class="pat"><div><span class="n">' + thl(name) + '</span></div>' + body + '</div>'; }
function futCard(sym, d) {
  var v = d.values || {};
  if (!d.ts) return '<div class="card"><h2>' + esc(sym) + '</h2><p class="note">' + th('fut.none') + '</p></div>';
  var fund = v.funding_rate == null ? th('fut.na') : esc(mval('funding_rate', v.funding_rate)) +
    (d.next_funding ? ' <span class="note">' + th('fut.next', { time: new Date(d.next_funding).toLocaleTimeString() }) + '</span>' : '');
  var cvd = v.cvd_1h == null ? th('fut.na') : (v.cvd_1h >= 0 ? '▲ ' : '▼ ') + esc(mval('cvd_1h', v.cvd_1h)) + ' <span class="note">' + th(v.cvd_1h >= 0 ? 'fut.up' : 'fut.down') + '</span>';
  var liq = d.liq ? '<div class="det">' + th('fut.liq_line', { l: mval('liq_long', d.liq.long), s: mval('liq_short', d.liq.short) }) + tip('liqd') + '</div>' : '';
  return '<div class="card"><h2>' + esc(sym) + '</h2>' +
    futRow('metric.open_interest', '<div>' + esc(mval('open_interest', v.open_interest)) + '</div>') +
    futRow('metric.funding_rate', '<div>' + fund + '</div>') +
    futRow('metric.long_short_ratio', sideBar(tx('fut.long'), tx('fut.short'), v.long_short_ratio)) +
    futRow('metric.top_trader_ratio', sideBar(tx('fut.long'), tx('fut.short'), v.top_trader_ratio)) +
    futRow('metric.taker_ratio', sideBar(tx('fut.buy'), tx('fut.sell'), v.taker_ratio)) +
    futRow('metric.cvd_1h', '<div>' + cvd + '</div>') + liq +
    '<p class="note">' + th('fut.updated', { time: new Date(d.ts * 1000).toLocaleTimeString() }) + '</p></div>';
}
async function futuresView() {
  var F = await api('/api/futures');
  var cards = Object.keys(F.pairs).map(function (s) { return futCard(s, F.pairs[s]); }).join('');
  return '<div class="card"><h2>' + th('fut.title') + '</h2><p class="note">' + th('fut.help') + '</p>' +
    (F.liq_on ? '' : '<p class="note">' + th('fut.liq_off') + '</p>') + '</div>' + cards;
}

var WHALE_KIND = { trade: 'whale.kind.trade', liq: 'whale.kind.liq', top: 'whale.kind.top', chain: 'whale.kind.chain' };
async function whalesView() {
  var W = await api('/api/whales'), p = W.prefs;
  var opts = W.options.map(function (n) {
    return '<option value="' + n + '"' + (n === p.min_usd ? ' selected' : '') + '>' + esc(mval('open_interest', n)) + '</option>';
  }).join('');
  var kinds = W.kinds.map(function (k) {
    return '<label class="line"><input type="checkbox" data-kind="' + k + '"' + (p.kinds.indexOf(k) >= 0 ? ' checked' : '') + '><span>' + th(WHALE_KIND[k]) + '</span></label>';
  }).join('');
  var feed = W.feed.length ? W.feed.map(function (e) {
    return '<div class="pat"><div><span class="n">' + esc(e.title) + '</span></div><div class="det">' + esc(e.body) + ' · ' + esc(new Date(e.ts * 1000).toLocaleTimeString()) + '</div></div>';
  }).join('') : '<p class="note">' + th('whale.empty') + '</p>';
  return '<div class="card"><h2>' + th('whale.title') + '</h2><p class="note">' + th('whale.help') + '</p>' +
    '<form data-form="whales"><label class="line"><input id="wh-on" type="checkbox"' + (p.enabled ? ' checked' : '') + '><span>' + th('whale.enable') + '</span></label>' +
    '<label class="sub" for="wh-min">' + th('whale.min') + '</label><select id="wh-min">' + opts + '</select>' +
    '<label class="sub">' + th('whale.kinds') + '</label>' + kinds +
    (W.chain_on ? '' : '<p class="note">' + th('whale.chain_off') + '</p>') + (W.liq_on ? '' : '<p class="note">' + th('whale.liq_off') + '</p>') +
    '<p class="note">' + th('whale.pairs_note') + '</p>' +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('whale.save') + '</button></div></form></div>' +
    '<div class="card">' + feed + '</div>';
}

function safeHref(u) { return /^https?:\/\//i.test(String(u || '')) ? String(u) : '#'; }
async function newsView() {
  var N = await api('/api/news'), p = N.prefs;
  var list = N.items.length ? N.items.map(function (it) {
    var label = th(it.breaking ? 'news.label_breaking' : 'news.label');
    var when = esc(new Date(it.ts * 1000).toLocaleString());
    if (it.locked) {
      return '<div class="pat"><div><span class="n' + (it.breaking ? ' brk' : '') + '">' + label + '</span></div><div class="det">' + when + '</div>' +
        '<div class="btns"><button class="btn" data-act="watch" data-sym="NEWS" data-tf="news" data-ct="' + esc(it.id) + '">' + th('news.watch') + '</button></div></div>';
    }
    return '<div class="pat"><div><span class="n' + (it.breaking ? ' brk' : '') + '">' + label + '</span></div><div>' + esc(it.title) + '</div><div class="det">' + when + '</div>' +
      '<div class="btns"><a class="btn alt" href="' + esc(safeHref(it.link)) + '" target="_blank" rel="noopener noreferrer">' + th('news.read', { source: it.source }) + '</a></div></div>';
  }).join('') : '<p class="note">' + th('news.empty') + '</p>';
  return '<div class="card"><h2>' + th('news.title') + '</h2><p class="note">' + th('news.help') + '</p>' +
    '<form data-form="news"><label class="line"><input id="nw-on" type="checkbox"' + (p.enabled ? ' checked' : '') + '><span>' + th('news.enable') + '</span></label>' +
    '<label class="line"><input id="nw-bo" type="checkbox"' + (p.breaking_only ? ' checked' : '') + '><span>' + th('news.breaking_only') + '</span></label>' +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('news.save') + '</button></div></form></div>' +
    '<div class="card">' + list + '</div>';
}

var IMPACT_WORD = { high: 'calendar.impact_high', medium: 'calendar.impact_medium', low: 'calendar.impact_low' };
async function calendarView() {
  var C = await api('/api/calendar'), p = C.prefs;
  function opts(list, cur, labeler) {
    return list.map(function (v) { return '<option value="' + esc(v) + '"' + (String(v) === String(cur) ? ' selected' : '') + '>' + esc(labeler(v)) + '</option>'; }).join('');
  }
  var list = C.items.length ? C.items.map(function (it) {
    var label = th(IMPACT_WORD[it.impact] || 'calendar.impact_low');
    var when = esc(new Date(it.ts * 1000).toLocaleString());
    if (it.locked) {
      return '<div class="pat"><div><span class="n' + (it.impact === 'high' ? ' brk' : '') + '">' + label + '</span></div><div class="det">' + when + '</div>' +
        '<div class="btns"><button class="btn" data-act="watch" data-sym="CAL" data-tf="calendar" data-ct="' + esc(it.id) + '">' + th('calendar.watch') + '</button></div></div>';
    }
    var nums = (it.forecast || it.previous) ? '<div class="det">' + th('calendar.numbers', { forecast: it.forecast || '-', previous: it.previous || '-' }) + '</div>' : '';
    return '<div class="pat"><div><span class="n' + (it.impact === 'high' ? ' brk' : '') + '">' + label + '</span> ' + esc(it.country) + '</div><div>' + esc(it.title) + '</div>' +
      '<div class="det">' + when + '</div>' + nums + '</div>';
  }).join('') : '<p class="note">' + th('calendar.empty') + '</p>';
  return '<div class="card"><h2>' + th('calendar.title') + '</h2><p class="note">' + th('calendar.help') + '</p>' +
    '<form data-form="calendar"><label class="line"><input id="cl-on" type="checkbox"' + (p.enabled ? ' checked' : '') + '><span>' + th('calendar.enable') + '</span></label>' +
    '<label class="sub" for="cl-lead">' + th('calendar.lead') + '</label><select id="cl-lead">' + opts(C.leads, p.lead, function (v) { return th('calendar.minutes', { n: v }); }) + '</select>' +
    '<label class="sub" for="cl-imp">' + th('calendar.which') + '</label><select id="cl-imp">' + opts(['high', 'medium'], p.impact, function (v) { return tx(v === 'high' ? 'calendar.only_high' : 'calendar.only_medium'); }) + '</select>' +
    '<label class="sub" for="cl-cur">' + th('calendar.country') + '</label><select id="cl-cur">' + opts(C.currencies.concat(['ALL']), p.currency, function (v) { return v === 'ALL' ? tx('calendar.all') : v; }) + '</select>' +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('calendar.save') + '</button></div></form></div>' +
    '<div class="card">' + list + '</div>';
}

var BIAS_WORD = { any: 'rules.dir_any', bullish: 'rules.dir_bullish', bearish: 'rules.dir_bearish' };
function partText(p) {
  return (p.family === 'Any' ? tx('rules.any_family') : p.family) + ' / ' + tx(BIAS_WORD[p.bias] || BIAS_WORD.any) + (p.word ? ' / "' + p.word + '"' : '');
}
async function rulesView() {
  var R = await api('/api/rules');
  function opts(list, labeler) { return list.map(function (v) { return '<option value="' + esc(v) + '">' + esc(labeler(v)) + '</option>'; }).join(''); }
  var fams = ['Any'].concat(R.families);
  var wins = [1, 2, 3, 4, 5].filter(function (n) { return n <= R.window_max; });
  var rows = [1, 2, 3].map(function (n) {
    var famOpts = (n > R.parts[0] ? '<option value="">' + th('rules.not_used') + '</option>' : '') + opts(fams, function (v) { return v === 'Any' ? tx('rules.any_family') : v; });
    return '<div class="pat"><div class="det">' + th('rules.part', { n: n }) + '</div>' +
      '<select id="ru-f' + n + '" aria-label="' + th('rules.family') + '">' + famOpts + '</select>' +
      '<select id="ru-b' + n + '" aria-label="' + th('rules.direction') + '">' + opts(['any', 'bullish', 'bearish'], function (v) { return tx(BIAS_WORD[v]); }) + '</select>' +
      '<input id="ru-w' + n + '" maxlength="30" autocomplete="off" placeholder="' + th('rules.word') + '"></div>';
  }).join('');
  var list = R.rules.length ? R.rules.map(function (r) {
    return '<div class="pat"><div><span class="n">' + esc(r.name) + '</span> ' + th(r.enabled ? 'rules.on' : 'rules.off') + '</div>' +
      '<div class="det">' + r.parts.map(function (p) { return esc(partText(p)); }).join('<br>') + '</div>' +
      '<div class="det">' + th('rules.window_is', { n: r.window }) + '</div>' +
      '<div class="btns"><button class="btn alt" data-act="rule-toggle" data-id="' + esc(r.id) + '" data-on="' + (r.enabled ? '1' : '0') + '">' + th(r.enabled ? 'rules.switch_off' : 'rules.switch_on') + '</button>' +
      '<button class="btn alt" data-act="rule-del" data-id="' + esc(r.id) + '">' + th('rules.delete') + '</button></div></div>';
  }).join('') : '<p class="note">' + th('rules.none') + '</p>';
  var hits = R.hits.length ? R.hits.map(function (h) {
    return '<div class="pat"><div><span class="n">' + esc(h.name) + '</span> ' + esc(symLabel(h.symbol)) + ' ' + esc(h.tf) + '</div><div>' + esc(h.detail) + '</div>' +
      '<div class="det">' + esc(new Date(h.close_t).toLocaleString()) + '</div></div>';
  }).join('') : '<p class="note">' + th('rules.no_hits') + '</p>';
  var form = R.rules.length >= R.max ? '<p class="note">' + th('rules.full', { n: R.max }) + '</p>' :
    '<form data-form="rules"><label class="sub" for="ru-name">' + th('rules.name') + '</label><input id="ru-name" maxlength="40" autocomplete="off">' +
    '<label class="sub" for="ru-win">' + th('rules.window') + '</label><select id="ru-win">' + opts(wins, function (v) { return tx('rules.candles', { n: v }); }) + '</select>' +
    rows + '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" type="submit">' + th('rules.save') + '</button></div></form>';
  return '<div class="card"><h2>' + th('rules.title') + '</h2><p class="note">' + th('rules.help', { n: R.max }) + '</p>' + form + '</div>' +
    '<div class="card"><h2>' + th('rules.mine') + '</h2>' + list + '</div><div class="card"><h2>' + th('rules.hits') + '</h2>' + hits + '</div>';
}

async function strategyView() {
  var R = await api('/api/strategies');
  var on = {};
  R.on.forEach(function (k) { on[k] = true; });
  function card(it) {
    var btn = R.allowed ? '<div class="btns"><button class="btn alt" data-act="strat-toggle" data-key="' + esc(it.key) + '" data-on="' + (on[it.key] ? '1' : '0') + '">' +
      th(on[it.key] ? 'strategy.switch_off' : 'strategy.switch_on') + '</button></div>' : '';
    var set = '';
    if (R.allowed && !(S.me.plan && S.me.plan.edit_params)) {
      set = '<p class="note">' + th('strategy.fixed') + '</p>';
    } else if (R.allowed) {
      var mine = R.mine[it.key] || {};
      var changed = Object.keys(mine).length > 0;
      set = '<details' + (S.openStrat === it.key ? ' open' : '') + '><summary>' + th('strategy.settings') + (changed ? ' · ' + th('strategy.yours') : '') + '</summary>' +
        it.params.map(function (p) {
          var v = mine[p.name] !== undefined ? mine[p.name] : p.default;
          return '<label class="sub">' + esc(p.label) + ' <span class="note">(' + p.min + ' – ' + p.max + ', ' + th('strategy.default') + ' ' + p.default + ')</span>' +
            '<input type="number" inputmode="decimal" data-skey="' + esc(it.key) + '" data-pname="' + esc(p.name) + '" value="' + esc(v) + '" min="' + p.min + '" max="' + p.max + '" step="' + (p.kind === 'int' ? 1 : 'any') + '"></label>';
        }).join('') +
        '<div class="err" role="alert" data-smsg="' + esc(it.key) + '"></div>' +
        '<div class="btns"><button class="btn" data-act="strat-save" data-key="' + esc(it.key) + '">' + th('strategy.save') + '</button>' +
        '<button class="btn alt" data-act="strat-reset" data-key="' + esc(it.key) + '">' + th('strategy.reset') + '</button></div></details>';
    }
    return '<div class="pat"><div><span class="n">' + esc(it.name) + '</span>' + (R.allowed ? ' ' + th(on[it.key] ? 'strategy.on' : 'strategy.off') : '') + '</div>' +
      '<div class="det">' + esc(it.text) + '</div>' + btn + set + '</div>';
  }
  function group(g, title) {
    return '<div class="card"><h2>' + th(title) + '</h2>' + R.items.filter(function (i) { return i.group === g; }).map(card).join('') + '</div>';
  }
  var tailor = (S.me.plan && S.me.plan.requests)
    ? '<p class="note">' + th('strategy.tailor') + '</p><div class="btns"><button class="btn alt" data-act="tab" data-tab="request">' + th('strategy.tailor_button') + '</button></div>'
    : '<p class="note">' + th('strategy.tailor_locked') + '</p>';
  var head = '<div class="card"><h2>' + th('strategy.title') + '</h2><p class="note">' + th(R.allowed ? 'strategy.help_max' : 'strategy.help_locked') + '</p>' + tailor +
    (R.allowed ? '<div class="btns"><button class="btn" data-act="strat-all" data-on="1">' + th('strategy.all_on') + '</button><button class="btn alt" data-act="strat-all" data-on="0">' + th('strategy.all_off') + '</button></div>' : '') + '</div>';
  var hits = '';
  if (R.allowed) {
    hits = '<div class="card"><h2>' + th('strategy.hits') + '</h2>' + (R.hits.length ? R.hits.map(function (h) {
      return '<div class="pat"><div><span class="n">' + esc(h.name) + '</span> ' + esc(symLabel(h.symbol)) + ' ' + esc(h.tf) + ' ' + tx(BIAS_WORD[h.bias] || BIAS_WORD.any) + '</div>' +
        '<div class="det">' + esc(new Date(h.close_t).toLocaleString()) + '</div></div>';
    }).join('') : '<p class="note">' + th('strategy.no_hits') + '</p>') + '</div>';
  }
  return head + hits + group('single', 'strategy.singles') + group('mix', 'strategy.mixes');
}

/* Chart tab: the candles of the chosen pair and timeframe, the signals found marked on them (tap one to read it), saved layouts. Show-only. */
async function chartView() {
  var m = S.me, c = S.chart = S.chart || { type: 'candles', tf: null, focus: null, ind: [] };
  if (!m.plan.chart) return '<div class="card"><p class="note">' + th('chart.locked') + '</p></div>';
  if (c.focus && m.pairs.indexOf(c.focus.sym) >= 0) { S.pair = c.focus.sym; c.tf = c.focus.tf; c.sym = null; }
  var extra = m.plan.market ? (m.config.catalog || []) : [], mtfs = m.plan.market_tfs || [];
  var sym = (c.sym && (m.pairs.indexOf(c.sym) >= 0 || extra.indexOf(c.sym) >= 0)) ? c.sym : (S.pair && m.pairs.indexOf(S.pair) >= 0) ? S.pair : m.pairs[0];
  if (!c.sym) S.pair = sym;
  var tfList = m.pairs.indexOf(sym) >= 0 ? m.tfs.concat(mtfs.filter(function (t) { return m.tfs.indexOf(t) < 0; })) : mtfs;
  if (!c.tf || tfList.indexOf(c.tf) < 0) c.tf = tfList[0];
  if (m.plan.chart_types.indexOf(c.type) < 0) c.type = m.plan.chart_types[0];
  if (!sym || !c.tf) return '<div class="card"><p class="note">' + th('chart.none') + '</p></div>';
  c.ind = c.ind || [];
  var base = '/api/chart?symbol=' + encodeURIComponent(sym) + '&tf=' + encodeURIComponent(c.tf) + '&type=' + encodeURIComponent(c.type);
  var R;
  try { R = await api(base + (c.ind.length ? '&ind=' + encodeURIComponent(JSON.stringify(c.ind)) : '')); }
  catch (e) { if (e.silent || !c.ind.length) throw e; c.ind = []; R = await api(base); }       // indicators the plan no longer allows are dropped
  c.R = R;
  var tfs = tfList.map(function (t) { return '<button class="chip' + (t === c.tf ? ' on' : '') + '" data-act="chart-tf" data-tf="' + esc(t) + '">' + esc(t) + '</button>'; }).join('');
  var types = R.types.map(function (t) { return '<button class="chip' + (t === c.type ? ' on' : '') + '" data-act="chart-type" data-type="' + esc(t) + '">' + th('chart.type.' + t) + '</button>'; }).join('');
  var lay = '';
  if (R.max_layouts > 0) {
    lay = '<div class="sub">' + th('chart.layouts') + '</div><div class="chips">' + (R.layouts.length ? R.layouts.map(function (l) {
      return '<span class="chip"><button class="lnk" data-act="chart-layout" data-id="' + l.id + '">' + esc(l.name) + '</button> <button class="lnk" aria-label="' + th('chart.delete') + '" data-act="chart-layout-del" data-id="' + l.id + '">×</button></span>';
    }).join('') : '<span class="note">' + th('chart.no_layouts') + '</span>') + '</div>' +
      '<div class="lrow"><input id="chart-name" type="text" maxlength="30" placeholder="' + th('chart.layout_name') + '"><button class="btn alt" data-act="chart-save">' + th('chart.save') + '</button></div>';
  }
  return '<div class="card"><h2><span>' + esc(symLabel(sym)) + '</span><span class="sub">' + esc(c.tf) + '</span></h2><div class="chips">' + tfs + '</div><div class="chips">' + types + '</div>' + indBox(R, c) + '<div id="drawbox">' + drawBox(R, c) + '</div><div id="replaybox">' + replayBox(R, c) + '</div>' + lay +
    '<div id="msg" role="status"></div>' +
    (R.bars.length ? '<div class="legend">' + th('chart.legend') + '</div><div id="chartbox"></div><div id="chartread" class="note" aria-live="polite">' + th('chart.hint') + '</div>' : '<p class="note">' + th('chart.no_data') + '</p>') +
    '</div><div id="chartdetail"></div><p class="note">' + th('chart.disclaimer') + '</p>';
}
function indLabel(k, it) {
  return k.name + (k.params.length ? ' (' + k.params.map(function (p) { return it.params[p.name]; }).join(', ') + ')' : '');
}
function indDefaults(k) {
  var d = {};
  k.params.forEach(function (p) { d[p.name] = p.default; });
  return d;
}
function indCatalog(R) {
  var cat = {};
  (R.catalog || []).forEach(function (k) { cat[k.key] = k; });
  return cat;
}
/* The Indicators button of the Chart tab: what is on (each with its own numbers) and what can be added. They are only drawn. */
function indBox(R, c) {
  if (!R.catalog || !R.catalog.length) return '';
  var head = '<div class="chips"><button class="chip' + (c.indOpen ? ' on' : '') + '" data-act="ind-toggle">' + th('chart.ind') + (c.ind.length ? ' (' + c.ind.length + ')' : '') + '</button></div>';
  if (!c.indOpen) return head;
  var cat = indCatalog(R);
  var active = c.ind.map(function (it, i) {
    var k = cat[it.key];
    if (!k) return '';
    var own = !!(S.me.plan && S.me.plan.edit_params);
    var inputs = !own ? '<p class="note">' + th('chart.ind.fixed') + '</p>' : k.params.length ? k.params.map(function (p) {
      return '<label class="sub">' + esc(p.label) + ' <span class="note">(' + p.min + ' – ' + p.max + ', ' + th('strategy.default') + ' ' + p.default + ')</span>' +
        '<input type="number" inputmode="decimal" data-iidx="' + i + '" data-pname="' + esc(p.name) + '" value="' + esc(it.params[p.name]) + '" min="' + p.min + '" max="' + p.max + '" step="' + (p.kind === 'int' ? 1 : 'any') + '"></label>';
    }).join('') : '<p class="note">' + th('chart.ind.nonum') + '</p>';
    return '<details' + (c.indEdit === i ? ' open' : '') + '><summary>' + esc(indLabel(k, it)) + '</summary>' + inputs +
      '<div class="err" role="alert" data-imsg="' + i + '"></div><div class="btns">' +
      (own && k.params.length ? '<button class="btn" data-act="ind-apply" data-i="' + i + '">' + th('chart.ind.apply') + '</button><button class="btn alt" data-act="ind-reset" data-i="' + i + '">' + th('chart.ind.reset') + '</button>' : '') +
      '<button class="btn alt" data-act="ind-remove" data-i="' + i + '">' + th('chart.ind.remove') + '</button></div></details>';
  }).join('');
  function adds(kind) {
    return '<div class="chips">' + R.catalog.filter(function (k) { return k.kind === kind; }).map(function (k) {
      return '<button class="chip" data-act="ind-add" data-key="' + esc(k.key) + '">' + esc(k.name) + '</button>';
    }).join('') + '</div>';
  }
  return head + '<div class="card in"><p class="note">' + th('chart.ind.note') + ' ' + th('chart.ind.max', { n: R.ind_max }) + '</p>' +
    '<div class="sub">' + th('chart.ind.active') + '</div>' + (active || '<p class="note">' + th('chart.ind.none') + '</p>') +
    (R.ind_off ? '<p class="note">' + th('chart.ind.renko') + '</p>' : '') +
    '<div class="sub">' + th('chart.ind.on_chart') + '</div>' + adds('overlay') +
    '<div class="sub">' + th('chart.ind.under') + '</div>' + adds('panel') + '</div>';
}
/* The Draw button of the Chart tab: lines, shapes and notes on the chart, and the measure. They are only drawn; they never trigger anything. */
var DRAW_NAME = { trend: 'draw.trend', ray: 'draw.ray', hline: 'draw.hline', vline: 'draw.vline', rect: 'draw.rect', fib: 'draw.fib', text: 'draw.text', measure: 'draw.measure' };
var DRAW_COLOR = { blue: 'draw.c.blue', green: 'draw.c.green', red: 'draw.c.red', orange: 'draw.c.orange', purple: 'draw.c.purple', grey: 'draw.c.grey' };
function drawBox(R, c) {
  if (!R.max_drawings) return '';
  var head = '<div class="chips"><button class="chip' + (c.drawOpen ? ' on' : '') + '" data-act="draw-toggle">' + th('draw.title') + (R.drawings.length ? ' (' + R.drawings.length + ')' : '') + '</button></div>';
  if (!c.drawOpen) return head;
  if (R.type === 'renko') return head + '<div class="card in"><p class="note">' + th('draw.renko') + '</p></div>';
  var tools = R.draw_kinds.concat(['measure']).map(function (k) {
    return '<button class="chip' + (c.tool === k ? ' on' : '') + '" data-act="draw-tool" data-kind="' + esc(k) + '">' + th(DRAW_NAME[k]) + '</button>';
  }).join('');
  var cur = c.sel != null ? ((R.drawings.filter(function (d) { return d.id === c.sel; })[0] || {}).color) : c.dcolor;
  var cols = R.draw_colors.map(function (k) {
    return '<button class="chip sw sw-' + esc(k) + ((cur || 'blue') === k ? ' on' : '') + '" aria-label="' + th(DRAW_COLOR[k]) + '" data-act="draw-color" data-color="' + esc(k) + '"><span></span></button>';
  }).join('');
  var txt = c.tool === 'text' ? '<input id="draw-text" type="text" maxlength="' + R.draw_text_max + '" placeholder="' + th('draw.text_ph') + '" value="' + esc(c.dtext || '') + '">' : '';
  var sel = c.sel != null ? '<div class="btns"><button class="btn alt" data-act="draw-del">' + th('draw.delete') + '</button></div>' : '';
  return head + '<div class="card in"><p class="note">' + th('draw.note') + ' ' + th('draw.max', { n: R.max_drawings }) + '</p>' +
    '<div class="chips">' + tools + '</div>' + txt + '<div class="sub">' + th('draw.color') + '</div><div class="chips">' + cols + '</div>' + sel +
    (R.drawings.length ? '<div class="btns"><button class="btn alt" data-act="draw-clear">' + th('draw.clear') + '</button></div>' : '') + '</div>';
}
function drawRefresh() {
  var el = $('#drawbox');
  if (el && S.chart && S.chart.R) el.innerHTML = drawBox(S.chart.R, S.chart);
}
/* The Replay button of the Chart tab: watch the chart candle by candle from an earlier point. Only candles, signals and indicator lines up to that point are shown. Nothing is sent. */
var RP_SPEEDS = [1, 2, 5, 10];
function rpInfo(R, c) {
  var t = R.bars[c.rp - 1][0];
  return th('replay.at', { n: c.rp, m: R.bars.length }) + ' · ' + esc(TAChart._t.fmtTime(t, R.step, null));
}
function replayBox(R, c) {
  if (!R.replay) return '';
  var head = '<div class="chips"><button class="chip' + (c.rpOpen ? ' on' : '') + '" data-act="replay-toggle">' + th('replay.title') + '</button></div>';
  if (!c.rpOpen) return head;
  if (R.type === 'renko') return head + '<div class="card in"><p class="note">' + th('replay.renko') + '</p></div>';
  var n = R.bars.length, body = '<p class="note">' + th('replay.note') + '</p>';
  if (c.rp == null) {
    var ago = [50, 100, 200].filter(function (k) { return k < n; }).map(function (k) { return '<button class="chip" data-act="replay-ago" data-n="' + k + '">' + th('replay.ago', { n: k }) + '</button>'; }).join('');
    return head + '<div class="card in">' + body + (c.rpPicking ? '<p class="note">' + th('replay.picking') + '</p>' : '') +
      '<div class="chips"><button class="chip' + (c.rpPicking ? ' on' : '') + '" data-act="replay-pick">' + th('replay.pick') + '</button>' + ago + '</div></div>';
  }
  var speeds = RP_SPEEDS.map(function (k) { return '<button class="chip' + (c.rpSpeed === k ? ' on' : '') + '" data-act="replay-speed" data-n="' + k + '" aria-label="' + th('replay.speed', { n: k }) + '">' + k + 'x</button>'; }).join('');
  return head + '<div class="card in">' + body + '<p class="note" id="rp-info">' + rpInfo(R, c) + '</p>' +
    '<div class="chips"><button class="chip" data-act="replay-step" data-n="-1">' + th('replay.back') + '</button>' +
    '<button class="chip' + (c.rpPlay ? ' on' : '') + '" data-act="replay-play">' + th(c.rpPlay ? 'replay.pause' : 'replay.play') + '</button>' +
    '<button class="chip" data-act="replay-step" data-n="1">' + th('replay.forward') + '</button></div>' +
    '<div class="sub">' + th('replay.speed_title') + '</div><div class="chips">' + speeds + '</div>' +
    (c.rpHidden ? '<p class="note">' + th('replay.hidden') + '</p>' : '') +
    '<div class="btns"><button class="btn alt" data-act="replay-exit">' + th('replay.exit') + '</button></div></div>';
}
function replayRefresh() {
  var el = $('#replaybox');
  if (el && S.chart && S.chart.R) el.innerHTML = replayBox(S.chart.R, S.chart);
}
function replayStop(c) { if (c.rpTimer) { clearInterval(c.rpTimer); c.rpTimer = null; } c.rpPlay = false; }
function replaySet(c, n) {                                  // show the first n candles (null = all)
  c.rpHidden = c.ch.replay(n);
  c.rp = n == null ? null : c.ch.state.rp;
}
function replayGo(c) {                                      // play: one candle each tick
  replayStop(c); c.rpPlay = true;
  var ch = c.ch;
  c.rpTimer = setInterval(function () {
    if (S.chart !== c || c.ch !== ch || !$('#rp-info')) { replayStop(c); return; }
    if (c.rp >= c.R.bars.length) { replayStop(c); replayRefresh(); say(tx('replay.end')); return; }
    replaySet(c, c.rp + 1);
    $('#rp-info').innerHTML = rpInfo(c.R, c);
    if (c.rp >= c.R.bars.length) { replayStop(c); replayRefresh(); say(tx('replay.end')); }
  }, Math.round(1000 / (c.rpSpeed || 2)));
}
function mountChart() {
  var box = $('#chartbox'), c = S.chart;
  if (!box || !c || !c.R) return;
  var R = c.R, rd = $('#chartread');
  var ch = TAChart.create(box, { height: 380, label: tx('chart.aria', { sym: R.symbol, tf: R.tf }) });
  ch.onHover = function (h) {
    if (!rd) return;
    if (!h) { rd.textContent = tx('chart.hint'); return; }
    var b = h.bar;
    rd.textContent = new Date(b[0] * 1000).toLocaleString() + '  ' + tx('chart.ohlc', { o: px(b[1]), h: px(b[2]), l: px(b[3]), c: px(b[4]), v: Math.round(b[5]) });
  };
  ch.onMark = function (mk) { showChartDetail(R.symbol, R.tf, mk.close_t); };
  ch.fmtMeasure = function (m) { return tx('draw.measure_fmt', { dp: (m.dp >= 0 ? '+' : '-') + px(Math.abs(m.dp)), pct: (m.pct >= 0 ? '+' : '-') + Math.abs(m.pct).toFixed(2), bars: m.bars }); };
  ch.onDraw = async function (d) {
    var note = (c.dtext || '').trim();
    if (d.kind === 'text' && !note) { say(tx('draw.text_first')); return; }
    try {
      var back = await api('/api/chart/drawing', { body: { symbol: R.symbol, kind: d.kind, pts: d.pts, text: d.kind === 'text' ? note : undefined, color: c.dcolor || 'blue' } });
      R.drawings = back.drawings; ch.setDrawings(back.drawings);
      var newest = back.drawings.reduce(function (a, b) { return !a || b.id > a.id ? b : a; }, null);
      c.tool = null; ch.setTool(null); c.sel = newest ? newest.id : null; ch.select(c.sel); say('', true); drawRefresh();
    } catch (e) { if (!e.silent) say(e.message); }
  };
  ch.onEdit = async function (d) {
    try {
      var back = await api('/api/chart/drawing', { body: { symbol: R.symbol, id: d.id, kind: d.kind, pts: d.pts, text: d.text, color: d.color } });
      R.drawings = back.drawings; ch.setDrawings(back.drawings);
    } catch (e) { if (!e.silent) say(e.message); renderMain(); }
  };
  ch.onSelect = function (d) { c.sel = d ? d.id : null; drawRefresh(); };
  c.ch = ch; replayStop(c); c.rp = null; c.rpPicking = false; c.rpHidden = 0;
  ch.onPick = function (i) { c.rpPicking = false; replaySet(c, i + 1); say('', true); replayRefresh(); };
  ch.set(R);
  if (R.type === 'renko') { c.tool = null; c.sel = null; }
  if (c.tool) ch.setTool(c.tool, c.dcolor);
  if (c.sel != null) ch.select(c.sel);
  if (c.focus) {
    var f = c.focus; c.focus = null;
    ch.focus(Number(f.ct) / 1000 - R.step);
    showChartDetail(f.sym, f.tf, f.ct);
  }
}
async function showChartDetail(sym, tf, ct) {
  var el = $('#chartdetail');
  if (!el) return;
  try {
    var a = await api('/api/analysis?symbol=' + encodeURIComponent(sym) + '&tf=' + encodeURIComponent(tf) + '&close_t=' + encodeURIComponent(ct));
    el.innerHTML = card(sym, tf, a, null);
  } catch (e) { if (!e.silent) el.innerHTML = '<p class="err">' + esc(e.message) + '</p>'; }
}

function signalsCard() {
  var p = S.me.plan;
  if (!p || !p.signals) return '';
  var sg = p.signals;
  var boxes = sg.choosable.map(function (s) {
    return '<label><input type="checkbox" name="sig" value="' + esc(s) + '"' + (sg.chosen.indexOf(s) >= 0 ? ' checked' : '') + '> ' + esc(s) + '</label>';
  }).join('');
  return '<div class="card"><h2>' + th('settings.signals.title') + tip('signals') + '</h2>' + (sg.fixed.length ? '<p class="note">' + th('settings.signals.fixed', { list: sg.fixed.join(', ') }) + '</p>' : '') +
    '<p class="note">' + th(sg.fixed.length ? 'settings.signals.pick' : 'settings.signals.pick_any', { n: sg.slots }) + '</p><div class="checks">' + boxes + '</div>' +
    '<div class="btns"><button class="btn" data-act="save-signals">' + th('settings.save') + '</button></div><div id="msg2" role="status"></div></div>';
}


// ---------------------------------------------------------------- Your alerts: a signal + a timeframe each, up to the plan's number
function alOptions(cat, sel) {
  var fam = cat.families.map(function (f) { return '<option value="family:' + esc(f) + '"' + (sel === 'family:' + f ? ' selected' : '') + '>' + esc(f) + '</option>'; }).join('');
  var pat = cat.patterns.map(function (p) { return '<option value="pattern:' + esc(p) + '"' + (sel === 'pattern:' + p ? ' selected' : '') + '>' + esc(p.replace('[x]%', tx('settings.alerts.levels'))) + '</option>'; }).join('');
  return '<optgroup label="' + th('settings.alerts.types') + '">' + fam + '</optgroup><optgroup label="' + th('settings.alerts.patterns') + '">' + pat + '</optgroup>';
}
function alertsCard() {
  var a = S.al;
  if (!a || !S.me.plan || !S.me.plan.alerts) return '';
  var n = a.cat.slots, rows = a.draft.map(function (it, i) {
    return '<div class="alrow"><select class="alsig" aria-label="' + th('settings.alerts.signal') + '">' + alOptions(a.cat, it.kind + ':' + it.name) + '</select>' +
      '<select class="altf" aria-label="' + th('settings.alerts.tf') + '">' + a.cat.timeframes.map(function (t) { return '<option value="' + esc(t) + '"' + (it.tf === t ? ' selected' : '') + '>' + esc(t) + '</option>'; }).join('') + '</select>' +
      '<button class="btn alt" data-act="al-del" data-i="' + i + '">' + th('settings.alerts.remove') + '</button></div>';
  }).join('');
  var full = a.draft.length >= n;
  return '<div class="card" id="alcard"><h2>' + th('settings.alerts.title') + '</h2><p class="note">' + th('settings.alerts.note', { n: n }) + '</p>' +
    '<p class="note"><b>' + th('settings.alerts.count', { k: a.draft.length, n: n }) + '</b></p>' +
    (rows || '<p class="note">' + th('settings.alerts.none') + '</p>') +
    '<div class="btns"><button class="btn alt" data-act="al-add"' + (full ? ' disabled' : '') + '>' + th('settings.alerts.add') + '</button><button class="btn" data-act="al-save">' + th('settings.save') + '</button></div>' +
    (full ? '<p class="note">' + th('settings.alerts.full', { n: n }) + '</p>' : '') +
    '<p class="note">' + th('settings.alerts.tfnote') + '</p><div id="msg3" role="status"></div></div>';
}
function alRead() {
  var rows = document.querySelectorAll('#alcard .alrow');
  if (!rows.length && !S.al.draft.length) return;
  S.al.draft = Array.prototype.map.call(rows, function (r) {
    var v = r.querySelector('.alsig').value, i = v.indexOf(':');
    return { kind: v.slice(0, i), name: v.slice(i + 1), tf: r.querySelector('.altf').value };
  });
}
function alRedraw() { var el = $('#alcard'); if (el) el.outerHTML = alertsCard(); }
async function alAct(name, el) {
  var a = S.al;
  if (!a) return;
  alRead();
  if (name === 'al-add') {
    if (a.draft.length >= a.cat.slots) return;
    var last = a.draft[a.draft.length - 1];
    a.draft.push({ kind: last ? last.kind : 'family', name: last ? last.name : a.cat.families[0], tf: a.cat.timeframes[Math.min(a.cat.timeframes.length - 1, last ? a.cat.timeframes.indexOf(last.tf) + 1 : 0)] });
    alRedraw();
  } else if (name === 'al-del') {
    a.draft.splice(Number(el.dataset.i), 1); alRedraw();
  } else if (name === 'al-save') {
    var m = $('#msg3');
    try {
      await api('/api/my-alerts', { body: { items: a.draft } });
      await loadMe(); await loadLatest(); render();
      var m2 = $('#msg3'); if (m2) { m2.className = 'ok'; m2.textContent = tx('settings.alerts.saved'); }
    } catch (e) { if (m) { m.className = 'err'; m.textContent = e.message; } }
  }
}

function langRow() {
  var langs = (S.pub && S.pub.languages) || [];
  if (langs.length < 2) return '';
  var cur = S.me.lang || '';
  var opts = '<option value=""' + (cur === '' ? ' selected' : '') + '>' + th('settings.language.auto') + '</option>' + langs.map(function (l) {
    return '<option value="' + esc(l.code) + '"' + (cur === l.code ? ' selected' : '') + '>' + esc(l.name) + '</option>';
  }).join('');
  return '<label class="sub" for="lang">' + th('settings.language') + '</label><select id="lang" data-act="lang">' + opts + '</select>';
}

async function billingCard() {
  var B;
  try { B = await api('/api/billing'); } catch (e) { return ''; }
  var t = B.trial, parts = [];
  if (B.subscribed) {
    parts.push('<p class="note">' + th('billing.subscribed', { plan: B.plan === 'max' ? 'Pro Max' : 'Pro' }) + '</p>' + pricesBlock(B));
    if (B.payments) parts.push('<div class="btns"><button class="btn alt" data-act="bill-portal">' + th('billing.manage') + '</button></div>');
  } else {
    if (t.active) parts.push('<p class="note">' + th('billing.trial_active', { date: new Date(t.ends * 1000).toLocaleDateString() }) + '</p>');
    parts.push(pricesBlock(B));
    if (t.available) parts.push('<div class="btns"><button class="btn" data-act="bill-trial">' + th('billing.trial_start', { n: t.days }) + '</button></div>');
    if (B.payments) {
      if (t.available2) parts.push('<p class="note">' + th('billing.trial2', { n: t.days2 }) + '</p>');
      parts.push('<div class="btns">' + B.paid_plans.map(function (p) {
        return '<button class="btn alt" data-act="bill-pay" data-plan="' + esc(p) + '">' + th(p === 'max' ? 'billing.pick_max' : 'billing.pick_basic', { price: planPriceText(B, p) }) + '</button>';
      }).join('') + '</div>');
    } else {
      parts.push('<p class="note">' + th('billing.off') + '</p>');
    }
  }
  return '<div class="card"><h2>' + th('billing.title') + '</h2>' + parts.join('') + '<div id="bmsg" class="err" role="alert"></div></div>';
}

function settingsView() {
  var m = S.me, c = m.config;
  var pairs = c.catalog.map(function (p) {
    var box = function (v, k) {
      return '<label><input type="checkbox" name="pair" value="' + esc(v) + '"' + (m.pairs.indexOf(v) >= 0 ? ' checked' : '') + '> ' + th(k) + '</label>';
    };
    return '<div class="pairrow"><span class="pn">' + esc(p) + '</span>' + box(p, 'pair.futures') +
      ((c.spot || []).indexOf(p) >= 0 ? box(p + '.SPOT', 'pair.spot') : '<span class="pnone">' + th('pair.nospot') + '</span>') + '</div>';
  }).join('');
  var tfs = c.timeframes.map(function (t) {
    return '<label><input type="checkbox" name="tf" value="' + esc(t) + '"' + (m.tfs.indexOf(t) >= 0 ? ' checked' : '') + '> ' + esc(t) + '</label>';
  }).join('');
  var plan = '<p class="note">' + th('settings.plan', { plan: m.plan.label }) + (m.plan.max_tf ? ' ' + th('settings.plan.max_tf', { tf: m.plan.max_tf }) : '') + '</p>';
  return '<div class="card"><h2>' + th('settings.watch.title') + '</h2>' + plan + '<p class="note">' + th('settings.watch.pairs', { n: c.max_pairs }) + tip('pairs_tfs') + '</p><div class="checks">' + pairs + '</div>' +
    '<p class="note">' + th('settings.watch.tfs', { n: c.max_tfs }) + '</p><div class="checks">' + tfs + '</div>' +
    '<div class="btns"><button class="btn" data-act="save-prefs">' + th('settings.save') + '</button></div><div id="msg" role="status"></div></div>' +
    signalsCard() + alertsCard() +
    '<div class="card"><h2>' + th('settings.account') + '</h2><p class="note">' + esc(m.email) + '</p>' + langRow() + themeRow() + viewRow() +
    '<form data-form="password"><label class="sub" for="oldpw">' + th('settings.pw.current') + '</label><input id="oldpw" type="password" autocomplete="current-password" required>' +
    '<label class="sub" for="newpw">' + th('settings.pw.new') + '</label><input id="newpw" type="password" autocomplete="new-password" required minlength="8">' +
    '<div class="btns"><button class="btn alt" type="submit">' + th('settings.pw.change') + '</button></div></form><hr class="sep">' +
    '<form data-form="export"><label class="sub" for="exppw">' + th('settings.export.label') + '</label>' +
    '<input id="exppw" type="password" autocomplete="current-password" placeholder="' + th('settings.delete.placeholder') + '" required>' +
    '<div class="btns"><button class="btn alt" type="submit">' + th('settings.export.button') + '</button></div></form><hr class="sep">' +
    '<form data-form="delete"><label class="sub" for="delpw">' + th('settings.delete.label') + '</label>' +
    '<input id="delpw" type="password" autocomplete="current-password" placeholder="' + th('settings.delete.placeholder') + '" required>' +
    '<div class="btns"><button class="btn danger" type="submit">' + th('settings.delete.button') + '</button></div></form></div>';
}

/* ---------------------------------------------------------------- Market tab: a watchlist, top movers, a screener, alerts. Show-only. */
var MK_VIEWS = [['watch', 'market.watch'], ['movers', 'market.movers'], ['screener', 'market.screener'], ['alerts', 'market.alerts']];
var MK_COLS = [['symbol', 'market.col.symbol'], ['price', 'market.col.price'], ['change', 'market.col.change'], ['volume', 'market.col.volume'], ['rsi', 'market.col.rsi'], ['trend', 'market.col.trend']];
var MK_TREND = { up: 'market.trend.up', down: 'market.trend.down' };
var MK_LIST = { gainers: 'market.list.gainers', losers: 'market.list.losers', active: 'market.list.active', volatile: 'market.list.volatile' };
var MK_KIND = { high24: 'market.kind.high24', low24: 'market.kind.low24', rsi_up: 'market.kind.rsi_up', rsi_down: 'market.kind.rsi_down', top_enter: 'market.kind.top_enter', move_any: 'market.kind.move_any' };
var MK_ROW = { high24: 'market.kind.row_high24', low24: 'market.kind.row_low24', rsi_up: 'market.kind.row_rsi_up', rsi_down: 'market.kind.row_rsi_down', top_enter: 'market.kind.row_top_enter', move_any: 'market.kind.row_move_any' };
var MK_WINDOWS = ['1h', '4h', '24h'];
function mk() { return S.mk = S.mk || { view: 'watch', tf: null, win: '24h', sort: { col: 'symbol', dir: 1 }, filters: [], stf: null, res: null, akind: 'high24' }; }
function mkPct(x) { return x == null ? '–' : (x >= 0 ? '+' : '') + x.toFixed(2) + '%'; }
function mkCls(x) { return x == null ? '' : x >= 0 ? 'mk-up' : 'mk-down'; }
function mkNum(x) { return x == null ? '–' : px(x); }
function mkTfs() { return (S.me.plan && S.me.plan.market_tfs) || []; }
function mkSym(sym, tf0) {
  var tf = tf0 || mk().tf || mkTfs()[0] || '';
  return '<button class="sym" data-act="mk-chart" data-sym="' + esc(sym) + '" data-tf="' + esc(tf) + '">' + esc(symLabel(sym)) + '</button>';
}
function mkChips(items, cur, act, attr) {
  return '<div class="chips">' + items.map(function (v) {
    return '<button class="chip' + (v === cur ? ' on' : '') + '" data-act="' + act + '" data-' + attr + '="' + esc(v) + '">' + esc(v) + '</button>';
  }).join('') + '</div>';
}
function mkHead() {
  var views = MK_VIEWS.map(function (v) { return '<button class="chip' + (mk().view === v[0] ? ' on' : '') + '" data-act="mk-view" data-view="' + v[0] + '">' + th(v[1]) + '</button>'; }).join('');
  return '<div class="card"><div class="chips">' + views + '</div><p class="note">' + th('market.help', { n: (S.me.config.catalog || []).length }) + '</p></div>';
}
function mkTable(rows, tf) {
  return '<div class="tablewrap"><table class="mk"><tbody>' + rows.map(function (r) {
    return '<tr><td>' + mkSym(r.symbol, tf) + '</td><td class="r">' + mkNum(r.price) + '</td><td class="r ' + mkCls(r.change) + '">' + mkPct(r.change) + '</td>' +
      '<td class="r">' + (r.volume == null ? '–' : mval('open_interest', r.volume)) + '</td><td class="r">' + (r.rsi == null ? '–' : r.rsi.toFixed(1)) + '</td></tr>';
  }).join('') + '</tbody></table></div>';
}
async function mkWatch() {
  var st = mk(), tfs = mkTfs();
  if (!st.tf || tfs.indexOf(st.tf) < 0) st.tf = tfs[0];
  var W = await api('/api/market/watchlist?tf=' + encodeURIComponent(st.tf));
  var col = st.sort.col, dir = st.sort.dir, rows = W.rows.slice();
  rows.sort(function (a, b) {
    var x = a[col], y = b[col];
    if (x == null || y == null) { if (x == null && y == null) return a.symbol < b.symbol ? -1 : 1; return x == null ? 1 : -1; }
    return x < y ? -dir : x > y ? dir : (a.symbol < b.symbol ? -1 : 1);
  });
  var head = MK_COLS.map(function (c) {
    var on = col === c[0];
    return '<th class="' + (c[0] === 'symbol' || c[0] === 'trend' ? '' : 'r') + '"><button class="sortb' + (on ? ' on' : '') + '" data-act="mk-sort" data-col="' + c[0] + '">' + th(c[1]) + (on ? (dir > 0 ? ' ▲' : ' ▼') : '') + '</button></th>';
  }).join('');
  var body = rows.map(function (r) {
    return '<tr><td>' + mkSym(r.symbol) + '</td><td class="r">' + mkNum(r.price) + '</td><td class="r ' + mkCls(r.change) + '">' + mkPct(r.change) + '</td>' +
      '<td class="r">' + (r.volume == null ? '–' : mval('open_interest', r.volume)) + '</td><td class="r">' + (r.rsi == null ? '–' : r.rsi.toFixed(1)) + '</td>' +
      '<td class="' + (r.trend ? (r.trend === 'up' ? 'mk-up' : 'mk-down') : '') + '">' + (r.trend ? th(MK_TREND[r.trend]) : '–') + '</td></tr>';
  }).join('');
  var mine = rows.map(function (r) { return r.symbol; });
  var stars = W.pairs.map(function (p) {
    var on = mine.indexOf(p) >= 0;
    return '<button class="chip star' + (on ? ' on' : '') + '" data-act="mk-star" data-sym="' + esc(p) + '" data-on="' + (on ? 0 : 1) + '">' + esc(p) + '</button>';
  }).join('');
  return mkHead() +
    '<div class="card"><h2>' + th('market.watch') + '</h2>' + mkChips(tfs, st.tf, 'mk-tf', 'tf') +
    (W.ts ? '' : '<p class="note">' + th('market.stale') + '</p>') +
    (rows.length ? '<div class="tablewrap"><table class="mk"><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table></div><p class="note">' + th('market.open_chart') + '</p>' : '<p class="note">' + th('market.watch_empty') + '</p>') +
    '<div id="msg" class="err" role="alert"></div></div>' +
    '<div class="card"><h2>' + th('market.choose', { n: mine.length, max: W.max }) + '</h2><p class="note">' + th('market.choose_help') + '</p><div class="chips">' + stars + '</div>' +
    (S.me.plan.live_alerts > 0 ? '<p class="note">' + th('market.watch_live') + '</p>' : '') + '</div>';
}
async function mkMovers() {
  var st = mk(), M = await api('/api/market/movers?window=' + encodeURIComponent(st.win));
  var lists = ['gainers', 'losers', 'active', 'volatile'].map(function (k) {
    var rows = M[k].map(function (r) {
      var v = k === 'active' ? mval('open_interest', r.value) : k === 'volatile' ? r.value.toFixed(2) + '%' : '';
      return '<tr><td>' + mkSym(r.symbol) + '</td><td class="r">' + mkNum(r.price) + '</td><td class="r ' + mkCls(r.change) + '">' + mkPct(r.change) + '</td><td class="r">' + esc(v) + '</td></tr>';
    }).join('');
    var note = k === 'active' ? '<p class="note">' + th('market.list.active_note') + '</p>' : k === 'volatile' ? '<p class="note">' + th('market.list.volatile_note') + '</p>' : '';
    return '<div class="card"><h2>' + th(MK_LIST[k]) + '</h2>' + note + (rows ? '<div class="tablewrap"><table class="mk"><tbody>' + rows + '</tbody></table></div>' : '<p class="note">' + th('market.none') + '</p>') + '</div>';
  }).join('');
  return mkHead() + '<div class="card"><h2>' + th('market.movers') + '</h2>' + mkChips(MK_WINDOWS, st.win, 'mk-win', 'win') +
    '<p class="note">' + th('market.open_chart') + '</p><div id="msg" class="err" role="alert"></div></div>' + lists;
}
function mkReadFilters() {
  var st = mk();
  Array.prototype.forEach.call(document.querySelectorAll('input[data-fidx]'), function (x) {
    var f = st.filters[Number(x.dataset.fidx)];
    if (f) f.params[x.dataset.pname] = x.value === '' ? null : Number(x.value);
  });
}
function mkNumInput(attr, idx, p, value) {
  return '<label class="sub">' + esc(p.label) + ' <span class="note">(' + th('market.s.range', { min: p.min, max: p.max, def: p.default }) + ')</span>' +
    '<input type="number" inputmode="decimal" data-' + attr + '="' + idx + '" data-pname="' + esc(p.name) + '" value="' + esc(value) + '" min="' + p.min + '" max="' + p.max + '" step="' + (p.kind === 'int' ? 1 : 'any') + '"></label>';
}
async function mkScreener() {
  var st = mk(), tfs = mkTfs();
  if (!st.stf || tfs.indexOf(st.stf) < 0) st.stf = tfs[0];
  var C = await api('/api/market/screener');
  st.cat = {};
  C.filters.forEach(function (f) { st.cat[f.key] = f; });
  var editor = st.filters.map(function (f, i) {
    var sp = st.cat[f.key];
    if (!sp) return '';
    return '<div class="mkf"><div class="n">' + esc(sp.name) + '</div><div class="note">' + esc(sp.text) + '</div><div class="row">' +
      sp.params.map(function (p) { return mkNumInput('fidx', i, p, f.params[p.name]); }).join('') + '</div>' +
      '<div class="btns"><button class="btn alt" data-act="mk-fdel" data-i="' + i + '">' + th('market.s.remove') + '</button></div></div>';
  }).join('');
  var opts = C.filters.map(function (f) { return '<option value="' + esc(f.key) + '">' + esc(f.name) + '</option>'; }).join('');
  var res = '';
  if (st.res) {
    res = st.res.rows.length ? '<p class="note">' + th('market.s.found', { n: st.res.rows.length, total: st.res.looked_at }) + '</p>' + mkTable(st.res.rows, st.res.tf) + '<p class="note">' + th('market.open_chart') + '</p>' : '<p class="note">' + th('market.s.nomatch') + '</p>';
  }
  var saved = C.saved.map(function (s) {
    return '<div class="pat"><div><span class="n">' + esc(s.name) + '</span> <span class="sub">' + esc(s.tf) + ' · ' + s.filters.length + '</span></div>' +
      (s.alert ? '<div class="note">' + th('market.s.alert_is_on') + '</div>' : '') +
      '<div class="btns"><button class="btn alt" data-act="mk-sload" data-id="' + s.id + '">' + th('market.s.load') + '</button>' +
      '<button class="btn alt" data-act="mk-salert" data-id="' + s.id + '" data-on="' + (s.alert ? 0 : 1) + '">' + th(s.alert ? 'market.s.alert_off' : 'market.s.alert_on') + '</button>' +
      '<button class="btn alt" data-act="mk-sdel" data-id="' + s.id + '">' + th('market.s.delete') + '</button></div></div>';
  }).join('');
  return mkHead() + '<div class="card"><h2>' + th('market.screener') + '</h2><p class="note">' + th('market.s.help') + '</p>' +
    '<div class="sub">' + th('market.tf') + '</div>' + mkChips(tfs, st.stf, 'mk-stf', 'tf') +
    (editor || '<p class="note">' + th('market.s.none') + '</p>') +
    '<label class="sub" for="mk-fadd">' + th('market.s.add') + '</label><select id="mk-fadd">' + opts + '</select>' +
    '<div class="btns"><button class="btn alt" data-act="mk-fadd">' + th('market.s.add_button') + '</button><button class="btn" data-act="mk-run">' + th('market.s.run') + '</button></div>' +
    '<div id="msg" class="err" role="alert"></div>' + res + '</div>' +
    '<div class="card"><h2>' + th('market.s.save') + '</h2><div class="lrow"><input id="mk-sname" type="text" maxlength="30" placeholder="' + th('market.s.name') + '"><button class="btn alt" data-act="mk-ssave">' + th('market.s.save') + '</button></div>' +
    '<div class="sub">' + th('market.s.saved', { n: C.saved.length, max: C.max }) + '</div>' + (saved || '<p class="note">' + th('market.s.saved_none') + '</p>') + '</div>';
}
function mkAlertRow(a) {
  var p = a.params, vars = { sym: a.symbol, level: p.level, tf: a.tf, n: p.n, list: p.list ? tx(MK_LIST[p.list]) : '', window: p.window, pct: p.pct };
  var always = a.kind === 'top_enter' || a.kind === 'move_any';
  var val = a.fired_value == null ? '' : (a.kind.indexOf('rsi') === 0 ? a.fired_value.toFixed(1) : px(a.fired_value));
  var state = a.active ? tx(always ? 'market.a.watching' : 'market.a.waiting') : a.expired ? tx('extras.expired') : tx('market.a.fired', { time: new Date(a.fired_at * 1000).toLocaleString(), value: val });
  return '<div class="pat"><div><span class="n">' + esc(tx(MK_ROW[a.kind], vars)) + '</span></div><div class="det">' + esc(state) + '</div>' + extrasLines(a) +
    '<div class="btns"><button class="btn alt" data-act="mk-adel" data-id="' + a.id + '">' + th('market.a.delete') + '</button></div></div>';
}
async function mkAlerts() {
  var st = mk(), A = await api('/api/market/alerts');
  if (!A.kinds[st.akind]) st.akind = 'high24';
  var k = A.kinds[st.akind];
  function sel(id, vals, labelFn, pick) { return '<select id="' + id + '">' + vals.map(function (v) { return '<option value="' + esc(v) + '"' + (v === pick ? ' selected' : '') + '>' + (labelFn ? labelFn(v) : esc(v)) + '</option>'; }).join('') + '</select>'; }
  var kinds = '<select id="mk-akind" data-act="mk-akind">' + Object.keys(MK_KIND).filter(function (x) { return A.kinds[x]; }).map(function (x) {
    return '<option value="' + x + '"' + (x === st.akind ? ' selected' : '') + '>' + th(MK_KIND[x]) + '</option>';
  }).join('') + '</select>';
  var form = '<label class="sub" for="mk-akind">' + th('market.a.kind') + '</label>' + kinds +
    (k.symbol ? '<label class="sub" for="mk-apair">' + th('market.a.pair') + '</label>' + sel('mk-apair', A.pairs) : '') +
    (k.tf ? '<label class="sub" for="mk-atf">' + th('market.a.tf') + '</label>' + sel('mk-atf', A.tfs) : '') +
    (k.window ? '<label class="sub" for="mk-awin">' + th('market.a.window') + '</label>' + sel('mk-awin', A.windows, null, '24h') : '') +
    (k.list ? '<label class="sub" for="mk-alist">' + th('market.a.list') + '</label>' + sel('mk-alist', A.lists, function (v) { return th(MK_LIST[v]); }) : '') +
    k.params.map(function (p, i) { return mkNumInput('apidx', i, p, p.default); }).join('') + extrasForm('mka', A);
  return mkHead() + '<div class="card"><h2>' + th('market.alerts') + '</h2><p class="note">' + th('market.a.help') + '</p>' + form +
    '<div id="msg" class="err" role="alert"></div><div class="btns"><button class="btn" data-act="mk-aadd">' + th('market.a.add') + '</button></div>' +
    '<p class="note">' + th('market.a.count', { n: A.used, max: A.max }) + '</p></div>' +
    (A.alerts.length ? '<div class="card"><h2>' + th('market.a.yours') + '</h2>' + A.alerts.map(mkAlertRow).join('') + '</div>' : '');
}
async function marketView() {
  if (!S.me.plan.market) return '<div class="card"><p class="note">' + th('market.locked') + '</p></div>';
  var v = mk().view;
  return v === 'movers' ? mkMovers() : v === 'screener' ? mkScreener() : v === 'alerts' ? mkAlerts() : mkWatch();
}
async function mkAct(name, el) {
  var st = mk();
  if (name === 'mk-view') { st.view = el.dataset.view; renderMain(); }
  else if (name === 'mk-tf') { st.tf = el.dataset.tf; renderMain(); }
  else if (name === 'mk-win') { st.win = el.dataset.win; renderMain(); }
  else if (name === 'mk-stf') { mkReadFilters(); st.stf = el.dataset.tf; st.res = null; renderMain(); }
  else if (name === 'mk-sort') { st.sort = { col: el.dataset.col, dir: st.sort.col === el.dataset.col ? -st.sort.dir : 1 }; renderMain(); }
  else if (name === 'mk-star') { await api('/api/market/watchlist', { body: { symbol: el.dataset.sym, on: el.dataset.on === '1' } }); renderMain(); }
  else if (name === 'mk-chart') {
    S.chart = S.chart || { type: 'candles', tf: null, focus: null, ind: [] };
    S.chart.sym = el.dataset.sym; S.chart.tf = el.dataset.tf; S.chart.focus = null; S.tab = 'chart'; S.page = null; render(); window.scrollTo(0, 0);
  }
  else if (name === 'mk-fadd') {
    mkReadFilters();
    var key = $('#mk-fadd').value, sp = st.cat && st.cat[key];
    if (sp) { var d = {}; sp.params.forEach(function (p) { d[p.name] = p.default; }); st.filters.push({ key: key, params: d }); st.res = null; renderMain(); }
  }
  else if (name === 'mk-fdel') { mkReadFilters(); st.filters.splice(Number(el.dataset.i), 1); st.res = null; renderMain(); }
  else if (name === 'mk-run') {
    mkReadFilters();
    st.res = await api('/api/market/screener/run', { body: { tf: st.stf, filters: st.filters } });
    renderMain();
  }
  else if (name === 'mk-ssave') {
    mkReadFilters();
    await api('/api/market/screener/save', { body: { name: $('#mk-sname').value, tf: st.stf, filters: st.filters } });
    renderMain();
  }
  else if (name === 'mk-sload') {
    var C = await api('/api/market/screener'), s = C.saved.filter(function (x) { return String(x.id) === el.dataset.id; })[0];
    if (s) { st.filters = JSON.parse(JSON.stringify(s.filters)); st.stf = s.tf; st.res = null; renderMain(); }
  }
  else if (name === 'mk-sdel') { await api('/api/market/screener/delete', { body: { id: Number(el.dataset.id) } }); renderMain(); }
  else if (name === 'mk-salert') { await api('/api/market/screener/alert', { body: { id: Number(el.dataset.id), on: el.dataset.on === '1' } }); renderMain(); }
  else if (name === 'mk-aadd') {
    var A = await api('/api/market/alerts'), k = A.kinds[st.akind], body = { kind: st.akind, params: {} };
    if (k.symbol) body.symbol = $('#mk-apair').value;
    if (k.tf) body.tf = $('#mk-atf').value;
    if (k.window) body.params.window = $('#mk-awin').value;
    if (k.list) body.params.list = $('#mk-alist').value;
    Array.prototype.forEach.call(document.querySelectorAll('input[data-apidx]'), function (x) { body.params[x.dataset.pname] = x.value === '' ? null : Number(x.value); });
    await api('/api/market/alerts', { body: extrasBody('mka', body) });
    renderMain();
  }
  else if (name === 'mk-adel') { await api('/api/market/alerts/delete', { body: { id: Number(el.dataset.id) } }); renderMain(); }
}

async function renderMain() {
  var el = $('#main');
  if (!el || !S.me) return;
  if (guideOn()) { setMain(guideView()); return; }
  try {
    if (S.tab === 'now') { drawNow(); }
    else if (S.tab === 'history') { setMain(tabHead('history') + (await historyView())); }
    else if (S.tab === 'live') { setMain(await liveView()); }
    else if (S.tab === 'futures') { setMain(await futuresView()); }
    else if (S.tab === 'whales') { setMain(await whalesView()); }
    else if (S.tab === 'news') { setMain(await newsView()); }
    else if (S.tab === 'calendar') { setMain(await calendarView()); }
    else if (S.tab === 'rules') { setMain(await rulesView()); }
    else if (S.tab === 'strategy') { setMain(await strategyView()); }
    else if (S.tab === 'chart') { setMain(tabHead('chart') + (await chartView())); mountChart(); }
    else if (S.tab === 'market') { setMain(await marketView()); }
    else if (S.tab === 'backtest') { setMain(await backtestView()); btDraw(); }
    else if (S.tab === 'mock') { setMain(await mockView()); mtPoll(); }
    else if (S.tab === 'request') { setMain(requestView()); }
    else if (S.tab === 'admin' && S.me.admin) { setMain(await adminView()); }
    else if (S.tab === 'alerts') { await refreshPushLocal(); await loadEmail(); setMain(tabHead('alerts') + alertsView()); }
    else {
      S.al = null;
      if (S.me.plan && S.me.plan.alerts) { var alr = await api('/api/my-alerts'); S.al = { cat: alr, draft: alr.items.slice() }; }
      try { S.aff = await api('/api/affiliate'); } catch (_) { S.aff = null; }
      setMain(tabHead('settings') + (await billingCard()) + settingsView() + affCard());
    }
  } catch (e) { if (!e.silent) setMain('<p class="err">' + esc(e.message) + '</p>'); }
}

function render() {
  var root = $('#app');
  if (!S.me) { root.innerHTML = authView(); return; }
  if (!S.pair || S.me.pairs.indexOf(S.pair) < 0) S.pair = S.me.pairs[0];
  root.innerHTML = shell();
  if (S.latest) { var n = $('#now'); if (n) n.textContent = S.latest.now_label; }
  if (S.me.ack && S.me.ack.needed) { showGate(); return; }       // nothing is loaded until the disclaimer is accepted
  if (S.me.guide && !S.guideOff) { $('#main').innerHTML = guideView(); return; }
  renderMain();
}

/* ---------------------------------------------------------------- Email alerts box (Alerts tab) */
var EM_KIND = { signal: 'email.kind.signal', live: 'email.kind.live', market: 'email.kind.market', rule: 'email.kind.rule', strategy: 'email.kind.strategy', news: 'email.kind.news', whale: 'email.kind.whale', calendar: 'email.kind.calendar', mock: 'email.kind.mock' };
var EM_MODE = { now: 'email.mode.now', daily: 'email.mode.daily' };
function emHour(h) {
  var d = new Date(Date.UTC(2000, 0, 1, h));
  return (h < 10 ? '0' : '') + h + ':00 UTC (' + d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) + ')';
}
async function loadEmail() {
  S.email = null;
  if (S.me && S.me.plan && S.me.plan.email) { try { S.email = await api('/api/email'); } catch (err) { S.email = null; } }
}
function emailBox() {
  var m = S.me, e = S.email;
  if (!m.plan || !m.plan.email || !e || !e.allowed) return '';
  var h = '<div class="card"><h2>' + th('email.title') + '</h2>';
  if (!e.ready) return h + '<p class="note">' + th('email.off_server') + '</p></div>';
  h += '<p class="note">' + th('email.help') + '</p>';
  if (!e.address || !e.confirmed || S.emChange) {
    h += (e.address && !e.confirmed ? '<p class="banner">' + th('email.waiting', { address: e.address }) + '</p>' : '') +
      '<label class="sub" for="em-addr">' + th('email.address') + '</label><input type="text" id="em-addr" inputmode="email" autocomplete="email" maxlength="254" value="' + esc(e.address || m.email) + '">' +
      '<div class="btns"><button class="btn" data-act="em-address">' + th(e.address ? 'email.change' : 'email.add') + '</button>' +
      (e.address && !e.confirmed ? '<button class="btn alt" data-act="em-resend">' + th('email.resend') + '</button>' : '') +
      (e.address ? '<button class="btn alt" data-act="em-remove">' + th('email.remove') + '</button>' : '') +
      (S.emChange ? '<button class="btn alt" data-act="em-cancel">' + th('email.cancel') + '</button>' : '') + '</div></div>';
    return h;
  }
  h += '<p class="note">' + th('email.address_is', { address: e.address }) + '</p>' +
    '<label class="line"><input type="checkbox" id="em-on"' + (e.enabled ? ' checked' : '') + '><span>' + th('email.send') + '</span></label>' +
    '<h3>' + th('email.kinds') + '</h3><div class="checks">' + e.all_kinds.map(function (k) {
      return '<label><input type="checkbox" name="em-kind" value="' + esc(k) + '"' + (e.kinds.indexOf(k) >= 0 ? ' checked' : '') + '>' + th(EM_KIND[k]) + '</label>';
    }).join('') + '</div>' +
    '<h3>' + th('email.only') + '</h3><p class="note">' + th('email.only_help') + '</p><div class="checks">' + e.own_pairs.map(function (p) {
      return '<label><input type="checkbox" name="em-pair" value="' + esc(p) + '"' + (e.pairs && e.pairs.indexOf(p) >= 0 ? ' checked' : '') + '>' + esc(symLabel(p)) + '</label>';
    }).join('') + e.own_tfs.map(function (t) {
      return '<label><input type="checkbox" name="em-tf" value="' + esc(t) + '"' + (e.tfs && e.tfs.indexOf(t) >= 0 ? ' checked' : '') + '>' + esc(t) + '</label>';
    }).join('') + '</div>' +
    '<label class="sub" for="em-mode">' + th('email.how') + '</label><select id="em-mode" data-act="em-mode">' +
    ['now', 'daily'].map(function (k) { return '<option value="' + k + '"' + (e.mode === k ? ' selected' : '') + '>' + th(EM_MODE[k]) + '</option>'; }).join('') + '</select>' +
    '<div id="em-hour-row"' + (e.mode === 'daily' ? '' : ' class="hide"') + '><label class="sub" for="em-hour">' + th('email.hour') + '</label><select id="em-hour">' +
    Array.apply(null, { length: 24 }).map(function (_, i) { return '<option value="' + i + '"' + (e.hour === i ? ' selected' : '') + '>' + esc(emHour(i)) + '</option>'; }).join('') + '</select></div>' +
    '<p class="note">' + th('email.limit', { n: e.per_day, sent: e.sent_today, waiting: e.queued }) + '</p>' +
    '<div class="btns"><button class="btn" data-act="em-save">' + th('email.save') + '</button><button class="btn alt" data-act="em-address-new">' + th('email.change') + '</button>' +
    '<button class="btn alt" data-act="em-remove">' + th('email.remove') + '</button></div></div>';
  return h;
}
async function emAct(name) {
  var r, e = S.email, said = 'email.saved';
  if (name === 'em-address-new' || name === 'em-cancel') { S.emChange = name === 'em-address-new'; await renderMain(); return; }
  if (name === 'em-address') { r = await api('/api/email/address', { body: { address: $('#em-addr').value } }); said = 'email.confirm_sent'; }
  else if (name === 'em-resend') { r = await api('/api/email/resend', { body: {} }); said = 'email.confirm_sent'; }
  else if (name === 'em-remove') { r = await api('/api/email/remove', { body: {} }); said = 'email.removed'; }
  else if (name === 'em-save') {
    r = await api('/api/email/settings', { body: { enabled: $('#em-on').checked, mode: $('#em-mode').value, hour: Number($('#em-hour').value), kinds: checked('em-kind'), pairs: checked('em-pair'), tfs: checked('em-tf') } });
  } else return;
  S.email = r; S.emChange = false;
  await renderMain(); say(tx(said), true);
}

/* ---------------------------------------------------------------- Mock Trade tab (pretend trades that run live on the server; show-only) */
var MT_REASON = { stop: 'bt.reason.stop', trail: 'bt.reason.trail', target: 'bt.reason.target', opposite: 'bt.reason.opposite', time: 'bt.reason.time', liquidated: 'mock.reason.liquidated', manual: 'mock.reason.manual' };
var MT_NUM = ['margin', 'lev', 'sl', 'tp', 'trail', 'hold', 'fee_pct', 'slip_pct'];
function mt() { if (!S.mock) S.mock = { cat: null, st: null, shared: [], admin: null, edit: null, ask: null, timer: null }; return S.mock; }
function mtMoney(v) { return v === null || v === undefined ? '–' : Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
function mtSigned(v) { return v === null || v === undefined ? '–' : (v > 0 ? '+' : '') + mtMoney(v); }
function mtPx(v) { return v === null || v === undefined ? '–' : px(v); }
function mtStat(labelKey, html, cls) { return '<div class="stat"><span>' + thl(labelKey) + '</span><b class="' + (cls || '') + '">' + html + '</b></div>'; }
function mtSourceOf(f) {
  if (f.kind === 'strategy') {
    var p = {}, mine = f.sparams[f.skey] || {};
    Object.keys(mine).forEach(function (k) { if (String(mine[k]).trim() !== '') p[k] = Number(numText(mine[k])); });
    return { kind: 'strategy', key: f.skey, params: p };
  }
  if (f.kind === 'rule') return { kind: 'rule', id: f.rid };
  return { kind: 'signal', family: f.family, bias: f.bias, word: f.word };
}
function mtBlank(cat, n, s) {
  var f, so = s ? s.source : null, strat = cat.strategies.length ? cat.strategies[0].key : '', rid = cat.rules.length ? cat.rules[0].id : null;
  f = {
    slot: n, isNew: !s, name: s ? s.name : '', symbol: s ? s.symbol : (cat.own_pairs.indexOf(S.pair) >= 0 ? S.pair : cat.own_pairs[0]), tf: s ? s.tf : cat.own_tfs[0],
    kind: so ? so.kind : 'signal', family: so && so.kind === 'signal' ? so.family : 'Any', bias: so && so.kind === 'signal' ? so.bias : 'any', word: so && so.kind === 'signal' ? so.word : '',
    skey: so && so.kind === 'strategy' ? so.key : strat, sparams: {}, rid: so && so.kind === 'rule' ? so.id : rid,
    o: JSON.parse(JSON.stringify(s ? s.opts : cat.defaults)), balance: s ? s.start_balance : cat.default_balance, share: s ? s.share : false, show: s ? s.show_results : false, orig: ''
  };
  if (so && so.kind === 'strategy') { f.sparams[so.key] = {}; Object.keys(so.params || {}).forEach(function (k) { f.sparams[so.key][k] = String(so.params[k]); }); }
  f.orig = JSON.stringify(mtSourceOf(f));
  return f;
}
function mtRead() {
  var m = mt(), f = m.edit && m.edit.f, o;
  if (!f || !$('#mt-sym')) return;
  f.name = $('#mt-name').value; f.symbol = $('#mt-sym').value; f.tf = $('#mt-tf').value; f.kind = $('#mt-kind').value;
  if ($('#mt-fam')) { f.family = $('#mt-fam').value; f.bias = $('#mt-bias').value; f.word = $('#mt-word').value; }
  if ($('#mt-skey')) {
    f.skey = $('#mt-skey').value;
    Array.prototype.forEach.call(document.querySelectorAll('input[data-mp]'), function (i) { f.sparams[f.skey] = f.sparams[f.skey] || {}; f.sparams[f.skey][i.dataset.mp] = i.value; });
  }
  if ($('#mt-rid')) f.rid = Number($('#mt-rid').value);
  o = f.o;
  ['side', 'sl_mode', 'tp_mode', 'trail_mode'].forEach(function (k) { o[k] = $('#mt-o-' + k).value; });
  MT_NUM.forEach(function (k) { o[k] = Number(numText($('#mt-o-' + k).value)); });
  ['opposite', 'alert_open', 'alert_close'].forEach(function (k) { o[k] = $('#mt-o-' + k).checked; });
  if ($('#mt-balance')) f.balance = Number(numText($('#mt-balance').value));
  f.share = $('#mt-share').checked; f.show = $('#mt-show').checked && f.share;
}
function mtDist(key, labelKey, o, modes) {
  var id = 'mt-o-' + key;
  return '<div class="cols"><div><label class="sub" for="' + id + '_mode">' + thl(labelKey) + '</label><select id="' + id + '_mode">' + btOpt(modes, o[key + '_mode'], function (v) { return tx(BT_DIST[v]); }) + '</select></div>' +
    '<div>' + btNum(id, thl('bt.size'), o[key], '') + '</div></div>';
}
function mtFormHtml() {
  var m = mt(), e = m.edit, f = e.f, c = m.cat, o = f.o, src = '';
  if (f.kind === 'signal') {
    src = '<div class="cols"><div><label class="sub" for="mt-fam">' + th('rules.family') + '</label><select id="mt-fam">' +
      btOpt(['Any'].concat(c.families), f.family, function (v) { return v === 'Any' ? tx('rules.any_family') : v; }) + '</select></div>' +
      '<div><label class="sub" for="mt-bias">' + th('rules.direction') + '</label><select id="mt-bias">' + btOpt(c.bias, f.bias, function (v) { return tx(BIAS_WORD[v]); }) + '</select></div></div>' +
      '<label class="sub" for="mt-word">' + th('rules.word') + '</label><input type="text" id="mt-word" maxlength="' + c.word_max + '" autocomplete="off" value="' + esc(f.word) + '">';
  } else if (f.kind === 'strategy') {
    var st = c.strategies.filter(function (s) { return s.key === f.skey; })[0] || c.strategies[0];
    src = '<label class="sub" for="mt-skey">' + th('bt.strategy') + '</label><select id="mt-skey" data-act="mt-redraw">' +
      c.strategies.map(function (s) { return '<option value="' + esc(s.key) + '"' + (s.key === st.key ? ' selected' : '') + '>' + esc(s.name) + '</option>'; }).join('') + '</select>' +
      '<div class="det">' + esc(st.text) + '</div><p class="note">' + th('mock.numbers_help') + '</p>' +
      st.params.map(function (p) {
        var mine = (f.sparams[st.key] || {})[p.name];
        return '<label class="sub">' + esc(p.label) + ' <span class="note">(' + p.min + ' – ' + p.max + ', ' + th('strategy.default') + ' ' + p.default + ')</span>' +
          '<input type="text" inputmode="decimal" data-mp="' + esc(p.name) + '" value="' + esc(mine === undefined ? p.default : mine) + '" autocomplete="off"></label>';
      }).join('');
  } else {
    src = c.rules.length ? '<label class="sub" for="mt-rid">' + th('bt.rule') + '</label><select id="mt-rid">' + btOpt(c.rules.map(function (r) { return r.id; }), f.rid, function (v) {
      return c.rules.filter(function (r) { return r.id === v; })[0].name;
    }) + '</select>' : '<p class="note">' + th('bt.no_rules') + '</p>';
  }
  var kinds = ['signal'].concat(c.strategies.length ? ['strategy'] : [], ['rule']);
  return '<div class="card"><h2>' + th('mock.slot', { n: f.slot }) + tip('slot') + '</h2>' +
    '<label class="sub" for="mt-name">' + th('mock.name') + '</label><input type="text" id="mt-name" maxlength="' + c.name_max + '" autocomplete="off" value="' + esc(f.name) + '">' +
    '<div class="cols"><div><label class="sub" for="mt-sym">' + th('bt.pair') + '</label><select id="mt-sym">' + btOpt(c.own_pairs, f.symbol, symLabel) + '</select></div>' +
    '<div><label class="sub" for="mt-tf">' + th('bt.tf') + '</label><select id="mt-tf">' + btOpt(c.own_tfs, f.tf, function (v) { return v; }) + '</select></div></div>' +
    '<label class="sub" for="mt-kind">' + th('mock.source') + '</label><select id="mt-kind" data-act="mt-redraw">' + btOpt(kinds, f.kind, function (v) { return tx(BT_KIND[v]); }) + '</select>' + src +
    '<hr class="sep"><h3>' + th('mock.money') + '</h3>' +
    (f.isNew ? btNum('mt-balance', th('mock.balance'), f.balance, '(' + c.bounds.balance[0] + ' – ' + c.bounds.balance[1] + ')') : '') +
    btNum('mt-o-margin', thl('mock.margin'), o.margin, '(' + c.bounds.margin[0] + ' – ' + c.bounds.margin[1] + ')') +
    (String(f.symbol).slice(-5) === '.SPOT' ? '<p class="note">' + th('mock.spot_note') + '</p>' : '') +
    btNum('mt-o-lev', thl('mock.lev'), o.lev, '(' + c.bounds.lev[0] + ' – ' + c.bounds.lev[1] + ')') +
    btNum('mt-o-fee_pct', thl('bt.fee'), o.fee_pct, '(0 – ' + c.bounds.fee_pct[1] + ')') + btNum('mt-o-slip_pct', thl('bt.slip'), o.slip_pct, '(0 – ' + c.bounds.slip_pct[1] + ')') +
    '<hr class="sep"><h3>' + th('bt.trade') + '</h3>' +
    '<label class="sub" for="mt-o-side">' + th('bt.side') + '</label><select id="mt-o-side">' + btOpt(c.sides, o.side, function (v) { return tx(BT_SIDE[v]); }) + '</select>' +
    mtDist('sl', 'bt.stop', o, c.sl_modes) + mtDist('tp', 'bt.target', o, c.tp_modes) + mtDist('trail', 'bt.trail', o, c.tr_modes) +
    btNum('mt-o-hold', thl('mock.hold'), o.hold, '(' + c.bounds.hold[0] + ' – ' + c.bounds.hold[1] + ')') +
    '<label class="line"><input type="checkbox" id="mt-o-opposite"' + (o.opposite ? ' checked' : '') + '> ' + th('bt.opposite') + '</label>' +
    '<hr class="sep"><h3>' + th('mock.alerts') + '</h3>' +
    '<label class="line"><input type="checkbox" id="mt-o-alert_open"' + (o.alert_open ? ' checked' : '') + '> ' + th('mock.alert_open') + '</label>' +
    '<label class="line"><input type="checkbox" id="mt-o-alert_close"' + (o.alert_close ? ' checked' : '') + '> ' + th('mock.alert_close') + '</label>' +
    '<hr class="sep"><h3>' + th('mock.sharing') + '</h3>' +
    (f.kind === 'rule' ? '<p class="note">' + th('mock.share_rule') + '</p>' : '') +
    '<label class="line"><input type="checkbox" id="mt-share" data-act="mt-redraw"' + (f.share && f.kind !== 'rule' ? ' checked' : '') + (f.kind === 'rule' ? ' disabled' : '') + '> ' + thl('mock.share') + '</label>' +
    '<label class="line"><input type="checkbox" id="mt-show"' + (f.show && f.share && f.kind !== 'rule' ? ' checked' : '') + (f.share && f.kind !== 'rule' ? '' : ' disabled') + '> ' + th('mock.show') + '</label>' +
    '<div id="msg" class="err" role="alert"></div>' +
    '<div class="btns"><button class="btn" data-act="mt-save">' + th('mock.save') + '</button><button class="btn alt" data-act="mt-cancel">' + th('mock.cancel') + '</button></div></div>';
}
function mtTermsHtml() {
  return '<div class="card"><h2>' + th('mock.terms_title') + '</h2><ul><li>' + th('mock.terms_1') + '</li><li>' + th('mock.terms_2') + '</li><li>' + th('mock.terms_3') + '</li><li>' + th('mock.terms_4') + '</li></ul>' +
    '<div class="btns"><button class="btn" data-act="mt-accept">' + th('mock.accept') + '</button></div></div>';
}
function mtOpenHtml(s) {
  var t = s.open;
  if (!t) return '<p class="note">' + th('mock.none_open') + '</p>';
  return '<div class="pat"><div class="n">' + th('mock.open') + ': ' + th(t.side > 0 ? 'bt.long' : 'bt.short') + ' ' + esc(symLabel(t.symbol)) + ' ' + esc(t.tf) + ' · ' + esc(t.label) + '</div><div class="stats">' +
    mtStat('bt.col.entry', esc(mtPx(t.entry))) + mtStat('mock.now', esc(mtPx(t.price))) + mtStat('mock.pnl', esc(mtSigned(t.pnl)) + (t.pnl_pct === undefined || t.pnl_pct === null ? '' : ' (' + esc(Number(t.pnl_pct).toFixed(1)) + '%)'), btCls(t.pnl)) +
    mtStat('bt.stop', esc(mtPx(t.stop))) + mtStat('bt.target', esc(mtPx(t.tp))) + mtStat('bt.trail', esc(mtPx(t.trail))) + mtStat('mock.liq', esc(mtPx(t.liq))) +
    mtStat('mock.margin_lev', esc(mtMoney(t.margin)) + ' × ' + t.lev) + mtStat('bt.col.bars', String(t.bars)) + '</div>' +
    '<div class="btns"><button class="btn alt" data-act="mt-close" data-slot="' + s.slot + '">' + th('mock.close_now') + '</button></div></div>';
}
function mtStatsHtml(st) {
  if (!st.trades) return '<p class="note">' + th('mock.no_trades') + '</p>';
  return '<div class="stats">' + mtStat('bt.s.trades', String(st.trades)) + mtStat('bt.s.win_rate', esc(btFmt(st.win_rate, 1)) + '%') + mtStat('bt.s.return', esc(mtSigned(st.return_pct)) + '%', btCls(st.return_pct)) +
    mtStat('bt.s.max_dd', esc(btFmt(st.max_dd_pct, 1)) + '%') + mtStat('bt.s.pf', esc(btFmt(st.profit_factor, 2))) + '</div>';
}
function mtTradesHtml(list) {
  if (!list || !list.length) return '';
  return '<div class="tablewrap"><table class="mk"><tr><th>' + th('bt.col.in') + '</th><th>' + th('bt.col.side') + '</th><th class="r">' + th('bt.col.entry') + '</th><th class="r">' + th('bt.col.exit') + '</th><th>' + th('bt.col.why') + '</th><th class="r">' + th('mock.col.pnl') + '</th></tr>' +
    list.map(function (t) {
      return '<tr><td>' + esc(new Date(t.t_in * 1000).toLocaleString()) + '</td><td>' + th(t.side > 0 ? 'bt.long' : 'bt.short') + '</td><td class="r">' + esc(mtPx(t.entry)) + '</td><td class="r">' + esc(mtPx(t.exit)) +
        '</td><td>' + th(MT_REASON[t.reason] || 'mock.reason.manual') + '</td><td class="r ' + btCls(t.pnl) + '">' + esc(mtSigned(t.pnl)) + '</td></tr>';
    }).join('') + '</table></div>';
}
function mtSlotHtml(n) {
  var m = mt(), s = m.st.slots.filter(function (x) { return x.slot === n; })[0];
  if (m.edit && m.edit.slot === n) return mtFormHtml();
  if (!s) return '<div class="card"><h2>' + th('mock.slot', { n: n }) + '</h2><p class="note">' + th('mock.empty') + '</p>' + (m.st.accepted ? '<div class="btns"><button class="btn" data-act="mt-new" data-slot="' + n + '">' + th('mock.setup') + '</button></div>' : '') + '</div>';
  var status = !s.active ? th('mock.status.paused') : s.on_list ? th('mock.status.running') : th('mock.status.off_list', { pair: s.symbol, tf: s.tf });
  var asking = m.ask && m.ask.slot === n;
  return '<div class="card"><h2>' + th('mock.slot', { n: n }) + (s.name ? ': ' + esc(s.name) : '') + tip('slot') + '</h2>' +
    '<p class="note">' + esc(s.symbol + ' ' + s.tf) + ' · ' + esc(s.source_text) + (s.source.kind === 'strategy' ? ' · ' + th(s.tailored ? 'mock.tailored' : 'mock.fixed') : '') + ' · ' + status +
    (s.share ? ' · ' + th(s.show_results ? 'mock.shared_results' : 'mock.shared_only') : '') + '</p>' +
    '<div class="stats">' + mtStat('mock.balance_now', esc(mtMoney(s.balance)), btCls(s.balance - s.start_balance)) + mtStat('mock.balance_start', esc(mtMoney(s.start_balance))) +
    mtStat('mock.margin_lev', esc(mtMoney(s.opts.margin)) + ' × ' + s.opts.lev) + '</div>' +
    mtOpenHtml(s) + mtStatsHtml(s.stats) + mtTradesHtml(s.trades) +
    (asking ? '<p class="banner">' + th(m.ask.what === 'reset' ? 'mock.sure_reset' : 'mock.sure_delete') + '</p><div class="btns"><button class="btn" data-act="mt-yes">' + th('mock.yes') + '</button><button class="btn alt" data-act="mt-no">' + th('mock.no') + '</button></div>' :
      '<div class="btns"><button class="btn alt" data-act="mt-edit" data-slot="' + n + '">' + th('mock.edit') + '</button>' +
      '<button class="btn alt" data-act="mt-toggle" data-slot="' + n + '">' + th(s.active ? 'mock.pause' : 'mock.resume') + '</button>' +
      '<button class="btn alt" data-act="mt-ask" data-slot="' + n + '" data-what="reset">' + th('mock.reset') + '</button>' +
      '<button class="btn alt" data-act="mt-ask" data-slot="' + n + '" data-what="delete">' + th('mock.delete') + '</button></div>') + '</div>';
}
function mtSharedHtml() {
  var m = mt(), c = m.cat, used = m.st.slots.map(function (s) { return s.slot; });
  var free = Array.apply(null, { length: c.max }).map(function (_, i) { return i + 1; }).filter(function (n) { return used.indexOf(n) < 0; });
  var h = '<div class="card"><h2>' + th('mock.shared_title') + '</h2><p class="note">' + th('mock.shared_help') + '</p>';
  if (!m.shared.length) return h + '<p class="note">' + th('mock.shared_none') + '</p></div>';
  m.shared.forEach(function (x) {
    var o = x.opts, bits = [th(BT_SIDE[o.side]), o.lev + '×', mtMoney(o.margin)];
    ['sl', 'tp', 'trail'].forEach(function (k) { if (o[k + '_mode'] !== 'none') bits.push(th('bt.' + (k === 'sl' ? 'stop' : k === 'tp' ? 'target' : 'trail')) + ' ' + esc(o[k]) + ' ' + th(BT_DIST[o[k + '_mode']])); });
    h += '<div class="pat"><div class="n">' + esc(x.name || x.symbol) + ' · ' + esc(x.symbol + ' ' + x.tf) + (x.mine ? ' · ' + th('mock.yours') : ' · ' + esc(x.trader)) + '</div>' +
      '<div class="det">' + esc(x.source_text) + (x.source.kind === 'strategy' ? ' · ' + th(x.tailored ? 'mock.tailored' : 'mock.fixed') : '') + '</div><div class="det">' + bits.join(' · ') + ' · ' + th('mock.copies', { n: x.copies }) + '</div>';
    if (x.results) {
      var s = x.results.stats;
      h += '<div class="det">' + th('bt.s.trades') + ' ' + s.trades + ' · ' + th('bt.s.win_rate') + ' ' + esc(btFmt(s.win_rate, 1)) + '% · ' + th('bt.s.return') + ' ' + esc(mtSigned(s.return_pct)) + '% · ' + th('bt.s.max_dd') + ' ' + esc(btFmt(s.max_dd_pct, 1)) + '%</div>';
      h += '<div class="det note">' + th('mock.shared_note') + '</div>';
    } else h += '<div class="det">' + th('mock.results_private') + '</div>';
    if (!x.mine) {
      h += free.length ? '<div class="cols"><div><select id="mt-copy-' + x.id + '">' + free.map(function (n) { return '<option value="' + n + '">' + th('mock.slot', { n: n }) + '</option>'; }).join('') + '</select></div>' +
        '<div><button class="btn alt" data-act="mt-copy" data-id="' + x.id + '">' + th('mock.copy') + '</button></div></div>' : '<p class="note">' + th('mock.no_free_slot') + '</p>';
    }
    h += '</div>';
  });
  return h + '</div>';
}
function mtAdminHtml() {
  var a = mt().admin;
  if (!a) return '';
  var h = '<div class="card"><h2>' + th('mock.admin_title') + '</h2><p class="note">' + th('mock.admin_summary', { people: a.people, active: a.active, open: a.open_trades, shared: a.shared }) + '</p>';
  if (!a.slots.length) return h + '<p class="note">' + th('mock.shared_none') + '</p></div>';
  return h + '<div class="tablewrap"><table class="mk"><tr><th>' + th('mock.admin_user') + '</th><th>' + th('mock.admin_slot') + '</th><th>' + th('bt.pair') + '</th><th>' + th('mock.source') + '</th><th class="r">' + th('mock.balance_now') + '</th><th class="r">' + th('bt.s.return') + '</th><th class="r">' + th('bt.s.trades') + '</th><th>' + th('mock.admin_state') + '</th><th></th></tr>' +
    a.slots.map(function (s) {
      var flags = [s.active ? th('mock.status.running') : th('mock.status.paused')];
      if (s.open) flags.push(th('mock.open'));
      if (s.share) flags.push(th(s.show_results ? 'mock.shared_results' : 'mock.shared_only'));
      if (s.copied_from) flags.push(th('mock.copied'));
      if (s.blocked) flags.push(th('mock.admin_blocked'));
      var acts = (s.share ? '<button class="btn alt" data-act="mt-unshare" data-id="' + s.id + '">' + th('mock.admin_unshare') + '</button> ' : '') +
        (s.email && !s.is_admin ? '<button class="btn alt" data-act="mt-block" data-uid="' + s.user_id + '" data-on="' + (s.blocked ? '0' : '1') + '">' + th(s.blocked ? 'mock.admin_unblock' : 'mock.admin_block') + '</button>' : '');
      return '<tr><td>' + esc(s.email) + '</td><td>' + s.slot + (s.name ? ' ' + esc(s.name) : '') + '</td><td>' + esc(s.symbol + ' ' + s.tf) + '</td><td>' + esc(s.source_text) + '</td><td class="r">' + esc(mtMoney(s.balance)) +
        '</td><td class="r ' + btCls(s.stats.return_pct) + '">' + esc(mtSigned(s.stats.return_pct)) + '%</td><td class="r">' + s.stats.trades + '</td><td>' + flags.join(', ') + '</td><td>' + acts + '</td></tr>';
    }).join('') + '</table></div></div>';
}
function mtHtml() {
  var m = mt(), c = m.cat, h = '<div class="card"><h2>' + th('mock.title') + '</h2><p class="note">' + th('mock.help') + '</p><p class="note">' + th('mock.how', { mmr: c.mmr_pct }) + '</p></div>';
  if (!m.st.accepted) h += mtTermsHtml();
  for (var n = 1; n <= c.max; n++) h += mtSlotHtml(n);
  return h + (m.st.accepted ? mtSharedHtml() : '') + mtAdminHtml();
}
function mtPoll() {
  var m = mt();
  if (m.timer) clearTimeout(m.timer);
  m.timer = setTimeout(async function () {
    m.timer = null;
    if (S.tab !== 'mock' || !S.me) return;
    var ae = document.activeElement;
    if (!m.edit && !m.ask && !(ae && /^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName))) {
      try { m.st = await api('/api/mock/state'); if (S.tab === 'mock' && !m.edit && !m.ask) setMain(mtHtml()); } catch (err) { /* try again next time */ }
    }
    if (S.tab === 'mock') mtPoll();
  }, 5000);
}

// ---------------------------------------------------------------- Admin: the numbers of each plan, promotions, people
var ADM_LABEL = {
  label: 'admin.f.label', max_pairs: 'admin.f.max_pairs', max_tfs: 'admin.f.max_tfs', min_tf: 'admin.f.min_tf', max_tf: 'admin.f.max_tf',
  edit_params: 'admin.f.edit_params', alert_slots: 'admin.f.alert_slots', live_alerts: 'admin.f.live_alerts', custom_rules: 'admin.f.custom_rules',
  market_alerts: 'admin.f.market_alerts', email_alerts: 'admin.f.email_alerts', email_per_day: 'admin.f.email_per_day',
  strategies: 'admin.f.strategies', chart: 'admin.f.chart', backtest: 'admin.f.backtest', replay: 'admin.f.replay', market: 'admin.f.market',
  futures: 'admin.f.futures', whales: 'admin.f.whales', news: 'admin.f.news', calendar: 'admin.f.calendar', requests: 'admin.f.requests',
  alert_extras: 'admin.f.alert_extras', live_range: 'admin.f.live_range', chart_ind_max: 'admin.f.chart_ind_max', chart_layouts: 'admin.f.chart_layouts',
  chart_drawings: 'admin.f.chart_drawings', backtest_saved: 'admin.f.backtest_saved', watchlist_pairs: 'admin.f.watchlist_pairs',
  screeners: 'admin.f.screeners', mock_slots: 'admin.f.mock_slots', history_items: 'admin.f.history_items', ads: 'admin.f.ads'
};
var ADM_GROUP = { alerts: 'admin.g.alerts', tabs: 'admin.g.tabs', extras: 'admin.g.extras' };
function adm() { if (!S.adm) S.adm = { v: null, people: null }; return S.adm; }
async function adminView() {
  var a = adm();
  a.v = await api('/api/admin/plans');
  a.people = await api('/api/admin/people');
  try { a.aff = await api('/api/admin/affiliate'); } catch (_) { a.aff = null; }
  try { a.price = await api('/api/admin/pricing'); } catch (_) { a.price = null; }
  return admHtml();
}
function admShow(kind, v) {
  if (kind === 'bool') return tx(v ? 'admin.on' : 'admin.off');
  if (v === null || v === undefined || v === '') return tx('admin.nolimit');
  return String(v);
}
function admField(plan, f, p) {
  var cur = p.now[f.key], base = p.base[f.key], kind = f.kind, chg = p.changed.indexOf(f.key) >= 0;
  var id = 'adm-' + plan + '-' + f.key, inp = '';
  if (kind === 'text') inp = '<input type="text" maxlength="24" id="' + id + '" data-plan="' + plan + '" data-key="' + f.key + '" data-kind="text" value="' + esc(cur) + '">';
  else if (kind === 'count' || kind === 'count_or_none') inp = '<input type="number" min="0" max="1000" step="1" id="' + id + '" data-plan="' + plan + '" data-key="' + f.key + '" data-kind="num" value="' + (cur === null || cur === undefined ? '' : esc(cur)) + '"' + (kind === 'count' ? '' : ' placeholder="' + esc(tx('admin.nolimit')) + '"') + '>';
  else if (kind === 'bool') inp = '<select id="' + id + '" data-plan="' + plan + '" data-key="' + f.key + '" data-kind="bool"><option value="1"' + (cur ? ' selected' : '') + '>' + th('admin.on') + '</option><option value="0"' + (cur ? '' : ' selected') + '>' + th('admin.off') + '</option></select>';
  else if (kind === 'tf') inp = '<select id="' + id + '" data-plan="' + plan + '" data-key="' + f.key + '" data-kind="tf"><option value="">' + th('admin.any') + '</option>' + adm().v.timeframes.map(function (t) { return '<option value="' + t + '"' + (cur === t ? ' selected' : '') + '>' + t + '</option>'; }).join('') + '</select>';
  return '<div class="adm-f' + (chg ? ' chg' : '') + '"><label for="' + id + '">' + th(ADM_LABEL[f.key]) + (chg ? ' <span class="adm-mark">' + th('admin.changed') + '</span>' : '') + '</label>' + inp +
    '<span class="note">' + th('admin.start_is', { v: admShow(kind, base) }) + '</span></div>';
}
function admStrat(plan, p, v) {
  var cur = p.now.strategy_keys, base = p.base.strategy_keys, chg = p.changed.indexOf('strategy_keys') >= 0;
  var box = function (s) {
    var on = cur === null || cur === undefined || cur.indexOf(s.key) >= 0;
    return '<label class="adm-chk"><input type="checkbox" data-plan="' + plan + '" data-key="strategy_keys" data-kind="skey" data-skey="' + s.key + '"' + (on ? ' checked' : '') + '> ' + esc(s.name) + '</label>';
  };
  var group = function (g, label) { return '<h4>' + th(label) + '</h4><div class="adm-chks">' + v.strategies.filter(function (s) { return s.group === g; }).map(box).join('') + '</div>'; };
  return '<details class="adm-strat"><summary>' + th('admin.f.strategy_keys') + (chg ? ' <span class="adm-mark">' + th('admin.changed') + '</span>' : '') + ' · ' +
    th('admin.strat.count', { n: cur === null || cur === undefined ? v.strategies.length : cur.length, m: v.strategies.length }) + '</summary><p class="note">' + th('admin.strat.note') + '</p>' +
    '<div class="btns"><button class="btn alt" data-act="adm-strat-all" data-plan="' + plan + '">' + th('admin.strat.all_on') + '</button> <button class="btn alt" data-act="adm-strat-none" data-plan="' + plan + '">' + th('admin.strat.all_off') + '</button></div>' +
    group('single', 'admin.strat.single') + group('mix', 'admin.strat.mix') + '<span class="note">' + th('admin.start_is', { v: base === null || base === undefined ? tx('admin.strat.all') : base.length }) + '</span></details>';
}
function admHtml() {
  var v = adm().v, h = '<div class="card"><h2>' + th('admin.title') + '</h2><p class="note">' + th('admin.intro') + '</p></div>';
  // promotions
  var opts = function (sel) { return v.order.map(function (n) { return '<option value="' + n + '"' + (n === sel ? ' selected' : '') + '>' + esc(v.plans[n].now.label) + '</option>'; }).join(''); };
  h += '<div class="card"><h2>' + th('admin.promo_title') + '</h2><p class="note">' + th('admin.promo_note') + '</p>';
  if (v.promos.length) {
    h += '<div class="tablewrap"><table class="mk"><tr><th>' + th('admin.promo_plan') + '</th><th>' + th('admin.promo_gets') + '</th><th>' + th('admin.promo_from') + '</th><th>' + th('admin.promo_to') + '</th><th>' + th('admin.promo_state') + '</th><th></th></tr>' +
      v.promos.map(function (p) {
        var st = p.running ? 'admin.promo_running' : (p.end < v.today ? 'admin.promo_ended' : 'admin.promo_waiting');
        return '<tr><td>' + esc(v.plans[p.target].now.label) + '</td><td>' + esc(v.plans[p.gets].now.label) + '</td><td>' + esc(p.start) + '</td><td>' + esc(p.end) + '</td><td>' + th(st) + (p.note ? ' · ' + esc(p.note) : '') + '</td>' +
          '<td><button class="btn alt" data-act="adm-promo-del" data-id="' + p.id + '">' + th('admin.delete') + '</button></td></tr>';
      }).join('') + '</table></div>';
  } else h += '<p class="note">' + th('admin.promo_none') + '</p>';
  h += '<div class="adm-promo"><label>' + th('admin.promo_plan') + ' <select id="adm-pt">' + opts('basic') + '</select></label> ' +
    '<label>' + th('admin.promo_gets') + ' <select id="adm-pg">' + opts('max') + '</select></label> ' +
    '<label>' + th('admin.promo_from') + ' <input type="date" id="adm-ps" value="' + esc(v.today) + '"></label> ' +
    '<label>' + th('admin.promo_to') + ' <input type="date" id="adm-pe"></label> ' +
    '<label>' + th('admin.promo_label') + ' <input type="text" maxlength="80" id="adm-pn"></label> ' +
    '<button class="btn" data-act="adm-promo-add">' + th('admin.promo_add') + '</button></div><p class="note" id="adm-pmsg"></p></div>';
  // each plan
  v.order.forEach(function (n) {
    var p = v.plans[n];
    h += '<details class="card adm-plan"' + (adm().open === n ? ' open' : '') + '><summary>' + esc(p.now.label) + (p.promo ? ' <span class="adm-mark">' + th('admin.promo_running') + '</span>' : '') + '</summary>';
    ['alerts', 'tabs', 'extras'].forEach(function (g) {
      h += '<h3>' + th(ADM_GROUP[g]) + '</h3><div class="adm-grid">' + v.fields.filter(function (f) { return f.group === g && f.kind !== 'keys'; }).map(function (f) { return admField(n, f, p); }).join('') + '</div>' + (g === 'tabs' ? admStrat(n, p, v) : '');
    });
    h += '<div class="btns"><button class="btn" data-act="adm-save" data-plan="' + n + '">' + th('admin.save') + '</button> ' +
      '<button class="btn alt" data-act="adm-reset" data-plan="' + n + '">' + th('admin.reset') + '</button></div><p class="note" data-admmsg="' + n + '"></p></details>';
  });
  // people
  var pe = adm().people;
  h += '<div class="card"><h2>' + th('admin.people_title') + '</h2><p class="note">' + th('admin.people_note') + '</p><div class="tablewrap"><table class="mk"><tr><th>' + th('admin.person') + '</th><th>' + th('admin.promo_plan') + '</th><th></th></tr>' +
    pe.people.map(function (u) {
      return '<tr><td>' + esc(u.email) + '</td><td><select id="adm-up-' + u.id + '">' + pe.plans.map(function (n) { return '<option value="' + n + '"' + (n === u.plan ? ' selected' : '') + '>' + esc(pe.labels[n]) + '</option>'; }).join('') + '</select></td>' +
        '<td><button class="btn alt" data-act="adm-person" data-uid="' + u.id + '">' + th('admin.set') + '</button></td></tr>';
    }).join('') + '</table></div></div>';
  h += admPriceHtml();
  h += admAffHtml();
  // log
  h += '<div class="card"><h2>' + th('admin.log_title') + '</h2>' + (v.log.length ? '<ul class="adm-log">' + v.log.map(function (l) {
    return '<li>' + esc(new Date(l.t * 1000).toLocaleString()) + ' · ' + esc(l.who) + ' · ' + esc(l.what) + '</li>';
  }).join('') + '</ul>' : '<p class="note">' + th('admin.log_none') + '</p>') + '</div>';
  return h;
}
function admRead(plan) {
  var out = {};
  document.querySelectorAll('[data-plan="' + plan + '"][data-key]').forEach(function (el) {
    var k = el.dataset.key, kind = el.dataset.kind;
    if (kind === 'text') out[k] = el.value;
    else if (kind === 'num') out[k] = el.value === '' ? null : el.value;
    else if (kind === 'bool') out[k] = el.value === '1';
    else if (kind === 'tf') out[k] = el.value === '' ? null : el.value;
  });
  var boxes = document.querySelectorAll('[data-plan="' + plan + '"][data-kind="skey"]');
  if (boxes.length) {
    var ticked = [];
    boxes.forEach(function (b) { if (b.checked) ticked.push(b.dataset.skey); });
    out.strategy_keys = ticked.length === boxes.length ? null : ticked;
  }
  return out;
}
async function admAct(name, el) {
  if (name.indexOf('adm-aff-') === 0) { await admAffAct(name, el); return; }
  if (name.indexOf('adm-price-') === 0) { await admPriceAct(name, el); return; }
  var a = adm(), msg = null;
  try {
    if (name === 'adm-save') {
      msg = document.querySelector('[data-admmsg="' + el.dataset.plan + '"]'); a.open = el.dataset.plan;
      a.v = await api('/api/admin/plans/set', { body: { plan: el.dataset.plan, values: admRead(el.dataset.plan) } });
      setMain(admHtml()); say(tx('admin.saved'), true);
    } else if (name === 'adm-strat-all' || name === 'adm-strat-none') {
      document.querySelectorAll('[data-plan="' + el.dataset.plan + '"][data-kind="skey"]').forEach(function (b) { b.checked = name === 'adm-strat-all'; });
      return;
    } else if (name === 'adm-reset') {
      msg = document.querySelector('[data-admmsg="' + el.dataset.plan + '"]');
      if (!window.confirm(tx('admin.reset_confirm'))) return;
      a.open = el.dataset.plan;
      a.v = await api('/api/admin/plans/reset', { body: { plan: el.dataset.plan } });
      setMain(admHtml()); say(tx('admin.reset_done'), true);
    } else if (name === 'adm-promo-add') {
      msg = $('#adm-pmsg');
      a.v = await api('/api/admin/promo', { body: { target: $('#adm-pt').value, gets: $('#adm-pg').value, start: $('#adm-ps').value, end: $('#adm-pe').value, note: $('#adm-pn').value } });
      setMain(admHtml()); say(tx('admin.saved'), true);
    } else if (name === 'adm-promo-del') {
      a.v = await api('/api/admin/promo/delete', { body: { id: Number(el.dataset.id) } });
      setMain(admHtml()); say(tx('admin.deleted'), true);
    } else if (name === 'adm-person') {
      await api('/api/admin/person-plan', { body: { user_id: Number(el.dataset.uid), plan: $('#adm-up-' + el.dataset.uid).value } });
      a.people = await api('/api/admin/people'); a.v = await api('/api/admin/plans'); setMain(admHtml()); say(tx('admin.saved'), true);
    }
  } catch (e) { if (msg) msg.textContent = e.message; else say(e.message); }
}

async function mockView() {
  var m = mt();
  m.cat = await api('/api/mock/catalog');
  m.st = await api('/api/mock/state');
  m.shared = await mtShared();
  m.admin = null;
  if (S.me.admin) { try { m.admin = await api('/api/admin/mock'); } catch (err) { m.admin = null; } }
  return mtHtml();
}
async function mtShared() { return mt().st && mt().st.accepted ? (await api('/api/mock/shared')).shared : []; }
function mtPaint() { mtRead(); setMain(mtHtml()); }
async function mtAct(name, el) {
  var m = mt(), n = el && el.dataset ? Number(el.dataset.slot) : 0, r;
  if (name === 'mt-new') { m.edit = { slot: n, f: mtBlank(m.cat, n, null) }; m.ask = null; setMain(mtHtml()); }
  else if (name === 'mt-edit') { m.edit = { slot: n, f: mtBlank(m.cat, n, m.st.slots.filter(function (x) { return x.slot === n; })[0]) }; m.ask = null; setMain(mtHtml()); }
  else if (name === 'mt-accept') { m.st = await api('/api/mock/accept', { body: {} }); m.shared = await mtShared(); setMain(mtHtml()); }
  else if (name === 'mt-cancel') { m.edit = null; setMain(mtHtml()); }
  else if (name === 'mt-redraw') { mtPaint(); }
  else if (name === 'mt-save') {
    mtRead();
    var f = m.edit.f, o = JSON.parse(JSON.stringify(f.o)), src = mtSourceOf(f), share = f.share && f.kind !== 'rule';
    if (f.isNew) {
      m.st = await api('/api/mock/create', { body: { slot: f.slot, name: f.name, symbol: f.symbol, tf: f.tf, source: src, opts: o, balance: f.balance } });
      if (share) m.st = await api('/api/mock/update', { body: { slot: f.slot, fields: { share: true, show_results: !!f.show } } });
    } else {
      var fields = { name: f.name, opts: o, share: share, show_results: share && !!f.show }, cur = m.st.slots.filter(function (x) { return x.slot === f.slot; })[0];
      if (f.symbol !== cur.symbol) fields.symbol = f.symbol;
      if (f.tf !== cur.tf) fields.tf = f.tf;
      if (JSON.stringify(src) !== f.orig) fields.source = src;
      m.st = await api('/api/mock/update', { body: { slot: f.slot, fields: fields } });
    }
    m.edit = null; m.shared = await mtShared(); setMain(mtHtml()); say(tx('mock.saved'), true);
  } else if (name === 'mt-toggle') {
    var cur2 = m.st.slots.filter(function (x) { return x.slot === n; })[0];
    m.st = await api('/api/mock/update', { body: { slot: n, fields: { active: !cur2.active } } }); setMain(mtHtml());
  } else if (name === 'mt-close') { m.st = await api('/api/mock/close', { body: { slot: n } }); setMain(mtHtml()); }
  else if (name === 'mt-ask') { m.ask = { slot: n, what: el.dataset.what }; setMain(mtHtml()); }
  else if (name === 'mt-no') { m.ask = null; setMain(mtHtml()); }
  else if (name === 'mt-yes') {
    var ask = m.ask; m.ask = null;
    r = await api(ask.what === 'reset' ? '/api/mock/reset' : '/api/mock/delete', { body: { slot: ask.slot } });
    m.st = r; m.shared = await mtShared(); setMain(mtHtml());
  } else if (name === 'mt-unshare') {
    await api('/api/admin/mock/unshare', { body: { id: Number(el.dataset.id) } });
    m.admin = await api('/api/admin/mock'); m.shared = await mtShared(); setMain(mtHtml());
  } else if (name === 'mt-block') {
    var on = el.dataset.on === '1';
    if (on && !window.confirm(tx('mock.admin_block_confirm'))) return;
    await api('/api/admin/block', { body: { user_id: Number(el.dataset.uid), blocked: on } });
    m.admin = await api('/api/admin/mock'); m.shared = await mtShared(); setMain(mtHtml());
  } else if (name === 'mt-copy') {
    m.st = await api('/api/mock/copy', { body: { id: Number(el.dataset.id), slot: Number($('#mt-copy-' + el.dataset.id).value) } });
    m.shared = await mtShared(); setMain(mtHtml()); say(tx('mock.copied_ok'), true);
  }
}

/* ---------------------------------------------------------------- Backtest tab (show-only: what would have happened on the past candles) */
var BT_SIDE = { follow: 'bt.side.follow', long_only: 'bt.side.long_only', short_only: 'bt.side.short_only', reverse: 'bt.side.reverse', all_long: 'bt.side.all_long', all_short: 'bt.side.all_short' };
var BT_MODE = { one: 'bt.mode.one', all: 'bt.mode.all' };
var BT_DIST = { none: 'bt.dist.none', atr: 'bt.dist.atr', pct: 'bt.dist.pct', r: 'bt.dist.r' };
var BT_REASON = { stop: 'bt.reason.stop', trail: 'bt.reason.trail', target: 'bt.reason.target', opposite: 'bt.reason.opposite', time: 'bt.reason.time', end: 'bt.reason.end' };
var BT_KIND = { signal: 'bt.kind.signal', strategy: 'bt.kind.strategy', rule: 'bt.kind.rule' };
var BT_NOTE = { few_trades: 'bt.note.few_trades', short_history: 'bt.note.short_history' };
var BT_SIDE_NAME = { long: 'bt.long', short: 'bt.short' };
var BT_STATS = [
  ['bt.s.trades', 'trades', 0], ['bt.s.win_rate', 'win_rate', 1], ['bt.s.avg', 'avg_pct', 2], ['bt.s.return', 'return_pct', 2], ['bt.s.buy_hold', 'buy_hold_pct', 2],
  ['bt.s.max_dd', 'max_dd_pct', 1], ['bt.s.pf', 'profit_factor', 3], ['bt.s.expect_r', 'expectancy_r', 4], ['bt.s.best', 'best_pct', 2], ['bt.s.worst', 'worst_pct', 2],
  ['bt.s.avg_win', 'avg_win_pct', 2], ['bt.s.avg_loss', 'avg_loss_pct', 2], ['bt.s.win_streak', 'win_streak', 0], ['bt.s.loss_streak', 'loss_streak', 0],
  ['bt.s.avg_bars', 'avg_bars', 5], ['bt.s.exposure', 'exposure_pct', 1], ['bt.s.entries', 'entries', 0], ['bt.s.no_dir', 'skipped_no_trade', 0], ['bt.s.busy', 'skipped_busy', 0], ['bt.s.candles', 'candles', 0]
];
var BT_NUM = ['hold', 'sl', 'tp', 'trail', 'size_pct', 'fee_pct', 'slip_pct', 'split_pct'];

function bt() { if (!S.bt) S.bt = { cat: null, f: null, res: null, busy: false, jid: null, timer: null, prog: 0, err: '', tab: 'side' }; return S.bt; }
function btDate(sec) { return sec ? new Date(sec * 1000).toISOString().slice(0, 10) : ''; }
function btFmt(v, nd) { return v === null || v === undefined ? '–' : (nd === 0 ? String(Math.round(v)) : Number(v).toFixed(nd === 5 ? 1 : nd)); }
function btCls(v) { return v > 0 ? 'mk-up' : v < 0 ? 'mk-down' : ''; }
function btInit(cat) {
  var b = bt(); b.cat = cat;
  if (!b.f || cat.pairs.indexOf(b.f.symbol) < 0 || cat.tfs.indexOf(b.f.tf) < 0) {
    var own = cat.own_pairs.length ? cat.own_pairs : cat.pairs;
    b.f = { symbol: own.indexOf(S.pair) >= 0 ? S.pair : own[0], tf: (cat.own_tfs.length ? cat.own_tfs : cat.tfs)[0], kind: 'signal', family: 'Any', bias: 'any', word: '',
      skey: cat.strategies.length ? cat.strategies[0].key : '', sparams: {}, rid: cat.rules.length ? cat.rules[0].id : null, o: JSON.parse(JSON.stringify(cat.defaults)), from: '', to: '' };
  }
}
function btRead() {
  var b = bt(), f = b.f, o;
  if (!f || !$('#bt-sym')) return;
  f.symbol = $('#bt-sym').value; f.tf = $('#bt-tf').value; f.kind = $('#bt-kind').value;
  if ($('#bt-fam')) { f.family = $('#bt-fam').value; f.bias = $('#bt-bias').value; f.word = $('#bt-word').value; }
  if ($('#bt-skey')) {
    f.skey = $('#bt-skey').value;
    Array.prototype.forEach.call(document.querySelectorAll('input[data-bp]'), function (i) { f.sparams[f.skey] = f.sparams[f.skey] || {}; f.sparams[f.skey][i.dataset.bp] = i.value; });
  }
  if ($('#bt-rid')) f.rid = Number($('#bt-rid').value);
  o = f.o;
  ['side', 'mode', 'sl_mode', 'tp_mode', 'trail_mode'].forEach(function (k) { o[k] = $('#bt-o-' + k).value; });
  BT_NUM.forEach(function (k) { o[k] = Number(numText($('#bt-o-' + k).value)); });
  ['opposite', 'compound', 'sweep'].forEach(function (k) { o[k] = $('#bt-o-' + k).checked; });
  f.from = $('#bt-from').value; f.to = $('#bt-to').value;
}
function btSource() {
  var f = bt().f;
  if (f.kind === 'strategy') {
    var p = {}, mine = f.sparams[f.skey] || {};
    Object.keys(mine).forEach(function (k) { if (String(mine[k]).trim() !== '') p[k] = Number(numText(mine[k])); });
    return { kind: 'strategy', key: f.skey, params: p };
  }
  if (f.kind === 'rule') return { kind: 'rule', id: f.rid };
  return { kind: 'signal', family: f.family, bias: f.bias, word: f.word };
}
function btOptions() {
  var f = bt().f, o = JSON.parse(JSON.stringify(f.o));
  o.from_t = f.from ? Date.parse(f.from + 'T00:00:00Z') / 1000 : null;
  o.to_t = f.to ? Date.parse(f.to + 'T00:00:00Z') / 1000 + 86399 : null;
  return o;
}
function btOpt(list, cur, labeler) {
  return list.map(function (v) { return '<option value="' + esc(v) + '"' + (String(v) === String(cur) ? ' selected' : '') + '>' + esc(labeler(v)) + '</option>'; }).join('');
}
function btNum(id, label, val, hint) {
  return '<label class="sub" for="' + id + '">' + label + (hint ? ' <span class="note">' + hint + '</span>' : '') + '</label><input type="text" inputmode="decimal" id="' + id + '" value="' + esc(val) + '" autocomplete="off">';
}
function btDist(key, labelKey, f, cat, modes) {
  var o = f.o, id = 'bt-o-' + key;
  return '<div class="cols"><div><label class="sub" for="' + id + '_mode">' + thl(labelKey) + '</label><select id="' + id + '_mode">' + btOpt(modes, o[key + '_mode'], function (v) { return tx(BT_DIST[v]); }) + '</select></div>' +
    '<div>' + btNum(id, thl('bt.size'), o[key], '') + '</div></div>';
}
function btFormHtml() {
  var b = bt(), f = b.f, c = b.cat, o = f.o, src = '';
  if (f.kind === 'signal') {
    src = '<div class="cols"><div><label class="sub" for="bt-fam">' + th('rules.family') + '</label><select id="bt-fam">' +
      btOpt(['Any'].concat(c.families), f.family, function (v) { return v === 'Any' ? tx('rules.any_family') : v; }) + '</select></div>' +
      '<div><label class="sub" for="bt-bias">' + th('rules.direction') + '</label><select id="bt-bias">' + btOpt(c.bias, f.bias, function (v) { return tx(BIAS_WORD[v]); }) + '</select></div></div>' +
      '<label class="sub" for="bt-word">' + th('rules.word') + '</label><input type="text" id="bt-word" maxlength="' + c.word_max + '" autocomplete="off" value="' + esc(f.word) + '">';
  } else if (f.kind === 'strategy') {
    var st = c.strategies.filter(function (s) { return s.key === f.skey; })[0] || c.strategies[0];
    src = '<label class="sub" for="bt-skey">' + th('bt.strategy') + '</label><select id="bt-skey" data-act="bt-redraw">' +
      c.strategies.map(function (s) { return '<option value="' + esc(s.key) + '"' + (s.key === st.key ? ' selected' : '') + '>' + esc(s.name) + '</option>'; }).join('') + '</select>' +
      '<div class="det">' + esc(st.text) + '</div>' +
      st.params.map(function (p) {
        var mine = (f.sparams[st.key] || {})[p.name];
        return '<label class="sub">' + esc(p.label) + ' <span class="note">(' + p.min + ' – ' + p.max + ', ' + th('strategy.default') + ' ' + p.default + ')</span>' +
          '<input type="text" inputmode="decimal" data-bp="' + esc(p.name) + '" value="' + esc(mine === undefined ? p.default : mine) + '" autocomplete="off"></label>';
      }).join('');
  } else {
    src = c.rules.length ? '<label class="sub" for="bt-rid">' + th('bt.rule') + '</label><select id="bt-rid">' + btOpt(c.rules.map(function (r) { return r.id; }), f.rid, function (v) {
      return c.rules.filter(function (r) { return r.id === v; })[0].name;
    }) + '</select>' : '<p class="note">' + th('bt.no_rules') + '</p>';
  }
  var kinds = ['signal'].concat(c.strategies.length ? ['strategy'] : [], ['rule']);
  var splits = c.splits.map(function (v) { return v; });
  return '<div class="card"><h2>' + th('bt.title') + '</h2><p class="note">' + th('bt.help') + '</p>' +
    '<div class="cols"><div><label class="sub" for="bt-sym">' + th('bt.pair') + '</label><select id="bt-sym">' + btOpt(c.pairs, f.symbol, symLabel) + '</select></div>' +
    '<div><label class="sub" for="bt-tf">' + th('bt.tf') + '</label><select id="bt-tf">' + btOpt(c.tfs, f.tf, function (v) { return v; }) + '</select></div></div>' +
    '<label class="sub" for="bt-kind">' + th('bt.test') + '</label><select id="bt-kind" data-act="bt-redraw">' + btOpt(kinds, f.kind, function (v) { return tx(BT_KIND[v]); }) + '</select>' + src +
    '<hr class="sep"><h3>' + th('bt.trade') + '</h3>' +
    '<label class="sub" for="bt-o-side">' + th('bt.side') + '</label><select id="bt-o-side">' + btOpt(c.sides, o.side, function (v) { return tx(BT_SIDE[v]); }) + '</select>' +
    btNum('bt-o-hold', thl('bt.hold'), o.hold, '(' + c.bounds.hold[0] + ' – ' + c.bounds.hold[1] + ')') +
    btDist('sl', 'bt.stop', f, c, c.sl_modes) + btDist('tp', 'bt.target', f, c, c.tp_modes) + btDist('trail', 'bt.trail', f, c, c.tr_modes) +
    '<label class="line"><input type="checkbox" id="bt-o-opposite"' + (o.opposite ? ' checked' : '') + '> ' + th('bt.opposite') + '</label>' +
    '<hr class="sep"><h3>' + th('bt.money') + '</h3>' +
    '<label class="sub" for="bt-o-mode">' + th('bt.mode') + '</label><select id="bt-o-mode">' + btOpt(c.modes, o.mode, function (v) { return tx(BT_MODE[v]); }) + '</select>' +
    btNum('bt-o-size_pct', th('bt.size_pct'), o.size_pct, '(' + c.bounds.size_pct[0] + ' – ' + c.bounds.size_pct[1] + ')') +
    '<label class="line"><input type="checkbox" id="bt-o-compound"' + (o.compound ? ' checked' : '') + '> ' + thl('bt.compound') + '</label>' +
    btNum('bt-o-fee_pct', thl('bt.fee'), o.fee_pct, '(0 – ' + c.bounds.fee_pct[1] + ')') + btNum('bt-o-slip_pct', thl('bt.slip'), o.slip_pct, '(0 – ' + c.bounds.slip_pct[1] + ')') +
    '<hr class="sep"><h3>' + th('bt.range') + '</h3>' +
    '<div class="cols"><div><label class="sub" for="bt-from">' + th('bt.from') + '</label><input type="date" id="bt-from" value="' + esc(f.from) + '"></div>' +
    '<div><label class="sub" for="bt-to">' + th('bt.to') + '</label><input type="date" id="bt-to" value="' + esc(f.to) + '"></div></div>' +
    '<label class="sub" for="bt-o-split_pct">' + thl('bt.split') + '</label><select id="bt-o-split_pct">' + btOpt(splits, o.split_pct, function (v) { return v ? tx('bt.split_at', { n: v }) : tx('bt.split_off'); }) + '</select>' +
    '<label class="line"><input type="checkbox" id="bt-o-sweep"' + (o.sweep ? ' checked' : '') + '> ' + th('bt.sweep') + '</label>' +
    '<div id="msg" class="err" role="alert"></div>' +
    '<div class="btns"><button class="btn" data-act="bt-run"' + (b.busy ? ' disabled' : '') + '>' + th('bt.run') + '</button></div>' +
    (b.busy ? '<div class="bar bt-prog"><i id="bt-prog" data-w="' + Math.round(b.prog * 100) + '"></i></div><p class="note">' + th('bt.working') + '</p>' : '') + '</div>';
}
function btSavedHtml() {
  var b = bt(), c = b.cat;
  if (c.max_saved <= 0) return '';
  var list = c.saved.length ? c.saved.map(function (s) {
    return '<div class="pat"><div><span class="n">' + esc(s.name) + '</span> ' + esc(symLabel(s.setup.symbol)) + ' ' + esc(s.setup.tf) + '</div>' +
      '<div class="btns"><button class="btn alt" data-act="bt-load" data-id="' + esc(s.id) + '">' + th('bt.load') + '</button><button class="btn alt" data-act="bt-del" data-id="' + esc(s.id) + '">' + th('rules.delete') + '</button></div></div>';
  }).join('') : '<p class="note">' + th('bt.no_saved') + '</p>';
  var add = c.saved.length >= c.max_saved ? '<p class="note">' + th('bt.saved_full', { n: c.max_saved }) + '</p>' :
    '<label class="sub" for="bt-name">' + th('rules.name') + '</label><input type="text" id="bt-name" maxlength="40" autocomplete="off"><div class="btns"><button class="btn alt" data-act="bt-save">' + th('bt.save') + '</button></div>';
  return '<div class="card"><h2>' + th('bt.saved') + '</h2>' + add + list + '</div>';
}
function btTable(rows, labeler) {
  if (!rows || !rows.length) return '<p class="note">' + th('bt.none') + '</p>';
  return '<div class="tablewrap"><table class="mk"><tr><th></th><th class="r">' + th('bt.s.trades') + '</th><th class="r">' + thl('bt.s.win_rate') + '</th><th class="r">' + th('bt.s.avg') + '</th><th class="r">' + th('bt.col.sum') + '</th><th class="r">' + thl('bt.s.pf') + '</th></tr>' +
    rows.map(function (r) {
      return '<tr><td>' + esc(labeler(r.key)) + '</td><td class="r">' + r.trades + '</td><td class="r">' + btFmt(r.win_rate, 1) + '</td><td class="r ' + btCls(r.avg_pct) + '">' + btFmt(r.avg_pct, 2) + '</td><td class="r ' + btCls(r.sum_pct) + '">' + btFmt(r.sum_pct, 2) + '</td><td class="r">' + btFmt(r.profit_factor, 2) + '</td></tr>';
    }).join('') + '</table></div>';
}
function btStatsHtml(s) {
  return '<div class="stats">' + BT_STATS.map(function (d) {
    var v = s[d[1]], txt = btFmt(v, d[2]);
    if (v !== null && v !== undefined && ['win_rate', 'avg_pct', 'return_pct', 'buy_hold_pct', 'max_dd_pct', 'best_pct', 'worst_pct', 'avg_win_pct', 'avg_loss_pct', 'exposure_pct'].indexOf(d[1]) >= 0) txt += '%';
    var cls = ['avg_pct', 'return_pct', 'buy_hold_pct', 'best_pct', 'worst_pct', 'avg_win_pct', 'avg_loss_pct', 'expectancy_r'].indexOf(d[1]) >= 0 ? btCls(v) : '';
    return '<div class="stat"><span>' + thl(d[0]) + '</span><b class="' + cls + '">' + esc(txt) + '</b></div>';
  }).join('') + '</div>';
}
function btMiniHtml(titleKey, s) {
  return '<div class="pat"><div class="n">' + titleKey + '</div><div class="det">' + th('bt.s.trades') + ' ' + s.trades + ' · ' + th('bt.s.win_rate') + ' ' + btFmt(s.win_rate, 1) + '% · ' + th('bt.s.avg') + ' ' + btFmt(s.avg_pct, 2) + '% · ' +
    th('bt.s.return') + ' ' + btFmt(s.return_pct, 2) + '% · ' + th('bt.s.pf') + ' ' + btFmt(s.profit_factor, 2) + ' · ' + th('bt.s.max_dd') + ' ' + btFmt(s.max_dd_pct, 1) + '%</div></div>';
}
function btResultHtml(r) {
  var b = bt(), s = r.summary, by = r.by, html = '';
  html += '<div class="card"><h2>' + th('bt.result') + '</h2><p class="note">' + esc(r.symbol + ' ' + r.tf) + ' · ' + esc(new Date(s.first_t * 1000).toLocaleDateString()) + ' – ' + esc(new Date(s.last_t * 1000).toLocaleDateString()) + '</p>' +
    r.notes.map(function (n) { return '<div class="banner">' + th(BT_NOTE[n]) + '</div>'; }).join('') + btStatsHtml(s) +
    '<h3>' + th('bt.equity') + '</h3><canvas id="bt-eq" class="btc" role="img" aria-label="' + th('bt.equity') + '"></canvas>' +
    '<h3>' + th('bt.drawdown') + '</h3><canvas id="bt-dd" class="btc" role="img" aria-label="' + th('bt.drawdown') + '"></canvas>' +
    '<h3>' + th('bt.hist') + '</h3><canvas id="bt-hs" class="btc" role="img" aria-label="' + th('bt.hist') + '"></canvas>' +
    '<div class="btns"><a class="btn alt" href="/api/backtest/csv?id=' + encodeURIComponent(b.jid) + '" download>' + th('bt.csv') + '</a></div></div>';
  if (r.split) html += '<div class="card"><h2>' + th('bt.split_title') + '</h2><p class="note">' + th('bt.split_help') + '</p>' + btMiniHtml(th('bt.in_sample'), r.split['in']) + btMiniHtml(th('bt.out_sample'), r.split.out) + '</div>';
  if (r.sweep) {
    html += '<div class="card"><h2>' + th('bt.sweep_title') + '</h2><div class="tablewrap"><table class="mk"><tr><th>' + thl('bt.hold') + '</th><th class="r">' + th('bt.s.trades') + '</th><th class="r">' + thl('bt.s.win_rate') + '</th><th class="r">' + th('bt.s.avg') + '</th><th class="r">' + th('bt.s.return') + '</th><th class="r">' + thl('bt.s.pf') + '</th><th class="r">' + thl('bt.s.max_dd') + '</th></tr>' +
      r.sweep.map(function (w) {
        return '<tr><td>' + w.hold + '</td><td class="r">' + w.trades + '</td><td class="r">' + btFmt(w.win_rate, 1) + '</td><td class="r ' + btCls(w.avg_pct) + '">' + btFmt(w.avg_pct, 2) + '</td><td class="r ' + btCls(w.return_pct) + '">' + btFmt(w.return_pct, 2) + '</td><td class="r">' + btFmt(w.profit_factor, 2) + '</td><td class="r">' + btFmt(w.max_dd_pct, 1) + '</td></tr>';
      }).join('') + '</table></div></div>';
  }
  var tabs = ['side', 'year', 'month', 'weekday', 'hour', 'reason'].concat(by.signal ? ['signal'] : []);
  var names = { side: 'bt.by.side', year: 'bt.by.year', month: 'bt.by.month', weekday: 'bt.by.weekday', hour: 'bt.by.hour', reason: 'bt.by.reason', signal: 'bt.by.signal' };
  if (tabs.indexOf(b.tab) < 0) b.tab = 'side';
  var lab = {
    side: function (k) { return tx(BT_SIDE_NAME[k]); }, year: String,
    month: function (k) { return new Date(Date.UTC(2000, k - 1, 1)).toLocaleString(undefined, { month: 'short', timeZone: 'UTC' }); },
    weekday: function (k) { return new Date(Date.UTC(2023, 0, 2 + k)).toLocaleString(undefined, { weekday: 'short', timeZone: 'UTC' }); },
    hour: function (k) { return (k < 10 ? '0' : '') + k + ':00'; }, reason: function (k) { return tx(BT_REASON[k]); }, signal: String
  };
  html += '<div class="card"><h2>' + th('bt.breakdown') + '</h2><div class="chips">' + tabs.map(function (k) {
    return '<button class="chip' + (b.tab === k ? ' on' : '') + '" data-act="bt-tab" data-k="' + k + '">' + th(names[k]) + '</button>';
  }).join('') + '</div>' + btTable(by[b.tab], lab[b.tab]) + '</div>';
  html += '<div class="card"><h2>' + th('bt.trades') + '</h2><p class="note">' + th('bt.trades_note', { n: r.trades.length, total: r.trades_total }) + '</p>' +
    (r.trades.length ? '<div class="tablewrap"><table class="mk"><tr><th>' + th('bt.col.in') + '</th><th>' + th('bt.col.side') + '</th><th>' + th('bt.col.signal') + '</th><th class="r">' + th('bt.col.entry') + '</th><th class="r">' + th('bt.col.exit') + '</th><th>' + th('bt.col.why') + '</th><th class="r">%</th><th class="r">R</th><th class="r">' + th('bt.col.bars') + '</th></tr>' +
      r.trades.map(function (x) {
        return '<tr><td>' + esc(new Date(x.t_in * 1000).toLocaleString()) + '</td><td>' + th(BT_SIDE_NAME[x.side]) + '</td><td>' + esc(x.label) + '</td><td class="r">' + esc(px(x.entry)) + '</td><td class="r">' + esc(px(x.exit)) + '</td><td>' + th(BT_REASON[x.reason]) + '</td><td class="r ' + btCls(x.pct) + '">' + btFmt(x.pct, 2) + '</td><td class="r">' + btFmt(x.r, 2) + '</td><td class="r">' + x.bars + '</td></tr>';
      }).join('') + '</table></div>' : '<p class="note">' + th('bt.none') + '</p>') + '</div>';
  return html;
}
function btHtml() {
  var b = bt(), out = btFormHtml();
  if (b.res && !b.busy) out += btResultHtml(b.res);
  return out + btSavedHtml();
}
function btCanvas(id) {
  var cv = $('#' + id);
  if (!cv) return null;
  var w = Math.max(200, cv.clientWidth || cv.parentNode.clientWidth || 300), h = 150, d = window.devicePixelRatio || 1;
  cv.width = Math.round(w * d); cv.height = Math.round(h * d);
  var g = cv.getContext('2d'); g.setTransform(d, 0, 0, d, 0, 0);
  var cs = getComputedStyle(document.documentElement);
  return { g: g, w: w, h: h, ink: cs.getPropertyValue('--mute').trim() || '#888', line: cs.getPropertyValue('--line').trim() || '#ddd', up: cs.getPropertyValue('--up').trim() || '#2a2', down: cs.getPropertyValue('--down').trim() || '#d44', acc: cs.getPropertyValue('--accent').trim() || '#26f' };
}
function btLine(id, pts, base, fillColorKey) {
  var c = btCanvas(id);
  if (!c || !pts.length) return;
  var g = c.g, xs = pts.map(function (p) { return p[0]; }), ys = pts.map(function (p) { return p[1]; }).concat([base]);
  var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
  if (x1 === x0) x1 = x0 + 1;
  if (y1 === y0) { y1 = y0 + 1; }
  var pad = 4;
  function X(v) { return pad + (v - x0) / (x1 - x0) * (c.w - 2 * pad); }
  function Y(v) { return c.h - pad - (v - y0) / (y1 - y0) * (c.h - 2 * pad); }
  g.strokeStyle = c.line; g.beginPath(); g.moveTo(0, Y(base)); g.lineTo(c.w, Y(base)); g.stroke();
  g.beginPath(); g.moveTo(X(pts[0][0]), Y(pts[0][1]));
  pts.forEach(function (p) { g.lineTo(X(p[0]), Y(p[1])); });
  g.strokeStyle = c[fillColorKey]; g.lineWidth = 1.5; g.stroke();
  g.lineTo(X(pts[pts.length - 1][0]), Y(base)); g.lineTo(X(pts[0][0]), Y(base)); g.closePath();
  g.globalAlpha = 0.15; g.fillStyle = c[fillColorKey]; g.fill(); g.globalAlpha = 1;
  g.fillStyle = c.ink; g.font = '11px system-ui'; g.fillText(btFmt(y1, 2), 4, 12); g.fillText(btFmt(y0, 2), 4, c.h - 4);
}
function btHist(id, h) {
  var c = btCanvas(id);
  if (!c) return;
  var g = c.g, n = h.counts.length, mx = Math.max.apply(null, h.counts.concat([1])), bw = c.w / n;
  h.counts.forEach(function (v, i) {
    var mid = h.lo + (i + 0.5) * (h.hi - h.lo) / n, ht = v / mx * (c.h - 20);
    g.fillStyle = mid >= 0 ? c.up : c.down; g.fillRect(i * bw + 1, c.h - 14 - ht, Math.max(1, bw - 2), ht);
  });
  g.fillStyle = c.ink; g.font = '11px system-ui'; g.fillText(btFmt(h.lo, 1) + '%', 2, c.h - 2); var t = btFmt(h.hi, 1) + '%'; g.fillText(t, c.w - g.measureText(t).width - 2, c.h - 2);
}
function btDraw() {
  var b = bt(), r = b.res;
  Array.prototype.forEach.call(document.querySelectorAll('.bar i[data-w]'), function (i) { i.style.width = i.getAttribute('data-w') + '%'; });
  if (!r || b.busy) return;
  btLine('bt-eq', r.equity, 10000, 'acc'); btLine('bt-dd', r.drawdown.map(function (p) { return [p[0], -p[1]]; }), 0, 'down'); btHist('bt-hs', r.hist);
}
function btPaint() { btRead(); setMain(btHtml()); btDraw(); if (bt().err) { say(bt().err); bt().err = ''; } }
function btPoll(id) {
  var b = bt();
  clearTimeout(b.timer);
  b.timer = setTimeout(async function () {
    if (S.tab !== 'backtest' || b.jid !== id) return;
    try {
      var r = await api('/api/backtest/job?id=' + encodeURIComponent(id));
      if (r.status === 'done') { b.busy = false; b.res = r.result; btPaint(); return; }
      if (r.status === 'error') { b.busy = false; b.err = r.error; btPaint(); return; }
      b.prog = r.progress; var i = $('#bt-prog'); if (i) i.style.width = Math.round(r.progress * 100) + '%';
    } catch (e) { b.busy = false; b.err = e.message; btPaint(); return; }
    btPoll(id);
  }, 600);
}
async function backtestView() {
  var b = bt();
  btInit(await api('/api/backtest/catalog'));
  if (b.busy && b.jid) btPoll(b.jid);
  return btHtml();
}
async function btAct(name, el) {
  var b = bt();
  if (name === 'bt-run') {
    btRead();
    b.res = null;
    var j = await api('/api/backtest/run', { body: { symbol: b.f.symbol, tf: b.f.tf, source: btSource(), options: btOptions() } });
    b.busy = true; b.jid = j.job; b.prog = 0; btPaint(); btPoll(j.job);
  } else if (name === 'bt-redraw') { btPaint(); }
  else if (name === 'bt-tab') { btRead(); b.tab = el.dataset.k; btPaint(); }
  else if (name === 'bt-save') {
    btRead();
    var r = await api('/api/backtest/save', { body: { name: $('#bt-name').value, symbol: b.f.symbol, tf: b.f.tf, source: btSource(), options: btOptions() } });
    b.cat.saved = r.saved; btPaint(); say(tx('bt.saved_ok'), true);
  } else if (name === 'bt-del') {
    var d = await api('/api/backtest/delete', { body: { id: Number(el.dataset.id) } });
    b.cat.saved = d.saved; btPaint();
  } else if (name === 'bt-load') {
    var s = b.cat.saved.filter(function (x) { return String(x.id) === el.dataset.id; })[0];
    if (!s) return;
    var f = b.f, st = s.setup, so = st.source;
    f.symbol = st.symbol; f.tf = st.tf; f.kind = so.kind;
    if (so.kind === 'signal') { f.family = so.family; f.bias = so.bias; f.word = so.word; }
    if (so.kind === 'strategy') { f.skey = so.key; f.sparams[so.key] = {}; Object.keys(so.params || {}).forEach(function (k) { f.sparams[so.key][k] = String(so.params[k]); }); }
    if (so.kind === 'rule') f.rid = so.id;
    f.o = Object.assign(JSON.parse(JSON.stringify(b.cat.defaults)), st.options);
    f.from = btDate(st.options.from_t); f.to = btDate(st.options.to_t);
    delete f.o.from_t; delete f.o.to_t;
    b.res = null; setMain(btHtml()); btDraw();
  }
}

/* ---------------------------------------------------------------- loading */
async function loadMe() {
  try { S.me = await api('/api/me'); } catch (_) { S.me = null; }
  armAck();
}
async function loadLatest() {
  if (!S.me || (S.me.ack && S.me.ack.needed)) return;
  try {
    S.latest = await api('/api/latest');
    await loadEdu();
    var n = $('#now'); if (n) n.textContent = S.latest.now_label;
    if (S.tab === 'now') { drawNow(); }
  } catch (_) { /* try again at the next refresh */ }
}

async function afterAuth() {
  await loadMe();
  if (S.me) { window.APP_NAME = S.me.config.app_name; await setupLang(); }
  render();
  loadLatest();
  afterReady();
}

/* ---------------------------------------------------------------- actions */
function checked(name) { return Array.prototype.map.call(document.querySelectorAll('input[name=' + name + ']:checked'), function (x) { return x.value; }); }

async function savePrefs(extra) {
  var m = S.me;
  var body = { pairs: m.pairs, tfs: m.tfs, push_on: m.push_on, tg_on: m.tg_on };
  Object.keys(extra || {}).forEach(function (k) { body[k] = extra[k]; });
  await api('/api/prefs', { body: body });
  await loadMe();
  await loadLatest();
}

async function act(name, el) {
  try {
    if (name === 'mode') { S.authMode = el.dataset.mode; render(); }
    else if (name === 'notice-x') { await api('/api/notices/dismiss', { body: { id: Number(el.dataset.id) } }); S.me.notices = (S.me.notices || []).filter(function (n) { return n.id !== Number(el.dataset.id); }); var nb = $('#notices'); if (nb) nb.innerHTML = noticesHtml(); }
    else if (name === 'aff-join' || name === 'aff-leave-yes') {
      S.aff = await api(name === 'aff-join' ? '/api/affiliate/join' : '/api/affiliate/leave', { body: {} }); S.affLeave = false;
      if (name === 'aff-leave-yes') { await loadMe(); render(); } else { renderMain(); }
    }
    else if (name === 'aff-leave') { S.affLeave = true; renderMain(); }
    else if (name === 'aff-leave-no') { S.affLeave = false; renderMain(); }
    else if (name === 'aff-copy') { var li = $('#aff-link'); if (li) { li.select(); try { await navigator.clipboard.writeText(li.value); say(tx('aff.copied'), true); } catch (_) { document.execCommand && document.execCommand('copy'); } } }
    else if (name === 'guide-next') { S.guide.step += 1; render(); }
    else if (name === 'guide-back') { S.guide.step = Math.max(0, S.guide.step - 1); render(); }
    else if (name === 'guide-market') { S.guide.market = el.dataset.v; if (S.guide.market === 'spot' && (S.me.config.spot || []).indexOf(S.guide.coin) < 0) S.guide.coin = 'BTCUSDT'; S.guide.step = 2; render(); }
    else if (name === 'guide-tf') { S.guide.tf = el.dataset.v; S.guide.step = 4; render(); }
    else if (name === 'guide-kind') { S.guide.kind = el.dataset.v; S.guide.step = 5; render(); }
    else if (name === 'guide-skip') { await api('/api/guide', { body: { skip: true } }); S.guideOff = true; S.me.guide = false; render(); }
    else if (name === 'guide-done') {
      var gg = S.guide;
      await api('/api/guide', { body: { coin: gg.coin, market: gg.market, tf: gg.tf, kind: gg.kind } });
      setView('simple'); S.guide = null; S.tab = 'now'; await loadMe(); await loadLatest(); render();
    }
    else if (name === 'view-full') { setView('full'); render(); }
    else if (name === 'tab') { S.guideOff = true; S.tab = el.dataset.tab; S.page = null; S.eduView = null; render(); if (S.tab === 'now') loadLatest(); }
    else if (name.indexOf('adm-') === 0) { await admAct(name, el); }
    else if (name.indexOf('al-') === 0) { await alAct(name, el); }
    else if (name === 'edu-past') { var ej = await api('/api/edu?archive=1'); S.eduPast = ej.past; S.eduView = 'past'; drawNow(); window.scrollTo(0, 0); }
    else if (name === 'edu-go') { var sl = $('#eduslider'); if (sl) sl.scrollTo({ left: Number(el.dataset.i) * sl.clientWidth, behavior: 'smooth' }); }
    else if (name === 'edu-back') { S.eduView = null; drawNow(); window.scrollTo(0, 0); }
    else if (name === 'pair') { S.pair = el.dataset.pair; S.page = null; if (S.chart) S.chart.sym = null; render(); }
    else if (name.indexOf('mk-') === 0) { await mkAct(name, el); }
    else if (name.indexOf('bt-') === 0) { await btAct(name, el); }
    else if (name.indexOf('mt-') === 0) { await mtAct(name, el); }
    else if (name.indexOf('em-') === 0) { await emAct(name); }
    else if (name === 'sig') {
      var a = S.seen[el.dataset.sym + '|' + el.dataset.tf + '|' + el.dataset.ct];
      if (a) { S.page = { a: a, idx: Number(el.dataset.k), from: S.page ? 'list' : 'now' }; S.tab = 'now'; renderMain(); window.scrollTo(0, 0); }
    }
    else if (name === 'bill-trial') { await api('/api/billing/trial', { body: {} }); await loadMe(); render(); }
    else if (name === 'bill-pay') { var j = await api('/api/billing/checkout', { body: { plan: el.dataset.plan } }); location.href = j.url; }
    else if (name === 'bill-portal') { var k = await api('/api/billing/portal', { body: {} }); location.href = k.url; }
    else if (name === 'rule-toggle') { await api('/api/rules/toggle', { body: { id: Number(el.dataset.id), enabled: el.dataset.on !== '1' } }); renderMain(); }
    else if (name === 'strat-toggle') { await api('/api/strategies', { body: { key: el.dataset.key, enabled: el.dataset.on !== '1' } }); renderMain(); }
    else if (name === 'chart-tf') { S.chart.tf = el.dataset.tf; S.chart.focus = null; renderMain(); }
    else if (name === 'chart-type') { S.chart.type = el.dataset.type; S.chart.focus = null; renderMain(); }
    else if (name === 'chart-open') {
      S.chart = S.chart || { type: 'candles' };
      S.chart.focus = { sym: el.dataset.sym, tf: el.dataset.tf, ct: el.dataset.ct };
      S.pair = el.dataset.sym; S.tab = 'chart'; S.page = null; render(); window.scrollTo(0, 0);
    }
    else if (name === 'ind-toggle') { S.chart.indOpen = !S.chart.indOpen; renderMain(); }
    else if (name === 'ind-add') {
      var cat1 = indCatalog(S.chart.R), k1 = cat1[el.dataset.key];
      if (k1) {
        if (S.chart.ind.length >= S.chart.R.ind_max) { say(tx('chart.ind.max', { n: S.chart.R.ind_max })); return; }
        S.chart.ind.push({ key: k1.key, params: indDefaults(k1) }); S.chart.indEdit = S.chart.ind.length - 1; renderMain();
      }
    }
    else if (name === 'ind-remove') { S.chart.ind.splice(Number(el.dataset.i), 1); S.chart.indEdit = null; renderMain(); }
    else if (name === 'ind-reset') {
      var i2 = Number(el.dataset.i), k2 = indCatalog(S.chart.R)[S.chart.ind[i2].key];
      S.chart.ind[i2].params = indDefaults(k2); S.chart.indEdit = i2; renderMain();
    }
    else if (name === 'ind-apply') {
      var i3 = Number(el.dataset.i), vals3 = {};
      Array.prototype.forEach.call(document.querySelectorAll('input[data-iidx]'), function (x) {
        if (Number(x.dataset.iidx) === i3) { vals3[x.dataset.pname] = x.value === '' ? null : Number(x.value); }
      });
      var list = S.chart.ind.map(function (it, j) { return j === i3 ? { key: it.key, params: vals3 } : it; });
      var back = await api('/api/chart/indicators', { body: { ind: list } });
      S.chart.ind = back.ind; S.chart.indEdit = i3; renderMain();
    }
    else if (name === 'chart-layout') {
      var lay = (S.chart.R ? S.chart.R.layouts : []).filter(function (l) { return String(l.id) === el.dataset.id; })[0];
      if (lay) { S.pair = lay.symbol; S.chart.sym = lay.symbol; S.chart.tf = lay.tf; S.chart.type = lay.type; S.chart.ind = lay.ind || []; S.chart.indEdit = null; S.chart.focus = null; render(); }
    }
    else if (name === 'chart-save') {
      var nm = $('#chart-name');
      await api('/api/chart/layout', { body: { name: nm ? nm.value : '', symbol: S.chart.R.symbol, tf: S.chart.tf, type: S.chart.type, ind: S.chart.ind || [] } });
      renderMain();
    }
    else if (name === 'replay-toggle') {
      var rc = S.chart; rc.rpOpen = !rc.rpOpen;
      if (!rc.rpOpen) { replayStop(rc); rc.ch.pick(false); rc.rpPicking = false; replaySet(rc, null); }
      replayRefresh();
    }
    else if (name === 'replay-pick') { var rk = S.chart; rk.rpPicking = !rk.rpPicking; rk.ch.pick(rk.rpPicking); replayRefresh(); }
    else if (name === 'replay-ago') { var ra = S.chart; replaySet(ra, ra.R.bars.length - Number(el.dataset.n)); replayRefresh(); }
    else if (name === 'replay-step') {
      var rs = S.chart; replayStop(rs); replaySet(rs, rs.rp + Number(el.dataset.n)); say(''); replayRefresh();
    }
    else if (name === 'replay-play') {
      var rp = S.chart;
      if (rp.rpPlay) { replayStop(rp); say(''); replayRefresh(); }
      else if (rp.rp >= rp.R.bars.length) say(tx('replay.end'));
      else { replayGo(rp); say(''); replayRefresh(); }
    }
    else if (name === 'replay-speed') { var rv = S.chart; rv.rpSpeed = Number(el.dataset.n); if (rv.rpPlay) replayGo(rv); replayRefresh(); }
    else if (name === 'replay-exit') { var rx = S.chart; replayStop(rx); replaySet(rx, null); say(''); replayRefresh(); }
    else if (name === 'draw-toggle') { S.chart.drawOpen = !S.chart.drawOpen; if (!S.chart.drawOpen) { S.chart.tool = null; S.chart.ch.setTool(null); S.chart.ch.clearMeasure(); } drawRefresh(); }
    else if (name === 'draw-tool') {
      var dc = S.chart, kd = el.dataset.kind;
      dc.tool = dc.tool === kd ? null : kd; dc.sel = null; dc.ch.setTool(dc.tool, dc.dcolor); dc.ch.clearMeasure(); say(''); drawRefresh();
      if (dc.tool === 'text') { var ti = $('#draw-text'); if (ti) ti.focus(); }
    }
    else if (name === 'draw-color') {
      var cc = S.chart, col = el.dataset.color;
      if (cc.sel != null) {
        var one = cc.R.drawings.filter(function (d) { return d.id === cc.sel; })[0];
        if (one) { var bk = await api('/api/chart/drawing', { body: { symbol: cc.R.symbol, id: one.id, kind: one.kind, pts: one.pts, text: one.text, color: col } }); cc.R.drawings = bk.drawings; cc.ch.setDrawings(bk.drawings); }
      } else { cc.dcolor = col; if (cc.tool) cc.ch.setTool(cc.tool, col); }
      drawRefresh();
    }
    else if (name === 'draw-del') {
      var dl = S.chart, bd = await api('/api/chart/drawing/delete', { body: { symbol: dl.R.symbol, id: dl.sel } });
      dl.R.drawings = bd.drawings; dl.sel = null; dl.ch.setDrawings(bd.drawings); drawRefresh();
    }
    else if (name === 'draw-clear') {
      if (!confirm(tx('draw.clear_ask'))) return;
      var cl = S.chart, ba = await api('/api/chart/drawing/delete', { body: { symbol: cl.R.symbol, all: true } });
      cl.R.drawings = ba.drawings; cl.sel = null; cl.ch.setDrawings(ba.drawings); drawRefresh();
    }
    else if (name === 'chart-layout-del') { await api('/api/chart/layout/delete', { body: { id: Number(el.dataset.id) } }); renderMain(); }
    else if (name === 'strat-save') {
      var vals = {};
      Array.prototype.forEach.call(document.querySelectorAll('input[data-skey]'), function (x) {
        if (x.dataset.skey === el.dataset.key) { vals[x.dataset.pname] = x.value === '' ? null : Number(x.value); }
      });
      S.openStrat = el.dataset.key;
      await api('/api/strategies', { body: { key: el.dataset.key, params: vals } }); renderMain();
    }
    else if (name === 'strat-reset') { S.openStrat = el.dataset.key; await api('/api/strategies', { body: { key: el.dataset.key, reset: true } }); renderMain(); }
    else if (name === 'strat-all') { await api('/api/strategies', { body: { all: el.dataset.on === '1' } }); renderMain(); }
    else if (name === 'rule-del') { await api('/api/rules/delete', { body: { id: Number(el.dataset.id) } }); renderMain(); }
    else if (name === 'live-del') { await api('/api/live/delete', { body: { id: Number(el.dataset.id) } }); renderMain(); }
    else if (name === 'back') {
      if (S.page && S.page.idx != null && S.page.from === 'list') S.page.idx = null; else S.page = null;
      renderMain(); window.scrollTo(0, 0);
    }
    else if (name === 'ack') { await accept(); }
    else if (name === 'watch') { await watchAd(el.dataset.sym, el.dataset.tf, el.dataset.ct); }
    else if (name === 'logout') { await api('/api/logout', { body: {} }); S.me = null; S.latest = null; S.edu = null; S.eduIdx = 0; S.eduView = null; S.page = null; S.authMode = 'login'; hideGate(); await setupLang(); render(); }
    else if (name === 'install') { S.installEvt.prompt(); await S.installEvt.userChoice; S.installEvt = null; renderMain(); }
    else if (name === 'push-on') { await enablePush(); renderMain(); }
    else if (name === 'push-off') { await disablePush(); renderMain(); }
    else if (name === 'tg-link') {
      var j = await api('/api/telegram/link', { body: {} });
      window.open(j.url, '_blank', 'noopener');
      say(tx('alerts.tg_opened'), true);
    }
    else if (name === 'tg-unlink') { await api('/api/telegram/unlink', { body: {} }); await loadMe(); renderMain(); say(tx('alerts.tg_unlinked'), true); }
    else if (name === 'test') {
      var r = await api('/api/test-alert', { body: {} });
      var anySent = !!(r.push || r.telegram || r.email);
      say(anySent ? ((r.push || r.telegram ? tx('alerts.test.sent', { push: r.push, tg: r.telegram }) + ' ' : '') + (r.email ? tx('alerts.test.email') : '')) : tx('alerts.test.none'), anySent);
    }
    else if (name === 'save-prefs') {
      await savePrefs({ pairs: checked('pair'), tfs: checked('tf') });
      render();
      say(tx('settings.saved'), true);
    }
    else if (name === 'save-signals') {
      await api('/api/signals', { body: { choose: checked('sig') } });
      await loadMe(); await loadLatest(); render();
      var m2 = $('#msg2'); if (m2) { m2.className = 'ok'; m2.textContent = tx('settings.signals.saved'); }
    }
  } catch (e) {
    if (e.silent) return;
    if (name === 'save-signals') { var m3 = $('#msg2'); if (m3) { m3.className = 'err'; m3.textContent = e.message; } return; }
    if (name === 'ind-apply') {
      var m5 = document.querySelector('[data-imsg="' + el.dataset.i + '"]');
      if (m5) { m5.textContent = e.message; return; }
    }
    if (name === 'strat-save' || name === 'strat-reset') {
      var m4 = document.querySelector('[data-smsg="' + el.dataset.key + '"]');
      if (m4) { m4.textContent = e.message; return; }
    }
    say(e.message);
  }
}

document.addEventListener('click', function (e) {
  var tp = e.target.closest('.tip');
  if (tp) { e.preventDefault(); tipToggle(tp); return; }
  if (!e.target.closest('#tipbox')) tipClose();
  var t = e.target.closest('[data-act]');
  if (!t || t.tagName === 'INPUT' || t.tagName === 'SELECT') return;
  act(t.dataset.act, t);
});
document.addEventListener('keydown', function (e) { if (e.key === 'Escape') tipClose(); });
window.addEventListener('resize', tipClose);
document.addEventListener('input', function (e) { if (e.target && e.target.id === 'draw-text' && S.chart) S.chart.dtext = e.target.value; });
document.addEventListener('change', async function (e) {
  var t = e.target;
  if (t.tagName === 'INPUT' && t.dataset.act === 'pref') {
    try { var o = {}; o[t.dataset.key] = t.checked; await savePrefs(o); renderMain(); }
    catch (err) { t.checked = !t.checked; if (!err.silent) say(err.message); }
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'live-metric') {
    var info = (S.liveMetrics || {})[t.value] || { moves: false };
    $('#lv-op').innerHTML = liveOps(info.moves, (S.liveRange || []).indexOf(t.value) >= 0);
    $('#lv-cross').classList.remove('hide'); $('#lv-move').classList.add('hide'); $('#lv-high').classList.add('hide');
    $('#lv-level-l').textContent = tx('live.level');
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'live-type') {
    var mv = t.value.indexOf('move') === 0, rg = t.value.indexOf('range') > 0;
    $('#lv-cross').classList.toggle('hide', mv); $('#lv-move').classList.toggle('hide', !mv); $('#lv-high').classList.toggle('hide', !rg);
    $('#lv-level-l').textContent = tx(rg ? 'live.low' : 'live.level');
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'em-mode') {
    $('#em-hour-row').classList.toggle('hide', t.value !== 'daily');
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'bt-redraw') {
    try { await btAct('bt-redraw', t); } catch (err) { if (!err.silent) say(err.message); }
  } else if ((t.tagName === 'SELECT' || t.tagName === 'INPUT') && t.dataset.act === 'mt-redraw') {
    try { await mtAct('mt-redraw', t); } catch (err) { if (!err.silent) say(err.message); }
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'mk-akind') {
    mk().akind = t.value; renderMain();
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'guide-coin') {
    S.guide.coin = t.value;
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'view') {
    setView(t.value); render();
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'theme') {
    try { localStorage.setItem('ta_theme', t.value); } catch (_) { /* no storage */ }
    applyTheme(t.value); render();
  } else if (t.tagName === 'SELECT' && t.dataset.act === 'lang') {
    try {
      await savePrefs({ lang: t.value });
      try { if (t.value) localStorage.setItem('ta_lang', t.value); else localStorage.removeItem('ta_lang'); } catch (_) { /* no storage */ }
      await setupLang(); render();
    } catch (err) { if (!err.silent) say(err.message); }
  }
});
document.addEventListener('submit', async function (e) {
  e.preventDefault();
  var f = e.target, kind = f.dataset.form;
  try {
    if (kind === 'login') {
      await api('/api/login', { body: { email: $('#email').value, password: $('#pw').value } });
      await afterAuth();
    } else if (kind === 'signup') {
      await api('/api/signup', { body: { email: $('#email').value, password: $('#pw').value, accept: $('#accept').checked, ref: $('#ref').value } });
      S.ref = ''; try { sessionStorage.removeItem('ta_ref'); } catch (_) { /* ok */ }
      S.tab = 'now';
      await afterAuth();
    } else if (kind === 'live') {
      var op = $('#lv-op').value, mv = op.indexOf('move') === 0, rg = op.indexOf('range') > 0;
      var lb = { symbol: $('#lv-sym').value, metric: $('#lv-metric').value, op: op, level: numText((mv ? $('#lv-pct') : $('#lv-level')).value), window_min: mv ? Number($('#lv-win').value) : 0 };
      if (rg) lb.level2 = numText($('#lv-level2').value);
      await api('/api/live', { body: extrasBody('lv', lb) });
      renderMain();
    } else if (kind === 'news') {
      await api('/api/news', { body: { enabled: $('#nw-on').checked, breaking_only: $('#nw-bo').checked } });
      await renderMain(); say(tx('news.saved'), true);
    } else if (kind === 'rules') {
      var parts = [];
      [1, 2, 3].forEach(function (n) {
        var f = $('#ru-f' + n).value;
        if (f) parts.push({ family: f, bias: $('#ru-b' + n).value, word: $('#ru-w' + n).value });
      });
      await api('/api/rules', { body: { name: $('#ru-name').value, window: Number($('#ru-win').value), parts: parts } });
      await renderMain(); say(tx('rules.saved'), true);
    } else if (kind === 'calendar') {
      await api('/api/calendar', { body: { enabled: $('#cl-on').checked, lead: Number($('#cl-lead').value), impact: $('#cl-imp').value, currency: $('#cl-cur').value } });
      await renderMain(); say(tx('calendar.saved'), true);
    } else if (kind === 'whales') {
      var ks = Array.prototype.slice.call(document.querySelectorAll('input[data-kind]')).filter(function (x) { return x.checked; }).map(function (x) { return x.dataset.kind; });
      await api('/api/whales', { body: { enabled: $('#wh-on').checked, min_usd: Number($('#wh-min').value), kinds: ks } });
      await renderMain(); say(tx('whale.saved'), true);
    } else if (kind === 'request') {
      if (!$('#rq-ok').checked) { say(tx('req.need_accept')); return; }
      var pic = await readPicture($('#rq-img').files[0]);
      await api('/api/request', { body: { text: $('#rq-text').value, image: pic, terms: true } });
      renderMain(); say(tx('req.sent'), true);
    } else if (kind === 'password') {
      await api('/api/password', { body: { old: $('#oldpw').value, new: $('#newpw').value } });
      f.reset(); say(tx('settings.pw.changed'), true);
    } else if (kind === 'export') {
      var dump = await api('/api/account/export', { body: { password: $('#exppw').value } });
      var blob = new Blob([JSON.stringify(dump, null, 1)], { type: 'application/json' });
      var a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'my-data.json';
      document.body.appendChild(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 5000);
      f.reset(); say(tx('settings.export.done'), true);
    } else if (kind === 'delete') {
      if (!window.confirm(tx('settings.delete.confirm'))) return;
      await api('/api/account/delete', { body: { password: $('#delpw').value } });
      S.me = null; S.latest = null; S.authMode = 'login'; await setupLang(); render();
    }
  } catch (err) { if (!err.silent) say(err.message); }
});
window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); S.installEvt = e; if (S.tab === 'alerts') renderMain(); });
document.addEventListener('visibilitychange', function () { if (!document.hidden) checkAck(); });

async function start() {
  try {                                           // a link or QR code from a friend: /?ref=TA-XXXXXX fills the sign-up box
    var rp = new URLSearchParams(location.search).get('ref');
    if (rp) { sessionStorage.setItem('ta_ref', rp.slice(0, 20)); history.replaceState(null, '', '/'); }
    S.ref = sessionStorage.getItem('ta_ref') || '';
    if (S.ref) S.authMode = 'signup';
  } catch (_) { /* no storage: the person types the ID */ }
  S.open = parseLink(location.href);
  if (S.open) { try { history.replaceState(null, '', '/'); } catch (_) { /* ok */ } }
  var pub = { logged_in: true };
  try { pub = await api('/api/public'); window.APP_NAME = pub.app_name; } catch (_) { /* default name */ }
  S.pub = pub;
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/sw.js').catch(function () {});
    navigator.serviceWorker.addEventListener('message', function (e) {
      var o = parseLink(e.data && e.data.url);
      if (o) { S.open = o; afterReady(); }
    });
  }
  if (pub.logged_in) await loadMe();
  if (S.me) { window.APP_NAME = S.me.config.app_name; }
  await setupLang();
  render();
  loadLatest();
  afterReady();
  setInterval(function () { checkAck(); if (S.me && S.tab === 'now' && !document.hidden) loadLatest(); }, 15000);
  setInterval(function () {            // the Market tab's lists follow the prices (the forms are left alone)
    var v = S.mk && S.mk.view, a = document.activeElement;
    if (S.me && S.tab === 'market' && (v === 'watch' || v === 'movers' || !v) && !document.hidden && !(a && (a.tagName === 'INPUT' || a.tagName === 'SELECT'))) renderMain();
  }, 10000);
}
start();
