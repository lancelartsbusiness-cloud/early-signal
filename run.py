"""Early Signal: one run of the bot. GitHub starts this every 30 minutes.

Order of a run:
  1. read your Telegram commands and 👍/👎 taps
  2. read all news sources
  3. Claude rates the new headlines, double-checks the big ones
  4. send alerts (max 3 a day; historic news up to 10)
  5. once a day in the morning: the "Today" events alert
  6. report problems if something is broken
"""
import json
import os
import sys
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

import brain
import sources
import store
from tg import Telegram, TelegramError, esc, format_alerts

BASE = Path(__file__).resolve().parent
HELP = (
    "👋 <b>Early Signal</b>\n"
    "I message you only when something big happens: AI, crypto, your stocks, "
    "quantum, or historic news. Max 3 a day, at least 3 hours apart. "
    "Truly historic news can come anytime (up to 10 a day).\n\n"
    "<b>Commands</b>\n"
    "/watch NAME: start watching a stock, coin or topic (e.g. /watch AMD)\n"
    "/unwatch NAME: stop watching it\n"
    "/status: is the bot working, today's alert count, what I'm watching\n\n"
    "Tap 👍 or 👎 under alerts so I learn what you like.\n"
    "<i>I wake up every 30 minutes, so replies can take up to half an hour.</i>"
)


def log(msg):
    print(f"[{datetime.now(timezone.utc):%H:%M:%S} UTC] {msg}", flush=True)


