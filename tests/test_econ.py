"""Economic calendar: events from a JSON list, alerts a set time before, once per event. Free opens each event after an ad."""
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fakes import FakeNet, new_device, decrypt_push, Resp
import dbq
from app import config, econ, notify, plans, users, web, runner as RN
from test_live import db, mk, FR, client      # noqa: F401  (db is the autouse fixture)

NOW = 1_800_000_000


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    econ.reset_caps()
    monkeypatch.setattr(config, "AD_SECONDS", 0)
    monkeypatch.setattr(config, "CALENDAR_URL", "https://cal.example/week.json")
    yield


def iso(ts, hours=-5):
    return datetime.fromtimestamp(ts, timezone(timedelta(hours=hours))).isoformat()


def row(title="CPI m/m", country="USD", ts=NOW + 600, impact="High", forecast="0.3%", previous="0.4%"):
    return {"title": title, "country": country, "date": iso(ts), "impact": impact, "forecast": forecast, "previous": previous}


def feed(*rows):
    return json.dumps(list(rows)).encode()


class Src:
    """A fake calendar source: bytes, or an int status to fail with."""
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def get(self, url, headers=None, params=None, timeout=None):
        self.calls.append((url, headers))
        r = self.answer
        resp = Resp(r if isinstance(r, int) else 200, {})
        resp.content = b"" if isinstance(r, int) else r
        return resp


def person(email="a@x.com", plan=None, **prefs):
    u = mk(email, plan)
    priv, sub, auth = new_device()
    users.add_push(u["id"], f"https://push.example/{email}", sub["p256dh"], sub["auth"])
    users.link_telegram(users.new_tg_token(u["id"]), 100)
    p = {"enabled": True, "lead": 15, "impact": "high", "currency": "USD"}
    p.update(prefs)
    if p["enabled"] is not None:
        econ.set_prefs(u, p)
    return u, priv, auth


def put(*rows, now=NOW):
    return econ.store(econ.parse(feed(*rows)), now)


# ---------------------------------------------------------------- reading the list
def test_a_list_is_read_into_clean_events():
    ev = econ.parse(feed(row(), row("Rate <b>decision</b>", "eur", NOW + 5000, "Medium", "", "")))
    assert [(e["title"], e["country"], e["impact"], e["forecast"], e["previous"]) for e in ev] == \
        [("CPI m/m", "USD", "high", "0.3%", "0.4%"), ("Rate decision", "EUR", "medium", "", "")]
    assert ev[0]["ts"] == NOW + 600 and 0 < ev[0]["id"] < 2 ** 48 and ev[0]["id"] != ev[1]["id"]


def test_the_same_event_keeps_its_number_when_the_time_or_forecast_changes():
    a = econ.parse(feed(row(ts=NOW + 600)))[0]
    b = econ.parse(feed(row(ts=NOW + 1200, forecast="0.5%")))[0]
    assert a["id"] == b["id"]
    assert put(row(ts=NOW + 600)) == 1 and put(row(ts=NOW + 1200, forecast="0.5%")) == 1
    e = econ.upcoming(NOW)[0]
    assert e["ts"] == NOW + 1200 and e["forecast"] == "0.5%"


@pytest.mark.parametrize("data", [None, "", b"", b"not json", b"{}", b'{"a": 1}', b"5", b"[1, 2, \"x\", null]", "[]",
                                  b"x" * (econ.MAX_BYTES + 1), "x" * (econ.MAX_BYTES + 1)])
def test_bad_documents_give_nothing(data):
    assert econ.parse(data) == []


@pytest.mark.parametrize("bad", [
    {"country": "USD", "date": iso(NOW), "impact": "High"},                              # no title
    {"title": "t", "date": iso(NOW), "impact": "High"},                                  # no country
    {"title": "t", "country": "US$", "date": iso(NOW), "impact": "High"},                # not a currency code
    {"title": "t", "country": "USD", "impact": "High"},                                  # no date
    {"title": "t", "country": "USD", "date": "garbage", "impact": "High"},
    {"title": "t", "country": "USD", "date": iso(NOW), "impact": "Holiday"},             # not an impact we use
    {"title": "t", "country": "USD", "date": iso(NOW)},
    {"title": "   ", "country": "USD", "date": iso(NOW), "impact": "High"},
])
def test_rows_that_are_not_complete_are_dropped(bad):
    assert econ.parse(feed(bad)) == []


def test_parse_takes_text_bytes_or_a_list():
    r = [row()]
    assert len(econ.parse(json.dumps(r))) == len(econ.parse(json.dumps(r).encode())) == len(econ.parse(r)) == 1


