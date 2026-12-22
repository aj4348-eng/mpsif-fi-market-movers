from datetime import datetime, timedelta, timezone

from movers import digest, judge, sources

NOW = datetime.now(timezone.utc)
RSS = """<rss><channel>
<item><title>Fed's Waller backs half-point hike - Reuters</title><link>http://a/1</link>
<pubDate>{d}</pubDate><description>Waller said more is needed.</description><source>Reuters</source></item>
<item><title>Team wins the cup</title><link>http://a/2</link><pubDate>{d}</pubDate><description>Sport.</description></item>
</channel></rss>""".format(d=NOW.strftime("%a, %d %b %Y %H:%M:%S +0000"))


def item(title, topic="fed_policy", direction=4.0, importance=2.0, relevant=0.9, new=0.9):
    ans = {"relevant": relevant, "topic": topic, "topic_conf": 0.9, "direction": direction, "direction_conf": 0.9,
           "importance": importance, "importance_conf": 0.9, "new_info": new, "curve": "front_end", "curve_conf": 0.9}
    return {"title": title, "url": "http://x", "source": "Test", "published": NOW, "also": [], "jev": ans,
            **judge.derive(ans)}


def test_parse_strips_publisher_and_filters():
    items = sources.parse("Google News: Fed", RSS, True)
    assert items[0]["title"] == "Fed's Waller backs half-point hike" and items[0]["source"] == "Reuters"
    general = sources.parse("BBC business", RSS, False)
    assert sources.relevant(general[0]) and not sources.relevant(general[1])


def test_key_ignores_publisher_suffix_and_case():
    assert sources.key("Oil Falls 2% - Reuters") == sources.key("oil falls 2%")


def test_same_story():
    a = sources.tokens("Fed's Waller says central bank may need to shock people with half-point rate hike")
    b = sources.tokens("Two-year yield climbs as Waller warns Fed may need to shock people with half-point rate hike")
    c = sources.tokens("Oil prices fall as US crude inventories rise")
    assert sources.same_story(a, b) and not sources.same_story(a, c)


def test_derive_and_label():
    hawk = judge.derive({"direction": 4, "importance": 3, "relevant": 1, "new_info": 1})
    assert hawk == {"read": 1.0, "mover": 1.0} and judge.label(hawk["read"]) == "bearish"
    dove = judge.derive({"direction": 0, "importance": 3, "relevant": 1, "new_info": 0})
    assert dove["read"] == -1.0 and dove["mover"] == 0.5 and judge.label(-1.0) == "bullish"
    assert judge.label(0.1) == "neutral"


def test_topic_read_is_weighted_by_mover():
    big, small = item("a", direction=4, importance=3), item("b", direction=0, importance=1)
    assert digest.topic_read([big, small]) > 0
    assert digest.topic_read([]) is None


def test_digest_builds_without_market_data_and_hides_irrelevant():
    judged = [item("Waller backs a bigger hike"), item("Celebrity news", relevant=0.1),
              item("Oil jumps on Hormuz attack", topic="geopolitics_oil", direction=3)]
    text = digest.build(NOW.date(), NOW - timedelta(hours=24), judged, [], {}, ["Feeds that failed: X."])
    assert "Waller backs a bigger hike" in text and "Celebrity news" not in text
    assert "| Fed policy | 1 | bearish (+1.00)" in text and "> Feeds that failed: X." in text
    assert "—" not in text


def test_unjudged_items_are_listed():
    raw = {"title": "Some headline", "url": "http://x", "source": "Test"}
    text = digest.build(NOW.date(), NOW, [], [raw], {}, [])
    assert "## Not judged" in text and "Some headline" in text


# ---- alerts ----
import json as _json
from zoneinfo import ZoneInfo

from movers import alerts

NY = ZoneInfo("America/New_York")
NOON = datetime(2026, 11, 18, 12, 0, tzinfo=NY)


