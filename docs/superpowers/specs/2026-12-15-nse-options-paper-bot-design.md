# NSE options paper bot: design

Date: 2026-12-15. Status: approved by the user on 2026-12-15.

## Intent

A paper-trading bot for NIFTY weekly options, run on GitHub Actions every 15 minutes with a
virtual ₹1,00,000, and a public dashboard on Vercel. It exists to show how one fixed set of
options rules plays out in live markets, with fills that are honest enough to learn from, before
any real money is involved. It is a separate project from the stock bot (`EPFRAGHU/nse-paper-bot`),
which keeps running untouched.

The strategy rules below are the user's choices. The bot does not judge whether they are good.

## Goals

- Trade hedged NIFTY credit spreads on paper, following the rules below exactly, every trading day
  without anyone at the keyboard.
- Record every leg order, every closed position and the equity curve in CSV files in the repo.
- Show the current state on a dashboard: today's signal, the open position and its legs, the stop
  and target, recent trades, equity, and whether the data feed is healthy.
- Be honest about fills. When unsure, assume the worse price.

## Non-goals

- No real orders, ever. No broker login, no Kite calls, no API keys of any broker.
- No buying naked options and no naked selling. No stocks, no futures, no other indices.
- No backtesting engine. The bot trades forward only.
- No strategy optimisation or parameter search.

## Anti-goals (it fails even if it runs)

- Fills that flatter the strategy: filling stops at the stop level when the price seen was worse,
  or pricing a fill from data older than the decision.
- Trading on stale or missing data, or quietly showing "ok" when the feed broke.
- Anything that could touch the live stock bot's repo, state or schedule.
- Secrets in the repo.

## Constraints

- **Option prices come from Groww's public web API**, the only free source found that answers
  from GitHub runners. Tested on 2026-12-15 from a GitHub Actions run (Azure IP): HTTP 200 in
  1.6 s, full chain for a named expiry.
  - Chain: `GET https://groww.in/v1/api/option_chain_service/v1/option_chain/derivatives/nifty?expiry=YYYY-MM-DD`.
    Without `/derivatives/` the expiry parameter is ignored. The response holds
    `optionChain.optionChains[]` (each with `callOption`, `putOption`, `strikePrice` in paise ×100,
    i.e. 2590000 = 25,900) and `optionChain.expiryDetailsDto` (`expiryDates`, `currentExpiry`,
    `expiryLotSize`). Each option has `ltp`, `openInterest`, `volume`, `lastTradeTime`
    (epoch seconds), `marketLot`, `growwContractId`.
  - It gives **LTP only, no bid/ask**, and **no intraday candles for option contracts** (the
    charting endpoint returned empty candles for every symbol form tried). Option prices are
    therefore snapshots taken at each run.
  - It is unofficial and undocumented. It can change or block without notice, and Groww's terms
    probably do not cover this use. The bot must fail safe (see Data failures).
  - NSE's own option-chain API redirects GitHub runners (HTTP 301), so it is not used.
- **NIFTY spot and India VIX 5-minute bars come from Yahoo** (`^NSEI`, `^INDIAVIX`), the same
  source and code path the stock bot uses, verified from a runner on the same day.
- Lot size is read from the chain (`expiryLotSize`), 65 today. Strikes are 50 points apart.
- Account: ₹1,00,000 virtual. Real margin for a 200-point NIFTY spread is far below that, so
  margin is not simulated beyond the rule that the worst case must fit the cash (see Risk).
- Liquidity seen on 2026-12-15 10:11 IST (22 Dec expiry): strikes up to 1,000 points from spot
  had traded within seconds; a 0.20-delta put spread paid about 36 points, a call spread about 31,
  a condor about 67.
- GitHub's cron is unreliable; the stock bot's self-chaining `next` job is the proven fix.

## Approaches considered

1. **Copy the stock bot's layout and swap the trading parts (chosen).** Same workflow, scheduler,
   calendar, records, export and dashboard style; new data, pricing, strategy and engine modules
   for spreads. Proven in production since this morning; no shared code with the live bot, so
   nothing here can break it.