def test_text_is_made_safe():
    e = econ.parse(feed(row("<script>x</script>Bold\x00 \n" + "y" * 400, forecast="<i>1</i>%" + "z" * 100)))[0]
    assert "<" not in e["title"] and "\x00" not in e["title"] and len(e["title"]) <= 120 and len(e["forecast"]) <= 30 and "<" not in e["forecast"]


# ---------------------------------------------------------------- the list we keep
def test_old_events_are_forgotten_and_the_list_is_in_time_order():
    put(row("Old", ts=NOW - 3 * 86400), row("Later", ts=NOW + 7200), row("Soon", ts=NOW + 600), row("JustStarted", ts=NOW - 1800), row("LongGone", ts=NOW - 2 * 3600))
    assert [e["title"] for e in econ.upcoming(NOW)] == ["JustStarted", "Soon", "Later"]          # an hour back is still shown
    assert econ.get(econ.parse(feed(row("Old", ts=NOW - 3 * 86400)))[0]["id"]) is None
    assert econ.get(econ.parse(feed(row("Soon", ts=NOW + 600)))[0]["id"])["title"] == "Soon"
    assert econ.get(5) is None


# ---------------------------------------------------------------- choices
def test_choices_default_off_and_save():
    u = mk()
    assert econ.get_prefs(u["id"]) == {"enabled": False, "lead": 15, "impact": "high", "currency": "USD"}
    got = econ.set_prefs(u, {"enabled": True, "lead": 30, "impact": "medium", "currency": "ALL"})
    assert got == {"enabled": True, "lead": 30, "impact": "medium", "currency": "ALL"} == econ.get_prefs(u["id"])
    good = {"enabled": True, "lead": 5, "impact": "high", "currency": "EUR"}
    for k, v in (("enabled", 1), ("enabled", None), ("lead", 7), ("lead", True), ("lead", "15"), ("impact", "low"), ("impact", "HIGH"),
                 ("currency", "XYZ"), ("currency", "usd"), ("currency", None)):
        with pytest.raises(ValueError):
            econ.set_prefs(u, dict(good, **{k: v}))
    with pytest.raises(ValueError):
        econ.set_prefs(u, {})
    assert econ.get_prefs(u["id"]) == {"enabled": True, "lead": 30, "impact": "medium", "currency": "ALL"}        # bad tries changed nothing


def test_everyone_has_the_calendar_free_with_ads():
    assert all(plans.PLANS[p]["calendar"] for p in ("free", "basic", "max")) and plans.PLANS["free"]["ads"]
    econ.set_prefs(mk("f@x.com", "free"), {"enabled": True, "lead": 5, "impact": "high", "currency": "USD"})


def test_a_plan_without_the_calendar_cannot_switch_it_on(monkeypatch):
    monkeypatch.setitem(plans.PLANS["free"], "calendar", False)
    with pytest.raises(ValueError):
        econ.set_prefs(mk("f@x.com", "free"), {"enabled": True, "lead": 5, "impact": "high", "currency": "USD"})
    u, *_ = person("g@x.com", "max")
    monkeypatch.setitem(plans.PLANS["max"], "calendar", False)
    put(row(ts=NOW + 100))
    assert econ.pending(NOW) == []                                                                              # and gets nothing


# ---------------------------------------------------------------- who is told, and when
def names(now=NOW):
    return sorted((u["email"], e["title"], m) for u, e, m in econ.pending(now))


def test_told_only_inside_the_lead_time():
    person(lead=15)
    put(row("In10", ts=NOW + 600), row("In15", ts=NOW + 900), row("In16", ts=NOW + 960), row("Now", ts=NOW), row("Past", ts=NOW - 60))
    assert names() == [("a@x.com", "In10", 10), ("a@x.com", "In15", 15)]                      # exactly 15 min counts; the one that began does not


def test_minutes_left_round_up_and_never_show_zero():
    person(lead=15)
    put(row("A", ts=NOW + 61), row("B", ts=NOW + 1))
    assert names() == [("a@x.com", "A", 2), ("a@x.com", "B", 1)]


@pytest.mark.parametrize("prefs,expected", [
    ({"impact": "high", "currency": "USD"}, ["HighUSD"]),
    ({"impact": "medium", "currency": "USD"}, ["HighUSD", "MedUSD"]),
    ({"impact": "high", "currency": "EUR"}, ["HighEUR"]),
    ({"impact": "high", "currency": "ALL"}, ["HighEUR", "HighUSD"]),
    ({"impact": "medium", "currency": "ALL"}, ["HighEUR", "HighUSD", "MedEUR", "MedUSD"]),
])
def test_impact_and_country_choices(prefs, expected):
    person(**prefs)
    put(row("HighUSD", "USD", NOW + 300, "High"), row("MedUSD", "USD", NOW + 300, "Medium"), row("LowUSD", "USD", NOW + 300, "Low"),
        row("HighEUR", "EUR", NOW + 300, "High"), row("MedEUR", "EUR", NOW + 300, "Medium"))
    assert sorted(t for _, t, _ in names()) == expected


