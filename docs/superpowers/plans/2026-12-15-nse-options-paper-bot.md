# NSE Options Paper Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A paper-only NIFTY weekly credit-spread bot that runs on GitHub Actions every 15 minutes, records every leg and trade, and publishes a dark dashboard on Vercel.

**Architecture:** A copy of the stock bot's shape (`D:\My_Projects\nse-paper-bot`): `bot.py` does one run (fetch, then call a pure `engine.run`, then write CSVs and state), `export_dashboard.py` turns records into JSON for `docs/`, and a workflow with a self-chaining `next` job keeps the 15-minute slots. New modules price options from Groww's chain (`data.py`, `greeks.py`), choose trades (`strategy.py`) and manage the position (`engine.py`).

**Tech Stack:** Python 3.11, standard library only; pytest for tests; GitHub Actions; static HTML dashboard on Vercel.

**Spec:** `docs/superpowers/specs/2026-12-15-nse-options-paper-bot-design.md` (approved 2026-12-15). Read it before any task.

## Global Constraints

- Paper only: no broker code, no Kite calls, no order APIs, no API keys in the repo.
- Standard library only at runtime (`urllib`, `json`, `math`, `csv`, `datetime`); pytest only for tests.
- Option data: `https://groww.in/v1/api/option_chain_service/v1/option_chain/derivatives/nifty?expiry=YYYY-MM-DD`. Spot and VIX bars: Yahoo `^NSEI`, `^INDIAVIX`, 5-minute.
- Times are naive IST `datetime`. Run slots :07 :22 :37 :52, 09:07-15:37, NSE trading days.
- Opening range 09:15-09:45; breakout bars closing 09:50-13:00; condor check at first run ≥ 11:00, VIX < 15; no entries in runs after 13:00.
- Short strike |delta| nearest 0.20 (Black-Scholes, r = 0.065, T to 15:30 IST on expiry date); long strike 200 points further OTM.
- Target: cost to close ≤ 0.5 × credit. Stop: cost to close ≥ 2 × credit. Expiry-day exit at first run ≥ 14:20; stale fallback at first run ≥ 15:20.
- Lots: max lots with credit × qty × lots + round-trip charges ≤ ₹5,000, never more than 2, worst case ≤ cash; 0 lots means skip. Day loss ≥ ₹10,000 below day-start equity: close and stop for the day. Halt below 90% of peak. One position at a time, one entry per day. `STOP` file blocks entries.
- Fill = LTP moved 1% against the bot, at least ₹0.50, rounded to ₹0.05 against the bot. Exits fill at prices seen at that run.
- Charges per leg order: brokerage ₹20; STT 0.1% of sell premium; exchange 0.03503% of premium; SEBI ₹10 per crore; stamp 0.003% of buy premium; GST 18% on brokerage + exchange + SEBI.
- Stale leg: `lastTradeTime` older than 15 minutes at run time, or volume 0, or OI 0. Stale data: no entry, no exit on old prices (except the 15:20 fallback).
- Code comments and docs in plain prose. Commits carry no attribution lines.

## Review Focus

1. Groww answers HTTP 200 but with an empty or reshaped body (no `optionChain`, no rows for the expiry): run records "data error", no trade, no crash. Test in Task 2.
2. The same slot runs twice (cron plus chained dispatch): no second entry, no double exit. Test in Task 5.
3. The 14:22 run is missed on expiry day: the next run closes the position. Test in Task 5.
4. Expiry moved by a holiday (e.g. Monday expiry): expiry-day logic follows the chain's date, not "Tuesday". Test in Task 4.
5. Overnight position whose chain fetch fails all next day: position stays, equity uses last known cost, dashboard shows data error; closed by the 15:20 fallback on expiry day. Test in Task 5.

---

### Task 1: Project skeleton, copied helpers, F&O charges

**Files:**
- Create: `optbot/__init__.py`, `optbot/calendar.py` (copy of `nsebot/calendar.py`), `optbot/records.py` (copy of `nsebot/records.py`, field lists replaced as below), `optbot/market.py`, `notify.py` (copy, default text "nse-options-paper-bot test alert"), `next_slot.py` (copy, imports from `optbot`), `LICENSE.india-day-trader-skill` (copy), `.gitignore` (copy), `tests/conftest.py`, `tests/test_market.py`, `tests/test_next_slot.py` (copy, imports changed)
- Run `git init -b main` in `D:\My_Projects\nse-options-paper-bot` first (the spec file is already there).

