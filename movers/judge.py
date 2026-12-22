"""Jev reads each item and returns typed answers. Code keeps every threshold and ranking.

Jev (TypeSafe's decision model) does not write text. It answers the questions below with
choices, scores and probabilities, one request per item. Raw answers are saved, so the
thresholds in this file can change without asking Jev again.
"""
import concurrent.futures as cf
import os

import httpx
from typesafe_sdk import Choice, Noul, Score, SystemOneResponse

OPENROUTER_URL = "https://openrouter.ai/api/alpha/decisions"
OPENROUTER_MODEL = os.environ.get("OPENROUTER_JEV_MODEL", "~typesafe/jev-latest")

TOPICS = {
    "geopolitics_oil": "Wars, sanctions, shipping lanes, OPEC and other events that move oil and energy prices",
    "fed_policy": "Federal Reserve decisions, speeches, minutes, and market pricing of US rate hikes or cuts",
    "inflation": "US consumer or producer prices, US inflation expectations, wages as a price pressure, tariffs raising US prices",
    "jobs": "US payrolls, unemployment, jobless claims, job openings, hiring and layoffs",
    "consumer": "US retail sales, consumer spending, consumer sentiment, household credit and delinquencies",
    "growth": "US GDP, manufacturing and services surveys, industrial output, housing, business investment",
    "fiscal_supply": "US federal deficits and debt, budget fights and shutdowns, the debt limit, Treasury auctions "
                     "and issuance, foreign demand for Treasuries, US sovereign rating",
    "credit_risk": "Corporate credit spreads, defaults, bank stress, and broad risk-on or risk-off moves in stocks",
    "global_rates": "Economic data, inflation, central banks and government bond yields outside the United States, "
                    "and currency moves",
    "rates_market": "A description of the day's move in Treasury yields or bond prices itself",
    "other": "None of the above",
}
LABELS = {
    "geopolitics_oil": "Geopolitics and oil", "fed_policy": "Fed policy", "inflation": "Inflation", "jobs": "Jobs",
    "consumer": "The consumer", "growth": "Growth and activity", "fiscal_supply": "Fiscal and Treasury supply",
    "credit_risk": "Credit and risk appetite", "global_rates": "Global rates and FX",
    "rates_market": "Rates market wrap", "other": "Other",
}
DIRECTION = [
    "Clearly points to lower Treasury yields: weaker growth or jobs, falling inflation, a more dovish Fed, or a flight to safety",
    "Leans toward lower Treasury yields",
    "No clear direction for Treasury yields, or offsetting forces",
    "Leans toward higher Treasury yields",
    "Clearly points to higher Treasury yields: stronger growth or jobs, rising inflation, a more hawkish Fed, or heavier Treasury supply",
]
IMPORTANCE = [
    "Routine or minor: bond traders would ignore it",
    "Worth noting, but unlikely to move Treasury yields by itself",
    "Significant: likely to move Treasury yields a few basis points or shift expectations for the Fed",
    "Major: a surprise or regime-changing event that would drive the whole day in the bond market",
]
QUESTIONS = {
    "relevant": Noul(instructions="Could the news in `item` plausibly affect US Treasury yields, US credit spreads, "
                                  "or expectations for Federal Reserve policy?"),
    "topic": Choice(instructions="Which topic best describes the main subject of `item`, from the point of view "
                                 "of a US bond investor?", criteria=TOPICS),
    "direction": Score(instructions="Taken on its own, which way does the news in `item` push US Treasury yields?",
                       criteria=DIRECTION),
    "importance": Score(instructions="How important is the news in `item` for the US Treasury market?",
                        criteria=IMPORTANCE),
    "new_info": Noul(instructions="Does `item` report a new event, data release, decision or statement, rather than "
                                  "commentary, a recap, a forecast roundup or an explainer?"),
    "curve": Choice(
        instructions="If `item` moves Treasury yields, which part of the yield curve does it affect most?",
        criteria={"front_end": "Short maturities such as the 2-year, driven by the expected path of Fed policy",
                  "long_end": "Long maturities such as the 10-year and 30-year, driven by inflation risk, "
                              "term premium, deficits or supply",
                  "whole_curve": "Both about equally, or it is not clear"}),
    "shock": Noul(
        instructions="Does `item` report a surprise, an unscheduled action or a record-setting event that would force "
                     "bond investors to rethink the outlook for US interest rates right away? Examples: an unexpected "
                     "central bank move, a large miss or beat in a major US data release, a ceasefire or a new war, a "
                     "US sovereign rating cut, a failed Treasury auction, a government shutdown or a bank failure. "
                     "Expected outcomes, speeches, previews, commentary and ordinary daily market moves do not count."),
}