def load_config():
    return json.loads((BASE / "config.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ problems

def report_problem(tg, state, chat_id, key, text, every_hours=12):
    """Sends a ⚠️ message, but the same problem at most once every few hours."""
    now = time.time()
    if now - state["problems"].get(key, 0) < every_hours * 3600:
        return
    state["problems"][key] = now
    log(f"PROBLEM {key}: {text}")
    if tg and chat_id:
        try:
            tg.send(chat_id, f"⚠️ <b>Early Signal problem</b>\n{esc(text)}")
        except TelegramError as exc:
            log(f"could not send problem message: {exc}")


def clear_problem(state, key):
    state["problems"].pop(key, None)


# ------------------------------------------------------------------ commands & buttons

def watch_list(cfg, state):
    removed = {w.lower() for w in state["watch_removed"]}
    base = cfg["watchlist"]["stocks"] + cfg["watchlist"]["crypto"]
    names = [b for b in base if b.split()[0].lower() not in removed]
    return names + state["watch_added"]


def status_text(cfg, state, now_local):
    failing = [n for n, s in state["feed_status"].items() if s != "ok"]
    total = len(state["feed_status"])
    last = state.get("last_run")
    last_txt = datetime.fromtimestamp(last, ZoneInfo(cfg["timezone"])).strftime("%H:%M") if last else "never"
    day = state["alerts_today"]
    today_count = day["count"] if day.get("date") == now_local.strftime("%Y-%m-%d") else 0
    lines = [
        "📡 <b>Early Signal status</b>",
        f"Last check: {last_txt} (Baku)",
        f"Alerts today: {today_count}/{cfg['max_alerts_per_day']}",
        f"Sources working: {total - len(failing)}/{total}",
    ]
    if failing:
        lines.append("Not working right now: " + esc(", ".join(failing[:8])))
    lines.append("\n👀 <b>Watching</b>\n" + esc(", ".join(watch_list(cfg, state))))
    if state["problems"]:
        lines.append("\n⚠️ Open problems: " + esc(", ".join(state["problems"].keys())))
    return "\n".join(lines)


def default_key(cfg, name):
    """'Nvidia', 'nvda' or 'NVDA (Nvidia)' -> 'nvda' if it's on the built-in watchlist, else None."""
    name = name.lower().strip()
    for entry in cfg["watchlist"]["stocks"] + cfg["watchlist"]["crypto"]:
        low = entry.lower()
        first = low.split()[0]
        inside = low[low.find("(") + 1: low.find(")")].split(" - ")[0].strip() if "(" in low else ""
        plain = low.split("(")[0].strip()
        if name in (first, plain, inside):
            return first
    return None


def handle_command(tg, cfg, state, chat_id, text, now_local):
    if not text.startswith("/"):
        return
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    arg = arg.strip()[:40]

    if cmd in ("/watch", "/unwatch") and not arg:
        tg.send(chat_id, f"Write a name after it, e.g. <code>{cmd} AMD</code>")
    elif cmd == "/watch":
        dkey = default_key(cfg, arg)
        if dkey:
            if dkey in state["watch_removed"]:
                state["watch_removed"].remove(dkey)     # a default you had removed: bring it back
        elif arg.lower() not in [w.lower() for w in state["watch_added"]]:
            state["watch_added"].append(arg)
        tg.send(chat_id, f"👀 Now watching <b>{esc(arg)}</b>.")
    elif cmd == "/unwatch":
        before = len(state["watch_added"])
        state["watch_added"] = [w for w in state["watch_added"] if w.lower() != arg.lower()]
        dkey = default_key(cfg, arg)
        if len(state["watch_added"]) == before and dkey and dkey not in state["watch_removed"]:
            state["watch_removed"].append(dkey)
        tg.send(chat_id, f"🙈 Stopped watching <b>{esc(arg)}</b>.")
    elif cmd == "/status":
        tg.send(chat_id, status_text(cfg, state, now_local))
    else:                                               # /start, /help, anything else
        tg.send(chat_id, HELP)


def handle_updates(tg, cfg, state, chat_id, now_local):
    try:
        updates = tg.call("getUpdates", offset=state["tg_offset"], timeout=0,
                          allowed_updates=["message", "callback_query"])
    except TelegramError as exc:
        log(f"getUpdates failed: {exc}")
        return chat_id

    for upd in updates:
        state["tg_offset"] = upd["update_id"] + 1

        if "message" in upd:
            msg = upd["message"]
            cid = msg["chat"]["id"]
            text = (msg.get("text") or "").strip()
            if not chat_id and text.startswith("/start") and msg["chat"].get("type") == "private":
                chat_id = cid                       # first /start locks the bot to you
                state["chat_id"] = cid
                log(f"locked to chat {cid}")
            if cid != chat_id:
                continue                            # ignore strangers
            try:
                handle_command(tg, cfg, state, chat_id, text, now_local)
            except TelegramError as exc:
                log(f"could not reply to command: {exc}")

        elif "callback_query" in upd:
            cq = upd["callback_query"]
            cid = cq.get("message", {}).get("chat", {}).get("id")
            if cid != chat_id:
                continue
            parts = (cq.get("data") or "").split("|")
            try:
                tg.call("answerCallbackQuery", callback_query_id=cq["id"],
                        text="Noted, thanks!" if parts[0] == "fb" else "")
            except TelegramError:
                pass                                # too old to answer, that's fine
            if len(parts) != 3 or parts[0] != "fb":
                continue
            _, aid, vote = parts
            alert = next((a for a in state["alerts"] if a["aid"] == aid), None)
            header = alert["header"] if alert else "(older alert)"
            state["feedback"] = [f for f in state["feedback"] if f.get("aid") != aid]
            state["feedback"].append({"aid": aid, "header": header, "vote": vote, "ts": time.time()})
            # replace that alert's buttons with a "saved" mark
            msg = cq["message"]
            rows = msg.get("reply_markup", {}).get("inline_keyboard", [])
            new_rows = []
            for row in rows:
                if any(aid in (b.get("callback_data") or "") for b in row):
                    label = row[0]["text"].replace("👍", "").strip()
                    mark = "👍" if vote == "up" else "👎"
                    new_rows.append([{"text": f"✓ {mark} saved {label}".strip(), "callback_data": "noop"}])
                else:
                    new_rows.append(row)
            try:
                tg.call("editMessageReplyMarkup", chat_id=cid, message_id=msg["message_id"],
                        reply_markup={"inline_keyboard": new_rows})
            except TelegramError:
                pass
    return chat_id


# ------------------------------------------------------------------ news alerts

def similar(a, b):
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def alert_budget(cfg, state, now, night):
    """How many alerts this run may send: (normal, historic).
    Normal news: max 3 a day, 1 per run, 3 hours apart, never at night.
    Historic news (score 10): any time, skips the gap, up to 10 a day."""
    count = state["alerts_today"]["count"]
    last = max((a["ts"] for a in state["alerts"]), default=0)
    gap_ok = now - last >= cfg.get("min_hours_between_alerts", 3) * 3600
    normal = 0
    if not night and gap_ok and count < cfg["max_alerts_per_day"]:
        normal = min(cfg.get("max_alerts_per_run", 1), cfg["max_alerts_per_day"] - count)
    historic = max(0, min(cfg.get("max_historic_per_run", 2),
                          cfg.get("max_alerts_per_day_historic", 10) - count))
    return normal, historic


def pick_alerts(cfg, rated, items_by_id, normal_slots, historic_slots):
    """Returns candidates [(item, rated, kind)], best first, with a few spares in case checks drop some."""
    priority_ids = {k.lower() for k in cfg["priority_companies"]}
    historic_score = cfg.get("historic_score", 10)
    chosen, n_normal, n_hist = [], 0, 0
    for r in sorted(rated, key=lambda x: x.get("score", 0), reverse=True):
        item = items_by_id.get(r["id"])
        if not item:
            continue
        if any(similar(r.get("header", ""), c[1].get("header", "")) > 0.6 for c in chosen):
            continue                                 # same story twice
        score = r.get("score", 0)
        ticker = (r.get("ticker") or "").lower()
        is_priority = item.get("priority") or ticker in priority_ids
        need = cfg["thresholds"]["priority_alert"] if is_priority else cfg["thresholds"]["alert"]
        if score >= historic_score and historic_slots > 0 and n_hist < historic_slots + 2:
            chosen.append((item, r, "historic"))
            n_hist += 1
        elif score >= need and normal_slots > 0 and n_normal < normal_slots + 2:
            chosen.append((item, r, "normal"))
            n_normal += 1
    return chosen


def build_alerts(api_key, cfg, chosen, normal_slots, historic_slots, now_local):
    final, n_normal = [], 0
    total_cap = max(normal_slots, historic_slots)
    for item, rated, kind in chosen:
        if len(final) >= total_cap:
            break
        if kind == "normal" and n_normal >= normal_slots:
            continue
        if kind == "historic" and len(final) >= historic_slots:
            continue
        alert = {
            "header": rated.get("header") or item["title"],
            "why": rated.get("why", ""),
            "summary": item["snippet"] if item["snippet"] and item["snippet"] != item["title"] else "",
            "url": item["link"],
            "source": item["source"],
            "rumor": bool(rated.get("rumor")),
            "ticker": rated.get("ticker", ""),
            "kind": kind,
        }
        try:
            check = brain.verify_item(api_key, cfg, item, rated, now_local)
            if check.get("keep") is False:
                log(f"dropped after check: {alert['header']}")
                continue
            for key in ("header", "why", "summary", "source"):
                if check.get(key):
                    alert[key] = check[key]
            if str(check.get("url") or "").startswith(("https://", "http://")):
                alert["url"] = check["url"]
            alert["rumor"] = bool(check.get("rumor", alert["rumor"]))
        except brain.ClaudeError:
            raise
        except Exception as exc:                     # check failed: still send, unchecked
            log(f"check failed ({exc}); sending unchecked")
        alert["aid"] = sources.make_id(item["id"])[:8]
        if kind == "normal":
            n_normal += 1
        final.append(alert)
    return final


# ------------------------------------------------------------------ morning events

def send_events(tg, api_key, cfg, state, chat_id, now_local):
    data = brain.todays_events(api_key, cfg, state, now_local)
    lines = []
    for ev in data["events"][:8]:
        time_txt = f" · {esc(ev.get('time'))}" if ev.get("time") else ""
        lines.append(f"{esc(ev.get('emoji', '📌'))} <b>{esc(ev.get('title'))}</b>{time_txt}")
        if ev.get("note"):
            lines.append(f"<i>{esc(ev['note'])}</i>")
        lines.append("")
    for un in data["unlocks"][:4]:
        key = str(un.get("key") or un.get("title"))
        if key in state["unlocks_sent"]:
            continue
        state["unlocks_sent"].append(key)
        date_txt = f" · {esc(un.get('date'))}" if un.get("date") else ""
        lines.append(f"🔓 <b>{esc(un.get('title'))}</b>{date_txt}")
        if un.get("note"):
            lines.append(f"<i>{esc(un['note'])}</i>")
        lines.append("")
    if lines:
        tg.send(chat_id, f"📅 <b>Today · {now_local:%a, %b %d}</b>\n\n" + "\n".join(lines).strip())
        log(f"sent today's events ({len(lines)} lines)")
    else:
        log("no events today")


# ------------------------------------------------------------------ main

def main():
    cfg = load_config()
    state = store.load()
    tz = ZoneInfo(cfg["timezone"])
    now = time.time()
    now_local = datetime.now(tz)
    today = now_local.strftime("%Y-%m-%d")

    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not token:
        log("TELEGRAM_TOKEN secret is missing. See SETUP.md, step 4.")
        sys.exit(1)
    tg = Telegram(token)
    env_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    chat_id = int(env_chat) if env_chat.lstrip("-").isdigit() else state.get("chat_id")

    try:
        # 1. commands and buttons
        chat_id = handle_updates(tg, cfg, state, chat_id, now_local)
        if not chat_id:
            log("Not connected yet: open your bot in Telegram and send /start, then run again.")
            return

        if state["alerts_today"]["date"] != today:
            state["alerts_today"] = {"date": today, "count": 0}

        # 2. news sources
        items, status = sources.fetch_all(cfg, state)
        state["feed_status"] = status
        failing = [n for n, s in status.items() if s != "ok"]
        log(f"read {len(items)} items, {len(failing)}/{len(status)} sources failing")
        if len(failing) > len(status) / 2:
            report_problem(tg, state, chat_id, "sources",
                           f"{len(failing)} of {len(status)} news sources aren't working right now. "
                           "If this keeps happening, tell Claude.", every_hours=24)

        max_age = cfg["max_item_age_hours"] * 3600
        new_items = [it for it in items
                     if it["id"] not in state["seen"] and not (it["ts"] and now - it["ts"] > max_age)]
        for it in items:
            state["seen"].setdefault(it["id"], now)

        # first run: remember everything that's already out there, don't flood you
        if not state["initialized"]:
            state["initialized"] = True
            tg.send(chat_id, "✅ <b>Early Signal is live.</b>\nFrom now on I'll message you only "
                             "when something big happens.\n\n" + HELP)
            log(f"first run: marked {len(items)} existing items as seen")
            return

        if not api_key:
            report_problem(tg, state, chat_id, "no_api_key",
                           "The ANTHROPIC_API_KEY secret is missing, so I can't filter news. See SETUP.md.")
            return

        # 3 + 4. rate, check, send
        nh = cfg["night_hours"]
        night = nh["start"] <= now_local.hour < nh["end"]
        normal_slots, historic_slots = alert_budget(cfg, state, now, night)
        try:
            if historic_slots > 0 and new_items:
                new_items.sort(key=lambda it: (not it["priority"], -(it["ts"] or now)))
                new_items = new_items[:150]
                rated = brain.rate_items(api_key, cfg, state, new_items, now_local)
                by_id = {it["id"]: it for it in new_items}
                chosen = pick_alerts(cfg, rated, by_id, normal_slots, historic_slots)
                log(f"{len(new_items)} new, {len(rated)} rated 8+, {len(chosen)} candidates, "
                    f"slots: {normal_slots} normal / {historic_slots} historic")
                alerts = build_alerts(api_key, cfg, chosen, normal_slots, historic_slots, now_local)
                if alerts:
                    text, buttons = format_alerts(alerts)
                    tg.send(chat_id, text, buttons=buttons)          # always rings
                    state["alerts_today"]["count"] += len(alerts)
                    for a in alerts:
                        state["alerts"].append({"aid": a["aid"], "header": a["header"],
                                                "url": a["url"], "ts": now})
                    log(f"sent {len(alerts)} alert(s): {[a['kind'] for a in alerts]}")

            # 5. morning events
            if state["events_date"] != today and now_local.hour >= cfg["events_hour"]:
                state["events_date"] = today
                send_events(tg, api_key, cfg, state, chat_id, now_local)

            clear_problem(state, "credit")
            clear_problem(state, "auth")
        except brain.ClaudeError as exc:
            if exc.kind == "credit":
                report_problem(tg, state, chat_id, "credit",
                               "Your Anthropic API credit has run out, so I can't filter news. "
                               "Top up at console.anthropic.com → Billing.")
            elif exc.kind == "auth":
                report_problem(tg, state, chat_id, "auth",
                               "Your Anthropic API key was rejected. Check the ANTHROPIC_API_KEY secret.")
            else:
                report_problem(tg, state, chat_id, "claude", f"Claude API error: {exc}", every_hours=6)
    except Exception as exc:
        report_problem(tg, state, chat_id, "crash", f"The bot crashed: {type(exc).__name__}: {exc}",
                       every_hours=6)
        raise
    finally:
        state["last_run"] = now
        store.prune(state, now)
        store.save(state)


if __name__ == "__main__":
    main()
