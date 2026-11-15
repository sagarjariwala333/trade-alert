"""News Alert / Breaking News: headlines from trusted outlets, a link to the source, nothing else. Free opens each after an ad."""
import json
import time

import pytest
from fakes import FakeNet, new_device, decrypt_push, Resp
import dbq
from app import ads, config, news, notify, plans, users, web, runner as RN
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)

NOW = 1_800_000_000


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    news.reset_caps()
    monkeypatch.setattr(config, "CMC_API_KEY", "")
    monkeypatch.setattr(config, "NEWS_FEEDS", [["Alpha", "https://alpha.example/rss"], ["Beta", "https://beta.example/feed"]])
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    yield


def rfc(ts):
    from email.utils import formatdate
    return formatdate(ts, usegmt=True)


def rss(*items):
    body = "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>{rfc(ts)}</pubDate></item>" for t, l, ts in items)
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


class Feeds:
    """Fake outlets: url -> bytes, or an int status to fail with."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, headers, params))
        r = self.routes.get(url)
        if r is None:
            return Resp(404, {})
        resp = Resp(r if isinstance(r, int) else 200, {} if isinstance(r, int) else r)
        resp.content = b"" if isinstance(r, int) else r if isinstance(r, bytes) else None
        return resp


def person(email="a@x.com", plan=None, on=True, bo=False):
    u = mk(email, plan)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    if on:
        news.set_prefs(u, {"enabled": True, "breaking_only": bo})
    return u, priv, auth


# ---------------------------------------------------------------- reading a feed
def test_a_feed_is_read_into_clean_items():
    items = news.parse_rss(rss(("Bitcoin up", "https://a.example/1", NOW), ("ETH &lt;b&gt;news&lt;/b&gt; &amp; more", "http://a.example/2?x=1&amp;y=2", NOW - 60)), "Alpha")
    assert [i["title"] for i in items] == ["Bitcoin up", "ETH news & more"] and items[1]["link"] == "http://a.example/2?x=1&y=2"
    assert items[0]["link"] == "https://a.example/1" and items[0]["source"] == "Alpha" and items[0]["ts"] == NOW
    assert items[0]["id"] == news.item_id("https://a.example/1") and 0 < items[0]["id"] < 2 ** 48


def test_atom_feeds_work_too():
    atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom headline</title><link href="https://a.example/z"/>'
            b'<updated>2026-10-31T12:00:00Z</updated></entry></feed>')
    got = news.parse_rss(atom, "Atom")
    assert len(got) == 1 and got[0]["title"] == "Atom headline" and got[0]["link"] == "https://a.example/z"


@pytest.mark.parametrize("data", [
    None, "", b"", b"not xml", b"<rss><channel><item>", "text".encode() * 10,
    b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><rss><channel><item><title>&a;</title><link>https://a.example/</link></item></channel></rss>',
    b'<!DOCTYPE rss><rss><channel><item><title>t</title><link>https://a.example/</link><pubDate>Sat, 31 Oct 2026 12:00:00 +0000</pubDate></item></channel></rss>',
    b"x" * (news.MAX_BYTES + 1),
])
def test_bad_documents_give_nothing(data):
    assert news.parse_rss(data, "S") == []


@pytest.mark.parametrize("item", [
    ("", "https://a.example/1", NOW), ("title", "", NOW), ("title", "javascript:alert(1)", NOW), ("title", "ftp://a.example/x", NOW),
    ("title", "https://a.example/ has space", NOW),
])
def test_items_without_a_title_or_a_safe_link_are_dropped(item):
    assert news.parse_rss(rss(item), "S") == []


def test_an_item_without_a_date_is_dropped_and_odd_dates_are_not_a_crash():
    raw = b'<rss><channel><item><title>t</title><link>https://a.example/1</link></item><item><title>u</title><link>https://a.example/2</link><pubDate>garbage</pubDate></item></channel></rss>'
    assert news.parse_rss(raw, "S") == []


def test_titles_are_made_safe():
    t = news.clean_title("  <script>alert(1)</script>Hello\x00\x07 \n  world &lt;b&gt;  " + "x" * 400)
    assert "<" not in t.split("alert")[0] and "\x00" not in t and "\n" not in t and len(t) <= 200 and t.startswith("alert(1)Hello world")
    assert news.clean_link("https://a.example/ok?q=1") == "https://a.example/ok?q=1" and news.clean_link("https://a.example/" + "x" * 600) == ""
    assert news.clean_link(None) == "" and news.clean_link("data:text/html,x") == ""


def test_the_id_is_the_same_every_time_and_different_per_link():
    assert news.item_id("a") == news.item_id("a") != news.item_id("b")


# ---------------------------------------------------------------- breaking or not
@pytest.mark.parametrize("title,yes", [
    ("Exchange hacked, 100M stolen", True), ("SEC lawsuit against exchange", True), ("Bitcoin hits all-time high", True),
    ("Spot ETF approved by regulator", True), ("Fed announces rate cut", True), ("Stablecoin depegs", True),
    ("Bitcoin price today", False), ("Hackathon winners announced", False), ("Whale watchers", False), ("Crashing waves of memes", False), ("Shack of memes", False),
    ("", False),
])
def test_breaking_words(title, yes):
    assert news.is_breaking(title) is yes


def test_the_word_list_can_be_changed(monkeypatch):
    monkeypatch.setattr(config, "BREAKING_WORDS", ["merger"])
    assert news.is_breaking("Big Merger today") and not news.is_breaking("hack")
    monkeypatch.setattr(config, "BREAKING_WORDS", [])
    assert not news.is_breaking("hack")


# ---------------------------------------------------------------- the list we keep
def test_new_items_are_kept_once_and_old_ones_are_quiet():
    a = news.parse_rss(rss(("Fresh", "https://a.example/1", NOW - 60), ("Old", "https://a.example/2", NOW - 10 * 3600)), "A")
    fresh = news.store_new(a, NOW)
    assert [i["title"] for i in fresh] == ["Fresh"] and news.count() == 2                 # the old one is kept, not announced
    assert news.store_new(a, NOW + 5) == []                                               # nothing twice
    assert [i["title"] for i in news.latest()] == ["Fresh", "Old"]
    assert news.get(a[0]["id"])["title"] == "Fresh" and news.get(999) is None


def test_breaking_is_decided_when_stored():
    a = news.parse_rss(rss(("Exchange hacked", "https://a.example/1", NOW - 5), ("Quiet day", "https://a.example/2", NOW - 4)), "A")
    f = news.store_new(a, NOW)
    assert [(i["title"], i["breaking"]) for i in f] == [("Exchange hacked", True), ("Quiet day", False)]


def test_only_the_newest_are_kept():
    many = [{"id": i, "source": "S", "title": f"t{i}", "link": f"https://a.example/{i}", "ts": NOW - 1000 + i} for i in range(1, news.KEEP + 30)]
    news.store_new(many, NOW)
    assert news.count() == news.KEEP and news.latest(1)[0]["title"] == f"t{news.KEEP + 29}"


# ---------------------------------------------------------------- choices
def test_choices_default_off_and_save():
    u = mk()
    assert news.get_prefs(u["id"]) == {"enabled": False, "breaking_only": False}
    assert news.set_prefs(u, {"enabled": True, "breaking_only": True}) == {"enabled": True, "breaking_only": True}
    for bad in ({}, {"enabled": 1, "breaking_only": False}, {"enabled": True}, {"enabled": True, "breaking_only": "yes"}):
        with pytest.raises(ValueError):
            news.set_prefs(u, bad)
    assert news.get_prefs(u["id"]) == {"enabled": True, "breaking_only": True}


def test_everyone_has_news_free_with_ads():
    assert plans.PLANS["free"]["news"] and plans.PLANS["basic"]["news"] and plans.PLANS["max"]["news"] and plans.PLANS["free"]["ads"]
    news.set_prefs(mk("f@x.com", "free"), {"enabled": True, "breaking_only": False})


# ---------------------------------------------------------------- the alert
def item(title="Bitcoin ETF approved", breaking=True, i=1):
    return {"id": 1000 + i, "source": "Alpha", "title": title, "link": f"https://a.example/{i}", "ts": NOW, "breaking": breaking}


def test_a_paid_person_gets_the_headline():
    u, priv, auth = person()
    push, tg = FakeNet(), FakeNet()
    assert notify.news_dispatch([item()], NOW, push, tg) == 1
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    assert m == {"title": "Breaking News", "body": "Bitcoin ETF approved (Alpha)", "tag": "news-1001", "url": "/?tab=news"}
    assert tg.posts[0]["json"]["text"] == f"Breaking News\nBitcoin ETF approved (Alpha)\n{config.NOTICE}"
    due = users.due_snoozes(time.time() + 301)
    assert users.snooze_count(u["id"]) == 1 and due[0]["symbol"] == "NEWS" and due[0]["tf"] == "news" and due[0]["close_t"] == 1001


def test_a_free_person_gets_only_the_label_never_the_headline():
    u, priv, auth = person("f@x.com", "free")
    push, tg = FakeNet(), FakeNet()
    notify.news_dispatch([item(breaking=False)], NOW, push, tg)
    raw = decrypt_push(push.posts[0]["data"], priv, auth)
    raw = raw.decode() if isinstance(raw, bytes) else raw
    m = json.loads(raw)
    assert m["title"] == "News Alert" and m["body"] == "Open the app to read it."
    assert "Bitcoin" not in raw and "Alpha" not in raw and "Bitcoin" not in json.dumps(tg.posts[0]["json"])


def test_breaking_only_people_and_switched_off_people():
    person("a@x.com", bo=True)
    person("b@x.com")
    person("c@x.com", on=False)
    push = FakeNet()
    assert notify.news_dispatch([item("Quiet", False, 5)], NOW, push, FakeNet()) == 1             # only b
    assert {p["url"] for p in push.posts} == {"https://push.example/b@x.com"}
    push = FakeNet()
    assert notify.news_dispatch([item("Hack", True, 6)], NOW, push, FakeNet()) == 2               # a and b
    assert "https://push.example/c@x.com" not in {p["url"] for p in push.posts}


def test_a_person_is_told_at_most_so_many_an_hour(monkeypatch):
    monkeypatch.setattr(config, "NEWS_MAX_PER_HOUR", 2)
    person()
    push = FakeNet()
    got = [notify.news_dispatch([item(i=i)], NOW + i, push, FakeNet()) for i in range(4)]
    assert got == [1, 1, 0, 0]
    assert notify.news_dispatch([item(i=9)], NOW + 3700, push, FakeNet()) == 1


def test_one_failing_person_does_not_stop_the_rest(monkeypatch):
    person("a@x.com")
    person("b@x.com")
    calls = []

    def boom(u, it, *a):
        calls.append(u["email"])
        raise OSError("x")
    monkeypatch.setattr(notify, "send_news", boom)
    assert notify.news_dispatch([item()], NOW) == 0 and sorted(calls) == ["a@x.com", "b@x.com"]


# ---------------------------------------------------------------- the runner
def test_first_reading_only_fills_the_list_then_new_headlines_alert(monkeypatch):
    person()
    sent = []
    monkeypatch.setattr(notify, "news_dispatch", lambda items, now=None, *a: sent.append([i["title"] for i in items]))
    routes = {"https://alpha.example/rss": rss(("One", "https://a.example/1", time.time() - 60)),
              "https://beta.example/feed": rss(("Two", "https://b.example/1", time.time() - 50))}
    rn = RN.Runner(session=Feeds(routes))
    assert rn.news_tick() == [] and sent == [] and news.count() == 2
    routes["https://alpha.example/rss"] = rss(("One", "https://a.example/1", time.time() - 60), ("Exchange hacked", "https://a.example/3", time.time() - 5))
    got = rn.news_tick()
    assert [i["title"] for i in got] == ["Exchange hacked"] and got[0]["breaking"] is True and sent == [["Exchange hacked"]]
    assert rn.news_tick() == []                                                             # nothing repeated


def test_an_outlet_being_down_does_not_stop_the_others(monkeypatch):
    monkeypatch.setattr(notify, "news_dispatch", lambda *a, **k: None)
    rn = RN.Runner(session=Feeds({"https://alpha.example/rss": 500, "https://beta.example/feed": rss(("Two", "https://b.example/1", time.time()))}))
    rn.news_tick()
    assert news.count() == 1
    rn = RN.Runner(session=Feeds({}))
    assert rn.news_tick() == []


def test_the_outlets_are_asked_politely():
    f = Feeds({})
    RN.Runner(session=f).news_tick()
    assert [c[0] for c in f.calls] == ["https://alpha.example/rss", "https://beta.example/feed"] and "TradeAlert" in f.calls[0][1]["User-Agent"]


def test_coinmarketcap_is_used_only_with_a_key(monkeypatch):
    monkeypatch.setattr(notify, "news_dispatch", lambda *a, **k: None)
    cmc = {"data": [{"title": "CMC story", "source_url": "https://cmc.example/s", "released_at": "2026-10-31T12:00:00.000Z"},
                    {"title": "", "source_url": "https://cmc.example/t", "released_at": "2026-10-31T12:00:00Z"}, {"bad": 1}]}

    class S(Feeds):
        def get(self, url, headers=None, params=None, timeout=None):
            if "coinmarketcap" in url:
                self.calls.append((url, headers, params))
                return Resp(200, cmc)
            return super().get(url, headers, params, timeout)
    s = S({})
    RN.Runner(session=s).news_tick()
    assert not [c for c in s.calls if "coinmarketcap" in c[0]]
    monkeypatch.setattr(config, "CMC_API_KEY", "key123")
    RN.Runner(session=s).news_tick()
    c = [c for c in s.calls if "coinmarketcap" in c[0]][0]
    assert c[1]["X-CMC_PRO_API_KEY"] == "key123"
    assert [i["source"] for i in news.latest()] == ["CoinMarketCap"]
    assert news.parse_cmc(None) == [] and news.parse_cmc({"data": "x"}) == []


# ---------------------------------------------------------------- the web
def seed():
    news.store_new([{"id": 11, "source": "Alpha", "title": "Exchange hacked", "link": "https://a.example/1", "ts": time.time() - 60},
                    {"id": 12, "source": "Beta", "title": "Quiet day", "link": "https://b.example/1", "ts": time.time() - 120}], time.time())


def test_web_paid_person_sees_headlines_and_links():
    seed()
    cl = client()
    j = cl.get("/api/news").get_json()
    assert j["prefs"] == {"enabled": False, "breaking_only": False}
    assert [(i["id"], i["breaking"], i["locked"], i["title"], i["source"], i["link"]) for i in j["items"]] == \
        [(11, True, False, "Exchange hacked", "Alpha", "https://a.example/1"), (12, False, False, "Quiet day", "Beta", "https://b.example/1")]
    r = cl.post("/api/news", json={"enabled": True, "breaking_only": True})
    assert r.status_code == 200 and r.get_json() == {"enabled": True, "breaking_only": True}
    assert cl.post("/api/news", json={"enabled": "x"}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["news"] is True


def test_web_free_person_sees_labels_only_until_an_ad_is_watched():
    seed()
    cl = client("f@x.com", "free")
    items = cl.get("/api/news").get_json()["items"]
    assert items[0] == {"id": 11, "breaking": True, "ts": items[0]["ts"], "locked": True}                # no title, no link, no source
    assert "Exchange" not in json.dumps(items) and "a.example" not in json.dumps(items)
    s = cl.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11})
    assert s.status_code == 200
    assert cl.post("/api/ad/complete", json={"token": s.get_json()["token"]}).status_code == 200
    items = cl.get("/api/news").get_json()["items"]
    assert items[0]["locked"] is False and items[0]["title"] == "Exchange hacked" and items[0]["link"] == "https://a.example/1"
    assert items[1]["locked"] is True                                                                     # the other still needs its own ad
    again = cl.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11})
    assert again.status_code == 400                                                                       # already open: nothing to open


def test_web_the_ad_for_news_is_checked():
    seed()
    f = client("f@x.com", "free")
    for b in ({"symbol": "NEWS", "tf": "news", "close_t": 999}, {"symbol": "NEWS", "tf": "news", "close_t": "11"},
              {"symbol": "NEWS", "tf": "news", "close_t": True}, {"symbol": "NEWS", "tf": "1h", "close_t": 11}, {"symbol": "NEWS", "tf": "news"}):
        assert f.post("/api/ad/start", json=b).status_code == 400, b
    m = client("m@x.com", "max")
    assert m.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11}).status_code == 400   # a plan without ads has none
    with f.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert f.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11}).status_code == 403


def test_web_one_persons_ad_does_not_open_it_for_another():
    seed()
    a, b = client("a@x.com", "free"), client("b@x.com", "free")
    tok = a.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11}).get_json()["token"]
    assert b.post("/api/ad/complete", json={"token": tok}).status_code == 400
    a.post("/api/ad/complete", json={"token": tok})
    assert b.get("/api/news").get_json()["items"][0]["locked"] is True


def test_web_login_notice_and_snooze():
    anon = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert anon.get("/api/news").status_code == 401 and anon.post("/api/news", json={}).status_code == 401
    cl = client()
    u = users.user_by_email("w@x.com")
    users.add_snooze(u["id"], "NEWS", "news", 11, {"title": "t"})
    cl.get("/api/news")
    assert users.snooze_count(u["id"]) == 0
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/news").status_code == 403 and cl.post("/api/news", json={}).status_code == 403


def test_deleting_the_account_removes_the_choices_and_opened_ads():
    seed()
    cl = client("f@x.com", "free")
    cl.post("/api/news", json={"enabled": True, "breaking_only": False})
    t = cl.post("/api/ad/start", json={"symbol": "NEWS", "tf": "news", "close_t": 11}).get_json()["token"]
    cl.post("/api/ad/complete", json={"token": t})
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    for table in ("news_prefs", "reveals"):
        assert dbq.run(lambda c: c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) == 0
    assert news.count() == 2                                                                             # headlines are not personal


def test_a_huge_but_valid_document_is_refused():
    ok = rss(("Fine", "https://a.example/1", NOW))
    assert len(news.parse_rss(ok, "S")) == 1
    assert news.parse_rss(ok + b" " * news.MAX_BYTES, "S") == []
