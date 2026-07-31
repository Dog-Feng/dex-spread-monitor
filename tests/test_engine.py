import pytest

from dsm.config import SpreadCfg, SymbolMap
from dsm.engine import Engine
from dsm.models import Quote, compute_spread_bps
from dsm.registry import Registry


def _engine(stale_seconds=5.0):
    reg = Registry([
        SymbolMap("AAPL", 1.0, {"binance": "AAPLUSDT", "hyperliquid": "xyz:AAPL"}),
    ])
    return Engine(reg, SpreadCfg(stale_seconds=stale_seconds))


def _quote(venue, mark, ts, symbol):
    return Quote(venue=venue, canonical="AAPL", venue_symbol=symbol,
                 mark_px=mark, ts_source=ts, ts_recv=ts, quote_ccy="USDT")


def test_compute_spread_bps():
    assert compute_spread_bps(100.0, 100.0) == 0.0
    assert compute_spread_bps(101.0, 100.0) == pytest.approx(99.50, abs=0.01)
    assert compute_spread_bps(100.0, 101.0) == pytest.approx(-99.50, abs=0.01)
    assert compute_spread_bps(0.0, 0.0) == 0.0  # 防除零


def test_single_venue_yields_no_spread():
    eng = _engine()
    assert eng.process_quote(_quote("binance", 100.0, 1000.0, "AAPLUSDT"), now=1000.0) == []


def test_pair_spread_direction_and_value():
    eng = _engine()
    eng.process_quote(_quote("binance", 100.0, 1000.0, "AAPLUSDT"), now=1000.0)
    spreads = eng.process_quote(_quote("hyperliquid", 101.0, 1000.0, "xyz:AAPL"), now=1000.0)

    assert len(spreads) == 1
    s = spreads[0]
    # 方向按字典序固定: binance < hyperliquid
    assert (s.venue_a, s.venue_b) == ("binance", "hyperliquid")
    assert s.mark_a == 100.0 and s.mark_b == 101.0
    assert s.spread_abs == pytest.approx(-1.0)
    assert s.spread_bps == pytest.approx(-99.50, abs=0.01)
    assert s.stale is False


def test_staleness_guard():
    eng = _engine(stale_seconds=5.0)
    # 币安腿在 t=1000 收到, Hyperliquid 腿在 t=1012 —— 币安腿已过期 12s
    eng.process_quote(_quote("binance", 100.0, 1000.0, "AAPLUSDT"), now=1000.0)
    spreads = eng.process_quote(_quote("hyperliquid", 101.0, 1012.0, "xyz:AAPL"), now=1012.0)
    assert spreads[0].stale is True


def test_only_pairs_touching_updated_venue():
    # 三个场所时, 更新一个场所只产出与之相关的对 (不重算无关对)
    reg = Registry([SymbolMap("AAPL", 1.0, {
        "binance": "AAPLUSDT", "hyperliquid": "xyz:AAPL", "sodex": "AAPL-PERP"})])
    eng = Engine(reg, SpreadCfg())
    eng.process_quote(_quote("binance", 100.0, 1.0, "AAPLUSDT"), now=1.0)
    eng.process_quote(_quote("hyperliquid", 101.0, 1.0, "xyz:AAPL"), now=1.0)
    s = Quote(venue="sodex", canonical="AAPL", venue_symbol="AAPL-PERP",
              mark_px=102.0, ts_source=1.0, ts_recv=1.0, quote_ccy="USD")
    spreads = eng.process_quote(s, now=1.0)
    pairs = {(x.venue_a, x.venue_b) for x in spreads}
    assert pairs == {("binance", "sodex"), ("hyperliquid", "sodex")}
