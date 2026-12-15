"""Paper-trading engine: a pure function of (state, completed bars, option chain, now IST). No I/O.

Prices are per unit (one NIFTY) in rupees. A position's `credit` is what its entry fills netted;
its cost to close is what buying back the short legs and selling the long legs would fill at now,
slippage included, so target and stop compare like with like."""
from datetime import time, timedelta

from .market import fill_price, leg_charges
from .strategy import (LAST_ENTRY, WIDTH, _fresh, decide, opening_range, pick_expiry, pick_legs,
                       size)

TARGET_FRAC, STOP_MULT = 0.5, 2.0
DAY_LOSS, HALT_DD = 10000.0, 0.90
EXPIRY_EXIT, STALE_EXIT, MARKET_OPEN = time(14, 20), time(15, 20), time(9, 15)
CLOSE = {"SELL": "BUY", "BUY": "SELL"}


def new_state(capital=100000.0):
    return {"capital": capital, "cash": capital, "peak": capital, "halted": False, "day": None,
            "day_start_equity": capital, "entered_today": False, "day_stopped": False, "position": None,
            "last_cost": None, "signal": {}, "runs_today": 0, "last_run": None, "status": "new", "errors": []}


def equity(st):
    pos = st["position"]
    if not pos:
        return round(st["cash"], 2)
    return round(st["cash"] - (st["last_cost"] or 0.0) * pos["qty"], 2)


def _exit_fills(pos, ltps):
    """{contract: fill} for closing every leg at the given last traded prices."""
    return {l["contract"]: fill_price(ltps[l["contract"]], CLOSE[l["side"]]) for l in pos["legs"]}


def _net(pos, fills):
    """Per-unit cost to close: pay for the short legs, receive for the long legs."""
    return round(sum(fills[l["contract"]] * (1 if l["side"] == "SELL" else -1) for l in pos["legs"]), 2)


def cost_to_close(pos, chain, now):
    """(cost per unit or None when any leg is missing or stale, {contract: ltp seen})."""
    ltps = {}
    for l in pos["legs"]:
        q = chain.quotes.get((l["strike"], l["kind"]))
        if not _fresh(q, now):
            return None, {}
        ltps[l["contract"]] = q.ltp
    return _net(pos, _exit_fills(pos, ltps)), ltps


def _order(t, contract, side, qty, ltp, price, reason):
    return {"time": t, "contract": contract, "side": side, "qty": qty, "ltp": ltp, "price": price,
            "value": round(qty * price, 2), "reason": reason}


def _close(st, ltps, reason, stamp):
    pos, qty = st["position"], st["position"]["qty"]
    fills = _exit_fills(pos, ltps)
    exit_cost = _net(pos, fills)
    exit_ch = round(sum(leg_charges(CLOSE[l["side"]], fills[l["contract"]] * qty) for l in pos["legs"]), 2)
    st["cash"] = round(st["cash"] - exit_cost * qty - exit_ch, 2)
    gross = round((pos["credit"] - exit_cost) * qty, 2)
    charges = round(pos["entry_charges"] + exit_ch, 2)
    orders = [_order(stamp, l["contract"], CLOSE[l["side"]], qty, ltps[l["contract"]], fills[l["contract"]], reason)
              for l in pos["legs"]]
    trade = {"opened": pos["opened"], "closed": stamp, "structure": pos["structure"], "expiry": pos["expiry"],
             "strikes": "/".join(f"{l['strike']}{l['kind']}" for l in pos["legs"]), "lots": pos["lots"],
             "qty": qty, "credit": pos["credit"], "exit_cost": exit_cost, "gross": gross, "charges": charges,
             "net": round(gross - charges, 2), "planned_loss": pos["planned_loss"],
             "worst_case": pos["worst_case"], "exit_reason": reason}
    st["position"], st["last_cost"] = None, None
    return orders, [trade]


def _exit_reason(st, cost, now):
    pos = st["position"]
    if now.date().isoformat() == pos["expiry"] and now.time() >= EXPIRY_EXIT:
        return "expiry-day exit"
    if cost >= STOP_MULT * pos["credit"]:
        return "stop"
    if cost <= TARGET_FRAC * pos["credit"]:
        return "target"
    if equity(st) <= st["day_start_equity"] - DAY_LOSS:
        st["day_stopped"] = True
        return "day loss limit"
    return None


def _signal(now, spot_bars, vix_bars):
    rng = opening_range(spot_bars or [], now.date())
    vb = [b for b in vix_bars or [] if b.t.date() == now.date()]
    structure, why = decide(now, spot_bars or [], vix_bars or [])
    return {"or_high": rng[0] if rng else None, "or_low": rng[1] if rng else None,
            "vix": vb[-1].c if vb else None, "decision": structure, "reason": why}


