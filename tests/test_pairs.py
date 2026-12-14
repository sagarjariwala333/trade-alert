"""The pair list: 20 big coins by default, and a tool that says which ones Binance really lists."""
import importlib
import importlib.util
import os

import pytest
from fakes import Resp
from app import config, market, users

spec = importlib.util.spec_from_file_location("check_pairs", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "check_pairs.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def test_the_default_list_is_50_coins_plus_gold_all_different_usdt_pairs_with_bitcoin_first_and_gold_second():
    assert len(config.TOP_PAIRS) == 51 and len(set(config.TOP_PAIRS)) == 51
    assert config.TOP_PAIRS[:2] == ["BTCUSDT", "XAUUSDT"] and all(p.endswith("USDT") and p == p.upper() and p.isalnum() for p in config.TOP_PAIRS)
    assert not [p for p in config.TOP_PAIRS if p.startswith(("1000", "10000"))]          # no meme-style contracts


def test_the_list_can_be_changed_without_touching_code(monkeypatch):
    monkeypatch.setenv("PAIR_CATALOG", "btcusdt, ethusdt")
    try:
        c = importlib.reload(config)
        assert c.PAIR_CATALOG == ["BTCUSDT", "ETHUSDT"]
    finally:
        monkeypatch.delenv("PAIR_CATALOG")
        c = importlib.reload(config)
    assert c.PAIR_CATALOG == c.TOP_PAIRS


def test_a_new_account_starts_on_bitcoin_and_gold(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "p.db"))
    u = users.create_user("a@x.com", "password1", True)
    assert u["pairs"] == ["BTCUSDT", "XAUUSDT"]
    users.save_prefs(u["id"], ["BTCUSDT", "SUIUSDT", "TONUSDT", "ETHUSDT", "SOLUSDT"], ["1h"], True, True)
    with pytest.raises(ValueError, match="at most"):
        users.save_prefs(u["id"], config.TOP_PAIRS[:6], ["1h"], True, True)
    with pytest.raises(ValueError, match="not on the list"):
        users.save_prefs(u["id"], ["PEPEUSDT"], ["1h"], True, True)


class Info:
    def __init__(self, symbols, code=200):
        self.symbols, self.code = symbols, code

    def get(self, url, params=None, timeout=None):
        assert url.endswith("/fapi/v1/exchangeInfo")
        return Resp(self.code, {"symbols": self.symbols})


def sym(name, status="TRADING", kind="PERPETUAL", quote="USDT"):
    return {"symbol": name, "status": status, "contractType": kind, "quoteAsset": quote}


def test_only_trading_usdt_perpetuals_count():
    got = market.fetch_symbols(Info([sym("BTCUSDT"), sym("ETHUSDT", status="SETTLING"), sym("BTCUSDT_250627", kind="CURRENT_QUARTER"),
                                     sym("BTCUSD_PERP", quote="USD"), "junk", sym("SOLUSDT")]))
    assert got == {"BTCUSDT", "SOLUSDT"}
    assert market.fetch_symbols(Info([], 200)) == set()
    with pytest.raises(RuntimeError):
        market.fetch_symbols(Info([], 503))


def test_the_tool_reports_pairs_binance_does_not_list(monkeypatch):
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT", "ETHUSDT", "FOOUSDT"])
    lines = []
    assert tool.main(["t"], lines.append, Info([sym("BTCUSDT"), sym("ETHUSDT")])) == 1
    assert lines == ["NOT LISTED: FOOUSDT", "2 of 3 pairs are listed"]
    lines.clear()
    monkeypatch.setattr(config, "PAIR_CATALOG", ["BTCUSDT"])
    assert tool.main(["t"], lines.append, Info([sym("BTCUSDT")])) == 0 and lines == ["1 of 1 pairs are listed"]
    lines.clear()
    assert tool.main(["t"], lines.append, Info([], 503)) == 1 and "could not read Binance" in lines[0]
    lines.clear()
    assert tool.main(["t"], lines.append, Info([])) == 1 and "no symbols" in lines[0]
