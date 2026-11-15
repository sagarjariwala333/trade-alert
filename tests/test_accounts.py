import json
import sqlite3
import time

import pytest
from helpers import *
import dbq
from app import config, users


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "u.db"))
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT", "SOLUSDT"])
    monkeypatch.setattr(config, "MAX_USERS", 0)
    monkeypatch.setattr(users, "_DUMMY_HASH", None)


def mk(email="a@x.com", pw="password1"):
    return users.create_user(email, pw, True)


def test_signup_checks():
    for bad in ("", "nope", "a@b", "a b@x.com", None):
        with pytest.raises(ValueError):
            users.create_user(bad, "password1", True)
    with pytest.raises(ValueError):
        users.create_user("a@x.com", "short", True)
    with pytest.raises(ValueError):
        users.create_user("a@x.com", "x" * 201, True)
    with pytest.raises(ValueError):
        users.create_user("a@x.com", "password1", False)          # must accept the notice
    assert users.count_users() == 0


def test_signup_ok_and_defaults():
    u = mk("  A@X.com ")
    assert u["email"] == "a@x.com" and u["accepted"] is True
    assert u["pairs"] == ["BTCUSDT"] and u["tfs"] == ["1h", "4h", "12h", "1d"]
    assert u["push_on"] is True and u["tg_on"] is True and u["tg_chat"] is None
    with pytest.raises(ValueError):
        mk("a@X.COM")                                              # same email, other case


def test_password_is_hashed_and_checked():
    mk(pw="my secret pw")
    raw = dbq.connect().execute("select pw from users").fetchone()[0]
    assert "my secret pw" not in raw and ("scrypt" in raw or "pbkdf2" in raw)
    assert users.authenticate("a@x.com", "my secret pw")["email"] == "a@x.com"
    assert users.authenticate("A@X.com", "my secret pw") is not None
    assert users.authenticate("a@x.com", "wrong") is None
    assert users.authenticate("nobody@x.com", "my secret pw") is None
    assert users.authenticate("", "") is None
    assert users.authenticate("a@x.com", None) is None


def test_signup_cap(monkeypatch):
    monkeypatch.setattr(config, "MAX_USERS", 2)
    mk("a@x.com"); mk("b@x.com")
    with pytest.raises(ValueError):
        mk("c@x.com")


def test_prefs_checks():
    u = mk()
    ok = users.save_prefs(u["id"], ["ethusdt", "BTCUSDT", "BTCUSDT"], ["1d", "1h"], True, False)
    assert ok["pairs"] == ["ETHUSDT", "BTCUSDT"] and ok["tfs"] == ["1h", "1d"] and ok["tg_on"] is False
    for pairs, tfs in ((["DOGEUSDT"], ["1h"]), ([], ["1h"]), (["BTCUSDT"], []), (["BTCUSDT"], ["7m"]),
                       (["BTCUSDT"], ["3d"])):
        with pytest.raises(ValueError):
            users.save_prefs(u["id"], pairs, tfs, True, True)
    assert users.get_user(u["id"])["pairs"] == ["ETHUSDT", "BTCUSDT"]       # a bad save changes nothing


def test_prefs_limits(monkeypatch):
    u = mk()
    monkeypatch.setattr(config, "MAX_PAIRS_PER_USER", 2)
    monkeypatch.setattr(config, "MAX_TFS_PER_USER", 2)
    with pytest.raises(ValueError):
        users.save_prefs(u["id"], ["BTCUSDT", "ETHUSDT", "SOLUSDT"], ["1h"], True, True)
    with pytest.raises(ValueError):
        users.save_prefs(u["id"], ["BTCUSDT"], ["1h", "4h", "1d"], True, True)