def test_a_longer_lead_is_told_sooner_and_switched_off_people_are_not_told():
    person("a@x.com", lead=60)
    person("b@x.com", lead=5)
    person("c@x.com", enabled=False)
    put(row(ts=NOW + 1800))
    assert names() == [("a@x.com", "CPI m/m", 30)]
    assert names(NOW + 1500) == [("a@x.com", "CPI m/m", 5), ("b@x.com", "CPI m/m", 5)]


def test_one_alert_per_event_even_when_asked_again_and_again():
    u, *_ = person()
    put(row(ts=NOW + 300))
    push, tg = FakeNet(), FakeNet()
    assert notify.calendar_dispatch(NOW, push, tg) == 1
    assert notify.calendar_dispatch(NOW + 30, push, tg) == 0 and notify.calendar_dispatch(NOW + 60, push, tg) == 0
    assert len(push.posts) == 1
    put(row(ts=NOW + 300, forecast="0.9%"), now=NOW + 90)                           # the list is read again: still the same event
    assert notify.calendar_dispatch(NOW + 90, push, tg) == 0


def test_a_moved_event_is_not_told_twice():
    person()
    put(row(ts=NOW + 300))
    push = FakeNet()
    notify.calendar_dispatch(NOW, push, FakeNet())
    put(row(ts=NOW + 700), now=NOW + 10)
    assert notify.calendar_dispatch(NOW + 10, push, FakeNet()) == 0


def test_sent_marks_of_forgotten_events_are_cleaned():
    u, *_ = person()
    put(row(ts=NOW + 300))
    notify.calendar_dispatch(NOW, FakeNet(), FakeNet())
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM econ_sent").fetchone()[0]) == 1
    econ.store([], NOW + 3 * 86400)
    assert dbq.run(lambda c: c.execute("SELECT COUNT(*) FROM econ_sent").fetchone()[0]) == 0


# ---------------------------------------------------------------- the alert
def test_a_paid_person_gets_the_event_and_the_numbers():
    u, priv, auth = person("p@x.com", "max")
    put(row(ts=NOW + 300))
    push, tg = FakeNet(), FakeNet()
    assert notify.calendar_dispatch(NOW, push, tg) == 1
    m = json.loads(decrypt_push(push.posts[0]["data"], priv, auth))
    ev = econ.upcoming(NOW)[0]
    assert m == {"title": "Economic Event", "body": "CPI m/m (USD) starts in 5 min. Economists' poll 0.3%, previous 0.4%.", "tag": f"cal-{ev['id']}", "url": "/?tab=calendar"}
    assert tg.posts[0]["json"]["text"] == f"Economic Event\nCPI m/m (USD) starts in 5 min. Economists' poll 0.3%, previous 0.4%.\n{config.NOTICE}"
    due = users.due_snoozes(time.time() + 301)
    assert users.snooze_count(u["id"]) == 1 and due[0]["symbol"] == "CAL" and due[0]["tf"] == "calendar" and due[0]["close_t"] == ev["id"]


def test_an_event_without_numbers_has_no_numbers_sentence():
    u, priv, auth = person("p@x.com", "max")
    put(row(ts=NOW + 300, forecast="", previous=""))
    push = FakeNet()
    notify.calendar_dispatch(NOW, push, FakeNet())
    assert json.loads(decrypt_push(push.posts[0]["data"], priv, auth))["body"] == "CPI m/m (USD) starts in 5 min."


def test_a_free_person_gets_only_the_label_never_the_event():
    u, priv, auth = person("f@x.com", "free")
    put(row("Secret title", ts=NOW + 300))
    push, tg = FakeNet(), FakeNet()
    notify.calendar_dispatch(NOW, push, tg)
    raw = decrypt_push(push.posts[0]["data"], priv, auth)
    raw = raw.decode() if isinstance(raw, bytes) else raw
    m = json.loads(raw)
    assert m["title"] == "Economic Event" and m["body"] == "Open the app to see it."
    assert "Secret" not in raw and "USD" not in raw and "0.3" not in raw
    assert "Secret" not in json.dumps(tg.posts[0]["json"]) and "0.3" not in json.dumps(tg.posts[0]["json"])