**Interfaces:**
- Produces: `optbot.market.tick_round(price: float, mode: str) -> float` (mode "up"/"down", ₹0.05 grid, works in paise); `optbot.market.fill_price(ltp: float, side: str) -> float` (side "BUY" pays up, "SELL" receives down: `ltp ± max(0.5, 0.01 * ltp)`, then `tick_round` against the bot, never below 0.05); `optbot.market.leg_charges(side: str, premium_value: float) -> float` (one leg order, rupees, rounded to paise); `optbot.records.ORDER_FIELDS = ["time","contract","side","qty","ltp","price","value","reason"]`, `TRADE_FIELDS = ["opened","closed","structure","expiry","strikes","lots","qty","credit","exit_cost","gross","charges","net","planned_loss","worst_case","exit_reason"]`, `EQUITY_FIELDS = ["time","cash","open_cost","equity"]`, `append_csv`, `read_csv` unchanged; `optbot.calendar.is_trading_day`, `load_extra` unchanged; `optbot.data.IST` is needed by `next_slot.py`, so Task 1 creates `optbot/data.py` holding only `IST = timedelta(hours=5, minutes=30)` (Task 2 fills it in).

- [ ] **Step 1: Write failing tests** in `tests/test_market.py`:
  - `test_fill_sell_moves_down`: `fill_price(100.0, "SELL") == 99.0`; `fill_price(20.0, "SELL") == 19.5` (minimum ₹0.50); `fill_price(33.33, "SELL") == 32.80` (1% is below ₹0.50, so 32.83, rounded down to the tick).
  - `test_fill_buy_moves_up`: `fill_price(100.0, "BUY") == 101.0`; `fill_price(20.02, "BUY") == 20.55` (20.52 rounded up).
  - `test_fill_never_below_tick`: `fill_price(0.3, "SELL") == 0.05`.
  - `test_leg_charges_sell`: `leg_charges("SELL", 36 * 65)`; premium 2340: brokerage 20, STT 2.34, exchange 0.8197, SEBI 0.00234, GST 0.18 × 20.8220 = 3.7480; total ≈ 26.91 → `assert leg_charges("SELL", 2340.0) == pytest.approx(26.91, abs=0.01)`.
  - `test_leg_charges_buy`: stamp instead of STT: `leg_charges("BUY", 2340.0) == pytest.approx(20 + 0.8197 + 0.00234 + 0.0702 + 3.7480, abs=0.01)`.
  - `tests/test_next_slot.py`: copy the stock bot's tests with `nsebot` replaced by `optbot`.
- [ ] **Step 2: Run** `pytest -q` — expect failures (`optbot.market` missing).
- [ ] **Step 3: Implement** the files above. `conftest.py` holds fixture loaders added in Task 2; for now an empty module.
- [ ] **Step 4: Run** `pytest -q` — expect all pass.
- [ ] **Step 5: Commit** `git add -A && git commit -m "Project skeleton: calendar, records, scheduler, F&O fills and charges"` (the spec goes in with it).

### Task 2: Data — Yahoo index bars and the Groww chain

**Files:**
- Modify: `optbot/data.py`
- Create: `tests/fixtures/groww-nifty-2026-12-22.json.gz` (copy of `C:\Users\Dell\AppData\Local\Temp\claude\s\028571375870\scratchpad\fixtures\groww-nifty-2026-12-22-20261215T0441Z.json.gz`, taken 2026-12-15 10:11 IST), `tests/fixtures/yahoo-NSEI-5m.json.gz`, `tests/fixtures/yahoo-INDIAVIX-5m.json.gz` (same folder, same time), `tests/test_data.py`

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `Bar`, `IST`, `UA`, `DataError`, `parse_chart(doc) -> list[Bar]`, `completed(bars, now) -> list[Bar]` copied from `nsebot/data.py`.
  - `yahoo_url(symbol: str, rng: str, host: str) -> str` takes the raw Yahoo symbol (`"^NSEI"`), no `.NS` suffix.
  - `fetch_bars(symbol: str, rng: str = "1d") -> list[Bar]` same retry logic as the stock bot.
  - `Quote = namedtuple("Quote", "contract ltp oi volume last_trade")` (`last_trade` naive IST datetime).
  - `Chain = namedtuple("Chain", "expiry spot lot expiries quotes")`: `expiry` date, `spot` float or None, `lot` int, `expiries` list[date], `quotes` dict `{(strike:int, "CE"|"PE"): Quote}`.
  - `parse_chain(doc: dict, expiry: date) -> Chain`: strike = `strikePrice / 100`; raises `DataError` if `optionChain` is missing, rows are empty, or no row's contract matches `expiry` (check via each option's `longDisplayName`/`growwContractId` date, or simply that rows exist and `expiry in expiries`). Spot: the chain's live-index object if present, else None.
  - `fetch_chain(expiry: date | None) -> Chain`: GET the chain URL (expiry omitted when None, which returns the nearest), User-Agent `UA`, timeout 10 s, one retry after 5 s on network or 5xx errors; JSON or shape errors raise `DataError`.

