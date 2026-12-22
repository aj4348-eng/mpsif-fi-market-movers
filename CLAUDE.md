# FI Market Movers

A daily digest of fixed income market-moving news, judged by Jev. See README.md for the method.

## Rules

- This project reads feeds and writes files in this folder. It never trades or changes a duration view.
- The only email is the alert in `movers/alerts.py`, to the owner only, through `apps_script/AlertMailer.gs` and `config/mail_secret.toml`. Never add recipients, never use the jev or weekly view mailers or their tokens, and never send a test alert without the owner asking. The owner already gets the Fixed Income Digest email at 7 AM, so keep the alert bar high: run `--replay` and the tests after changing it.
- Jev returns typed answers, not prose. Keep thresholds, weights and ranking in code (`movers/judge.py`), and keep Jev's raw answers in `data/events.jsonl`.
- Do not use employer sell-side research, the employer research index or the Microsoft 365 account as a source.
- Do not write to the jev folder. The Jev client pattern is copied here.
- The Duration Tracker's research pack reads `data/events.jsonl`. Keep the fields `date`, `title`, `url`, `read`, `mover` and `jev.relevant`, `jev.topic`, or update `movers()` in its `research.py` and run its tests.
- Never invent a figure. Show the as-of date for market data and flag old prints.
- Writing style: direct and concise, no em dashes.

## Checks

- `PYTHONPATH=. .venv/bin/python -m pytest tests`
- `.venv/bin/python -m movers --dry-run` costs nothing. A full run calls Jev once per story.
