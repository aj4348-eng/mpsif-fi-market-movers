"""News feeds: fetch, parse, filter to rates-relevant items and drop duplicates.

Each feed is fetched on its own, so one failure is reported and the rest still run.
Only open feeds are used. Employer sell-side research is never a source.
"""
import concurrent.futures as cf
import html
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import certifi

UA = {"User-Agent": "Mozilla/5.0"}
TLS = ssl.create_default_context(cafile=certifi.where())


def gnews(query):
    q = urllib.parse.quote(f"{query} when:1d")
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


GNEWS_TOP = 20
# Google News carries many low-quality outlets and old stories that resurface. Only these publishers are kept.
PUBLISHERS = ("reuters", "bloomberg", "wall street journal", "wsj", "cnbc", "marketwatch", "financial times",
              "new york times", "washington post", "ap news", "associated press", "axios", "barron", "yahoo finance",
              "fortune", "politico", "economist", "npr", "cnn", "abc news", "cbs news", "nbc news", "bbc", "guardian",
              "forbes", "business insider", "semafor", "the hill", "fox business", "investing.com", "fxstreet",
              "investinglive", "federal reserve", "bureau of labor statistics", "treasury", "goldman sachs",
              "morningstar", "s&p global", "fitch", "moody", "nikkei", "globe and mail", "thestreet", "morgan stanley",
              "j.p. morgan", "jpmorgan", "pimco", "blackrock", "vanguard", "schwab", "ing think", "oilprice", "rigzone",
              "eia", "iea", "congressional budget office", "bipartisan policy center", "tax foundation", "brookings",
              "peterson institute", "conference board", "adp", "indeed hiring lab", "redfin", "zillow")

# name: (url, always). "always" feeds skip the keyword filter because every item is on topic.
FEEDS = {
    "Fed press": ("https://www.federalreserve.gov/feeds/press_all.xml", True),
    "Fed speeches": ("https://www.federalreserve.gov/feeds/speeches.xml", True),
    "BEA": ("https://apps.bea.gov/rss/rss.xml", True),
    "Census indicators": ("https://www.census.gov/economic-indicators/indicator.xml", True),
    "EIA": ("https://www.eia.gov/rss/todayinenergy.xml", True),
    "CNBC bonds": ("https://www.cnbc.com/id/10000113/device/rss/rss.html", False),
    "CNBC economy": ("https://www.cnbc.com/id/20910258/device/rss/rss.html", True),
    "CNBC energy": ("https://www.cnbc.com/id/19836768/device/rss/rss.html", False),
    "CNBC markets": ("https://www.cnbc.com/id/15839135/device/rss/rss.html", False),
    "WSJ markets": ("https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", False),
    "WSJ economy": ("https://feeds.content.dowjones.io/public/rss/socialeconomyfeed", True),
    "WSJ world": ("https://feeds.content.dowjones.io/public/rss/RSSWorldNews", False),
    "MarketWatch": ("https://feeds.content.dowjones.io/public/rss/mw_marketpulse", False),
    "BBC business": ("https://feeds.bbci.co.uk/news/business/rss.xml", False),
    "Al Jazeera": ("https://www.aljazeera.com/xml/rss/all.xml", False),
    "OilPrice": ("https://oilprice.com/rss/main", False),
    "Google News: Treasuries": (gnews("Treasury yields"), True),
    "Google News: Fed": (gnews("Federal Reserve interest rates"), True),
    "Google News: inflation": (gnews("US inflation CPI OR PCE OR PPI"), True),
    "Google News: jobs": (gnews("US jobs report OR payrolls OR jobless claims"), True),
    "Google News: consumer": (gnews("US consumer spending OR retail sales OR consumer sentiment"), True),
    "Google News: oil": (gnews("oil prices Brent OR Hormuz OR OPEC"), True),
    "Google News: auctions": (gnews("Treasury auction OR deficit OR debt ceiling"), True),
}

# A general feed's item must contain one of these words to be sent to Jev.
WORDS = {
    "fed", "fomc", "warsh", "powell", "waller", "treasury", "treasuries", "yield", "yields", "bond", "bonds",
    "rate", "rates", "hike", "inflation", "cpi", "pce", "ppi", "prices", "jobs", "payrolls", "payroll", "jobless",
    "unemployment", "labor", "wages", "hiring", "layoffs", "consumer", "retail", "spending", "sentiment",
    "gdp", "growth", "recession", "economy", "economic", "manufacturing", "ism", "pmi", "housing", "mortgage",
    "oil", "brent", "crude", "opec", "gasoline", "energy", "iran", "hormuz", "tariff", "tariffs", "sanctions",
    "war", "ceasefire", "strike", "deficit", "debt", "auction", "shutdown", "budget", "downgrade", "spreads",
    "credit", "default", "ecb", "boj", "dollar", "stagflation",
}
DROP = re.compile(r"\b(stock picks?|cramer|here's how to|how to (buy|invest)|best (cd|savings|credit card)|"
                  r"mortgage rates today|refinance rates|rates today|current price of|price on \w+ \d|price target|"
                  r"upgrades?|quiz|horoscope)\b", re.I)


