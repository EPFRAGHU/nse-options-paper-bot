import math
from datetime import date, datetime

import pytest

from optbot.greeks import bs_price, delta, implied_vol, years_to_expiry

S, K, T = 25900.0, 25900.0, 7 / 365


def test_put_call_parity():
    c = bs_price(S, K, T, 0.15, "CE")
    p = bs_price(S, K, T, 0.15, "PE")
    assert c - p == pytest.approx(S - K * math.exp(-0.065 * T), abs=1e-6)


@pytest.mark.parametrize("kind,strike", [("CE", 26300), ("PE", 25500), ("CE", 25900)])
@pytest.mark.parametrize("sigma", [0.08, 0.15, 0.4])
def test_iv_round_trip(kind, strike, sigma):
    price = bs_price(S, strike, T, sigma, kind)
    assert implied_vol(price, S, strike, T, kind) == pytest.approx(sigma, abs=1e-3)


def test_iv_none_below_intrinsic():
    assert implied_vol(1.0, 25900, 25000, T, "CE") is None
    assert implied_vol(0.0, 25900, 26500, T, "CE") is None


def test_delta_signs():
    dc = delta(S, K, T, 0.15, "CE")
    assert dc == pytest.approx(0.5, abs=0.05)
    assert delta(S, K, T, 0.15, "PE") == pytest.approx(dc - 1, abs=1e-9)
    assert 0 < delta(S, 27000, T, 0.15, "CE") < 0.2


def test_years_to_expiry():
    got = years_to_expiry(datetime(2026, 12, 15, 10, 7), date(2026, 12, 22))
    assert got == pytest.approx((7 * 24 * 60 + 5 * 60 + 23) / (365 * 24 * 60))
    assert years_to_expiry(datetime(2026, 12, 22, 15, 40), date(2026, 12, 22)) == pytest.approx(1 / (365 * 24 * 60))
