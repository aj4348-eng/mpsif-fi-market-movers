"""Usage:
  .venv/bin/python -m movers                 fetch, judge with Jev, write today's digest. Sends no email
  .venv/bin/python -m movers --watch         what the schedule runs once a day: fetch and judge new stories,
                                             email an alert if one clears the bar, and write the digest
  .venv/bin/python -m movers --dry-run       fetch and list what would be judged; no Jev, nothing saved
  .venv/bin/python -m movers --hours 48      look back a fixed number of hours instead of since the last run
  .venv/bin/python -m movers --max 60        cap the number of items sent to Jev (default 150)
  .venv/bin/python -m movers --rebuild       rewrite today's digest from data/events.jsonl; no Jev
  .venv/bin/python -m movers --replay        list the saved stories that clear the alert bar; sends nothing
"""
import argparse
import fcntl
import json
from datetime import date, datetime, timedelta, timezone

from . import DATA, DIGESTS, EVENTS, STATE, alerts, digest, judge, market, sources

DAILY_TOKENS = 500_000  # Jev input tokens per day, about $0.02 at $0.042 per million. A guard against a flood
PER_STORY = 1_300       # measured: about 1,230 for the questions plus the story text


def budget_left(state):
    used = state.get("tokens", {}).get(f"{date.today()}", 0)
    return max(0, DAILY_TOKENS - used)


def within_budget(items, state, notes):
    """Trims the batch to today's remaining token budget, keeping alert-eligible sources first."""
    room = budget_left(state) // PER_STORY
    if len(items) <= room:
        return items
    notes.append(f"Daily Jev budget of {DAILY_TOKENS:,} tokens reached: {len(items) - room} stories were not judged.")
    return sorted(items, key=lambda i: not alerts.trusted(i))[:room]


DIGEST_AFTER = (7, 30)  # --watch writes the day's digest on the first run at or after this local time


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {"last_run": None, "seen": {}}


def since_of(state, hours):
    now = datetime.now(timezone.utc)
    if hours:
        return now - timedelta(hours=hours)
    if state["last_run"]:
        # Since the last run, with an hour of overlap. Never more than 4 days, so a long gap stays bounded.
        return max(datetime.fromisoformat(state["last_run"]) - timedelta(hours=1), now - timedelta(days=4))
    return now - timedelta(hours=26)


def record(it, now):
    return {"date": f"{date.today()}", "judged": now.isoformat(timespec="seconds"),
            "published": it["published"].isoformat(timespec="minutes"),
            "source": it["source"], "feed": it["feed"], "title": it["title"], "summary": it["summary"],
            "url": it["url"], "key": it["key"], "also": it.get("also", []), "jev": it["jev"],
            "read": it["read"], "mover": it["mover"]}


def digest_start(state, new):
    """Where a digest's stories start. A new digest starts where the last one was written, and never
    more than 24 hours back, so a story is in one digest only even when the daily run is early one
    day and late the next. A rewrite of today's digest keeps the start it was written with."""
    day_ago = datetime.now(timezone.utc) - timedelta(hours=24)
    if new:
        last = state.get("digest_at")
        return max(datetime.fromisoformat(last), day_ago) if last else day_ago
    kept = state.get("digest_from") if state.get("digest_date") == f"{date.today()}" else None
    return datetime.fromisoformat(kept) if kept else day_ago


def saved_events(cutoff=None):
    """Stories in the log, re-scored from Jev's saved answers. `cutoff` keeps those judged after it.
    Strictly after: a run stamps its stories and the digest in the same second, and a story stamped
    at the cutoff was already in the digest written then."""
    out = {}
    if EVENTS.exists():
        for line in EVENTS.read_text().splitlines():
            r = json.loads(line)
            judged = datetime.fromisoformat(r["judged"]) if r.get("judged") else None
            if cutoff and (judged is None or judged <= cutoff):
                continue
            r["published"] = datetime.fromisoformat(r["published"])
            r.update(judge.derive(r["jev"]))  # thresholds and weights may have changed since it was saved
            out[r["key"]] = r
    return list(out.values())


