# NSE options paper bot

**Paper trading only.** This bot trades NIFTY weekly option spreads with a virtual ₹1,00,000. It never
places a real order, has no broker login and holds no API keys. Nothing here is investment advice.

It runs on GitHub Actions every 15 minutes on NSE trading days (09:07-15:37 IST), records every leg
order and closed position in CSV files in this repo, and publishes a dashboard from `docs/`.

Dashboard: https://nse-options-paper-bot.vercel.app

## Rules

The full rules are in the design: [docs/superpowers/specs/2026-12-15-nse-options-paper-bot-design.md](docs/superpowers/specs/2026-12-15-nse-options-paper-bot-design.md). In short:

- Opening range 09:15-09:45 on NIFTY 5-minute bars. A 5-minute close above it (until 13:00) opens a
  bull put spread; below it, a bear call spread. No breakout by 11:00 and India VIX below 15: an iron condor.
- Nearest weekly expiry (the next one on expiry day). Short strike nearest 0.20 delta, hedge 200 points further out.
- Target: the position costs 50% of its credit to close. Stop: 2x the credit. Held overnight; closed at
  14:22 on expiry day.
- At most 2 lots and a planned stop loss of ₹5,000 per trade; stop for the day after a ₹10,000 drawdown;
  halt below 90% of peak equity. One position at a time, one entry per day.
- Fills: last traded price moved 1% against the bot (at least ₹0.50), plus Zerodha F&O charges.

## Data and its limits

- Option prices: Groww's public option-chain endpoint (unofficial, undocumented, last traded price only,
  no bid/ask). It may change or stop answering at any time; the bot then records a data error and neither
  enters nor exits on old prices.
- NIFTY and India VIX 5-minute bars: Yahoo Finance (free, unofficial).
- Option prices are checked once per run. A position that spikes past its stop and comes back between
  two runs is never seen to stop out, so results lean slightly optimistic.

## Operating it

- Stop new entries: add an empty `STOP` file at the repo root (open positions are still managed).
- Stop everything: disable the workflow in the Actions tab.
- Check the data sources from GitHub: run the workflow by hand with "check_data" ticked.
- Telegram alerts (optional): add repo secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- Later NSE holiday lists go in `holidays.json` as `{"YYYY-MM-DD": "name"}`.

## Development

```
python -m pytest -q
python bot.py --check-data
python bot.py --once --root <scratch folder> --now "2026-12-15 10:07"
```

Python 3.11, standard library only. The calendar and scheduler come from the sibling stock bot
`EPFRAGHU/nse-paper-bot`; `optbot/calendar.py` carries a holiday list from
niftytrader36/india-day-trader-skill (MIT, see `LICENSE.india-day-trader-skill`).
