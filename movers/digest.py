"""Builds the daily digest in markdown from Jev's answers and the market data.

Jev returns judgments, not prose, so the digest is tables and tagged headlines. Every
read is a model judgment of the headline and summary only. Open the link before relying on it.
"""
from datetime import datetime

from . import judge
from .sources import same_story, tokens

ORDER = ["geopolitics_oil", "fed_policy", "inflation", "jobs", "consumer", "growth", "fiscal_supply",
         "credit_risk", "global_rates", "rates_market", "other"]
IMPORTANCE = ["minor", "notable", "significant", "major"]


def esc(text):
    return text.replace("|", "/").replace("[", "(").replace("]", ")")


def read_text(it):
    lab = judge.label(it["read"])
    return f"{lab} ({it['read']:+.2f})" if lab != "neutral" else "neutral"


def importance_text(it):
    return IMPORTANCE[min(3, round(it["jev"]["importance"]))]


def topic_read(items):
    """Importance-weighted average read for a topic. None when nothing carries weight."""
    w = sum(i["mover"] for i in items)
    return sum(i["read"] * i["mover"] for i in items) / w if w else None


def _num(v):
    return f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"


def build(today, since, judged, unjudged, mkt, notes):
    shown = [i for i in judged if i["jev"]["relevant"] >= judge.RELEVANT_MIN and i["jev"]["topic"] != "other"]
    shown.sort(key=lambda i: i["mover"], reverse=True)
    top = []  # one row per story: a looser match than the fetch step, within the same topic
    for i in shown:
        if i["mover"] < judge.TOP_MIN or len(top) == 10:
            break
        if not any(t["jev"]["topic"] == i["jev"]["topic"] and same_story(tokens(i["title"]), tokens(t["title"]), 0.3, 2)
                   for t in top):
            top.append(i)
    L = [f"# FI Market Movers, {today:%A, %B %-d, %Y}", "",
         f"News from {since.astimezone():%b %-d, %-I:%M %p} to {datetime.now():%b %-d, %-I:%M %p}. "
         f"{len(judged)} items judged by Jev, {len(shown)} relevant to rates, {len(top)} top movers.", "",
         "Reads are for duration: **bearish** means the news points to higher yields, **bullish** to lower yields. "
         "They are Jev's judgment of the headline and summary, from -1 to +1. Open the link before relying on one.", ""]
    for n in notes:
        L.append(f"> {n}")
    if notes:
        L.append("")

    L += ["## Board", "", "| Topic | Items | Net read for duration | Biggest item |", "|---|---|---|---|"]
    by = {t: [i for i in shown if i["jev"]["topic"] == t] for t in ORDER}
    for t in ORDER[:-1]:
        items = by[t]
        if not items:
            L.append(f"| {judge.LABELS[t]} | 0 | no news | |")
            continue
        net = topic_read(items)
        net_text = "neutral" if net is None or judge.label(net) == "neutral" else f"{judge.label(net)} ({net:+.2f})"
        L.append(f"| {judge.LABELS[t]} | {len(items)} | {net_text} | [{esc(items[0]['title'])}]({items[0]['url']}) |")
    L.append("")

    L += ["## Top movers", ""]
    if top:
        L += ["| Score | Topic | Headline | Source | Read | Importance | Curve |", "|---|---|---|---|---|---|---|"]
        for i in top:
            L.append(f"| {i['mover']:.2f} | {judge.LABELS[i['jev']['topic']]} | [{esc(i['title'])}]({i['url']}) | "
                     f"{esc(i['source'])} | {read_text(i)} | {importance_text(i)} | {i['jev']['curve'].replace('_', ' ')} |")
    else:
        L.append("Nothing cleared the top-mover threshold." if judged else "No items were judged.")
    L.append("")

    L += ["## Rates and markets", ""]
    if "treasury" in mkt:
        rows, as_of, prev = mkt["treasury"]
        L += [f"Treasury par curve, close of {as_of:%b %-d} against {prev:%b %-d}. These are daily closes: "
              "the move sits beside the news and is not attributed to any headline.", "",
              "| " + " | ".join(r["tenor"] for r in rows) + " |", "|" + "---|" * len(rows),
              "| " + " | ".join(f"{r['level']:.2f} ({r['bp']:+d}bp)" if "s" not in r["tenor"][:-1] or r["tenor"].endswith("y")
                                else f"{r['level']:.0f} ({r['bp']:+d})" for r in rows) + " |", ""]
    if mkt.get("cross"):
        L += ["| Market | Last | 1d change | As of |", "|---|---|---|---|"]
        L += [f"| {r['market']} | {_num(r['last'])} | {r['chg']:+.1f}% | {r['as_of']:%b %-d} |" for r in mkt["cross"]]
        L.append("")

    L += ["## By topic", ""]
    for t in ORDER[:-1]:
        items = by[t]
        if not items:
            continue
        net = topic_read(items)
        L += [f"### {judge.LABELS[t]}", "",
              f"Net read: {'neutral' if net is None else f'{judge.label(net)} ({net:+.2f})'} across {len(items)} items.", ""]
        for i in items[:10]:
            kind = "new" if i["jev"]["new_info"] >= 0.6 else "commentary" if i["jev"]["new_info"] <= 0.4 else "mixed"
            also = f" (+{len(i['also'])} more outlets)" if i.get("also") else ""
            L.append(f"- [{esc(i['title'])}]({i['url']}) · {esc(i['source'])}{also} · "
                     f"{i['published'].astimezone():%b %-d %-I:%M %p} · **{read_text(i)}**, {importance_text(i)}, {kind}")
        if len(items) > 10:
            L.append(f"- and {len(items) - 10} more in `data/events.jsonl`")
        L.append("")

    if mkt.get("calendar"):
        L += ["## Calendar, next few days", "",
              "US releases rated medium or high impact. Consensus is the calendar's forecast figure.", "",
              "| When (ET) | Event | Impact | Consensus | Previous |", "|---|---|---|---|---|"]
        L += [f"| {e['when']:%a %b %-d, %-I:%M %p} | {esc(e['event'])} | {e['impact']} | {e['forecast'] or 'n/a'} | "
              f"{e['previous'] or 'n/a'} |" for e in mkt["calendar"]]
        L.append("")

    if mkt.get("prints"):
        L += ["## Latest data prints", "",
              "From FRED. The date is the period the figure covers, not the release date. Old figures are flagged.", "",
              "| Topic | Measure | Latest | Prior | Period | |", "|---|---|---|---|---|---|"]
        L += [f"| {p['topic']} | {p['measure']} | {_num(p['latest'])} | {_num(p['prior'])} | {p['as_of']:%b %-d, %Y} | "
              f"{'OLD' if p['stale'] else ''} |" for p in mkt["prints"]]
        L.append("")

    if unjudged:
        L += ["## Not judged", "", "Jev was not available for these, so they carry no read. The next run retries them.", ""]
        L += [f"- [{esc(i['title'])}]({i['url']}) · {esc(i['source'])}" for i in unjudged[:40]]
        L.append("")
    return "\n".join(L) + "\n"
