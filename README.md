# Options Analyst (AXIOM V3)

A quantitative research system for **options swing trades held 2–8 weeks**.
It is an **analyst only**: it never places real orders. Trading happens only
in backtests and paper (pretend-money) portfolios.

The governing rule: **numbers first**. Every approved strategy must be a
measurable, reproducible rule that has passed statistical validation on data
it has never seen. News, sentiment and AI commentary are supporting inputs and
must prove they improve out-of-sample results before they influence anything.
The system is allowed to conclude that no reliable edge exists.

Full specification: [`docs/AXIOM_Options_Analyst_V3_Master_Prompt.pdf`](docs/AXIOM_Options_Analyst_V3_Master_Prompt.pdf),
summarized in [`MASTER_SPECIFICATION.md`](MASTER_SPECIFICATION.md).

## Status

| Phase | What | Status |
|---|---|---|
| 1 Foundation | calculation engine, options calculator, paper-only safety, data + quality checks, Risk Manager, paper accounting, events, basic regime, dashboard | Built |
| 2 Strategy Lab | Inventor, Backtester, Skeptic, Refiner, Librarian ledger, registry, walk-forward, holdout lock, scorecard, paper probation, approval, Setup Scanner, chain recorder | Built, free data only |
| 3 Intelligence | News Scout, Flow Scout, Sentiment Gauge, Editor morning briefing, Why Explainer, point-in-time feature archive | **Built, 113 tests passing**, free sources only, descriptive (not used by strategies) |
| 4 Advanced | health monitor, weekly review, portfolio research, agent control | Not started |

See [`ROADMAP.md`](ROADMAP.md) and [`BLOCKERS.md`](BLOCKERS.md).

## Start it with a double-click (easiest)

You set this up once. After that, starting the app is one double-click and the
dashboard opens in your web browser by itself.

**One-time setup (Windows)**

1. **Install Python.** Go to https://www.python.org/downloads/ and click the big
   yellow download button. Run the file you downloaded and accept the
   defaults. If you see a box saying **"Add python.exe to PATH"**, tick it. If
   a black window asks you a yes/no question, type **Y** and press Enter.
2. **Download the app.** On the GitHub page for this project, click the green
   **Code** button, then **Download ZIP**. Open your Downloads folder,
   right-click the ZIP, choose **Extract All...**, and pick a place you will
   remember, such as your Documents folder.
3. **Start it.** Open the extracted `options-analyst` folder and double-click
   **`start-windows.bat`**. The first time, a black window shows setup
   messages for a few minutes (it needs the internet; if it asks a yes/no
   question, type **Y** and press Enter). When it finishes, the
   dashboard opens in your browser. If Windows shows a blue
   "Windows protected your PC" box, click **More info**, then **Run anyway**.
4. **Make a desktop shortcut (optional).** Right-click `start-windows.bat`,
   choose **Show more options** (Windows 11), then **Send to > Desktop
   (create shortcut)**. From now on, double-click that shortcut.

**Every day after that:** double-click the shortcut. Keep the black window open
while you use the dashboard; close it when you are done to stop the app. If
the app is already running, double-clicking just opens the dashboard again.

**Mac:** same steps, but double-click **`start-mac.command`** instead. If the
Mac says it can't be opened, right-click the file, choose **Open**, then
**Open** again (only needed the first time). For a Dock shortcut, drag the
file to the right side of the Dock.

**Updates happen by themselves.** Every time you double-click the start file,
it checks GitHub for a newer version of the app and, if there is one, downloads
it and installs anything new before the dashboard opens. You never need to
download the ZIP or redo setup again. Your keys (`.env`) and everything in the
`var` folder (database, Trading Journal workbooks, pods, paper trades,
briefings) are never touched. If you are offline, it says so and starts the
version you already have. To switch updates off, set the environment variable
`TORC_NO_UPDATE=1`. (A folder made with `git clone` is not auto-updated; use
`git pull`.)

**Already using an older copy without auto-update?** Do this once: download the
ZIP again, extract it, then copy everything from the new folder into your
existing app folder and choose **Replace the files in the destination**. Your
`.env` and `var` folder are not in the ZIP, so they stay as they are. From then
on, updates are automatic.

**If something goes wrong:** read the message in the window. To redo setup
from scratch, delete the hidden `.venv` folder inside the app folder and
double-click the start file again.