2. **A shared package used by both bots.** Less duplicated code, but every change to the options
   bot would risk the live stock bot. Rejected.
3. **Model option prices from spot and VIX with Black-Scholes instead of scraping Groww.** Needs no
   unofficial API, but every fill would be invented, which defeats the purpose. Rejected as the
   main source; not built as a fallback either (a broken feed means no trading, not made-up prices).

## Strategy rules (decided by the user)

Times are IST. "Bar" means a completed 5-minute NIFTY spot bar. The bot runs at :07, :22, :37
and :52 past each hour from 09:07 to 15:37 on NSE trading days.

### Day signal

1. **Opening range**: high and low of NIFTY from 09:15 to 09:45 (the six bars starting 09:15
   through 09:40).
2. **Breakout**, checked on bars closing from 09:50 to 13:00:
   - a bar closes above the range high → **bull put spread** (sell a put, buy a put 200 points lower);
   - a bar closes below the range low → **bear call spread** (sell a call, buy a call 200 points higher).
   The first breakout bar of the day decides. Bars are only checked while the bot is flat and has
   not entered today.
3. **Quiet day**: at the first run at or after 11:00 (normally 11:07), if no breakout bar has
   closed and the last completed India VIX bar is **below 15**, open an **iron condor** (both spreads
   at once). If VIX is 15 or more, no condor that day; breakouts can still trigger a one-sided
   spread until 13:00.
4. No entries after 13:00.

### Contracts

- **Expiry**: the nearest weekly expiry from the chain's `expiryDates`. If today is that expiry
  date, use the next one. (Holiday-shifted expiries are handled because dates come from the chain.)
- **Short strike**: on the relevant side (puts below spot for a bull put spread, calls above spot
  for a bear call spread), the out-of-the-money strike whose delta is nearest **0.20** in absolute
  value. Delta comes from Black-Scholes with implied volatility backed out of that option's own LTP.
- **Long (hedge) strike**: **200 points** further out of the money than the short strike.
- An iron condor is both of the above at once, each side picked independently.

### Exits

- Prices are watched on the **whole position**: the current cost to close it (short legs bought
  back, long legs sold), against the net credit received at entry. An iron condor is one position.
- **Target**: close when the cost to close is **50% of the credit or less**.
- **Stop**: close when the cost to close is **2× the credit or more**.
- Positions **may be held overnight**.
- **Expiry-day exit**: on the position's expiry date, close it at the last run before 14:30
  (14:22). If that run is missed, the next run closes it.

### Risk

- **Per trade**: number of lots = the most lots for which the planned stop loss, 1× credit × lot
  size × lots, is at most **₹5,000**, and **never more than 2 lots** (a fixed cap, so a gap past
  the stop cannot cost more than about ₹26,000). If 1 lot does not fit, skip the trade for the day.
  Charges for the round trip count toward the ₹5,000. The worst case must also fit the cash on hand.
  The worst case (200 − credit) × lot size × lots, reached if prices gap past the stop, is
  recorded with every trade and shown on the dashboard.
- **Per day**: if equity falls **₹10,000 or more** below its value at the day's first run, close
  everything and make no new entries that day.

## Rules proposed by the builder and accepted in playback

- One open position at a time; at most one entry per day.
- Halt (no new entries, positions still managed and closed) when equity falls below 90% of its peak,
  the same rule as the stock bot. A `STOP` file in the repo also stops new entries, as in the stock bot.
- **Fills**: each leg fills at its Groww LTP moved **1% against the bot, minimum ₹0.50**, rounded
  to the ₹0.05 tick against the bot. Selling fills lower, buying fills higher.
- **One price basis**: the entry credit is the net of the slippage-adjusted fills, and the cost to
  close (for target, stop, equity, the day-loss check and the halt) is also priced with slippage,
  i.e. what closing would really cost at that run. Target and stop are therefore on the same basis.
- **Ineligible strikes**: if the chosen short or long strike fails the freshness or volume/OI checks,
  skip the trade that day (no hunting for a substitute, so the 200-point width always holds). For a
  condor, both sides must pass or nothing is opened.
