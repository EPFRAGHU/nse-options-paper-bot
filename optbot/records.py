"""CSV records committed by the workflow."""
import csv
import os

ORDER_FIELDS = ["time", "contract", "side", "qty", "ltp", "price", "value", "reason"]
TRADE_FIELDS = ["opened", "closed", "structure", "expiry", "strikes", "lots", "qty", "credit", "exit_cost",
                "gross", "charges", "net", "planned_loss", "worst_case", "exit_reason"]
EQUITY_FIELDS = ["time", "cash", "open_cost", "equity"]


def append_csv(path, rows, fields):
    if not rows:
        return
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
