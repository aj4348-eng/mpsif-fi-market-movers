# FI Market Movers

A daily digest of the news and events that move US fixed income, sorted by topic: geopolitics and oil, Fed policy, inflation, jobs, the consumer, growth, fiscal and Treasury supply, credit, and global rates.

Built for the PM of MPF, the Fixed Income fund of the Michael Price Student Investment Fund. It is a reading aid. Nothing here trades or changes a view. The only email it sends is a rare alert to the owner.

## What it does

1. **Fetch.** Reads 23 open news feeds and keeps what was published since the last run.
2. **Filter.** Drops off-topic items with a keyword list, drops anything already seen, and folds the same story from several outlets into one.
3. **Judge.** Sends each story to Jev, TypeSafe's decision model, one request per story. Jev answers seven typed questions:
   - is it relevant to Treasury yields, credit spreads or Fed policy
   - which topic it belongs to
   - which way it pushes Treasury yields
   - how important it is for the Treasury market
   - whether it is new information or commentary
   - which part of the curve it affects most
   - whether it is a surprise or unscheduled event (used only for email alerts)
4. **Rank.** Code turns the answers into a read from -1 to +1 and a mover score from 0 to 1.
5. **Write.** Saves `digests/<date>.md` and appends every judged story to `data/events.jsonl`.

Jev does not write text. The digest is tables and tagged headlines, with no written explanation of why a story matters. Each read is a model judgment of a headline and summary only, so open the link before relying on one.

## Reading the digest

| Section | What it shows |
|---|---|
| Board | One row per topic: story count, net read for duration and the biggest story |
| Top movers | Up to 10 stories with the highest mover score, one row per story |
| Rates and markets | The last day's move in the Treasury curve, oil, the dollar, stocks, VIX, MOVE, gold and copper |
| By topic | Up to 10 stories per topic with read, importance and whether it is new or commentary |
| Calendar | US releases for the next few days, with consensus where the calendar has it |
| Latest data prints | Latest and prior value of the main data series, with old figures flagged |

**Bearish** means the news points to higher yields, which hurts a long-duration position. **Bullish** means lower yields.

## Run it

Needs Python 3.11 or later and a Jev key in `~/.zshrc`: `OPENROUTER_API_KEY`, or `TYPESAFE_API_KEY`, which is used first if both are set.

    python3 -m venv .venv
    .venv/bin/pip install "typesafe-sdk==0.7.5" httpx certifi pytest
    .venv/bin/python -m movers --dry-run
    .venv/bin/python -m movers