def cycle(args, state, notes):
    """Fetch, judge and save new stories. Returns (judged, unjudged), or None on a dry run."""
    since = since_of(state, args.hours)
    # --hours is an explicit look-back, so it ignores what earlier runs have seen.
    items, failed, counts = sources.fetch(since, () if args.hours else state["seen"])
    print(f"[{datetime.now():%Y-%m-%d %H:%M}] Fetched {counts['fetched']} items from {len(sources.FEEDS) - len(failed)} "
          f"feeds; {counts['kept']} new stories on topic since {since.astimezone():%b %-d %-I:%M %p} "
          f"({counts['repeats']} repeats folded in).")
    if failed:
        notes.append("Feeds that failed: " + "; ".join(failed) + ".")
    if len(items) > args.max:
        notes.append(f"{len(items) - args.max} older items were over the cap of {args.max} and were not judged.")
        items = items[: args.max]
    if args.dry_run:
        for it in items:
            print(f"  {it['published'].astimezone():%b %-d %H:%M}  {it['source'][:22]:22}  {it['title'][:110]}")
            for f in it["folded"]:
                print(f"      folded in: {f[:120]}")
        print(f"Dry run: {len(items)} items would go to Jev. Nothing saved.")
        return None
    items = within_budget(items, state, notes)
    judged, unjudged, tokens = [], items, 0
    client = judge.make_client()
    if client is None:
        notes.append("No Jev key found (TYPESAFE_API_KEY or OPENROUTER_API_KEY), so nothing was judged.")
    elif items:
        judged, unjudged, tokens, errors = judge.judge(items, client)
        print(f"Jev judged {len(judged)} items ({tokens:,} input tokens; {budget_left(state) - tokens:,} left today); "
              f"{len(unjudged)} failed.")
        if errors:
            notes.append(f"Jev failed on {len(unjudged)} items (" + ", ".join(f"{k} x{v}" for k, v in errors.items()) + ").")
    now = datetime.now(timezone.utc)
    with EVENTS.open("a") as f:
        for it in judged:
            f.write(json.dumps(record(it, now)) + "\n")
    cutoff = f"{date.today() - timedelta(days=14)}"
    seen = {k: d for k, d in state["seen"].items() if d >= cutoff}
    for it in judged:
        for k in [it["key"], *it.get("twins", [])]:
            seen[k] = f"{date.today()}"
    spent = {f"{date.today()}": state.get("tokens", {}).get(f"{date.today()}", 0) + tokens}
    state.update(last_run=now.isoformat(timespec="seconds"), seen=seen, tokens=spent)
    STATE.write_text(json.dumps(state, indent=1))
    return judged, unjudged


def write_digest(unjudged, notes, start):
    """The digest covers every story judged since `start` (see digest_start)."""
    events = saved_events(start)
    floor = datetime.now(timezone.utc) - timedelta(hours=48)
    since = max(min((r["published"] for r in events), default=floor), floor)
    mkt, bad = market.gather()
    if bad:
        notes.append("Market data that failed: " + "; ".join(bad) + ".")
    path = DIGESTS / f"{date.today()}.md"
    path.write_text(digest.build(date.today(), since, events, unjudged, mkt, notes))
    print(f"Digest: {path}")


def replay():
    rows = sorted(saved_events(), key=lambda r: r["published"])
    hits = [r for r in rows if judge.alert_worthy(r["jev"])]
    old = sum("shock" not in r["jev"] for r in rows)
    print(f"{len(rows)} saved stories; {len(hits)} clear the alert bar "
          f"(shock >= {judge.ALERT_SHOCK} and importance >= {judge.ALERT_IMPORTANCE}, or importance >= {judge.ALERT_MAJOR}).")
    if old:
        print(f"{old} were judged before the surprise question existed and cannot clear it.")
    for r in hits:
        ok = "trusted source" if alerts.trusted(r) else "source not on the alert list"
        print(f"  {r['published'].astimezone():%b %-d %H:%M}  imp {r['jev']['importance']:.2f}  "
              f"shock {r['jev'].get('shock', 0):.2f}  {r['source'][:16]:16} {r['title'][:90]}  [{ok}]")
    print("Freshness, the topic cooldown and the daily cap also apply at send time. Nothing was sent.")


def main():
    ap = argparse.ArgumentParser()
    for flag in ("--dry-run", "--rebuild", "--watch", "--replay"):
        ap.add_argument(flag, action="store_true")
    ap.add_argument("--hours", type=float)
    ap.add_argument("--max", type=int, default=150)
    args = ap.parse_args()

    DATA.mkdir(exist_ok=True)
    DIGESTS.mkdir(exist_ok=True)
    if args.replay:
        return replay()
    lock = open(DATA / ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another run is in progress. Exiting.")
        return
    state, notes, unjudged = load_state(), [], []
    start = digest_start(state, new=False)
    if not args.rebuild:
        done = cycle(args, state, notes)
        if done is None:
            return
        judged, unjudged = done
        if args.watch:
            for note in notes:  # on most cycles no digest is written, so problems go to the log
                print(f"NOTE {note}")
            if not any(f.startswith("Google News") for f in sources.FEEDS if not any(f in n for n in notes)):
                print("NOTE Every Google News search failed: Reuters, Bloomberg, FT, NYT and Barron's are not being read.")
            for line in alerts.run(judged):
                print(f"ALERT {line}")
            now = datetime.now()
            due = (now.hour, now.minute) >= DIGEST_AFTER and state.get("digest_date") != f"{date.today()}"
            if not due:
                return
            start = digest_start(state, new=True)
            state.update(digest_date=f"{date.today()}", digest_from=start.isoformat(timespec="seconds"),
                         digest_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            STATE.write_text(json.dumps(state, indent=1))
    write_digest(unjudged, notes, start)


if __name__ == "__main__":
    main()