def test_allowed_timeframes_list(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_TIMEFRAMES", ["1h", "4h"])
    u = mk()
    assert u["tfs"] == ["1h", "4h"]                                 # defaults trimmed to what is allowed
    with pytest.raises(ValueError):
        users.save_prefs(u["id"], ["BTCUSDT"], ["1d"], True, True)


def test_active_combos_and_recipients():
    a, b = mk("a@x.com"), mk("b@x.com")
    users.save_prefs(a["id"], ["BTCUSDT"], ["1h", "4h"], True, True)
    users.save_prefs(b["id"], ["BTCUSDT", "ETHUSDT"], ["4h", "1d"], True, True)
    assert users.active_combos() == {("BTCUSDT", "1h"), ("BTCUSDT", "4h"), ("BTCUSDT", "1d"),
                                     ("ETHUSDT", "4h"), ("ETHUSDT", "1d")}
    assert sorted(u["email"] for u in users.recipients("BTCUSDT", "4h")) == ["a@x.com", "b@x.com"]
    assert [u["email"] for u in users.recipients("BTCUSDT", "1h")] == ["a@x.com"]
    assert [u["email"] for u in users.recipients("ETHUSDT", "1h")] == []
    assert [u["email"] for u in users.recipients("SOLUSDT", "4h")] == []


def test_combo_dropped_when_off_the_catalog(monkeypatch):
    a = mk()
    users.save_prefs(a["id"], ["BTCUSDT", "ETHUSDT"], ["1h"], True, True)
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT"])
    assert users.active_combos() == {("BTCUSDT", "1h")}


def test_change_password():
    u = mk()
    with pytest.raises(ValueError):
        users.change_password(u["id"], "wrong", "newpassword")
    with pytest.raises(ValueError):
        users.change_password(u["id"], "password1", "short")
    users.change_password(u["id"], "password1", "newpassword")
    assert users.authenticate("a@x.com", "password1") is None
    assert users.authenticate("a@x.com", "newpassword") is not None


def test_delete_removes_everything():
    u, other = mk("a@x.com"), mk("b@x.com")
    users.add_push(u["id"], "https://push.example/1", "p", "a")
    users.add_push(other["id"], "https://push.example/2", "p", "a")
    users.new_tg_token(u["id"])
    users.claim_alert(u["id"], "BTCUSDT", "1h", 1)
    with pytest.raises(ValueError):
        users.delete_user(u["id"], "wrong")
    assert users.get_user(u["id"]) is not None
    users.delete_user(u["id"], "password1")
    con = dbq.connect()
    for table in ("users", "push_subs", "tg_links", "sent"):
        col = "id" if table == "users" else "user_id"
        assert con.execute(f"select count(*) from {table} where {col}=?", (u["id"],)).fetchone()[0] == 0, table
    assert con.execute("select count(*) from push_subs where user_id=?", (other["id"],)).fetchone()[0] == 1
    assert users.authenticate("a@x.com", "password1") is None


def test_push_device_checks():
    u = mk()
    for ep, p, a in (("http://insecure/x", "p", "a"), ("", "p", "a"), ("https://x/y", "", "a"), ("https://x/y", "p", ""),
                     ("https://x/" + "a" * 1100, "p", "a")):
        with pytest.raises(ValueError):
            users.add_push(u["id"], ep, p, a)
    users.add_push(u["id"], "https://x/y", "p", "a")
    users.add_push(u["id"], "https://x/y", "p2", "a2")              # same device again: replaced, not doubled
    assert users.push_subs(u["id"]) == [{"endpoint": "https://x/y", "p256dh": "p2", "auth": "a2"}]
    users.remove_push("https://x/y", uid=u["id"] + 99)             # somebody else's id removes nothing
    assert len(users.push_subs(u["id"])) == 1
    users.remove_push("https://x/y", uid=u["id"])
    assert users.push_subs(u["id"]) == []


def test_telegram_link_rules(monkeypatch):
    a, b = mk("a@x.com"), mk("b@x.com")
    tok = users.new_tg_token(a["id"])
    assert users.link_telegram("wrong", 555) is None
    assert users.link_telegram(tok, 555) == "a@x.com"
    assert users.get_user(a["id"])["tg_chat"] == "555"
    assert users.link_telegram(tok, 556) is None                    # a code works once
    tok2 = users.new_tg_token(b["id"])
    assert users.link_telegram(tok2, 555) == "b@x.com"              # one chat belongs to one account
    assert users.get_user(a["id"])["tg_chat"] is None and users.get_user(b["id"])["tg_chat"] == "555"
    tok3 = users.new_tg_token(a["id"])
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 3 * 3600)    # a code older than an hour is dead
    assert users.link_telegram(tok3, 777) is None
    monkeypatch.setattr(time, "time", real)
    users.unlink_telegram(chat_id=555)
    assert users.get_user(b["id"])["tg_chat"] is None


def test_new_code_replaces_old():
    a = mk()
    t1 = users.new_tg_token(a["id"])
    t2 = users.new_tg_token(a["id"])
    assert users.link_telegram(t1, 1) is None and users.link_telegram(t2, 1) == "a@x.com"


def test_alert_claimed_once():
    a = mk()
    assert users.claim_alert(a["id"], "BTCUSDT", "1h", 100) is True
    assert users.claim_alert(a["id"], "BTCUSDT", "1h", 100) is False
    assert users.claim_alert(a["id"], "BTCUSDT", "1h", 101) is True
    assert users.claim_alert(a["id"], "BTCUSDT", "4h", 100) is True


def test_secret_key_is_made_once_and_kept():
    k1 = users.secret_key()
    assert len(k1) == 64 and users.secret_key() == k1


def test_clean_password_boundaries():
    assert users.clean_password("12345678") == "12345678"
    with pytest.raises(ValueError):
        users.clean_password("1234567")
    assert users.clean_password("x" * 200)
