"""NSE options paper-trading bot: one run per call (GitHub Actions). Paper only: no broker, no orders."""
import argparse
import json
import os
import sys
from datetime import date, datetime, time, timedelta

import notify
from optbot import data
from optbot.calendar import is_trading_day, load_extra
from optbot.engine import equity, new_state, run
from optbot.records import EQUITY_FIELDS, ORDER_FIELDS, TRADE_FIELDS, append_csv
from optbot.strategy import pick_expiry

OPEN_RUN, CLOSE_RUN = time(9, 7), time(15, 40)
BAR, STALE_BARS = timedelta(minutes=5), timedelta(minutes=15)  # same 15-minute limit as option prices


def now_ist():
    return (datetime.utcnow() + data.IST).replace(second=0, microsecond=0)


def load_state(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return new_state()


def save_state(path, st):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f, sort_keys=True, indent=1)


def fetch_chain_for(st, today):
    """The open position's expiry, else the entry expiry (nearest after today)."""
    pos = st["position"]
    if pos and date.fromisoformat(pos["expiry"]) >= today:  # an expired contract has no chain any more
        return data.fetch_chain(date.fromisoformat(pos["expiry"]))
    first = data.fetch_chain(None)
    want = pick_expiry(first.expiries, today)
    return first if first.expiry == want else data.fetch_chain(want)


def fetch_inputs(st, now):
    errors, bars = [], {}
    for sym in ("^NSEI", "^INDIAVIX"):
        try:
            bars[sym] = data.completed(data.fetch_bars(sym, "1d"), now)
            today = [b for b in bars[sym] if b.t.date() == now.date()]
            if now.time() >= time(9, 30) and not today:
                errors.append(f"{sym}: no bars for today")
            elif today and now.time() <= time(15, 30) and today[-1].t + BAR + STALE_BARS < now:
                errors.append(f"{sym}: stale, last bar ended {today[-1].t + BAR:%H:%M}")
                bars[sym] = []  # a frozen feed must not drive a signal
        except data.DataError as e:
            bars[sym] = []
            errors.append(str(e))
    try:
        chain = fetch_chain_for(st, now.date())
    except (data.DataError, ValueError) as e:  # ValueError: no expiry after today in the list
        chain = None
        errors.append(str(e))
    return bars["^NSEI"], bars["^INDIAVIX"], chain, errors


def check_data():
    ok = True
    try:
        c = data.fetch_chain(None)
        print(f"Groww chain OK: expiry {c.expiry}, {len(c.quotes)} quotes, spot {c.spot}")
    except data.DataError as e:
        ok = False
        print(f"Groww chain FAILED: {e}")
    for sym in ("^NSEI", "^INDIAVIX"):
        try:
            bs = data.fetch_bars(sym, "1d")
            print(f"Yahoo {sym} OK: {len(bs)} bars, last {bs[-1].t:%Y-%m-%d %H:%M} IST" if bs else f"Yahoo {sym} OK: 0 bars")
        except data.DataError as e:
            ok = False
            print(f"Yahoo {sym} FAILED: {e}")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--check-data", action="store_true")
    ap.add_argument("--now", help="YYYY-MM-DD HH:MM IST (tests)")
    ap.add_argument("--root", default=".")
    a = ap.parse_args(argv)
    if a.check_data:
        return check_data()
    if not a.once:
        ap.error("use --once or --check-data")
    now = datetime.strptime(a.now, "%Y-%m-%d %H:%M") if a.now else now_ist()
    p = lambda name: os.path.join(a.root, name)  # noqa: E731

    ok, note = is_trading_day(now.date(), load_extra(p("holidays.json")))
    if not ok:
        print(f"{now:%Y-%m-%d}: market closed ({note})")
        return 0
    if not OPEN_RUN <= now.time() <= CLOSE_RUN:
        print(f"{now:%H:%M} IST: outside 09:07-15:40, nothing to do")
        return 0

    st = load_state(p("state.json"))
    if st["last_run"] == now.isoformat(timespec="minutes"):
        print(f"{now:%H:%M} IST: this slot already ran, nothing to do")
        return 0
    spot, vix, chain, errors = fetch_inputs(st, now)
    was_halted = st["halted"]
    orders, trades = run(st, spot, vix, chain, now, stop_file=os.path.exists(p("STOP")))
    st["errors"] = ([note] if note else []) + errors
    if errors:
        st["status"] = "data error"  # never "ok" while an input failed
    append_csv(p("orders.csv"), orders, ORDER_FIELDS)
    append_csv(p("trades.csv"), trades, TRADE_FIELDS)
    eq = equity(st)
    append_csv(p("equity.csv"), [{"time": now.isoformat(timespec="minutes"), "cash": st["cash"],
                                  "open_cost": round(eq - st["cash"], 2), "equity": eq}], EQUITY_FIELDS)
    save_state(p("state.json"), st)
    for o in orders:
        notify.send(f"[paper] {o['side']} {o['qty']} {o['contract']} @ {o['price']} ({o['reason']})")
    for t in trades:
        notify.send(f"[paper] closed {t['structure']} {t['strikes']}: {t['exit_reason']}, net {t['net']}")
    if st["halted"] and not was_halted:
        notify.send(f"[paper] HALTED: equity {eq} below 90% of peak {st['peak']}")
    print(f"{now:%Y-%m-%d %H:%M} IST: {len(errors)} errors, {len(orders)} orders, {len(trades)} trades, "
          f"equity {eq}, status {st['status']}; signal: {st['signal'].get('reason', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
