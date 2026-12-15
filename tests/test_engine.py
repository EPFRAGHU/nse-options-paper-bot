import copy
from datetime import date, datetime, timedelta

import pytest

from conftest import mk_day
from optbot.data import Chain, Quote
from optbot.engine import cost_to_close, equity, new_state, run
from optbot.greeks import bs_price, years_to_expiry
from optbot.market import fill_price, leg_charges

D = date(2026, 12, 15)
EXP = date(2026, 12, 22)
EXPIRIES = [D, EXP, date(2026, 12, 29)]
OR = [25900, 25950, 25880, 25850, 25900, 25920]


def at(day, hh, mm):
    return datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)


def bs_chain(spot, now, expiry=EXP, sigma=0.15, traded=None):
    """Prices from Black-Scholes for strikes 24000-27800, all traded a minute before `now`."""
    T = years_to_expiry(now, expiry)
    t = traded or now - timedelta(minutes=1)
    q = {}
    for k in range(24000, 27850, 50):
        for kind in ("CE", "PE"):
            q[(k, kind)] = Quote(f"N{k}{kind}", round(max(0.05, bs_price(spot, k, T, sigma, kind)), 2), 100, 100, t)
    return Chain(expiry, spot, 65, EXPIRIES, q)


def with_prices(chain, prices, now):
    q = dict(chain.quotes)
    for key, ltp in prices.items():
        q[key] = q[key]._replace(ltp=ltp, last_trade=now - timedelta(minutes=1))
    return chain._replace(quotes=q)


def refresh(chain, now):
    """Same prices, traded just before `now`."""
    return chain._replace(quotes={k: v._replace(last_trade=now - timedelta(minutes=1)) for k, v in chain.quotes.items()})


VIX_LOW = mk_day(D, [14.7] * 40)


def opened_bull_put():
    st = new_state()
    now = at(D, 10, 7)
    chain = bs_chain(25960, now)
    orders, trades = run(st, mk_day(D, OR + [25960]), VIX_LOW, chain, now)
    assert st["position"] is not None
    return st, chain, orders


def legs_by_side(st):
    return {l["side"]: l for l in st["position"]["legs"]}


def test_entry_bull_put_on_breakout():
    st, chain, orders = opened_bull_put()
    pos = st["position"]
    assert pos["structure"] == "bull_put" and pos["expiry"] == "2026-12-22"
    assert [(o["side"], o["contract"][-2:]) for o in orders] == [("SELL", "PE"), ("BUY", "PE")]
    s, b = legs_by_side(st)["SELL"], legs_by_side(st)["BUY"]
    assert b["strike"] == s["strike"] - 200
    assert pos["credit"] == pytest.approx(s["entry"] - b["entry"])
    assert s["entry"] == fill_price(chain.quotes[(s["strike"], "PE")].ltp, "SELL")
    qty = pos["qty"]
    entry_ch = sum(leg_charges(l["side"], l["entry"] * qty) for l in pos["legs"])
    assert st["cash"] == pytest.approx(100000 + pos["credit"] * qty - entry_ch, abs=0.01)
    assert st["entered_today"] and pos["lots"] in (1, 2)


def test_duplicate_slot_is_noop():
    st, chain, _ = opened_bull_put()
    before = copy.deepcopy(st)
    assert run(st, mk_day(D, OR + [25960]), VIX_LOW, chain, at(D, 10, 7)) == ([], [])
    assert st == before


def _close_cheap(st, chain, now):
    s, b = legs_by_side(st)["SELL"], legs_by_side(st)["BUY"]
    cheap = with_prices(chain, {(s["strike"], "PE"): 5.0, (b["strike"], "PE"): 1.0}, now)
    return run(st, mk_day(D, OR + [25960] * 3), VIX_LOW, cheap, now)


def test_target_exit():
    st, chain, _ = opened_bull_put()
    pos = st["position"]
    orders, trades = _close_cheap(st, chain, at(D, 10, 22))
    assert st["position"] is None and len(trades) == 1
    t = trades[0]
    exit_cost = fill_price(5.0, "BUY") - fill_price(1.0, "SELL")
    assert t["exit_reason"] == "target" and t["exit_cost"] == pytest.approx(exit_cost)
    assert t["gross"] == pytest.approx((pos["credit"] - exit_cost) * pos["qty"], abs=0.01)
    assert t["net"] == pytest.approx(t["gross"] - t["charges"], abs=0.01)
    assert st["cash"] == pytest.approx(100000 + t["net"], abs=0.02)
    assert [o["side"] for o in orders] == ["BUY", "SELL"]


def test_no_second_entry_same_day():
    st, chain, _ = opened_bull_put()
    _close_cheap(st, chain, at(D, 10, 22))
    now = at(D, 10, 37)
    run(st, mk_day(D, OR + [25990] * 5), VIX_LOW, bs_chain(25990, now), now)
    assert st["position"] is None


def test_stop_exit_at_seen_price():
    st, chain, _ = opened_bull_put()
    pos = st["position"]
    s, b = legs_by_side(st)["SELL"], legs_by_side(st)["BUY"]
    now = at(D, 10, 22)
    short_ltp = s["ltp"] + 3 * pos["credit"]
    gapped = with_prices(chain, {(s["strike"], "PE"): short_ltp, (b["strike"], "PE"): b["ltp"]}, now)
    _, trades = run(st, mk_day(D, OR + [25960] * 3), VIX_LOW, gapped, now)
    seen = fill_price(short_ltp, "BUY") - fill_price(b["ltp"], "SELL")
    assert trades[0]["exit_reason"] == "stop"
    assert trades[0]["exit_cost"] == pytest.approx(seen) and seen > 2 * pos["credit"] + 1


