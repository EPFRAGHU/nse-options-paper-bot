import pytest

from optbot.market import fill_price, leg_charges, tick_round


def test_fill_sell_moves_down():
    assert fill_price(100.0, "SELL") == 99.0
    assert fill_price(20.0, "SELL") == 19.5  # minimum slippage of 0.50
    assert fill_price(33.33, "SELL") == 32.80  # 32.83 rounded down to the 0.05 tick


def test_fill_buy_moves_up():
    assert fill_price(100.0, "BUY") == 101.0
    assert fill_price(20.02, "BUY") == 20.55  # 20.52 rounded up to the 0.05 tick


def test_fill_never_below_tick():
    assert fill_price(0.3, "SELL") == 0.05


def test_tick_round_exact_in_paise():
    assert tick_round(76.25, "down") == 76.25
    assert tick_round(76.26, "up") == 76.30
    assert tick_round(76.29, "down") == 76.25


def test_leg_charges_sell():
    # brokerage 20 + STT 2.34 + exchange 0.8197 + SEBI 0.0023 + GST 18% of 20.8220
    assert leg_charges("SELL", 2340.0) == pytest.approx(26.91, abs=0.01)


def test_leg_charges_buy():
    # stamp 0.003% replaces STT on a buy
    assert leg_charges("BUY", 2340.0) == pytest.approx(20 + 0.8197 + 0.0023 + 0.0702 + 3.7480, abs=0.01)