- [ ] **Step 1: Copy the fixtures** (the Yahoo files are `yahoo-NSEI-5m-5d-20261215T0441Z.json.gz` and `yahoo-INDIAVIX-5m-5d-20261215T0441Z.json.gz`) and add `load_gz(name)` to `conftest.py`.
- [ ] **Step 2: Write failing tests** in `tests/test_data.py`:
  - `test_parse_chain_fixture`: `c = parse_chain(load_gz("groww-nifty-2026-12-22.json.gz"), date(2026,12,22))`; `c.lot == 65`; `date(2026,12,22) in c.expiries`; `c.quotes[(25900,"CE")].ltp == 199`; `c.quotes[(25500,"PE")].ltp == 76.25`; `c.quotes[(25900,"CE")].last_trade.date() == date(2026,12,15)`.
  - `test_parse_chain_empty_body_raises` (Review Focus 1): `parse_chain({}, ...)`, `parse_chain({"optionChain": {"optionChains": []}}, ...)` and `parse_chain({"error": "x"}, ...)` each raise `DataError`.
  - `test_index_bars_fixture`: `parse_chart(load_gz("yahoo-NSEI-5m.json.gz"))` gives bars dated 2026-12-15 starting 09:15; `yahoo_url("^NSEI","1d","query1")` ends with `/%5ENSEI?range=1d&interval=5m`.
- [ ] **Step 3: Run** `pytest tests/test_data.py -q` — expect failures.
- [ ] **Step 4: Implement** `optbot/data.py`. Inspect the fixture first to find where the spot object sits in the chain response.
- [ ] **Step 5: Run** `pytest -q` — all pass.
- [ ] **Step 6: Commit** `git commit -m "Data: Yahoo index bars and Groww option chain"` with the files of this task.

### Task 3: Greeks

**Files:** Create `optbot/greeks.py`, `tests/test_greeks.py`

**Interfaces:**
- Produces: `bs_price(S, K, T, sigma, kind, r=0.065) -> float` (kind "CE"/"PE"); `implied_vol(price, S, K, T, kind, r=0.065) -> float | None` (bisection on sigma in [0.01, 3.0], 100 iterations or 1e-4 price tolerance; None when price is outside the no-arbitrage bounds); `delta(S, K, T, sigma, kind, r=0.065) -> float` (CE in (0,1), PE in (−1,0)); `years_to_expiry(now: datetime, expiry: date) -> float` (to 15:30 IST on expiry, minimum 1 minute, in years of 365 days). Normal CDF from `math.erf`.

- [ ] **Step 1: Write failing tests:** `test_put_call_parity` (C − P == S − K·e^(−rT) within 1e-6 for S=25900, K=25900, T=7/365, sigma=0.15); `test_iv_round_trip` (for sigma in 0.08, 0.15, 0.4 and both kinds, `implied_vol(bs_price(...)) ≈ sigma` within 1e-3); `test_iv_none_below_intrinsic` (`implied_vol(1.0, 25900, 25000, 7/365, "CE") is None`); `test_delta_signs` (ATM call ≈ 0.5 ± 0.05; put delta = call delta − 1 within 1e-9); `test_years_to_expiry` (`years_to_expiry(datetime(2026,12,15,10,7), date(2026,12,22))` ≈ (7 days + 5h23m)/365 days).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass.
- [ ] **Step 5: Commit** `git commit -m "Black-Scholes price, implied vol and delta"`.

### Task 4: Strategy — signal, expiry, strikes, sizing

**Files:** Create `optbot/strategy.py`, `tests/test_strategy.py`

