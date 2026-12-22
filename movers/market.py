"""Market context for the digest: yields, cross-asset moves, data prints and the calendar.

Yields are daily closes, so the digest shows the day's move beside the news. It does not
attribute a move to a headline.
"""
import concurrent.futures as cf
import csv
import io
import json
import subprocess
import urllib.parse
from datetime import date, datetime, timedelta

from . import DATA
from .sources import _get

YAHOO = {"Brent": "BZ=F", "WTI": "CL=F", "Dollar index": "DX-Y.NYB", "S&P 500": "^GSPC", "VIX": "^VIX",
         "MOVE": "^MOVE", "Gold": "GC=F", "Copper": "HG=F"}
# (FRED id, label, transform, topic)
FRED = [
    ("CPIAUCSL", "Headline CPI m/m %", "mom", "Inflation"), ("CPILFESL", "Core CPI m/m %", "mom", "Inflation"),
    ("PCEPILFE", "Core PCE y/y %", "yoy", "Inflation"), ("MICH", "Michigan 1y inflation expectations %", "level", "Inflation"),
    ("GASREGW", "US gasoline $/gal", "level", "Inflation"),
    ("PAYEMS", "Payrolls change (000s)", "diff", "Jobs"), ("UNRATE", "Unemployment %", "level", "Jobs"),
    ("ICSA", "Initial jobless claims", "level", "Jobs"), ("JTSJOL", "Job openings (000s)", "level", "Jobs"),
    ("RSAFS", "Retail sales m/m %", "mom", "Consumer"), ("UMCSENT", "Michigan sentiment", "level", "Consumer"),
    ("GDPNOW", "Atlanta Fed GDPNow %", "level", "Growth"), ("INDPRO", "Industrial production m/m %", "mom", "Growth"),
    ("HOUST", "Housing starts (000s)", "level", "Growth"),
    ("BAMLC0A0CM", "IG OAS %", "level", "Credit"), ("BAMLH0A0HYM2", "HY OAS %", "level", "Credit"),
    ("DFII10", "10y real yield %", "level", "Rates"), ("T10YIE", "10y breakeven %", "level", "Rates"),
]


def _curl(url):
    """FRED resets connections from most clients but serves plain curl."""
    return subprocess.run(["curl", "-sS", "--fail", "-m", "45", url], capture_output=True, text=True, check=True).stdout


def treasury():
    """Last two closes of the par curve: [{tenor, level, change bp}], and the two dates."""
    rows = []
    for y in sorted({date.today().year, (date.today() - timedelta(days=10)).year}):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
               f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
        rows += list(csv.DictReader(io.StringIO(_get(url))))
    rows.sort(key=lambda r: datetime.strptime(r["Date"], "%m/%d/%Y"))
    last, prev = rows[-1], rows[-2]
    out = []
    for col, name in (("3 Mo", "3m"), ("2 Yr", "2y"), ("5 Yr", "5y"), ("10 Yr", "10y"), ("30 Yr", "30y")):
        out.append({"tenor": name, "level": float(last[col]), "bp": round((float(last[col]) - float(prev[col])) * 100)})
    lv = {r["tenor"]: r for r in out}
    for a, b in (("2y", "10y"), ("10y", "30y")):
        slope = round((lv[b]["level"] - lv[a]["level"]) * 100)
        out.append({"tenor": f"{a[:-1]}s{b[:-1]}s (bp)", "level": slope, "bp": lv[b]["bp"] - lv[a]["bp"]})
    as_of = datetime.strptime(last["Date"], "%m/%d/%Y").date()
    return out, as_of, datetime.strptime(prev["Date"], "%m/%d/%Y").date()


def _yahoo(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=10d&interval=1d"
    res = json.loads(_get(url))["chart"]["result"][0]
    pts = [(t, c) for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]) if c is not None]
    (_, prev), (t, last) = pts[-2], pts[-1]
    return last, (last / prev - 1) * 100, datetime.fromtimestamp(t).date()


def cross_asset():
    rows, failed = [], []
    with cf.ThreadPoolExecutor(8) as ex:
        jobs = {name: ex.submit(_yahoo, sym) for name, sym in YAHOO.items()}
    for name, job in jobs.items():
        try:
            last, chg, as_of = job.result()
            rows.append({"market": name, "last": last, "chg": chg, "as_of": as_of})
        except Exception:
            failed.append(f"Yahoo {name}")
    return rows, failed


def _series(sid):
    text = _curl(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=2024-06-01")
    out = []
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        try:
            out.append((date.fromisoformat(row[0]), float(row[1])))
        except (ValueError, IndexError):
            continue
    return out


def _transform(s, how):
    """Changes go by calendar month, because some months were never published."""
    if how == "level":
        return s
    by = dict(s)
    out = []
    for d, v in s:
        back = 12 if how == "yoy" else 1
        m = d.month - back
        p = date(d.year + (m - 1) // 12, (m - 1) % 12 + 1, 1)
        if p in by:
            out.append((d, v - by[p] if how == "diff" else (v / by[p] - 1) * 100))
    return out


def prints():
    """Latest and prior value of each data series, with its observation date and an age flag."""
    rows, failed = [], []
    with cf.ThreadPoolExecutor(6) as ex:
        jobs = {sid: ex.submit(_series, sid) for sid in {f[0] for f in FRED}}
    series = {}
    for sid, job in jobs.items():
        try:
            series[sid] = job.result()
        except Exception:
            failed.append(f"FRED {sid}")
    for sid, label, how, topic in FRED:
        s = _transform(series.get(sid, []), how)
        if len(s) > 1:
            (_, prior), (d, latest) = s[-2], s[-1]
            limit = 75 if how != "level" or sid in ("MICH", "UMCSENT", "JTSJOL", "HOUST", "UNRATE") else 21
            rows.append({"topic": topic, "measure": label, "latest": latest, "prior": prior, "as_of": d,
                         "stale": (date.today() - d).days > limit})
    return rows, failed


def calendar(days=4):
    """US releases from today through the next few days, with consensus where the source has one.

    Source: the Forex Factory weekly calendar file. It gives forecast and previous, not the
    actual print, and only covers the current week.
    """
    cache = DATA / "calendar.json"  # the source limits repeat requests, so the last good copy is kept
    try:
        text = _get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
        json.loads(text)
        cache.write_text(text)
    except Exception:
        if not cache.exists():
            raise
        text = cache.read_text()
    raw = json.loads(text)
    start, end = date.today(), date.today() + timedelta(days=days)
    out = []
    for e in raw:
        when = datetime.fromisoformat(e["date"])
        if e.get("country") == "USD" and e.get("impact") in ("High", "Medium") and start <= when.date() <= end:
            out.append({"when": when, "event": e["title"], "impact": e["impact"],
                        "forecast": e.get("forecast") or "", "previous": e.get("previous") or ""})
    return sorted(out, key=lambda r: r["when"])


def gather():
    """Everything above. Each part fails on its own and is reported."""
    out, failed = {}, []
    for name, fn in (("treasury", treasury), ("calendar", calendar)):
        try:
            out[name] = fn()
        except Exception as e:
            failed.append(f"{name}: {type(e).__name__}")
    out["cross"], bad = cross_asset()
    failed += bad
    out["prints"], bad = prints()
    failed += bad
    return out, failed
