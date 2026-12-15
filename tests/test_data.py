from datetime import date, time

import pytest

from conftest import load_gz
from optbot.data import DataError, parse_chain, parse_chart, yahoo_url

CHAIN = "groww-nifty-2026-12-22.json.gz"


def test_parse_chain_fixture():
    c = parse_chain(load_gz(CHAIN), date(2026, 12, 22))
    assert c.expiry == date(2026, 12, 22)
    assert c.lot == 65
    assert date(2026, 12, 22) in c.expiries and date(2026, 12, 15) in c.expiries
    assert c.spot == pytest.approx(25844.8)
    assert c.quotes[(25900, "CE")].ltp == 199
    assert c.quotes[(25500, "PE")].ltp == 76.25
    assert c.quotes[(25900, "CE")].contract == "NIFTY26D2225900CE"
    assert c.quotes[(25900, "CE")].last_trade.date() == date(2026, 12, 15)
    assert time(9, 15) < c.quotes[(25900, "CE")].last_trade.time() < time(10, 15)


def test_parse_chain_wrong_expiry_raises():
    with pytest.raises(DataError):
        parse_chain(load_gz(CHAIN), date(2026, 12, 29))


@pytest.mark.parametrize("doc", [{}, None, {"error": "x"}, {"optionChain": {"optionChains": []}},
                                 {"optionChain": {"optionChains": [], "expiryDetailsDto": {}}}])
def test_parse_chain_empty_body_raises(doc):
    with pytest.raises(DataError):
        parse_chain(doc, date(2026, 12, 22))


def test_index_bars_fixture():
    bars = [b for b in parse_chart(load_gz("yahoo-NSEI-5m.json.gz")) if b.t.date() == date(2026, 12, 15)]
    assert bars and bars[0].t.time() == time(9, 15)
    assert yahoo_url("^NSEI", "1d", "query1").endswith("/%5ENSEI?range=1d&interval=5m")


def test_parse_chain_drops_rows_without_strike():
    doc = load_gz(CHAIN)
    doc["optionChain"]["optionChains"].append({"callOption": {"ltp": 5, "lastTradeTime": 1797308190}})
    assert all(k > 0 for k, _ in parse_chain(doc, date(2026, 12, 22)).quotes)


def test_parse_chain_requires_expiry_list():
    doc = load_gz(CHAIN)
    doc["optionChain"]["expiryDetailsDto"]["expiryDates"] = []
    with pytest.raises(DataError):
        parse_chain(doc, date(2026, 12, 22))