def story(title="Fed raises rates by half a point in surprise move", topic="fed_policy", shock=0.95, importance=2.8,
          source="Reuters", feed="Google News: Fed", minutes_old=20, new=0.95, relevant=0.98):
    it = item(title, topic=topic, importance=importance, new=new, relevant=relevant)
    it["jev"]["shock"] = shock
    it.update(source=source, feed=feed, published=NOON - timedelta(minutes=minutes_old), summary="")
    return it


def test_alert_bar():
    assert judge.alert_worthy(story()["jev"])
    assert judge.alert_worthy(story(shock=0.9, importance=2.1)["jev"])
    assert judge.alert_worthy(story(shock=0.2, importance=2.8)["jev"])
    assert not judge.alert_worthy(story(shock=0.63, importance=2.5)["jev"])
    assert not judge.alert_worthy(story(shock=0.74, importance=2.41)["jev"])      # the biggest story of Nov 18
    assert not judge.alert_worthy(story(shock=0.07, importance=2.09)["jev"])      # a hawkish Fed speech
    assert not judge.alert_worthy(story(new=0.3)["jev"])                          # commentary
    old = story()["jev"]
    del old["shock"]
    old["importance"] = 2.4
    assert not judge.alert_worthy(old)                                             # judged before the question existed


def test_decide_source_freshness_and_morning_digest():
    assert alerts.decide(story(), NOON, []) == (True, "alert")
    assert alerts.decide(story(source="FinanceBuzz"), NOON, [])[1] == "source not on the alert list"
    assert alerts.decide(story(source="BEA", feed="BEA"), NOON, [])[0]
    assert alerts.decide(story(minutes_old=600), NOON, [])[1] == "not fresh"
    dawn = story()
    dawn["published"] = NOON.replace(hour=6, minute=20)
    assert alerts.decide(dawn, NOON.replace(hour=7, minute=20), [])[1] == "published before this morning's Fixed Income Digest"
    assert alerts.decide(dawn, NOON.replace(hour=6, minute=40), [])[0]   # before the 7 AM email has gone out
    fomc = story(title="Federal Reserve issues FOMC statement", source="Fed press", feed="Fed press")
    assert alerts.decide(fomc, NOON, [])[1].startswith("FOMC statement")


def test_decide_cooldown_same_story_and_cap():
    sent = {"at": NOON - timedelta(hours=2), "topic": "fed_policy", "title": "Fed lifts rates half a point in surprise"}
    assert alerts.decide(story(), NOON, [sent])[1] == "topic cooldown"
    other_topic = story(title="Iran and US sign ceasefire, Hormuz to reopen", topic="geopolitics_oil")
    assert alerts.decide(other_topic, NOON, [sent])[0]
    yesterday = {"at": NOON - timedelta(hours=20), "topic": "fed_policy", "title": "Fed raises rates half a point in surprise move"}
    assert alerts.decide(story(), NOON, [yesterday])[1] == "same story already alerted"
    three = [{"at": NOON - timedelta(hours=h), "topic": t, "title": f"unrelated headline number {h}"}
             for h, t in ((1, "jobs"), (2, "inflation"), (3, "growth"))]
    assert alerts.decide(other_topic, NOON, three)[1] == "daily cap reached"


def test_run_records_before_sending_and_never_retries(tmp_path):
    log, secret = tmp_path / "alerts.jsonl", tmp_path / "mail_secret.toml"
    secret.write_text('url = "https://example.invalid/exec"\ntoken = "t"\n')
    calls = []

    def timeout(url, payload):
        calls.append(payload)
        raise TimeoutError

    out = alerts.run([story()], NOON, log, secret, timeout)
    assert out[0].startswith("failed, not retried") and len(calls) == 1
    assert "to" not in calls[0] and set(calls[0]) == {"subject", "body", "token"}   # the request cannot name a recipient
    assert len(log.read_text().splitlines()) == 1
    assert alerts.run([story()], NOON + timedelta(minutes=30), log, secret, timeout) == [] and len(calls) == 1