def _run_expiry_day(st, chain, hh, mm):
    now = at(EXP, hh, mm)
    return run(st, mk_day(EXP, OR), mk_day(EXP, [14.7] * 40), refresh(chain, now), now)


def test_expiry_day_exit_1422():
    st, chain, _ = opened_bull_put()
    assert _run_expiry_day(st, chain, 14, 7)[1] == []
    _, trades = _run_expiry_day(st, chain, 14, 22)
    assert trades and trades[0]["exit_reason"] == "expiry-day exit"


def test_expiry_day_exit_after_missed_run():
    st, chain, _ = opened_bull_put()
    _, trades = _run_expiry_day(st, chain, 14, 52)
    assert trades and trades[0]["exit_reason"] == "expiry-day exit"


def test_stale_chain_no_exit_then_forced():
    st, chain, _ = opened_bull_put()
    last_cost = st["last_cost"]
    for hh, mm in ((9, 7), (12, 7), (14, 22), (15, 7)):
        now = at(EXP, hh, mm)
        orders, trades = run(st, mk_day(EXP, OR), [], None, now)
        assert trades == [] and st["position"] is not None and st["status"] == "data error"
        assert equity(st) == pytest.approx(st["cash"] - last_cost * st["position"]["qty"])
    _, trades = run(st, mk_day(EXP, OR), [], None, at(EXP, 15, 22))
    assert trades and trades[0]["exit_reason"] == "forced close on stale prices"
    assert trades[0]["exit_cost"] == pytest.approx(last_cost)


def test_stale_legs_block_exit():
    st, chain, _ = opened_bull_put()
    now = at(D, 11, 7)
    stale = chain._replace(quotes={k: v._replace(ltp=0.05) for k, v in chain.quotes.items()})  # last trade 10:06
    _, trades = run(st, mk_day(D, OR + [25960] * 10), VIX_LOW, stale, now)
    assert trades == [] and st["status"] == "data error"


def test_day_loss_limit():
    st, chain, _ = opened_bull_put()
    st["day_start_equity"] = equity(st) + 10000
    now = at(D, 10, 22)
    _, trades = run(st, mk_day(D, OR + [25960] * 3), VIX_LOW, refresh(chain, now), now)
    assert trades and trades[0]["exit_reason"] == "day loss limit" and st["day_stopped"]


def test_halt_blocks_entries():
    st = new_state()
    st["halted"] = True
    now = at(D, 10, 7)
    run(st, mk_day(D, OR + [25960]), VIX_LOW, bs_chain(25960, now), now)
    assert st["position"] is None


def test_stop_file_blocks_entries():
    st = new_state()
    now = at(D, 10, 7)
    run(st, mk_day(D, OR + [25960]), VIX_LOW, bs_chain(25960, now), now, stop_file=True)
    assert st["position"] is None


def test_halt_set_below_90pct_of_peak():
    st, chain, _ = opened_bull_put()
    st["peak"] = equity(st) / 0.89
    now = at(D, 10, 22)
    run(st, mk_day(D, OR + [25960] * 3), VIX_LOW, refresh(chain, now), now)
    assert st["halted"]


def test_condor_counts_as_one_position():
    st = new_state()
    now = at(D, 11, 7)
    chain = bs_chain(25900, now)
    orders, _ = run(st, mk_day(D, OR + [25900] * 20), VIX_LOW, chain, now)
    assert st["position"]["structure"] == "iron_condor" and len(orders) == 4
    later = at(D, 11, 22)
    cheap = with_prices(chain, {(l["strike"], l["kind"]): 1.0 for l in st["position"]["legs"]}, later)
    orders, trades = run(st, mk_day(D, OR + [25900] * 23), VIX_LOW, cheap, later)
    assert len(orders) == 4 and len(trades) == 1 and trades[0]["exit_reason"] == "target"


def test_cost_to_close_none_when_leg_missing():
    st, chain, _ = opened_bull_put()
    s = legs_by_side(st)["SELL"]
    q = dict(chain.quotes)
    del q[(s["strike"], "PE")]
    assert cost_to_close(st["position"], chain._replace(quotes=q), at(D, 10, 7))[0] is None


def test_after_expiry_position_closes_on_next_run():
    # Review fix: no run reached 15:20 on expiry day; the first run after expiry closes at last prices.
    st, chain, _ = opened_bull_put()
    later = at(date(2026, 12, 23), 10, 7)
    _, trades = run(st, mk_day(date(2026, 12, 23), OR), [], bs_chain(25960, later, expiry=date(2026, 12, 29)), later)
    assert trades and trades[0]["exit_reason"] == "closed after expiry on stale prices"
    assert st["position"] is None


def test_preopen_stale_prices_are_not_a_data_error():
    # Review fix: at 09:07 every LTP is from yesterday; that is the market being shut, not a broken feed.
    st, chain, _ = opened_bull_put()
    now = at(date(2026, 12, 16), 9, 7)
    _, trades = run(st, [], [], chain, now)
    assert trades == [] and st["position"] is not None and st["status"] == "ok"