Your data (paper trades, ledger, journal, briefings) is kept in the `var`
folder inside the app folder. If you ever move the app to a new folder, copy
`var` (and `.env`) across to keep your history.

## Run it (command line)

You need Python 3.11+.

```bash
git clone https://github.com/tommybellcamp3003/options-analyst
cd options-analyst
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest -q                                   # all tests should pass
uvicorn options_analyst.api:app --reload
```

Open http://127.0.0.1:8000. (`python -m options_analyst.launch` starts the
server and opens the browser for you; the start files above run exactly that.)

### Data (all free)

- **Yahoo Finance** (default, no signup) via the `yfinance` library: stock
  history and current option chains. Unofficial, personal use only, and it can
  break without notice; the dashboard says "data unavailable" when it does.
- **FRED** (free): VIX and related volatility indexes for the model.
- **Tradier sandbox** (optional, free token): set `TRADIER_SANDBOX_TOKEN` in `.env`.
- Without any source, the app runs on clearly labelled **SYNTHETIC** test data.

`cp .env.example .env` to change settings. `.env` is git-ignored; never commit keys.

## How the Strategy Lab works (plain English)

1. **Ideas** (Inventor): five classic swing hypotheses (trend breakouts,
   pullbacks in uptrends, breakdowns, rally fades), each with its reasoning and
   the settings it is allowed to try, written down *before* testing.
2. **Practice period** 2018–2022: every allowed setting is tested and counted.
   More settings tried = higher bar to pass later (so lucky flukes are penalised).
3. **Walk-forward**: settings chosen using only earlier years, then tested on the next year.
4. **Overfitting check**: measures how often the "best" setting was just lucky.
5. **Refiner**: up to 3 small, documented tweaks, using the practice period only.
6. **Exam** on unseen data (2023 to mid-2024): must beat costs, survive doubled
   trading costs, beat random entries, and pass the deflated Sharpe and bootstrap tests.
7. **Your holdout authorization**: one final unseen test (mid-2024 onward), usable once per idea.
8. **Paper probation** on real live prices: at least 8 weeks and 15+ trades (target 30).
9. **Your approval**. Only then can the Setup Scanner show its trade ideas.

Every step is written permanently to the **Winners / Losers** ledger. Failed ideas
are never deleted, and renaming a failed rule does not let it back in.

**Important:** past option prices are **estimated** with the pricing model
(free route 1), because real historical option data costs money. Estimates
can't show real skew or real fills, so a pass in steps 2–7 is provisional.
Steps 8 and 9 use real prices. The nightly recorder (route 2) builds real
option history over time so the estimates can be checked and replaced.

## Daily routine (automate it)

