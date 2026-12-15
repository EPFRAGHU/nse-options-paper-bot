"""Black-Scholes price, implied volatility and delta for NIFTY options (European, no dividend)."""
import math
from datetime import datetime, time

R = 0.065  # risk-free rate
MINUTE = 1 / (365 * 24 * 60)


def _cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _d1(S, K, T, sigma, r):
    return (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))


def bs_price(S, K, T, sigma, kind, r=R):
    d1 = _d1(S, K, T, sigma, r)
    d2 = d1 - sigma * math.sqrt(T)
    if kind == "CE":
        return S * _cdf(d1) - K * math.exp(-r * T) * _cdf(d2)
    return K * math.exp(-r * T) * _cdf(-d2) - S * _cdf(-d1)


def delta(S, K, T, sigma, kind, r=R):
    d = _cdf(_d1(S, K, T, sigma, r))
    return d if kind == "CE" else d - 1


def implied_vol(price, S, K, T, kind, r=R):
    """Volatility in [0.01, 3.0] that reproduces `price`, by bisection; None when the price is outside
    what any volatility in that range can give (at or below intrinsic value, for example)."""
    lo, hi = 0.01, 3.0
    if not bs_price(S, K, T, lo, kind, r) < price < bs_price(S, K, T, hi, kind, r):
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if bs_price(S, K, T, mid, kind, r) < price:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-7:
            break
    return (lo + hi) / 2


def years_to_expiry(now, expiry):
    """Years (of 365 days) from `now` to 15:30 IST on the expiry date; at least one minute."""
    secs = (datetime.combine(expiry, time(15, 30)) - now).total_seconds()
    return max(MINUTE, secs / (365 * 24 * 3600))
