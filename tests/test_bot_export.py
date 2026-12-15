import json
import os
from datetime import date, datetime

import pytest

import bot
import export_dashboard
from conftest import load_gz
from optbot import data
from optbot.records import read_csv

CHAIN = data.parse_chain(load_gz("groww-nifty-2026-12-22.json.gz"), date(2026, 12, 22))
BARS = {"^NSEI": data.parse_chart(load_gz("yahoo-NSEI-5m.json.gz")),
        "^INDIAVIX": data.parse_chart(load_gz("yahoo-INDIAVIX-5m.json.gz"))}


@pytest.fixture
def stubs(monkeypatch):
    calls = []

    def chain(expiry=None, timeout=10):
        calls.append(expiry)
        if expiry not in (None, CHAIN.expiry):
            raise data.DataError(f"chain: no stub for {expiry}")
        return CHAIN

    monkeypatch.setattr(data, "fetch_chain", chain)
    monkeypatch.setattr(data, "fetch_bars", lambda sym, rng="1d", timeout=10: BARS[sym])
    return calls


def test_bot_closed_day_noop(tmp_path, stubs, capsys):
    assert bot.main(["--once", "--now", "2026-12-19 10:07", "--root", str(tmp_path)]) == 0
    assert "market closed" in capsys.readouterr().out
    assert os.listdir(tmp_path) == []


def test_bot_once_with_stubs(tmp_path, stubs):
    assert bot.main(["--once", "--now", "2026-12-15 10:07", "--root", str(tmp_path)]) == 0
    st = json.loads((tmp_path / "state.json").read_text())
    assert st["last_run"] == "2026-12-15T10:07" and st["status"] in ("ok", "halted")
    assert len(read_csv(str(tmp_path / "equity.csv"))) == 1
    assert stubs == [None]  # the nearest chain was already the entry expiry


def test_bot_same_slot_twice_writes_once(tmp_path, stubs):
    args = ["--once", "--now", "2026-12-15 10:07", "--root", str(tmp_path)]
    bot.main(args)
    bot.main(args)
    assert len(read_csv(str(tmp_path / "equity.csv"))) == 1


def test_bot_chain_failure_records_error(tmp_path, stubs, monkeypatch):
    def boom(expiry=None, timeout=10):
        raise data.DataError("chain: HTTP 403")
    monkeypatch.setattr(data, "fetch_chain", boom)
    assert bot.main(["--once", "--now", "2026-12-15 10:07", "--root", str(tmp_path)]) == 0
    st = json.loads((tmp_path / "state.json").read_text())
    assert st["status"] == "data error" and "chain: HTTP 403" in st["errors"]
    assert not (tmp_path / "orders.csv").exists()


def test_export_build_shapes(tmp_path, stubs):
    bot.main(["--once", "--now", "2026-12-15 10:07", "--root", str(tmp_path)])
    out = export_dashboard.build(str(tmp_path), datetime(2026, 12, 15, 10, 7))
    assert set(out) == {"summary", "orders", "trades", "equity"}
    s = out["summary"]
    for k in ("status", "equity", "cash", "signal", "position", "stats", "limit_note", "runs_expected", "day_pnl"):
        assert k in s
    assert "15 minutes" in s["limit_note"]
    json.dumps(out)


def test_export_main_writes_docs(tmp_path, stubs):
    bot.main(["--once", "--now", "2026-12-15 10:07", "--root", str(tmp_path)])
    (tmp_path / "dashboard.html").write_text("<html></html>")
    export_dashboard.main(str(tmp_path))
    assert (tmp_path / "docs" / "index.html").exists()
    assert json.loads((tmp_path / "docs" / "data" / "summary.json").read_text())["last_run"] == "2026-12-15T10:07"


def test_bot_stale_yahoo_bars_are_an_error(tmp_path, stubs):
    # Review fix: the fixture's last bar ends 10:10; at 11:07 that is a frozen feed, not a quiet market.
    bot.main(["--once", "--now", "2026-12-15 11:07", "--root", str(tmp_path)])
    st = json.loads((tmp_path / "state.json").read_text())
    assert st["status"] == "data error" and any("^NSEI" in e and "stale" in e for e in st["errors"])
    assert st["signal"]["decision"] is None


def test_expired_position_fetches_entry_chain(stubs):
    st = {"position": {"expiry": "2026-12-22"}}
    with pytest.raises(data.DataError):  # the stub has no 29 Dec chain; only the calls matter here
        bot.fetch_chain_for(st, date(2026, 12, 23))
    assert stubs == [None, date(2026, 12, 29)]  # the entry chain, never the expired 22 Dec one