**Interfaces:**
- Consumes: `Bar`, `Chain`, `Quote` (Task 2); `implied_vol`, `delta`, `years_to_expiry` (Task 3); `leg_charges`, `fill_price` (Task 1).
- Produces:
  - `opening_range(bars: list[Bar], day: date) -> tuple[float, float] | None` — high/low of the six bars starting 09:15-09:40; None unless all six exist.
  - `breakout(bars, day, rng, until: time) -> tuple[str, datetime] | None` — first bar starting 09:45 or later and ending by `until` whose close is above the high (`"bull_put"`) or below the low (`"bear_call"`); returns the structure and the bar start.
  - `decide(now: datetime, spot_bars, vix_bars) -> tuple[str | None, str]` — returns (structure or None, reason text for the dashboard). Breakout bars may end up to `min(now, 13:00)`. If none and `now.time() >= 11:00` and `now.time() <= 13:00`: no breakout among bars ending by 11:00 and last completed VIX close < 15 → `"iron_condor"`. Reasons such as `"waiting for opening range"`, `"VIX 15.2 >= 15: no condor"`.
  - `pick_expiry(expiries: list[date], today: date) -> date` — nearest expiry ≥ today, skipping `today` itself.
  - `Leg` is a dict: `{"contract", "strike", "kind", "side"}`.
  - `pick_legs(chain: Chain, structure: str, now: datetime) -> tuple[list[dict] | None, str]` — short strike per side: OTM strikes of that kind (PE strike < spot, CE strike > spot), IV from LTP, |delta| nearest 0.20; long strike = short − 200 (PE) or short + 200 (CE). Every chosen leg must exist and be fresh (`last_trade` ≥ now − 15 min, volume > 0, oi > 0), else `(None, reason)`. Iron condor = both sides, both must pass. Spot = `chain.spot`, or the last spot bar close passed in by the caller when `chain.spot` is None (add param `spot: float`).
  - `size(credit: float, qty_per_lot: int, legs: list[dict], fills: dict, cash: float) -> int` — credit and fills in rupees per unit; lots from 2 down to 1: return the first where `credit*qty*lots + round-trip charges ≤ 5000` and `(200 − credit)*qty*lots ≤ cash` (for a condor `200 − credit` too); else 0. Round-trip charges = entry charges of all legs at entry fills + the same again as an estimate for the exit.