def test_a_person_is_told_at_most_so_many_an_hour(monkeypatch):
    monkeypatch.setattr(config, "CALENDAR_MAX_PER_HOUR", 2)
    person()
    put(*[row(f"E{i}", ts=NOW + 300 + i) for i in range(4)])
    push = FakeNet()
    assert notify.calendar_dispatch(NOW, push, FakeNet()) == 2
    assert notify.calendar_dispatch(NOW + 10, push, FakeNet()) == 0
    put(row("Later", ts=NOW + 3700 + 300), now=NOW + 3700)
    assert notify.calendar_dispatch(NOW + 3700, push, FakeNet()) == 1                 # an hour later there is room again


def test_a_held_back_event_stays_unmarked(monkeypatch):
    monkeypatch.setattr(config, "CALENDAR_MAX_PER_HOUR", 1)
    u, *_ = person()
    put(row("A", ts=NOW + 300), row("B", ts=NOW + 400))
    assert notify.calendar_dispatch(NOW, FakeNet(), FakeNet()) == 1
    assert [t for _, t, _ in names(NOW + 10)] == ["B"]


def test_one_failing_person_does_not_stop_the_rest(monkeypatch):
    person("a@x.com")
    person("b@x.com")
    put(row(ts=NOW + 300))
    calls = []

    def boom(u, ev, minutes, *a):
        calls.append(u["email"])
        raise OSError("x")
    monkeypatch.setattr(notify, "send_calendar", boom)
    assert notify.calendar_dispatch(NOW) == 0 and sorted(calls) == ["a@x.com", "b@x.com"]
    assert sorted(e for e, _, _ in names()) == ["a@x.com", "b@x.com"]                      # failed ones are tried again next time


# ---------------------------------------------------------------- the runner
def test_the_source_is_read_once_an_hour_but_alerts_are_checked_every_time():
    person()
    src = Src(feed(row(ts=time.time() + 300)))
    rn = RN.Runner(session=src)
    t0 = time.time()
    assert rn.calendar_tick(t0) == 1 and len(src.calls) == 1
    assert rn.calendar_tick(t0 + 30) == 0 and len(src.calls) == 1                          # not asked again so soon
    assert rn.calendar_tick(t0 + config.CALENDAR_FETCH_SECONDS + 1) == 0 and len(src.calls) == 2
    assert src.calls[0][0] == "https://cal.example/week.json" and "TradeAlert" in src.calls[0][1]["User-Agent"]


@pytest.mark.parametrize("bad", [500, b"garbage", b"", b"{}"])
def test_the_source_being_down_still_alerts_for_what_we_have(bad):
    person()
    put(row(ts=NOW + 300))
    assert RN.Runner(session=Src(bad)).calendar_tick(NOW) == 1
    assert [e["title"] for e in econ.upcoming(NOW)] == ["CPI m/m"]                         # and what we had is still there


def test_a_failed_fetch_is_not_retried_every_half_minute():
    src = Src(500)
    rn = RN.Runner(session=src)
    rn.calendar_tick(NOW)
    rn.calendar_tick(NOW + 30)
    assert len(src.calls) == 1


# ---------------------------------------------------------------- the web
def seed():
    t = time.time()
    put(row("CPI m/m", "USD", t + 3000), row("Rate decision", "EUR", t + 6000, "Medium", "", ""), now=t)
    return {e["title"]: e["id"] for e in econ.upcoming(t)}


