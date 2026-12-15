import gzip
import json
import os
from datetime import datetime, time, timedelta

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def load_gz(name):
    with gzip.open(os.path.join(FIXTURES, name), "rt", encoding="utf-8") as f:
        return json.load(f)


def mk_day(day, closes, highs=None, lows=None, vol=1000, start=time(9, 15), opens=None):
    """Synthetic 5-minute bars from 09:15. open = previous close unless given."""
    from optbot.data import Bar
    out, t = [], datetime.combine(day, start)
    prev = closes[0]
    for i, c in enumerate(closes):
        o = opens[i] if opens else prev
        h = highs[i] if highs else max(o, c)
        lo = lows[i] if lows else min(o, c)
        out.append(Bar(t, float(o), float(h), float(lo), float(c), vol))
        prev, t = c, t + timedelta(minutes=5)
    return out
