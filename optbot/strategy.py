"""The user's trading rules: day signal, expiry, strikes and position size. Pure functions, no I/O."""
from datetime import datetime, time, timedelta

from .greeks import delta, implied_vol, years_to_expiry
from .market import leg_charges

OR_START, OR_END = time(9, 15), time(9, 45)
CONDOR_FROM, LAST_ENTRY, VIX_BAR_BY = time(11, 0), time(13, 0), time(11, 5)
VIX_MAX = 15.0
TARGET_DELTA, WIDTH = 0.20, 200
MAX_PLANNED_LOSS, MAX_LOTS = 5000.0, 2
FRESH = timedelta(minutes=15)
FIVE = timedelta(minutes=5)


def _day_bars(bars, day, now=None):
    return [b for b in bars if b.t.date() == day and (now is None or b.t + FIVE <= now)]


def opening_range(bars, day):
    """(high, low) of the six bars starting 09:15-09:40, or None until all six exist."""
    rb = [b for b in _day_bars(bars, day) if OR_START <= b.t.time() < OR_END]
    if len(rb) < 6:
        return None
    return max(b.h for b in rb), min(b.l for b in rb)


def breakout(bars, day, rng, until):
    """First bar starting 09:45 or later and ending by `until` that closes outside the range."""
    hi, lo = rng
    for b in _day_bars(bars, day):
        if b.t.time() < OR_END or (b.t + FIVE).time() > until:
            continue
        if b.c > hi:
            return "bull_put", b.t
        if b.c < lo:
            return "bear_call", b.t
    return None


def decide(now, spot_bars, vix_bars):
    """(structure or None, reason) for an entry at `now`, from completed bars only."""
    day = now.date()
    if now.time() > LAST_ENTRY:
        return None, "no entries after 13:00"
    rng = opening_range(_day_bars(spot_bars, day, now), day)
    if rng is None:
        return None, "waiting for opening range"
    until = min(now.time(), LAST_ENTRY)
    b = breakout(_day_bars(spot_bars, day, now), day, rng, until)
    if b:
        side = "above range high" if b[0] == "bull_put" else "below range low"
        return b[0], f"5-min close {side} at {b[1]:%H:%M}"
    if now.time() < CONDOR_FROM:
        return None, "inside opening range, waiting"
    # VIX is judged once, as the 11:07 run would see it: the last bar ending by 11:05
    vb = [b for b in _day_bars(vix_bars, day, now) if (b.t + FIVE).time() <= VIX_BAR_BY]
    if not vb:
        return None, "no India VIX bar by 11:05"
    v = vb[-1].c
    if v < VIX_MAX:
        return "iron_condor", f"no breakout by 11:00, VIX {v:.2f} < {VIX_MAX:g}"
    return None, f"VIX {v:.2f} >= {VIX_MAX:g}: no condor, watching for a breakout until 13:00"


def pick_expiry(expiries, today):
    """Nearest expiry after today: on an expiry day, the next one."""
    return min(e for e in expiries if e > today)


def _fresh(q, now):
    return q is not None and q.volume > 0 and q.oi > 0 and q.last_trade >= now - FRESH


def _side(chain, kind, now, spot):
    T = years_to_expiry(now, chain.expiry)
    best = None
    for (strike, k), q in chain.quotes.items():
        if k != kind or (kind == "PE" and strike >= spot) or (kind == "CE" and strike <= spot):
            continue
        iv = implied_vol(q.ltp, spot, strike, T, kind)
        if iv is None:
            continue
        gap = abs(abs(delta(spot, strike, T, iv, kind)) - TARGET_DELTA)
        if best is None or gap < best[0]:
            best = (gap, strike)
    if best is None:
        return None, f"no {kind} strike with a usable price"
    short = best[1]
    long_ = short - WIDTH if kind == "PE" else short + WIDTH
    legs = []
    for strike, side in ((short, "SELL"), (long_, "BUY")):
        q = chain.quotes.get((strike, kind))
        if not _fresh(q, now):
            return None, f"{strike} {kind} stale or thin (no trade in 15 min, or no volume/OI)"
        legs.append({"contract": q.contract, "strike": strike, "kind": kind, "side": side})
    return legs, ""


def pick_legs(chain, structure, now, spot):
    """(legs, reason): short strike nearest 0.20 delta, hedge 200 points further out. Both legs must
    be fresh; an iron condor needs both sides, or nothing."""
    kinds = {"bull_put": ["PE"], "bear_call": ["CE"], "iron_condor": ["PE", "CE"]}[structure]
    legs = []
    for kind in kinds:
        got, why = _side(chain, kind, now, spot)
        if got is None:
            return None, why
        legs += got
    return legs, ""


def size(credit, qty_per_lot, legs, fills, cash):
    """Lots (0-2): planned stop loss (1x credit) plus round-trip charges at most 5,000, and the worst
    case (200 - credit per unit) within cash. Prices are rupees per unit; fills maps contract to fill."""
    for lots in range(MAX_LOTS, 0, -1):
        qty = qty_per_lot * lots
        charges = 2 * sum(leg_charges(l["side"], fills[l["contract"]] * qty) for l in legs)
        if credit * qty + charges <= MAX_PLANNED_LOSS and (WIDTH - credit) * qty <= cash:
            return lots
    return 0
