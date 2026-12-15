# NSE trading days. The 2026 holiday list is copied from india-scanner/scan.py of
# niftytrader36/india-day-trader-skill (commit 7417a8f, MIT; see LICENSE.india-day-trader-skill).
# Later years go in holidays.json ({"YYYY-MM-DD": "name"}) once NSE publishes them.
import json
import os

NSE_HOLIDAYS_2026 = {
    "2026-01-15": "Municipal Corporation Election - Maharashtra",
    "2026-01-26": "Republic Day",
    "2026-02-15": "Mahashivratri",
    "2026-03-03": "Holi",
    "2026-03-21": "Id-Ul-Fitr (Ramadan Eid)",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-08-15": "Independence Day",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-08": "Diwali Laxmi Pujan (Muhurat trading session only)",
    "2026-11-10": "Diwali-Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
}


def load_extra(path="holidays.json"):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def is_trading_day(d, extra=None):
    """(open?, note). note is the holiday name, 'weekend', or a warning when the year has no list."""
    extra = extra or {}
    key = d.isoformat()
    if d.weekday() >= 5:
        return False, "weekend"
    if key in extra:
        return False, extra[key]
    if d.year == 2026:
        if key in NSE_HOLIDAYS_2026:
            return False, NSE_HOLIDAYS_2026[key]
        return True, ""
    if any(k.startswith(f"{d.year}-") for k in extra):
        return True, ""
    return True, f"no NSE holiday list for {d.year}: weekends only"