def _enter(st, structure, chain, spot_bars, now, stamp):
    want = pick_expiry(chain.expiries, now.date())
    if chain.expiry != want:
        return [], f"chain is for {chain.expiry}, entry needs {want}"
    spot = chain.spot or (spot_bars[-1].c if spot_bars else None)
    if not spot:
        return [], "no NIFTY spot price"
    legs, why = pick_legs(chain, structure, now, spot)
    if legs is None:
        return [], f"skipped: {why}"
    ltps = {l["contract"]: chain.quotes[(l["strike"], l["kind"])].ltp for l in legs}
    fills = {l["contract"]: fill_price(ltps[l["contract"]], l["side"]) for l in legs}
    credit = round(sum(fills[l["contract"]] * (1 if l["side"] == "SELL" else -1) for l in legs), 2)
    if credit <= 0:
        return [], "skipped: no credit after slippage"
    lots = size(credit, chain.lot, legs, fills, st["cash"])
    if not lots:
        return [], f"skipped: credit {credit:.2f} too large for the 5,000 planned-loss cap at 1 lot"
    qty = chain.lot * lots
    entry_ch = round(sum(leg_charges(l["side"], fills[l["contract"]] * qty) for l in legs), 2)
    st["cash"] = round(st["cash"] + credit * qty - entry_ch, 2)
    pos = {"structure": structure, "expiry": chain.expiry.isoformat(), "lots": lots, "qty": qty,
           "legs": [{**l, "entry": fills[l["contract"]], "ltp": ltps[l["contract"]]} for l in legs],
           "credit": credit, "target": round(TARGET_FRAC * credit, 2), "stop": round(STOP_MULT * credit, 2),
           "entry_charges": entry_ch, "planned_loss": round(credit * qty + 2 * entry_ch, 2),
           "worst_case": round((WIDTH - credit) * qty + 2 * entry_ch, 2), "opened": stamp, "last_ltp": ltps}
    st["position"], st["entered_today"] = pos, True
    st["last_cost"] = _net(pos, _exit_fills(pos, ltps))
    orders = [_order(stamp, l["contract"], l["side"], qty, ltps[l["contract"]], fills[l["contract"]],
                     f"{structure} entry") for l in legs]
    return orders, f"opened {structure}, {lots} lot(s), credit {credit:.2f}"


def run(st, spot_bars, vix_bars, chain, now, stop_file=False):
    """One run. Mutates `st`; returns (order rows, trade rows). `chain` is None when the fetch failed;
    it is for the open position's expiry, or for the entry expiry when flat."""
    stamp = now.isoformat(timespec="minutes")
    if st["last_run"] == stamp:
        return [], []  # the same slot ran already (cron and the chained dispatch both fired)
    new_day = st["day"] != now.date().isoformat()
    if new_day:
        st.update(day=now.date().isoformat(), entered_today=False, day_stopped=False, runs_today=0)
    st["runs_today"] += 1
    st["last_run"] = stamp
    orders, trades = [], []

    pos, cost = st["position"], None
    if pos:
        if chain is not None and chain.expiry.isoformat() == pos["expiry"]:
            cost, ltps = cost_to_close(pos, chain, now)
            if cost is not None:
                st["last_cost"], pos["last_ltp"] = cost, ltps
    if new_day:
        st["day_start_equity"] = equity(st)

    if pos:
        reason = _exit_reason(st, cost, now) if cost is not None else None
        if reason:
            o, t = _close(st, pos["last_ltp"], reason, stamp)
        elif cost is None and pos["expiry"] < now.date().isoformat():
            # no run managed to close it on expiry day: never let it sit open past expiry
            o, t = _close(st, pos["last_ltp"], "closed after expiry on stale prices", stamp)
        elif cost is None and now.date().isoformat() == pos["expiry"] and now.time() >= STALE_EXIT:
            o, t = _close(st, pos["last_ltp"], "forced close on stale prices", stamp)
        else:
            o, t = [], []
        orders, trades = orders + o, trades + t
    if equity(st) <= st["day_start_equity"] - DAY_LOSS:
        st["day_stopped"] = True

    sig = _signal(now, spot_bars, vix_bars)
    can_enter = (st["position"] is None and not st["entered_today"] and not st["day_stopped"]
                 and not st["halted"] and not stop_file and now.time() <= LAST_ENTRY)
    if sig["decision"] and can_enter:
        if chain is None:
            sig["reason"] += "; no option chain this run"
        else:
            o, why = _enter(st, sig["decision"], chain, spot_bars, now, stamp)
            orders += o
            sig["reason"] += f"; {why}"
    elif sig["decision"] and not can_enter:
        sig["reason"] += "; not entering (position open, already traded today, or stopped)"
    st["signal"] = sig

    eq = equity(st)
    st["peak"] = max(st["peak"], eq)
    if eq < HALT_DD * st["peak"]:
        st["halted"] = True
    # before 09:15 every price is from the last session: that is the market being shut, not a broken feed
    held = st["position"]
    data_ok = chain is not None and (held is None or held["opened"] == stamp or cost is not None
                                     or now.time() < MARKET_OPEN)
    st["status"] = "data error" if not data_ok else ("halted" if st["halted"] else "ok")
    return orders, trades
