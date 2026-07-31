from dsm.config import SymbolMap
from dsm.registry import Registry


def _registry():
    return Registry([
        SymbolMap("AAPL", 1.0, {"binance": "AAPLUSDT", "hyperliquid": "xyz:AAPL"}),
        SymbolMap("TSLA", 2.0, {"binance": "TSLAUSDT"}),
    ])


def test_symbols_for_only_configured_venues():
    r = _registry()
    assert r.symbols_for("binance") == {"AAPL": "AAPLUSDT", "TSLA": "TSLAUSDT"}
    assert r.symbols_for("hyperliquid") == {"AAPL": "xyz:AAPL"}
    assert r.symbols_for("sodex") == {}


def test_reverse_mapping_roundtrip():
    r = _registry()
    assert r.canonical_for("binance", "AAPLUSDT") == "AAPL"
    assert r.canonical_for("hyperliquid", "xyz:AAPL") == "AAPL"
    assert r.venue_symbol("hyperliquid", "AAPL") == "xyz:AAPL"
    assert r.venue_symbol("hyperliquid", "TSLA") is None
    assert r.canonical_for("binance", "UNKNOWNUSDT") is None


def test_multiplier_default_and_custom():
    r = _registry()
    assert r.multiplier("AAPL") == 1.0
    assert r.multiplier("TSLA") == 2.0
    assert r.multiplier("MISSING") == 1.0
