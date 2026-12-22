"""FI Market Movers: a daily digest of news and events that move US fixed income."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DIGESTS = ROOT / "digests"
EVENTS = DATA / "events.jsonl"   # every judged item, with Jev's raw answers
STATE = DATA / "state.json"      # seen items and the time of the last run
