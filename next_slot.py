"""Seconds to sleep before the workflow dispatches its next run (backup for GitHub's unreliable cron).
Slots: :07 :22 :37 :52 from 09:07 to 15:37 IST on NSE trading days. A wait longer than one job may
last is capped, so the chain bridges nights and weekends with idle runs (the bot ignores them)."""
from datetime import datetime, time, timedelta

from optbot.calendar import is_trading_day, load_extra
from optbot.data import IST

MAX_WAIT = 20700  # 5h45m: a GitHub job may run 6h


def next_slot(now_ist, extra=None):
    d = now_ist.date()
    for _ in range(15):
        if is_trading_day(d, extra)[0]:
            t = datetime.combine(d, time(9, 7))
            while t.time() <= time(15, 37):
                if t > now_ist + timedelta(seconds=30):
                    return t
                t += timedelta(minutes=15)
        d += timedelta(days=1)
    raise RuntimeError("no trading day in 15 days")


def wait_seconds(now_ist, extra=None):
    return int(min(MAX_WAIT, (next_slot(now_ist, extra) - now_ist).total_seconds()))


if __name__ == "__main__":
    print(wait_seconds(datetime.utcnow() + IST, load_extra()))