def _get(url, tries=2):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30, context=TLS) as r:
                return r.read().decode("utf-8", "replace")
        except OSError:
            if attempt == tries - 1:
                raise


def clean(text):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    return re.sub(r"\s+", " ", text).strip()


def key(title):
    """Same story from two feeds, or with a ' - Publisher' suffix, gets the same key."""
    t = re.sub(r"\s+[-|]\s+[^-|]{2,40}$", "", title.lower())
    return re.sub(r"[^a-z0-9]+", " ", t).strip()[:120]


STOP = {"the", "a", "an", "to", "of", "in", "on", "as", "for", "and", "at", "with", "by", "from", "is", "are", "says",
        "say", "after", "amid", "its", "it", "that", "may", "could", "new", "over", "be", "s"}


def tokens(title):
    text = re.sub(r"\bu\.s\.?", "us", title.lower()).replace("u.k.", "uk")
    return {w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP}


def same_story(a, b, cut=0.6, shared=4):
    """Two headlines are the same story when they share most of the shorter one's distinct words."""
    return len(a & b) / max(1, min(len(a), len(b))) >= cut and len(a & b) >= shared


def _when(item):
    raw = item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date")
    if not raw:
        return None
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def parse(name, xml, always):
    root = ET.fromstring(xml.lstrip("﻿").strip())
    out = []
    for item in root.iter("item"):
        title = clean(item.findtext("title"))
        when = _when(item)
        if not title or when is None:
            continue
        summary = clean(item.findtext("description"))
        if summary.lower().startswith(title.lower()[:60]):  # Google News repeats the title as the summary
            summary = ""
        publisher = clean(item.findtext("source")) if name.startswith("Google News") else ""
        if publisher and title.endswith(f" - {publisher}"):
            title = title[: -len(publisher) - 3]
        publisher = re.split(r" [-|] ", publisher)[0][:40]
        if name.startswith("Google News") and not any(p in publisher.lower() for p in PUBLISHERS):
            continue
        out.append({"source": publisher or name, "feed": name, "title": title, "summary": summary[:600],
                    "url": (item.findtext("link") or "").strip(), "published": when, "always": always})
    # Google News returns up to 100 results per search, most relevant first. Keep the top of each.
    return out[:GNEWS_TOP] if name.startswith("Google News") else out


def relevant(item):
    if DROP.search(item["title"]):
        return False
    if item["always"]:
        return True
    return bool(set(re.findall(r"[a-z]+", f"{item['title']} {item['summary']}".lower())) & WORDS)


def fetch(since, seen=()):
    """Items published after `since`, filtered and deduplicated. Returns (items, failed feeds, counts)."""
    items, failed, raw = [], [], 0
    with cf.ThreadPoolExecutor(8) as ex:
        jobs = {name: ex.submit(_get, url) for name, (url, _) in FEEDS.items()}
    for name, job in jobs.items():
        try:
            items += parse(name, job.result(), FEEDS[name][1])
        except Exception as e:
            failed.append(f"{name}: {type(e).__name__}")
    raw = len(items)
    seen, out = set(seen), []
    # A fixed source order decides which copy of a story is kept: direct feeds before Google News,
    # then the order of FEEDS, then the earliest report.
    rank = {name: n for n, name in enumerate(FEEDS)}
    for it in sorted(items, key=lambda i: (i["feed"].startswith("Google"), rank[i["feed"]], i["published"].timestamp())):
        k = key(it["title"])
        if it["published"] < since or not k or k in seen or not relevant(it):
            continue
        seen.add(k)
        it["key"], it["tok"], it["also"] = k, tokens(it["title"]), []
        twin = next((o for o in out if same_story(it["tok"], o["tok"])), None)
        if twin:  # the same story from another outlet: count it, do not judge it twice
            if it["source"] != twin["source"] and it["source"] not in twin["also"]:
                twin["also"].append(it["source"])
            twin["twins"].append(k)
            twin["folded"].append(f"{it['source']}: {it['title']}")
            continue
        it["twins"], it["folded"] = [], []
        out.append(it)
    out.sort(key=lambda i: i["published"], reverse=True)
    return out, failed, {"fetched": raw, "kept": len(out), "repeats": sum(len(o["twins"]) for o in out)}