- **Stops and targets fill at the prices seen at the run that detects them**, never at the stop or
  target level. A stop seen after a gap fills at the gapped price.
- **Charges** (Zerodha F&O options, as of 2026): brokerage ₹20 per executed leg order; STT 0.1%
  of premium on sell legs; NSE transaction charge 0.03503% of premium; SEBI ₹10 per crore; stamp
  duty 0.003% of premium on buy legs; GST 18% on brokerage + transaction + SEBI.

## Data failures

- If the chain request fails, returns no rows for the wanted expiry, or a leg the bot needs has
  `lastTradeTime` older than 15 minutes during market hours, that run takes **no new entry** and
  **does not exit on old prices**. It records the reason in the state and on the dashboard
  (status "data error"), and the next run tries again.
- A leg with zero volume or zero open interest today is not eligible as a short or long strike.
- The one exception: if the expiry-day exit is due and fresh prices are still missing at the
  15:22 run, the position is closed at the last prices seen, marked "forced close on stale prices"
  in the trade record. Never later than that, so no position runs into settlement. If no run at all
  manages that (GitHub skipped them), the first run after the expiry date closes it the same way,
  marked "closed after expiry on stale prices".
- Yahoo bars whose last bar ended more than 15 minutes before a run (09:30-15:30) count as a data
  error: no signal is evaluated from a frozen feed.
- The quiet-day VIX test uses the VIX bar ending by 11:05 (what the 11:07 run sees), so a later run
  reaches the same verdict.
- If Yahoo spot or VIX bars are missing, no signal is evaluated that run (open positions are still
  managed from the Groww chain, which also carries the spot price).

## Known limit, stated on the dashboard

Option prices are checked once per run, roughly every 15 minutes. A position that spikes past its
stop and comes back between two runs is never seen to stop out, so results lean slightly
optimistic. LTP is also not a quote: real fills could be worse in thin strikes, which the 1%
slippage only partly covers.

## Records and dashboard

- `orders.csv`: one row per leg order (time, contract, side, qty, LTP seen, fill price, reason).
- `trades.csv`: one row per closed position (date opened and closed, structure, expiry, strikes,
  lots, credit, exit cost, gross, charges, net, planned loss, worst case, exit reason).
- `equity.csv`: equity at every run. `state.json` holds open position and day state.
- `export_dashboard.py` writes JSON to `docs/data/`; `docs/index.html` is the stock bot's dark
  terminal dashboard reworked to show: day signal (range high/low, VIX, decision and why), open
  position with each leg's LTP, credit, cost to close, target and stop levels, planned loss and
  worst case, trades table, equity curve, data status, and the known-limit note.
- Served from `docs/` by a new Vercel project linked to the new repo (root directory `docs`).

## How it gets built (builder's calls)

- New repo `EPFRAGHU/nse-options-paper-bot` (public), local copy at
  `D:\My_Projects\nse-options-paper-bot`. Created only after this design is approved.
- Python 3.11, standard library only (as the stock bot). Package `optbot/` with `calendar.py`
  (copied), `data.py` (Yahoo bars + Groww chain), `greeks.py` (Black-Scholes price, implied vol by
  bisection, delta; risk-free rate 6.5%, time to expiry measured to 15:30 IST on expiry day),
  `strategy.py` (signal, strike pick, sizing), `engine.py` (pure function of state, bars, chain,
  time; no I/O), `market.py` (charges, tick rounding), `records.py` (copied).
- `bot.py`, `next_slot.py`, `notify.py` and the workflow follow the stock bot, including the
  self-chaining `next` job, `--check-data`, and a separate concurrency group so the two bots never
  block each other. Telegram alerts work only if the user adds the two secrets to the new repo.
- Tests with `pytest` use a saved Groww chain snapshot and saved Yahoo bars as fixtures; the engine
  is tested as a pure function.

## Done means

The user approved this design; the bot is built and its tests pass; it is pushed to the new public
repo; one workflow run was started by hand from GitHub and finished cleanly; the Vercel dashboard
URL loads and shows that run's state.