| Command | What it does |
|---|---|
| `-m movers` | Fetch, judge and write today's digest. Sends no email |
| `-m movers --watch` | What the schedule runs: judge new stories, email an alert if one clears the bar, and write the digest once a day |
| `-m movers --dry-run` | List what would go to Jev. Calls nothing and saves nothing |
| `-m movers --hours 48` | Look back a fixed number of hours, ignoring what earlier runs saw |
| `-m movers --max 60` | Cap the stories sent to Jev (default 150) |
| `-m movers --rebuild` | Rewrite today's digest from `data/events.jsonl` without calling Jev |
| `-m movers --replay` | List the saved stories that clear the alert bar. Sends nothing |

Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests`

The digest covers every story judged since the last digest was written, and never more than 24 hours back, so a story appears in one digest only. With no key, or if Jev fails, the digest is still written and the stories are listed without reads.

## Schedule

`scripts/watch.sh` runs `--watch --max 300` once a day at 7:35 AM. That one run reads the news since the last run (about a day's worth), judges it, writes the day's digest and emails an alert if a story clears the bar. It was every 30 minutes until 2026-11-25; the owner uses the digest, not the alerts, so it now runs once. To install it:

    cp launchd/edu.mpsif.fi.marketmovers.plist ~/Library/LaunchAgents/
    launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/edu.mpsif.fi.marketmovers.plist

To stop it: `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/edu.mpsif.fi.marketmovers.plist`

If the Mac is asleep at 7:35 AM, the run starts on wake, and the script waits up to 2 minutes for the network first. If the Mac is switched off, that day is skipped and the next run covers both days (up to 4 days back). Logs are in `logs/`.

With one run a day, an alert can only fire for a story that is under 3 hours old at 7:35 AM and passes the morning digest rule below, so alerts are now rare. To get them back, go back to an interval: replace `StartCalendarInterval` in the plist with `StartInterval` and a number of seconds.

## Email alerts

An alert is an email to the owner only, for a story that is a real surprise. Most days it sends nothing. It is separate from two emails the owner already gets: the Fixed Income Digest every morning at 7 AM New York time, and the jev Fed watcher's email after each FOMC statement.

A story must pass every test:

| Test | Rule |
|---|---|
| The bar | Jev's surprise probability of 0.85 or more with importance of 2.0 or more, or importance of 2.7 or more on its own. Also relevance of 0.9 or more and new information of 0.7 or more |
| Source | An official feed (Fed, BEA, Census, EIA) or one of the eight publications the Fixed Income Digest trusts: WSJ, Bloomberg, Financial Times, Reuters, CNBC, New York Times, MarketWatch, Barron's. A story counts if any outlet that carried it is on the list. Reuters, Bloomberg, FT, NYT and Barron's are read only through Google News, so if those searches fail the log says so |
| Fresh | Published in the last 3 hours |
| Morning digest | After 7 AM New York time, a story published before 7 AM does not alert, since the Fixed Income Digest has just gone out |
| Fed statement | The FOMC statement itself is left to the Fed watcher |
| No storms | One alert per topic every 6 hours, the same story once in 48 hours, and at most 3 alerts a day |

The surprise question asks Jev whether the story is a surprise, an unscheduled action or a record-setting event that forces bond investors to rethink US rates right away.

**How the bar was set (2026-11-18).** It was tested on 22 headlines without summaries and on that day's stories.

| Case | Importance | Surprise | Alerts? |
|---|---|---|---|
| Fed raises rates half a point in a surprise move | 2.96 | 0.96 | Yes |
| Emergency Fed cut as banks wobble | 2.95 | 0.96 | Yes |
| Moody's cuts the US rating two notches | 2.72 | 0.96 | Yes |
| US and Iran sign a ceasefire, Brent falls 14% | 2.46 | 0.95 | Yes |
| Core CPI up 0.5%, well above forecasts | 2.36 | 0.92 | Yes |
| Government shuts down | 2.18 | 0.97 | Yes |
| Large bank failure | 2.17 | 0.92 | Yes |
| 30-year auction draws the weakest demand on record | 2.70 | 0.85 | Yes |
| "October payrolls top every forecast" (real, Nov 6) | 2.35 | 0.87 | Yes |
| "US yields jump after hotter-than-expected inflation data" (real, Nov 10) | 2.22 | 0.87 | Yes |
| Payrolls fall 85,000, unemployment jumps to 4.6% | 2.20 | 0.59 | **No: a miss** |
| "US adds 165,000 jobs as unemployment falls slightly" (real, Nov 6) | 1.78 | 0.15 | No: the headline does not say it was a surprise |
| Iran attacks Kuwait and Bahrain (biggest story of Nov 18) | 2.41 | 0.74 | No |
| Waller says the Fed may need a half-point hike | 2.09 | 0.07 | No |
| Fed raises rates a quarter point, as expected | 1.24 | 0.02 | No |
| Fed minutes show a split on the size of the next hike | 1.91 | 0.05 | No |

The ten "Yes" cases were then run twice through the production code and alerted both times. Three are borderline, with surprise scores of 0.87 to 0.89 against a bar of 0.85: the record-weak auction, "payrolls top every forecast" and "yields jump after hotter-than-expected inflation". Jev's answers move a little between runs, so stories like these can fall either side.

None of the stories judged on Nov 18 cleared the bar. The known weak spot is a data release whose headline gives the numbers without saying they were a surprise. To loosen or tighten the bar, change `ALERT_SHOCK`, `ALERT_IMPORTANCE` and `ALERT_MAJOR` in `movers/judge.py`, then run `--replay` to see what the saved stories would have sent.

**Setting up the mailer.** Until this is done, alerts are written to `alerts/outbox/` and shown as a desktop notification.

1. Go to script.google.com on your NYU account and create a new project. Keep it separate from the Fixed Income Digest and the other mailers. Paste in `apps_script/AlertMailer.gs`.
2. Run `fmmTestSend` and approve the permissions. You should get a test email.
3. Run `fmmCreateToken` and copy the token from the log.
4. Deploy as a web app: Execute as "Me", access "Anyone". Copy the URL.
5. Create `config/mail_secret.toml` with `url = "..."` and `token = "..."`, then run `chmod 600 config/mail_secret.toml`.

The script can only email the address written in it, and the request has no recipient field. Every alert is recorded in `data/alerts.jsonl` before it is sent, and a timeout is never retried, so an alert cannot repeat.

## How the scores work

| Number | Formula | Meaning |
|---|---|---|
| Read | (direction - 2) / 2 | -1 is clearly lower yields, +1 is clearly higher yields |
| Mover | relevance x (importance / 3) x (0.5 + 0.5 x new information) | 0 to 1. Commentary counts half |
| Topic net read | Average read, weighted by mover score | The topic's lean for duration |

Thresholds are in `movers/judge.py`: relevance of 0.5 to appear, a mover score of 0.45 for the top table, and a read beyond 0.25 either way to be called bearish or bullish. These are starting points. Jev's raw answers are saved, so they can change without asking Jev again: edit them and run `--rebuild`.

## Sources

| Kind | Sources |
|---|---|
| Official | Fed press releases and speeches, BEA, Census economic indicators, EIA |
| News | CNBC (bonds, economy, energy, markets), WSJ (markets, economy, world), MarketWatch, BBC business, Al Jazeera, OilPrice |
| Search | Google News, top 20 results for each of seven searches: Treasuries, the Fed, inflation, jobs, the consumer, oil, auctions and deficits |
| Market data | Treasury.gov par curve, Yahoo Finance prices, FRED data series |
| Calendar | Forex Factory weekly calendar file: forecast and previous only, current week only |

Not reachable by script: the BLS feed (refuses automated requests) and CME FedWatch. Not allowed: employer sell-side research, the same rule as the Duration Tracker.

## Link to the weekly duration view

The Duration Tracker's weekly research pack reads `data/events.jsonl` and adds a "Tagged news this week" table: story count, net read and top three stories per topic over the past 8 days. It is a file read with no model call (`movers()` in the tracker's `research.py`). If this folder moves, update `MOVERS` there. If the file is missing, the pack simply leaves the section out.

## Known limits

- Jev sees the headline and feed summary, not the article. A misleading headline gets a misleading read.
- Direction is judged story by story. An oil shock can be read as higher yields (inflation) or lower yields (flight to safety), so the geopolitics net read often sits near neutral.
- Google News includes low-quality outlets and old stories that resurface. The mover score does not judge the outlet.
- Yields are daily closes. The digest never attributes a move to a headline.
- The data prints table shows the period a figure covers, not its release date, and has no consensus for past releases.
- Alerts depend on the Mac being awake, and on Jev reading a headline correctly. Treat an alert as a prompt to look, and the absence of one as no guarantee.
- Cost: about 1,270 input tokens per story, or about 165,000 for a 130-story day. Jev's list price is $0.042 per million input tokens, so a day costs under one cent. Tokens follow the number of new stories, not the number of runs: a run that finds nothing new calls Jev zero times. `DAILY_TOKENS` in `movers/__main__.py` caps a day at 500,000 tokens (about $0.02); past it, stories go unjudged, with alert-eligible sources kept first.

## Cloud run (GitHub Actions)

This folder is a private GitHub repo, so the daily digest can run without the Mac being on. `.github/workflows/market-movers.yml` runs `python -m movers --watch --max 300` at 7:35 AM New York time and commits `data/` and `digests/` back to `main`. A failed run fails the workflow, and GitHub emails the repo owner.

**Proving mode (set up Dec 21, 2026).** The cloud run has no `config/mail_secret.toml`, so an alert is drafted and never sent. The Mac's launchd job still does the real work, and each side keeps its own state, so do not `git pull` here until cutover.

**Cutover.** Make the Mac's copy the new state on GitHub (`git fetch origin`, `git reset --soft origin/main`, `git add -A`, commit, `git push origin main`; do not pull or rebase, which conflicts on the state files), unload `edu.mpsif.fi.marketmovers`, then add the mailer's `url` and `token` as a repo secret and have the workflow write `config/mail_secret.toml` from it. After that, pull before reading `data/events.jsonl` locally: the Duration Tracker's weekly pack reads it.
