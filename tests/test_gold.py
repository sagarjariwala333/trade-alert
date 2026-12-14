"""Gold (Binance XAUUSDT, a TradFi perpetual) is on the list, futures only, and a new account starts with BTC and gold."""
import pytest

from app import config, main, market, plans, users
from test_launch_fixes import PW                              # noqa: F401
from test_live import db                                       # noqa: F401  (autouse database)
from test_pairs import Info, sym


@pytest.fixture(autouse=True)
def real_list(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", list(config.TOP_PAIRS))         # the test set-up trims it to BTC and ETH
    monkeypatch.setattr(config, "SPOT_CATALOG", [p for p in config.PAIR_CATALOG if p not in config.FUTURES_ONLY])


def test_the_default_for_a_new_account_is_btc_and_gold():
    assert config.DEFAULT_PAIRS == ["BTCUSDT", "XAUUSDT"]
    assert users.default_pairs() == ["BTCUSDT", "XAUUSDT"]
    u = users.create_user("gold@x.com", PW, True)
    assert u["pairs"] == ["BTCUSDT", "XAUUSDT"]


def test_gold_is_a_futures_pair_and_never_a_spot_pair():
    assert config.valid_pair("XAUUSDT") and "XAUUSDT" in config.PAIR_CATALOG
    assert not config.valid_pair("XAUUSDT.SPOT") and "XAUUSDT.SPOT" not in config.spot_pairs()
    assert "BTCUSDT.SPOT" in config.spot_pairs()


def test_a_free_account_has_room_for_both_and_can_change_them():
    free = plans.get_effective("free")
    assert plans.cap(free, "max_pairs", config.MAX_PAIRS_PER_USER) >= 2
    u = users.create_user("free@x.com", PW, True)
    users.save_prefs(u["id"], ["ETHUSDT"], ["1h"], True, True)                 # a person may swap them whenever they want
    assert users.get_user(u["id"])["pairs"] == ["ETHUSDT"]
    users.save_prefs(u["id"], ["BTCUSDT", "XAUUSDT"], ["1h"], True, True)
    assert users.get_user(u["id"])["pairs"] == ["BTCUSDT", "XAUUSDT"]


def test_binance_lists_gold_as_a_tradfi_perpetual_and_it_still_counts():
    got = market.fetch_symbols(Info([sym("BTCUSDT"), sym("XAUUSDT", kind="TRADIFI_PERPETUAL"), sym("XAUUSDT_X", kind="CURRENT_QUARTER")]))
    assert got == {"BTCUSDT", "XAUUSDT"}


def test_start_up_keeps_gold_futures_only_even_if_a_spot_list_names_it(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "XAUUSDT"])
    monkeypatch.setattr(market, "fetch_symbols", lambda s=None: {"BTCUSDT", "XAUUSDT"})
    monkeypatch.setattr(market, "fetch_spot_symbols", lambda s=None: {"BTCUSDT", "XAUUSDT"})
    main.drop_unlisted_pairs(out=lambda m: None)
    assert config.PAIR_CATALOG == ["BTCUSDT", "XAUUSDT"] and config.SPOT_CATALOG == ["BTCUSDT"]


def test_if_binance_does_not_list_gold_the_default_falls_back_to_what_is_left(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT"])
    assert users.default_pairs() == ["BTCUSDT"]
