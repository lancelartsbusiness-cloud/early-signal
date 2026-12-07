"""The bot's memory (state.json): what it has already seen, sent, and learned.

GitHub runs the bot fresh every 30 minutes, so everything it needs to
remember between runs lives in state.json, which is saved back to the repo.
"""
import json
import time
from pathlib import Path

STATE_PATH = Path(__file__).resolve().parent / "state.json"

SHORT_MEMORY_HOURS = 48      # normal news items
LONG_MEMORY_DAYS = 30        # trending repos/models (they stay on lists for weeks)

DEFAULT_STATE = {
    "initialized": False,
    "chat_id": None,
    "tg_offset": 0,
    "seen": {},                 # item id -> unix time first seen
    "alerts": [],               # [{aid, header, url, ts}]
    "feedback": [],             # [{header, vote, ts}]
    "watch_added": [],
    "watch_removed": [],
    "alerts_today": {"date": None, "count": 0},   # alerts sent today
    "events_date": None,
    "unlocks_sent": [],
    "problems": {},             # problem key -> unix time last reported
    "feed_status": {},          # feed name -> "ok" or error text
    "last_run": None,
}


def load():
    state = json.loads(json.dumps(DEFAULT_STATE))  # deep copy
    if STATE_PATH.exists():
        try:
            saved = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            state.update(saved)
            state.pop("daily", None)        # old names of the alert counter
            state.pop("day_count", None)
        except (ValueError, OSError) as exc:
            print(f"[state] could not read state.json ({exc}); starting fresh")
    return state


def save(state):
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )


def prune(state, now=None):
    now = now or time.time()
    short_cut = now - SHORT_MEMORY_HOURS * 3600
    long_cut = now - LONG_MEMORY_DAYS * 86400
    state["seen"] = {
        k: ts for k, ts in state["seen"].items()
        if ts >= (long_cut if k.startswith(("hf:", "gh:")) else short_cut)
    }
    state["alerts"] = [a for a in state["alerts"] if a["ts"] >= now - 3 * 86400][-30:]
    state["feedback"] = state["feedback"][-40:]
    state["unlocks_sent"] = state["unlocks_sent"][-60:]
