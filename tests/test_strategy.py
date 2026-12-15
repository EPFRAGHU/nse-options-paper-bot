from datetime import date, datetime, time

import pytest

from conftest import load_gz, mk_day
from optbot.data import parse_chain
from optbot.greeks import delta, implied_vol, years_to_expiry
from optbot.strategy import breakout, decide, opening_range, pick_expiry, pick_legs, size

D = date(2026, 12, 15)
# six opening-range bars between 25,850 and 25,950
OR = [25900, 25950, 25880, 25850, 25900, 25920]


def bars(after):
    return mk_day(D, OR + after)


def vix(level):
    return mk_day(D, [level] * 30)


def test_opening_range():
    assert opening_range(bars([]), D) == (25950.0, 25850.0)


def test_opening_range_incomplete():
    assert opening_range(mk_day(D, OR[:5]), D) is None


def test_breakout_up():
    got = breakout(bars([25930, 25960]), D, (25950.0, 25850.0), time(13, 0))
    assert got == ("bull_put", datetime(2026, 12, 15, 9, 50))


def test_breakout_down():
    got = breakout(bars([25900, 25840]), D, (25950.0, 25850.0), time(13, 0))
    assert got == ("bear_call", datetime(2026, 12, 15, 9, 50))


def test_no_breakout_inside():
    assert breakout(bars([25900] * 10), D, (25950.0, 25850.0), time(13, 0)) is None


def test_breakout_ignores_bars_ending_after_until():
    # bar starting 09:45 ends 09:50: allowed when until is 09:50, not when until is 09:45
    assert breakout(bars([25960]), D, (25950.0, 25850.0), time(9, 45)) is None


def test_decide_breakout_first():
    s, why = decide(datetime(2026, 12, 15, 10, 7), bars([25960]), vix(14.7))
    assert s == "bull_put" and "above" in why


def test_decide_condor_low_vix():
    s, why = decide(datetime(2026, 12, 15, 11, 7), bars([25900] * 20), vix(14.7))
    assert s == "iron_condor"


def test_decide_no_condor_high_vix():
    s, why = decide(datetime(2026, 12, 15, 11, 7), bars([25900] * 20), vix(15.0))
    assert s is None and "VIX" in why


def test_decide_waits_before_1100():
    s, _ = decide(datetime(2026, 12, 15, 10, 52), bars([25900] * 15), vix(14.7))
    assert s is None


def test_decide_waits_for_opening_range():
    s, why = decide(datetime(2026, 12, 15, 9, 37), mk_day(D, OR[:4]), vix(14.7))
    assert s is None and "opening range" in why


def test_decide_none_after_1300():
    s, _ = decide(datetime(2026, 12, 15, 13, 7), bars([25900] * 40 + [25990]), vix(14.7))
    assert s is None


def test_pick_expiry_skips_today():
    assert pick_expiry([date(2026, 12, 15), date(2026, 12, 22)], date(2026, 12, 15)) == date(2026, 12, 22)
    assert pick_expiry([date(2026, 12, 15), date(2026, 12, 22)], date(2026, 12, 14)) == date(2026, 12, 15)


def test_pick_expiry_holiday_monday():
    exp = [date(2026, 12, 21), date(2026, 12, 28)]
    assert pick_expiry(exp, date(2026, 12, 18)) == date(2026, 12, 21)
    assert pick_expiry(exp, date(2026, 12, 21)) == date(2026, 12, 28)


@pytest.fixture
def chain():
    return parse_chain(load_gz("groww-nifty-2026-12-22.json.gz"), date(2026, 12, 22))


NOW = datetime(2026, 12, 15, 10, 11)


def _abs_delta(chain, leg):
    q = chain.quotes[(leg["strike"], leg["kind"])]
    T = years_to_expiry(NOW, chain.expiry)
    iv = implied_vol(q.ltp, chain.spot, leg["strike"], T, leg["kind"])
    return abs(delta(chain.spot, leg["strike"], T, iv, leg["kind"]))


def test_pick_legs_fixture_bull_put(chain):
    legs, why = pick_legs(chain, "bull_put", NOW, chain.spot)
    assert legs is not None, why
    short, long_ = legs
    assert short["side"] == "SELL" and long_["side"] == "BUY"
    assert short["kind"] == long_["kind"] == "PE"
    assert long_["strike"] == short["strike"] - 200
    assert short["strike"] < chain.spot
    assert abs(_abs_delta(chain, short) - 0.20) < 0.05


def test_pick_legs_condor_has_four_legs(chain):
    legs, why = pick_legs(chain, "iron_condor", NOW, chain.spot)
    assert legs is not None, why
    assert sorted((l["kind"], l["side"]) for l in legs) == [("CE", "BUY"), ("CE", "SELL"), ("PE", "BUY"), ("PE", "SELL")]
    ce = {l["side"]: l["strike"] for l in legs if l["kind"] == "CE"}
    assert ce["BUY"] == ce["SELL"] + 200 and ce["SELL"] > chain.spot


def test_pick_legs_stale_skips(chain):
    legs, why = pick_legs(chain, "bull_put", datetime(2026, 12, 15, 10, 40), chain.spot)
    assert legs is None and "stale" in why


def _spread(short_fill, long_fill):
    legs = [{"contract": "S", "strike": 25500, "kind": "PE", "side": "SELL"},
            {"contract": "L", "strike": 25300, "kind": "PE", "side": "BUY"}]
    return legs, {"S": short_fill, "L": long_fill}


def test_size_caps():
    assert size(36.0, 65, *_spread(76.0, 40.0), 100000.0) == 2
    assert size(60.0, 65, *_spread(100.0, 40.0), 100000.0) == 1
    assert size(80.0, 65, *_spread(120.0, 40.0), 100000.0) == 0
    assert size(36.0, 65, *_spread(76.0, 40.0), 15000.0) == 1  # 2 lots' worst case 21,320 > cash


def test_condor_vix_verdict_fixed_at_1100():
    # Review fix: VIX is judged once, on the bar ending by 11:05; a later dip below 15 does not open a condor.
    v = mk_day(D, [15.2] * 22 + [14.8] * 10)  # bars starting 09:15..11:00 at 15.2, later 14.8
    s, why = decide(datetime(2026, 12, 15, 11, 22), bars([25900] * 20), v)
    assert s is None and "15.20" in why
    v = mk_day(D, [14.8] * 22 + [15.5] * 10)
    assert decide(datetime(2026, 12, 15, 11, 22), bars([25900] * 20), v)[0] == "iron_condor"