- [ ] **Step 1: Write failing tests** (use `mk_day`-style synthetic bars; copy `mk_day` from the stock bot's `conftest.py`):
  - `test_opening_range` and `test_opening_range_incomplete` (5 bars → None).
  - `test_breakout_up` / `test_breakout_down` / `test_no_breakout_inside`.
  - `test_decide_condor_low_vix` (no breakout, now 11:07, VIX 14.7 → `"iron_condor"`); `test_decide_no_condor_high_vix` (VIX 15.0 → None, reason mentions VIX); `test_decide_none_after_1300` (now 13:07 → None).
  - `test_pick_expiry_skips_today` (expiries [12-15, 12-22], today 12-15 → 12-22) and `test_pick_expiry_holiday_monday` (Review Focus 4: expiries [12-21 (Mon), 12-28], today 12-18 → 12-21; today 12-21 → 12-28).
  - `test_pick_legs_fixture_bull_put`: fixture chain, now 2026-12-15 10:11, spot 25895 → short PE delta closest to −0.20 (assert `|delta| within 0.05 of 0.20`), long strike = short − 200, both `side` correct.
  - `test_pick_legs_stale_skips`: same with now 10:40 (fixture trades are ~30 minutes old) → `(None, reason)` with "stale" in reason.
  - `test_size_caps`: credit 36, qty 65, cash 100000 → 2 lots; credit 60 → 1 lot (2 lots = 7,800 + charges > 5,000); credit 80 → 0 (1 lot = 5,200); credit 36 with cash 15000 → 1 (2 lots' worst case 21,320 exceeds cash, 1 lot's 10,660 fits).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** — pass.
- [ ] **Step 5: Commit** `git commit -m "Strategy: day signal, expiry, delta strikes, sizing"`.

### Task 5: Engine — the position life cycle

**Files:** Create `optbot/engine.py`, `tests/test_engine.py`

**Interfaces:**
- Consumes: Tasks 1-4.
- Produces:
  - `new_state(capital=100000.0) -> dict` with keys `capital, cash, peak, halted, day, day_start_equity, entered_today, day_stopped, position (dict|None), last_cost (float|None), signal (dict), runs_today, last_run, status, errors`.
  - `cost_to_close(position, chain, now) -> tuple[float | None, dict]` — per unit: Σ BUY-back fills of SELL legs − Σ sell fills of BUY legs (each via `fill_price`), and a dict of the LTPs seen per contract; None if any leg is missing or stale.
  - `equity(state) -> float` — `cash − last_cost × qty` when a position is open (cash already holds the credit minus charges), else `cash`.
  - `run(state, spot_bars, vix_bars, chain: Chain | None, now, stop_file=False) -> tuple[list[dict], list[dict]]` — mutates `state`, returns (order rows, trade rows) in `records` field order. `chain` None means the chain fetch failed this run.
- Run order inside `run`:
  1. New day: reset `day`, `entered_today`, `day_stopped`, `runs_today`; `day_start_equity` = equity at this first run. `runs_today += 1`, `last_run = now`. Skip the whole run (no change at all) if `now` equals `last_run` already (Review Focus 2).
  2. Mark: if a position is open and `chain` covers its expiry, `last_cost` = `cost_to_close`; remember per-leg LTPs in `position["last_ltp"]`.
  3. Exit checks, first match wins, only with a fresh `cost`: expiry date == today and now ≥ 14:20 → "expiry-day exit"; `cost ≥ 2×credit` → "stop"; `cost ≤ 0.5×credit` → "target"; `equity ≤ day_start_equity − 10000` → "day loss limit" (also sets `day_stopped`). With no fresh cost: expiry date == today and now ≥ 15:20 → close at `position["last_ltp"]` fills, reason "forced close on stale prices".
  4. Closing: one order row per leg (BUY back shorts, SELL longs), `cash −= exit_cost × qty + exit charges`, trade row with gross = (credit − exit_cost) × qty, charges = entry + exit charges, net = gross − charges.
  5. Entry if all hold: no position, not `entered_today`, not `day_stopped`, not `halted`, not `stop_file`, `now.time() <= 13:00`, chain fresh: `decide` → structure; expiry = `pick_expiry`; the chain passed in must be for that expiry (bot.py fetches it, see Task 6); `pick_legs`; fills via `fill_price`; credit = Σ SELL fills − Σ BUY fills; `size`; lots 0 → no trade, reason recorded. Else open: `cash += credit × qty − entry charges`, `entered_today = True`, position holds `structure, expiry, lots, qty, legs (with entry fill and LTP), credit, target, stop, planned_loss, worst_case, opened`.
  6. `peak = max(peak, equity)`; `halted = True` once equity < 0.9 × peak; `status` = "data error" if chain is None or stale for an open position, else "ok"; `state["signal"]` = `{or_high, or_low, vix, decision, reason}` for the dashboard.
- Tests use a small helper `mk_chain(expiry, spot, prices: dict[(strike, kind)] -> ltp, last_trade)` built on `Chain`/`Quote`.

- [ ] **Step 1: Write failing tests:**
  - `test_entry_bull_put_on_breakout`: bars with breakout at 10:00, chain with put prices, now 10:07 → one position, two order rows (SELL short PE, BUY long PE), `cash` up by credit × qty − charges, `entered_today`.
  - `test_no_second_entry_same_day` and `test_duplicate_slot_is_noop` (Review Focus 2: calling `run` twice with the same `now` changes nothing the second time).
  - `test_target_exit` (cost falls to ≤ 0.5 × credit → trade row reason "target", net matches hand calculation within ₹0.01) and `test_stop_exit_at_seen_price` (cost jumps past 2 × credit → exit priced at the seen cost, not at 2 × credit).
  - `test_expiry_day_exit_1422` and `test_expiry_day_exit_after_missed_run` (Review Focus 3: first run on expiry day is 14:52 → closes).
  - `test_stale_chain_no_exit_then_forced` (Review Focus 5: position open, chain None from 09:07 to 15:07 on expiry day → no exit, status "data error", equity uses last cost; at 15:22 → "forced close on stale prices").
  - `test_day_loss_limit` (cost rises so equity drops ₹10,000 below day start → close, `day_stopped`, no entry later that day).
  - `test_halt_blocks_entries` and `test_stop_file_blocks_entries`.
  - `test_condor_counts_as_one_position` (4 order rows, one trade row on exit).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** `pytest -q` — all pass.
- [ ] **Step 5: Commit** `git commit -m "Engine: entries, exits, risk limits, honest fills"`.

### Task 6: bot.py, export, dashboard

**Files:** Create `bot.py`, `export_dashboard.py`, `dashboard.html`, `tests/test_bot_export.py`

**Interfaces:**
- Consumes: Tasks 1-5.
- Produces:
  - `bot.py --once [--now "YYYY-MM-DD HH:MM"] [--root DIR]` and `bot.py --check-data` (fetches nearest chain and both Yahoo series, prints one OK/FAILED line each, exit code 1 on any failure, writes nothing). One run: trading-day and 09:07-15:40 guards as the stock bot; fetch `^NSEI` and `^INDIAVIX` with `fetch_bars(..., "1d")` and `completed()`; fetch the chain for the open position's expiry if one is open, else for `pick_expiry(nearest chain's expiries, today)` (first call without expiry gives the list; reuse it when it already is that expiry); any `DataError` → that input is None and its message goes to `state["errors"]`; then `engine.run`, append CSVs, equity row, save state, Telegram line per filled order (`[paper] SELL 65 NIFTY26D2225500PE @ 75.5 (bull_put entry)`).
  - `export_dashboard.build(root, now) -> dict` with keys `summary, orders, trades, equity`; `summary` holds status, errors, last_run, capital, cash, equity, peak, max_drawdown_pct, halted, stop_file, day_start_equity, day P&L, signal, position (legs with entry fill and last LTP, credit, current cost, target, stop, planned_loss, worst_case, unrealised), stats (trades, win rate, net, charges), runs_today, runs_expected (copy `runs_expected` from the stock bot), and `limit_note` (the spec's "Known limit" paragraph, verbatim).
  - `dashboard.html`: the stock bot's dark terminal page reworked for these fields: header (status, last run, runs today/expected), equity and day P&L tiles, signal panel, open-position table (legs, LTPs, cost to close vs target/stop bar), trades table, equity curve, errors, the limit note in the footer, "PAPER ONLY" banner. Copied to `docs/index.html` by `export_dashboard.main`.
- [ ] **Step 1: Write failing tests:** `test_bot_closed_day_noop` (Saturday → prints market closed, writes nothing); `test_bot_once_with_stubs` (monkeypatch `data.fetch_bars` and `data.fetch_chain` to return fixtures, `--now "2026-12-15 10:07"` in a temp root → `state.json`, `equity.csv` written, exit 0); `test_bot_chain_failure_records_error` (fetch_chain raises `DataError` → status "data error", no orders); `test_export_build_shapes` (after the stub run, `build` returns all keys, `summary["limit_note"]` non-empty, JSON-serialisable).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run** `pytest -q` — all pass; also run `python bot.py --check-data` locally (expect three OK lines while markets are open) and `python export_dashboard.py`, open `docs/index.html` in the browser pane and check it renders with no console errors.
- [ ] **Step 5: Commit** `git commit -m "Run script, dashboard export and page"`.

### Task 7: Workflow, README, publish, Vercel

**Files:** Create `.github/workflows/options-bot.yml`, `README.md`

**Interfaces:**
- Consumes: `bot.py`, `export_dashboard.py`, `next_slot.py`.
- Workflow = the stock bot's `paper-bot.yml` with: name `nse-options-paper-bot`; same cron `"7,22,37,52 3-10 * * 1-5"`; `workflow_dispatch` inputs `check_data` and `test_alert`; concurrency group `options-paper-bot`; commit step adds `docs state.json orders.csv trades.csv equity.csv`, message `paper tick <UTC time>`; `next` job dispatches `options-bot.yml`. README: what it is, paper-only warning, the rules (link to the spec), data source and its limits, how to stop it (`STOP` file or disable the workflow), Telegram secrets optional.

- [ ] **Step 1: Write the workflow and README;** run `pytest -q` (all pass).
- [ ] **Step 2: Commit** `git commit -m "Workflow with self-chaining backup trigger; README"`.
- [ ] **Step 3: Create the public repo and push:** `gh repo create EPFRAGHU/nse-options-paper-bot --public --source . --push`. Check no secrets: `git grep -nIiE "token|secret|api[_-]?key"` shows only the workflow's `secrets.` references and README text.
- [ ] **Step 4: Manual run:** `gh workflow run options-bot.yml -f check_data=true` then a normal `gh workflow run options-bot.yml`; watch with `gh run watch`; expect the check run to print OK lines and the tick run to commit `paper tick ...`. Then cancel nothing: the `next` job keeps the chain going.
- [ ] **Step 5: Vercel:** `create_git_project` in team `team_AkCj3iHayBB8dkFQ2Qbm1eIZ` for `EPFRAGHU/nse-options-paper-bot`, root directory `docs`, no build command; wait for the deployment, fetch the URL and confirm it shows the run's state. Add the URL to the README, commit, push.