**Easiest (Windows):** schedule everything with one command, run once from the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\schedule_daily_windows.ps1 -Time "16:45"
```

That runs `python -m options_analyst.cli daily` every weekday (use your local time
for about 15 minutes after the 4pm New York close). `daily` does all the steps
below plus refreshing the Treasury rate, VIX term structure, earnings dates,
FINRA short volume and CFTC futures positioning,
and logs to `var/daily.log`. The rate, VIX and earnings data also refresh by
themselves whenever the dashboard is open and the saved copy is over 12 hours old.

Or run the steps yourself:

Run these on weekdays after 4:30pm New York time:

```bash
python -m options_analyst.cli record      # save today's option chains (free history)
python -m options_analyst.cli probation   # paper-trade strategies in probation
python -m options_analyst.cli news        # archive today's news, filings and headlines
python -m options_analyst.cli briefing    # build and save a briefing (also archives sentiment + flow readings)
```

Running `news` and `briefing` every weekday is what builds the point-in-time
history that later tells us whether sentiment or flow carry any signal.

macOS/Linux, `crontab -e`:
```
45 16 * * 1-5 cd /path/to/options-analyst && .venv/bin/python -m options_analyst.cli record && .venv/bin/python -m options_analyst.cli probation
```
Windows: Task Scheduler → Create Basic Task → daily 4:45pm → program
`C:\path\to\options-analyst\.venv\Scripts\python.exe`, arguments
`-m options_analyst.cli record`, start in the project folder (add a second task for `probation`).

Other commands: `lab` (run the Strategy Lab), `ledger`, `scan`, `features`,
`holdout --version N --i-am-the-owner`, `request-approval --version N`,
`approve|reject --version N --note "..." --i-am-the-owner`. All are also buttons on the dashboard.

## Trading Journal (plain English)

The **Trading Journal** tab is where you log your own option trades (the app
still never places orders). Each trade belongs to a **pod**: a separate group
of trades with its own starting balance, for example "Swing" or "Earnings".
The first trade you save creates a pod called "Main"; add more pods and set
each starting balance in the Pods box.

For every trade it keeps: date, ticker, call or put, bought or sold, strike,
expiration, entry price, exit price, number of contracts, fees, P/L in dollars
and %, delta and IV when you entered, planned stop and target, whether you
followed the plan, setup type, the grade you gave it, how long you held it,
any rules you broke and what that cost. If you log a trade on the day you
enter it and leave delta/IV blank, they are read from the option chain.

Every change rebuilds the Excel files in `var/journal/`:

- `pods/<Pod>.xlsx`: one workbook per pod.
- `Master.xlsx`: every pod together, with a Daily P&L sheet that shows each
  pod's P/L and the total for each day.

Each workbook has Summary, Trade Log, Daily, Weekly, Monthly, Setups and
Rules Broken sheets. Weekly and monthly rows show total P/L, starting and
ending balance, win rate, average winner vs average loser, biggest drawdown,
best and worst setup, rules broken and what they cost. Trades count on the
day they were closed. Download any workbook from the tab. Make changes in the
app, not in Excel: the files are rebuilt from the app's database.

Command line: `python -m options_analyst.cli journal add|close|list|summary|pod|export`
(see `python -m options_analyst.cli --help`). Settings: `OA_JOURNAL_DIR`
(default `var/journal`) and `OA_JOURNAL_START_BALANCE` (default starting
balance for a new pod, 10000).

## Market Intelligence (Phase 3, plain English)

Two new dashboard tabs:

- **Market Intelligence**: press *Collect news now*. It reads free public feeds
  (Federal Reserve, Bureau of Labor Statistics, SEC, and headline lists from
  CNBC and NYT), plus Yahoo's per-ticker headlines. Each item is tagged
  **official** / **filing** (primary facts) or **reported** (a media headline,
  which can be wrong). Only headlines and links are kept.
  *Ticker check* shows a 0-100 sentiment gauge (StockTwits bullish/bearish tags
  plus headline tone), option-volume activity (put/call ratio, unusually large
  volume vs open interest) and a "why it moved" list that separates facts from
  reports. Free chains cannot show whether trades were buys or sells, so the
  app never claims to know what "smart money" intends.
- **Morning Briefing**: pick **Today** or **This week** and press *Build briefing*.
  It collects fresh news, then opens with the top stories, market moves (and
  whether each move is unusual for that ticker), **what to watch** (Fed
  meetings, CPI, jobs, options expiration, earnings, each with a short note on
  what it usually means for option prices) and anything in your watchlist
  worth a closer look. Below that: regime, events, official releases, filings,
  headlines, sentiment, options activity, the approved-strategy scanner, and
  risks. Saved in the database and in `var/briefings/`; *Download (.md)* saves a copy.
  From the command line: `python -m options_analyst.cli briefing --collect` (today)
  or `briefing --week --collect` (the week).

None of these readings change a trade. Every reading is saved with its time so
that, after a few months, *Do these readings predict anything?* can test them
against later returns. Until 60+ readings exist it says INSUFFICIENT DATA, and
even then a good result only becomes a hypothesis for the Strategy Lab.

Optional: to include SEC company filings (insider Form 4s, 8-Ks), add to `.env`
`OA_SEC_USER_AGENT=Options Analyst your-email@example.com` (the SEC requires a contact).

## Glossary for beginners

- **Call / put**: the right to buy / sell 100 shares at the strike price before expiry.
- **Debit spread**: buy one option and sell a cheaper one; you pay up front and your loss is capped.
- **Credit spread**: sell one option and buy a further-out one; you receive cash up front and your loss is capped.
- **Breakeven**: the stock price at expiry where the trade neither makes nor loses money.
- **IV (implied volatility)**: how much movement the option price is "expecting"; high IV makes options expensive.
- **Greeks**: delta (sensitivity to stock price), theta (daily time decay), vega (sensitivity to IV).
- **Expectancy (R)**: average profit per trade measured in units of the amount risked. +0.10 R means 10 cents per dollar risked.
- **Out-of-sample**: data a strategy was not built on. Passing on it is the main defence against fooling ourselves.
- **Deflated Sharpe**: a Sharpe ratio adjusted for how many variations were tried; trying 100 ideas makes one look good by luck.
