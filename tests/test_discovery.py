from dsm.discovery import build_symbols


def test_build_symbols_intersection_and_market():
    catalogs = {
        "binance": {"AAPL": "AAPLUSDT", "TSLA": "TSLAUSDT", "NVDA": "NVDAUSDT"},
        "hyperliquid": {"AAPL": "xyz:AAPL", "TSLA": "xyz:TSLA", "GME": "xyz:GME"},
        "sodex": {"AAPL": "AAPL-USD", "TSLA": "TSLA-USD"},
    }
    markets = {"AAPL": "US", "TSLA": "US", "NVDA": "US"}
    syms = build_symbols(catalogs, markets)

    # 只有三家都有的 AAPL / TSLA 入选 (NVDA 缺 sodex, GME 缺 binance/sodex)
    assert [s.canonical for s in syms] == ["AAPL", "TSLA"]
    aapl = syms[0]
    assert aapl.venue_symbols == {
        "binance": "AAPLUSDT", "hyperliquid": "xyz:AAPL", "sodex": "AAPL-USD"}
    assert aapl.market == "US"


def test_build_symbols_two_venue_fallback():
    # SoDEX 不可达时, 仅按 币安 ∩ Hyperliquid 求交集
    catalogs = {
        "binance": {"AAPL": "AAPLUSDT", "MSFT": "MSFTUSDT"},
        "hyperliquid": {"AAPL": "xyz:AAPL", "MSFT": "xyz:MSFT", "TSLA": "xyz:TSLA"},
    }
    syms = build_symbols(catalogs, {})
    assert [s.canonical for s in syms] == ["AAPL", "MSFT"]
    assert all(s.market == "US" for s in syms)   # 无 market 信息时默认 US


def test_build_symbols_empty():
    assert build_symbols({}, {}) == []
