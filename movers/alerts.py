"""Email alerts for stories that clear a high bar. Most days this sends nothing.

The owner already gets the Fixed Income Digest email at 7 AM New York time, and an email
from the jev Fed watcher after every FOMC statement. So an alert is only for a fresh,
surprising story from a trusted source, at most a few a day, and to the owner only.

The email goes through this project's own Apps Script (apps_script/AlertMailer.gs), which
has the owner's address fixed in it. This module never reads the other projects' mailer
settings. Until the script is deployed, alerts are written to alerts/outbox/ instead.
"""
import json
import re
import ssl
import tomllib
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import certifi

from . import DATA, ROOT, judge
from .sources import same_story, tokens

SECRET = ROOT / "config" / "mail_secret.toml"
LOG = DATA / "alerts.jsonl"      # every alert attempted, written before the send
OUTBOX = ROOT / "alerts" / "outbox"
NY = ZoneInfo("America/New_York")

FRESH_HOURS = 3        # older stories never alert, so a wake from sleep cannot send a backlog
DIGEST_HOUR = 7        # the Fixed Income Digest goes out at 7 AM New York time
DAILY_CAP = 3          # alerts per New York calendar day
COOLDOWN_HOURS = 6     # one alert per topic in this window
STORY_HOURS = 48       # the same story does not alert twice in this window

# Sources allowed to trigger an email: official feeds, plus the eight publications the
# Fixed Income Digest itself trusts. Everything else can appear in the digest but not alert.
OFFICIAL_FEEDS = ("Fed press", "BEA", "Census indicators", "EIA")
PUBLICATIONS = ("wsj", "wall street", "bloomberg", "financial times", "reuters", "cnbc", "new york times",
                "marketwatch", "barron")
DESKS = ("bonds", "economy", "energy", "markets", "world", "news", "government news", "law", "tax")
# The jev Fed watcher already emails each FOMC statement, so the statement itself is left to it.
FED_WATCHER_RE = "fomc statement"


def _publication(name):
    """True when a source name is one of the trusted publications, matched on whole words at the start
    (so "CNBC" and "CNBC bonds" pass, and "CNBC TV18" does not)."""
    name = re.sub(r"\.com$", "", name.lower().strip())
    name = re.sub(r"^the ", "", name)
    for p in PUBLICATIONS:
        rest = name[len(p):].strip() if name.startswith(p) else None
        if rest is not None and (rest == "" or rest in DESKS or rest.startswith(("journal", "'s", "\u2019s"))):
            return True
    return False


def trusted(item):
    """A story counts as trusted if any outlet that carried it is on the list, not only the copy that was kept."""
    names = [item["source"], item.get("feed", ""), *item.get("also", [])]
    return item.get("feed") in OFFICIAL_FEEDS or any(_publication(n) for n in names)


def history(path=None):
    path = path or LOG
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for r in rows:
        r["at"] = datetime.fromisoformat(r["at"])
    return rows


def decide(item, now, past):
    """(send, reason). `now` is passed in so the rule can be tested with a fixed clock."""
    ans = item["jev"]
    if not judge.alert_worthy(ans):
        return False, "below the bar"
    if not trusted(item):
        return False, "source not on the alert list"
    if item.get("feed") == "Fed press" and FED_WATCHER_RE in item["title"].lower():
        return False, "FOMC statement: the Fed watcher emails it"
    published = item["published"]
    if now - published > timedelta(hours=FRESH_HOURS):
        return False, "not fresh"
    local = now.astimezone(NY)
    cutoff = local.replace(hour=DIGEST_HOUR, minute=0, second=0, microsecond=0)
    if local >= cutoff and published < cutoff:
        return False, "published before this morning's Fixed Income Digest"
    today = [p for p in past if p["at"].astimezone(NY).date() == local.date()]
    if len(today) >= DAILY_CAP:
        return False, "daily cap reached"
    tok = tokens(item["title"])
    for p in past:
        age = now - p["at"]
        if age <= timedelta(hours=COOLDOWN_HOURS) and p["topic"] == ans["topic"]:
            return False, "topic cooldown"
        if age <= timedelta(hours=STORY_HOURS) and same_story(tok, tokens(p["title"]), 0.3, 2):
            return False, "same story already alerted"
    return True, "alert"


def compose(item, now):
    ans = item["jev"]
    topic = judge.LABELS[ans["topic"]]
    read = judge.label(item["read"])
    direction = {"bearish": "points to higher yields (bearish for duration)",
                 "bullish": "points to lower yields (bullish for duration)",
                 "neutral": "no clear direction for yields"}[read]
    level = ["minor", "notable", "significant", "major"][min(3, round(ans["importance"]))]
    lines = [
        item["title"],
        f"{item['source']}, {item['published'].astimezone(NY):%b %-d, %-I:%M %p} ET",
        item["url"], "",
        f"Topic: {topic}",
        f"Read: {direction}, {item['read']:+.2f} on a scale of -1 to +1",
        f"Importance: {level} ({ans['importance']:.2f} of 3)",
        f"Surprise: {ans.get('shock', 0):.0%} likely a surprise or unscheduled event",
        f"Curve: {ans['curve'].replace('_', ' ')}",
    ]
    if item.get("summary"):
        lines += ["", item["summary"]]
    lines += ["", "This is Jev's judgment of the headline and summary only. Open the link before acting on it.",
              "Alerts are rare by design: a surprise from a trusted source, published in the last few hours, "
              f"at most {DAILY_CAP} a day. The morning Fixed Income Digest covers everything else.",
              "", "Sent by FI Market Movers."]
    return {"subject": f"[FI alert] {topic}: {item['title']}"[:240], "body": "\n".join(lines)}


def post(url, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    ctx = ssl.create_default_context(cafile=certifi.where())
    with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
        return json.loads(r.read())


def deliver(msg, secret=None, send=post):
    """Returns a status string. A timeout is never retried, because the mail may have gone out."""
    secret = secret or SECRET
    if not secret.exists():
        OUTBOX.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.now():%Y%m%d-%H%M%S}.txt"
        (OUTBOX / name).write_text(f"Subject: {msg['subject']}\n\n{msg['body']}\n")
        return f"outbox ({name}): mailer not set up"
    with open(secret, "rb") as f:
        cfg = tomllib.load(f)
    try:
        reply = send(cfg["url"], {**msg, "token": cfg["token"]})
    except Exception as e:
        return f"failed, not retried ({type(e).__name__})"
    return "sent" if reply.get("ok") else f"refused ({reply.get('error')})"


def run(judged, now=None, log=None, secret=None, send=post):
    """Checks newly judged stories and sends what clears the bar. Returns the list of results."""
    now = now or datetime.now(timezone.utc)
    log = log or LOG
    past, results = history(log), []
    for item in sorted(judged, key=lambda i: i["mover"], reverse=True):
        ok, why = decide(item, now, past)
        if not ok:
            continue
        entry = {"at": now.isoformat(timespec="seconds"), "title": item["title"], "topic": item["jev"]["topic"],
                 "url": item["url"], "source": item["source"]}
        log.parent.mkdir(exist_ok=True)
        with log.open("a") as f:  # recorded before sending, so a crash or timeout cannot cause a repeat
            f.write(json.dumps(entry) + "\n")
        past.append({**entry, "at": now})
        status = deliver(compose(item, now), secret, send)
        results.append(f"{status}: {item['title']}")
    return results