def test_web_paid_person_sees_events_and_saves_choices():
    ids = seed()
    cl = client()
    j = cl.get("/api/calendar").get_json()
    assert j["prefs"] == {"enabled": False, "lead": 15, "impact": "high", "currency": "USD"} and j["leads"] == [5, 15, 30, 60]
    assert "USD" in j["currencies"]
    assert [(i["id"], i["impact"], i["locked"], i["title"], i["country"], i["forecast"], i["previous"]) for i in j["items"]] == \
        [(ids["CPI m/m"], "high", False, "CPI m/m", "USD", "0.3%", "0.4%"), (ids["Rate decision"], "medium", False, "Rate decision", "EUR", "", "")]
    r = cl.post("/api/calendar", json={"enabled": True, "lead": 30, "impact": "medium", "currency": "ALL"})
    assert r.status_code == 200 and r.get_json() == {"enabled": True, "lead": 30, "impact": "medium", "currency": "ALL"}
    assert cl.post("/api/calendar", json={"enabled": True, "lead": 31, "impact": "high", "currency": "USD"}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["calendar"] is True


def test_web_free_person_sees_labels_only_until_an_ad_is_watched():
    ids = seed()
    cl = client("f@x.com", "free")
    items = cl.get("/api/calendar").get_json()["items"]
    assert items[0] == {"id": ids["CPI m/m"], "impact": "high", "ts": items[0]["ts"], "locked": True}               # no title, country or numbers
    assert "CPI" not in json.dumps(items) and "USD" not in json.dumps(items) and "0.3" not in json.dumps(items)
    s = cl.post("/api/ad/start", json={"symbol": "CAL", "tf": "calendar", "close_t": ids["CPI m/m"]})
    assert s.status_code == 200
    assert cl.post("/api/ad/complete", json={"token": s.get_json()["token"]}).status_code == 200
    items = cl.get("/api/calendar").get_json()["items"]
    assert items[0]["locked"] is False and items[0]["title"] == "CPI m/m" and items[0]["forecast"] == "0.3%"
    assert items[1]["locked"] is True
    assert cl.post("/api/ad/start", json={"symbol": "CAL", "tf": "calendar", "close_t": ids["CPI m/m"]}).status_code == 400


def test_web_the_ad_for_an_event_is_checked():
    ids = seed()
    f = client("f@x.com", "free")
    eid = ids["CPI m/m"]
    for b in ({"symbol": "CAL", "tf": "calendar", "close_t": 999}, {"symbol": "CAL", "tf": "calendar", "close_t": str(eid)},
              {"symbol": "CAL", "tf": "calendar", "close_t": True}, {"symbol": "CAL", "tf": "1h", "close_t": eid}, {"symbol": "CAL", "tf": "calendar"},
              {"symbol": "NEWS", "tf": "calendar", "close_t": eid}):
        assert f.post("/api/ad/start", json=b).status_code == 400, b
    m = client("m@x.com", "max")
    assert m.post("/api/ad/start", json={"symbol": "CAL", "tf": "calendar", "close_t": eid}).status_code == 400    # a plan without ads has none
    with f.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert f.post("/api/ad/start", json={"symbol": "CAL", "tf": "calendar", "close_t": eid}).status_code == 403


def test_web_login_notice_and_snooze():
    anon = web.create_app(FR(), FakeNet(), FakeNet()).test_client()
    assert anon.get("/api/calendar").status_code == 401 and anon.post("/api/calendar", json={}).status_code == 401
    cl = client()
    u = users.user_by_email("w@x.com")
    users.add_snooze(u["id"], "CAL", "calendar", 11, {"title": "t"})
    cl.get("/api/calendar")
    assert users.snooze_count(u["id"]) == 0
    with cl.session_transaction() as s:
        s["ack_at"] = time.time() - 5 * 3600
    assert cl.get("/api/calendar").status_code == 403 and cl.post("/api/calendar", json={}).status_code == 403


def test_web_a_plan_without_the_calendar_is_refused(monkeypatch):
    seed()
    cl = client("m@x.com", "max")
    monkeypatch.setitem(plans.PLANS["max"], "calendar", False)
    assert cl.get("/api/calendar").status_code == 403
    assert cl.post("/api/calendar", json={"enabled": True, "lead": 5, "impact": "high", "currency": "USD"}).status_code == 400
    assert cl.get("/api/me").get_json()["plan"]["calendar"] is False


def test_deleting_the_account_removes_choices_marks_and_opened_ads():
    ids = seed()
    cl = client("f@x.com", "free")
    cl.post("/api/calendar", json={"enabled": True, "lead": 60, "impact": "medium", "currency": "ALL"})
    u = users.user_by_email("f@x.com")
    econ.mark_sent(u["id"], ids["CPI m/m"])
    t = cl.post("/api/ad/start", json={"symbol": "CAL", "tf": "calendar", "close_t": ids["CPI m/m"]}).get_json()["token"]
    cl.post("/api/ad/complete", json={"token": t})
    assert cl.post("/api/account/delete", json={"password": "password1"}).status_code == 200
    for table in ("econ_prefs", "econ_sent", "reveals"):
        assert dbq.run(lambda c: c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]) == 0
    assert len(econ.upcoming()) == 2                                                                              # events are not personal


def test_true_is_not_a_lead_time_even_if_one_minute_is_allowed(monkeypatch):
    monkeypatch.setattr(config, "CALENDAR_LEADS", [1, 5, 15])
    u = mk()
    assert econ.set_prefs(u, {"enabled": True, "lead": 1, "impact": "high", "currency": "USD"})["lead"] == 1
    with pytest.raises(ValueError):
        econ.set_prefs(u, {"enabled": True, "lead": True, "impact": "high", "currency": "USD"})
