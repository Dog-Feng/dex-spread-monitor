import pytest

from dsm.connectors.binance import _funding_interval_hours, _funding_per_hour


def test_binance_funding_rate_normalized_to_one_hour():
    assert _funding_per_hour("0.0008", 8) == pytest.approx(0.0001)
    assert _funding_per_hour("-0.0003", 3) == pytest.approx(-0.0001)
    assert _funding_per_hour("0.0001", 1) == pytest.approx(0.0001)


def test_binance_funding_rate_uses_standard_fallback_interval():
    assert _funding_per_hour("0.0008", None) == pytest.approx(0.0001)
    assert _funding_per_hour("0.0008", 0) == pytest.approx(0.0001)
    assert _funding_per_hour("", 8) is None


def test_binance_funding_interval_parsing():
    assert _funding_interval_hours({"fundingIntervalHours": 4}) == 4.0
    assert _funding_interval_hours({"fundingIntervalHours": "8"}) == 8.0
    assert _funding_interval_hours({"fundingIntervalHours": None}) is None
