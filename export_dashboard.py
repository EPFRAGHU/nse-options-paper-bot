"""Write docs/data/*.json for the dashboard and copy dashboard.html to docs/index.html.
Output depends only on the records, so a run that changed nothing commits nothing."""
import json
import os
import shutil
import sys
from collections import OrderedDict
from datetime import datetime, time, timedelta

from optbot.calendar import is_trading_day, load_extra
from optbot.engine import equity, new_state
from optbot.records import read_csv

NUM = {"qty", "ltp", "price", "value", "lots", "credit", "exit_cost", "gross", "charges", "net", "planned_loss",
       "worst_case", "cash", "open_cost", "equity"}
LIMIT_NOTE = ("Option prices are checked once per run, roughly every 15 minutes. A position that spikes past its "
              "stop and comes back between two runs is never seen to stop out, so results lean slightly "
              "optimistic. LTP is also not a quote: real fills could be worse in thin strikes, which the 1% "
              "slippage only partly covers.")


def _rows(path):
    return [{k: (float(v) if k in NUM and v not in ("", None) else v) for k, v in r.items()}
            for r in read_csv(path)]


def runs_expected(now, extra=None):
    if not is_trading_day(now.date(), extra)[0]:
        return 0
    end = min(now.time(), time(15, 37))
    t, n = datetime.combine(now.date(), time(9, 7)), 0
    while t.time() <= end:
        n += 1
        t += timedelta(minutes=15)
    return n


def _position(st):
    pos = st["position"]
    if not pos:
        return None
    cost = st["last_cost"]
    last = pos.get("last_ltp", {})
    legs = [{"contract": l["contract"], "strike": l["strike"], "kind": l["kind"], "side": l["side"],
             "entry": l["entry"], "ltp": last.get(l["contract"], l["ltp"])} for l in pos["legs"]]
    return {k: pos[k] for k in ("structure", "expiry", "lots", "qty", "credit", "target", "stop", "planned_loss",
                                "worst_case", "opened", "entry_charges")} | {
        "legs": legs, "cost": cost, "unrealised": round((pos["credit"] - (cost or 0)) * pos["qty"], 2)}


def build(root, now):
    p = lambda n: os.path.join(root, n)  # noqa: E731
    st = new_state()
    if os.path.exists(p("state.json")):
        with open(p("state.json"), encoding="utf-8") as f:
            st = json.load(f)
    orders, trades, eqrows = _rows(p("orders.csv")), _rows(p("trades.csv")), _rows(p("equity.csv"))
    eq = equity(st)

    daily = OrderedDict()
    for t in trades:
        d = str(t["closed"])[:10]
        daily[d] = round(daily.get(d, 0.0) + t["net"], 2)
    peak, mdd = st["capital"], 0.0
    for r in eqrows:
        peak = max(peak, r["equity"])
        mdd = max(mdd, (peak - r["equity"]) / peak * 100)
    wins = [t["net"] for t in trades if t["net"] > 0]
    losses = [t["net"] for t in trades if t["net"] <= 0]
    n = len(trades)
    stats = {"trades": n, "win_rate": round(len(wins) / n, 4) if n else None,
             "profit_factor": round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else None,
             "best_trade": max((t["net"] for t in trades), default=None),
             "worst_trade": min((t["net"] for t in trades), default=None)}
    today = now.date().isoformat()
    summary = {
        "as_of": st.get("last_run"), "last_run": st.get("last_run"), "status": st["status"],
        "errors": st.get("errors", []), "halted": st["halted"], "stop_file": os.path.exists(p("STOP")),
        "capital": st["capital"], "cash": st["cash"], "equity": eq, "peak": st["peak"],
        "max_drawdown_pct": round(mdd, 2), "day": st.get("day"),
        "day_start_equity": st.get("day_start_equity"),
        "day_pnl": round(eq - st["day_start_equity"], 2) if st.get("day") == today else 0.0,
        "day_stopped": st.get("day_stopped", False), "entered_today": st.get("entered_today", False),
        "signal": st.get("signal", {}), "position": _position(st),
        "net_since_start": round(sum(t["net"] for t in trades), 2),
        "charges_total": round(sum(t["charges"] for t in trades), 2),
        "stats": stats, "daily": [{"date": d, "net": v} for d, v in daily.items()],
        "runs_today": st["runs_today"] if st.get("day") == today else 0,
        "runs_expected": runs_expected(now, load_extra(p("holidays.json"))),
        "limit_note": LIMIT_NOTE,
    }
    return {"summary": summary, "orders": orders, "trades": trades, "equity": eqrows}


def main(root="."):
    st_path = os.path.join(root, "state.json")
    last = None
    if os.path.exists(st_path):
        with open(st_path, encoding="utf-8") as f:
            last = json.load(f).get("last_run")
    # data time = the last run, so the export is deterministic between runs
    now = datetime.fromisoformat(last) if last else datetime.utcnow() + timedelta(hours=5, minutes=30)
    out = build(root, now)
    d = os.path.join(root, "docs", "data")
    os.makedirs(d, exist_ok=True)
    for name, obj in out.items():
        with open(os.path.join(d, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1)
    shutil.copyfile(os.path.join(root, "dashboard.html"), os.path.join(root, "docs", "index.html"))
    print(f"exported {len(out['orders'])} orders, {len(out['trades'])} trades, {len(out['equity'])} equity rows")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
