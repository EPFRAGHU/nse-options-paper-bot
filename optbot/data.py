"""Market data: Yahoo 5-minute bars for NIFTY and India VIX, and Groww's public NIFTY option chain.
Both are free and unofficial: they can lag, change shape or refuse without notice."""
import json
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from collections import namedtuple
from datetime import date, datetime, timedelta

Bar = namedtuple("Bar", "t o h l c v")  # t = naive IST datetime of the bar start
Quote = namedtuple("Quote", "contract ltp oi volume last_trade")  # last_trade = naive IST datetime
Chain = namedtuple("Chain", "expiry spot lot expiries quotes")  # quotes: {(strike, "CE"|"PE"): Quote}
IST = timedelta(hours=5, minutes=30)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
CHAIN_URL = "https://groww.in/v1/api/option_chain_service/v1/option_chain/derivatives/nifty"


class DataError(Exception):
    pass


# ---- Yahoo (copied from the stock bot, with raw index symbols instead of SYMBOL.NS) ----

def yahoo_url(symbol, rng, host="query1"):
    sym = urllib.parse.quote(symbol, safe="-")
    return f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=5m"


def parse_chart(doc):
    result = ((doc or {}).get("chart") or {}).get("result") or []
    if not result:
        err = ((doc or {}).get("chart") or {}).get("error")
        raise DataError(f"no chart result: {err}")
    r = result[0]
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    bars = []
    for i, ts in enumerate(r.get("timestamp") or []):
        o, h, l, c = (q.get(k, [None] * (i + 1))[i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0 or h < l:
            continue  # Yahoo leaves some bars empty or zeroed: never a price
        t = datetime.utcfromtimestamp(ts) + IST
        if t.second or t.minute % 5:
            continue  # the live tick, off the 5-minute grid
        v = (q.get("volume") or [None] * (i + 1))[i] or 0
        bars.append(Bar(t, float(o), float(h), float(l), float(c), int(v)))
    return bars


def completed(bars, now_ist):
    return [b for b in bars if b.t + timedelta(minutes=5) <= now_ist]


def _get(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_bars(symbol, rng="1d", timeout=10):
    last = None
    for host, wait in (("query1", 0), ("query2", 0), ("query2", 5)):
        if wait:
            _time.sleep(wait)
        try:
            return parse_chart(_get(yahoo_url(symbol, rng, host), timeout))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                break
        except DataError:
            raise
        except Exception as e:  # network, JSON
            last = f"{type(e).__name__}: {e}"
    raise DataError(f"{symbol}: {last}")


# ---- Groww option chain ----

def _ist(epoch_s):
    return datetime.utcfromtimestamp(epoch_s) + IST


def parse_chain(doc, expiry):
    """Chain for `expiry` from a Groww response. Raises DataError unless the response is for that
    expiry and holds option rows."""
    oc = doc.get("optionChain") if isinstance(doc, dict) else None
    if not isinstance(oc, dict):
        raise DataError("chain: no optionChain in response")
    det = oc.get("expiryDetailsDto") or {}
    try:
        expiries = [date.fromisoformat(d) for d in det.get("expiryDates") or []]
        current = date.fromisoformat(det["currentExpiry"])
        lot = int(det["expiryLotSize"])
    except (KeyError, TypeError, ValueError) as e:
        raise DataError(f"chain: bad expiry details ({type(e).__name__})")
    if not expiries:
        raise DataError("chain: empty expiry list")
    if current != expiry:
        raise DataError(f"chain: asked for {expiry}, got {current}")
    quotes = {}
    for r in oc.get("optionChains") or []:
        strike = int(round((r.get("strikePrice") or 0) / 100))
        if strike <= 0:
            continue  # a row without a strike is not a price
        for key, kind in (("callOption", "CE"), ("putOption", "PE")):
            o = r.get(key)
            if not o or o.get("ltp") is None or not o.get("lastTradeTime"):
                continue
            quotes[(strike, kind)] = Quote(o.get("growwContractId", ""), float(o["ltp"]),
                                           int(o.get("openInterest") or 0), int(o.get("volume") or 0),
                                           _ist(o["lastTradeTime"]))
    if not quotes:
        raise DataError(f"chain: no option rows for {expiry}")
    live = doc.get("livePrice") or {}
    spot = float(live["value"]) if live.get("value") else None
    return Chain(expiry, spot, lot, expiries, quotes)


def fetch_chain(expiry=None, timeout=10):
    """Chain for `expiry`; with None, Groww returns the nearest expiry and the full expiry list."""
    url = CHAIN_URL + (f"?expiry={expiry.isoformat()}" if expiry else "")
    last = None
    for wait in (0, 5):
        if wait:
            _time.sleep(wait)
        try:
            doc = _get(url, timeout)
            want = expiry
            if want is None:
                cur = (((doc or {}).get("optionChain") or {}).get("expiryDetailsDto") or {}).get("currentExpiry")
                if not cur:
                    raise DataError("chain: no current expiry in response")
                want = date.fromisoformat(cur)
            return parse_chain(doc, want)
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                break
        except DataError:
            raise
        except Exception as e:  # network, JSON
            last = f"{type(e).__name__}: {e}"
    raise DataError(f"chain: {last}")