def test_run_sends_one_per_topic_and_uses_outbox_without_secret(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "OUTBOX", tmp_path / "outbox")
    log = tmp_path / "alerts.jsonl"
    two = [story(), story(title="Fed's surprise half-point hike stuns markets", importance=2.9)]
    out = alerts.run(two, NOON, log, tmp_path / "missing.toml")
    assert len(out) == 1 and out[0].startswith("outbox")
    text = next((tmp_path / "outbox").iterdir()).read_text()
    assert text.startswith("Subject: [FI alert] Fed policy:") and "—" not in text
    assert _json.loads(log.read_text().splitlines()[0])["topic"] == "fed_policy"


def test_trusted_matches_whole_names_and_folded_outlets():
    for name in ("Reuters", "CNBC", "CNBC bonds", "WSJ world", "The Wall Street Journal", "Bloomberg.com",
                 "Bloomberg Government News", "Barron's", "The New York Times", "Financial Times", "MarketWatch"):
        assert alerts.trusted({"source": name, "feed": "Google News: Fed"}), name
    for name in ("CNBC TV18", "FinanceBuzz", "Reuters Fan Blog", "OilPrice", "Al Jazeera"):
        assert not alerts.trusted({"source": name, "feed": name}), name
    folded = story(source="OilPrice", feed="OilPrice")
    assert alerts.decide(folded, NOON, [])[1] == "source not on the alert list"
    folded["also"] = ["Reuters"]
    assert alerts.decide(folded, NOON, [])[0]


def test_digest_starts_where_the_last_one_was_written():
    from datetime import date
    from movers import __main__ as cli
    near = timedelta(seconds=5)
    day_ago = NOW - timedelta(hours=24)
    late = (NOW - timedelta(hours=20)).isoformat()   # yesterday's run was late, today's is early
    assert cli.digest_start({"digest_at": late}, new=True) == datetime.fromisoformat(late)
    old = (NOW - timedelta(days=3)).isoformat()      # a long gap is capped at 24 hours
    assert abs(cli.digest_start({"digest_at": old}, new=True) - day_ago) < near
    assert abs(cli.digest_start({}, new=True) - day_ago) < near
    today = {"digest_date": f"{date.today()}", "digest_from": late, "digest_at": NOW.isoformat()}
    assert cli.digest_start(today, new=False) == datetime.fromisoformat(late)   # a rewrite keeps its start
    assert abs(cli.digest_start({**today, "digest_date": "2020-01-01"}, new=False) - day_ago) < near


def test_saved_events_keeps_stories_judged_from_the_cutoff(tmp_path, monkeypatch):
    import json
    from movers import __main__ as cli
    rows = []
    for key, hours in (("old", 30), ("yesterday", 21), ("today", 0)):
        it = item(key)
        rows.append({"key": key, "title": key, "judged": (NOW - timedelta(hours=hours)).isoformat(),
                     "published": NOW.isoformat(), "jev": it["jev"]})
    log = tmp_path / "events.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setattr(cli, "EVENTS", log)
    assert {r["key"] for r in cli.saved_events()} == {"old", "yesterday", "today"}
    # The last digest was written 20 hours ago, so yesterday's batch is not repeated.
    assert {r["key"] for r in cli.saved_events(NOW - timedelta(hours=20))} == {"today"}
    assert {r["key"] for r in cli.saved_events(NOW - timedelta(hours=24))} == {"yesterday", "today"}
    # A story stamped in the same second as the last digest was in that digest, so it is left out.
    assert {r["key"] for r in cli.saved_events(NOW - timedelta(hours=21))} == {"today"}


def test_daily_token_budget_keeps_trusted_sources_first():
    from datetime import date
    from movers import __main__ as cli
    state = {"tokens": {f"{date.today()}": cli.DAILY_TOKENS - 2 * cli.PER_STORY}}
    items = [{"source": "OilPrice", "feed": "OilPrice"}, {"source": "Reuters", "feed": "Google News: Fed"},
             {"source": "Al Jazeera", "feed": "Al Jazeera"}, {"source": "BEA", "feed": "BEA"}]
    notes = []
    kept = cli.within_budget(items, state, notes)
    assert [i["source"] for i in kept] == ["Reuters", "BEA"] and "2 stories were not judged" in notes[0]
    assert cli.within_budget(items, {"tokens": {"2020-01-01": 10**9}}, []) == items   # a new day starts a new budget