# Policy, in code. Starting points: recalibrate after a few weeks of digests.
RELEVANT_MIN = 0.5     # below this an item is logged but left out of the digest
TOP_MIN = 0.45         # mover score needed for the "top movers" table
READ_BAND = 0.25       # |read| above this is called bearish or bullish for duration

# Email alert bar. Calibrated 2026-11-18 on 22 test headlines and that day's 118 stories: it fired on
# surprise Fed moves, a ceasefire, a US downgrade, a record-weak auction, a shutdown, a bank failure and
# large data surprises, and on nothing from an ordinary busy day (highest shock that day: 0.74).
ALERT_SHOCK = 0.85       # Jev's probability that the story is a surprise or unscheduled event...
ALERT_IMPORTANCE = 2.0   # ...and importance of at least "significant"
ALERT_MAJOR = 2.7        # or importance this close to "major" on its own. That day's highest was 2.50,
                         # and Jev's answers move by up to about 0.1 between runs
ALERT_RELEVANT = 0.9
ALERT_NEW = 0.7


def alert_worthy(ans):
    """True when a story clears the email bar. Stories judged before the shock question existed never do."""
    if ans["relevant"] < ALERT_RELEVANT or ans["new_info"] < ALERT_NEW or ans["topic"] == "other":
        return False
    return (ans.get("shock", 0) >= ALERT_SHOCK and ans["importance"] >= ALERT_IMPORTANCE) or ans["importance"] >= ALERT_MAJOR


class OpenRouterJev:
    def __init__(self, api_key):
        self._http = httpx.Client(headers={"Authorization": f"Bearer {api_key}"}, timeout=90)

    def system_one(self, state, questions):
        body = {"model": OPENROUTER_MODEL, "state": state,
                "questions": {k: q.model_dump(mode="json", exclude_none=True) for k, q in questions.items()}}
        resp = self._http.post(OPENROUTER_URL, json=body)
        resp.raise_for_status()
        return SystemOneResponse.model_validate_json(resp.text)


def make_client():
    """TypeSafe directly if TYPESAFE_API_KEY is set, otherwise OpenRouter. None if neither key is set."""
    if os.environ.get("TYPESAFE_API_KEY"):
        from typesafe_sdk import TypeSafeClient
        return TypeSafeClient(model=os.environ.get("TYPESAFE_MODEL", "jev-latest"))
    if os.environ.get("OPENROUTER_API_KEY"):
        return OpenRouterJev(os.environ["OPENROUTER_API_KEY"])
    return None


def state_of(item):
    return {"item": {"headline": item["title"], "summary": item["summary"], "source": item["source"],
                     "published": item["published"].isoformat(timespec="minutes")}}


def answers_of(resp):
    a = resp.answers
    return {
        "relevant": round(a["relevant"].noul, 3),
        "topic": a["topic"].choice, "topic_conf": round(a["topic"].confidence, 3),
        "direction": round(a["direction"].score, 3), "direction_conf": round(a["direction"].confidence, 3),
        "importance": round(a["importance"].score, 3), "importance_conf": round(a["importance"].confidence, 3),
        "new_info": round(a["new_info"].noul, 3),
        "shock": round(a["shock"].noul, 3),
        "importance_p": [round(a["importance"].probabilities.get(k, 0), 3) for k in range(len(IMPORTANCE))],
        "curve": a["curve"].choice, "curve_conf": round(a["curve"].confidence, 3),
    }


def derive(ans):
    """Numbers the digest ranks on, computed from Jev's raw answers.

    read: -1 (yields lower, bullish for duration) to +1 (yields higher, bearish for duration).
    mover: 0 to 1. Relevance times importance, discounted when the item is commentary.
    """
    read = (ans["direction"] - 2) / 2
    mover = ans["relevant"] * (ans["importance"] / 3) * (0.5 + 0.5 * ans["new_info"])
    return {"read": round(read, 3), "mover": round(mover, 3)}


def label(read):
    if read >= READ_BAND:
        return "bearish"
    if read <= -READ_BAND:
        return "bullish"
    return "neutral"


def judge(items, client, workers=6):
    """Returns (judged, unjudged, input tokens). An item Jev fails on stays unjudged and is retried next run."""
    judged, unjudged, tokens = [], [], 0

    def one(it):
        return client.system_one(state_of(it), QUESTIONS)

    with cf.ThreadPoolExecutor(workers) as ex:
        jobs = [(it, ex.submit(one, it)) for it in items]
    errors = {}
    for it, job in jobs:
        try:
            resp = job.result()
            ans = answers_of(resp)
            tokens += getattr(resp.usage, "input_tokens", 0) or 0
            judged.append({**it, "jev": ans, **derive(ans)})
        except Exception as e:
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
            unjudged.append(it)
    return judged, unjudged, tokens, errors
