"""Option fills and charges for paper trades. NIFTY options tick in steps of 0.05."""
import math

TICK = 0.05


def tick_round(price, mode):
    """Round to the 0.05 tick, 'up' or 'down'. Works in paise so 76.25 stays exact."""
    t = int(round(TICK * 100))
    n = round(price * 100, 4) / t
    k = math.floor(n + 1e-9) if mode == "down" else math.ceil(n - 1e-9)
    return round(k * t / 100.0, 2)


def fill_price(ltp, side):
    """Paper fill: the last traded price moved against the bot by 1%, at least 0.50, on the tick.
    A buy pays more, a sell receives less. Never below one tick."""
    slip = max(0.5, 0.01 * ltp)
    if side == "BUY":
        return tick_round(ltp + slip, "up")
    return max(TICK, tick_round(ltp - slip, "down"))


def leg_charges(side, premium_value):
    """Charges in rupees for one executed option leg order (Zerodha F&O options, 2026)."""
    brokerage = 20.0
    stt = 0.001 * premium_value if side == "SELL" else 0.0
    exchange = 0.0003503 * premium_value
    sebi = premium_value * 10 / 1e7
    stamp = 0.00003 * premium_value if side == "BUY" else 0.0
    gst = 0.18 * (brokerage + exchange + sebi)
    return round(brokerage + stt + exchange + sebi + stamp + gst, 2)
