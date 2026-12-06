"""The AI part: Claude rates headlines, double-checks the big ones, and finds today's events."""
import json
import re
import time

import requests

API_URL = "https://api.anthropic.com/v1/messages"
WEB_SEARCH = {"type": "web_search_20250305", "name": "web_search"}


class ClaudeError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind          # "credit", "auth", "other"


def call_claude(api_key, model, system, user, max_tokens=2000, searches=0, timeout=180):
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    if searches:
        body["tools"] = [dict(WEB_SEARCH, max_uses=searches)]
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    last_error = ""
    for attempt in range(3):
        try:
            resp = requests.post(API_URL, headers=headers, json=body, timeout=timeout)
        except requests.RequestException as exc:
            last_error = str(exc)
            time.sleep(5 * (attempt + 1))
            continue
        if resp.status_code == 200:
            data = resp.json()
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        text = resp.text[:300]
        if resp.status_code == 401 or resp.status_code == 403:
            raise ClaudeError("auth", f"API key rejected ({resp.status_code}): {text}")
        if "credit balance" in text.lower() or "billing" in text.lower():
            raise ClaudeError("credit", text)
        if resp.status_code in (429, 500, 502, 503, 529):
            last_error = f"{resp.status_code}: {text}"
            time.sleep(10 * (attempt + 1))
            continue
        raise ClaudeError("other", f"{resp.status_code}: {text}")
    raise ClaudeError("other", f"Claude API not responding: {last_error}")


def extract_json(text):
    """Pulls the JSON out of Claude's answer, even if it added words around it."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    starts = [i for i in (text.find("["), text.find("{")) if i != -1]
    if not starts:
        raise ValueError("no JSON in answer")
    start = min(starts)
    closer = "]" if text[start] == "[" else "}"
    end = text.rfind(closer)
    return json.loads(text[start:end + 1])


# ---------------------------------------------------------------- 1. rate headlines

def _watch_text(cfg, state):
    removed = {w.lower() for w in state.get("watch_removed", [])}
    stocks = [s for s in cfg["watchlist"]["stocks"] if s.split()[0].lower() not in removed]
    crypto = [c for c in cfg["watchlist"]["crypto"] if c.split()[0].lower() not in removed]
    added = state.get("watch_added", [])
    priority = "\n".join(f"- {k}: {v}" for k, v in cfg["priority_companies"].items()
                         if k.split()[0].lower() not in removed)
    return (f"PRIORITY COMPANIES (watch most closely, lower bar):\n{priority}\n"
            f"OTHER STOCKS HE HOLDS/WATCHES: {', '.join(stocks)}\n"
            f"CRYPTO HE TRADES: {', '.join(crypto)}\n"
            f"ADDED WITH /watch (treat like priority): {', '.join(added) or 'none'}")


FILTER_SYSTEM = """You are the strict news filter for "Early Signal", a personal Telegram alert bot.
You only let through news that is genuinely BIG and relevant to the reader, the kind that may need his attention or action today. He gets at most 5 alerts per day, so the bar is very high. Everything else reaches him in a separate daily digest, so rejecting is safe.

READER: {about}

{watch}

SCORE 8-10 (alert-worthy):
- Major AI model releases or credible leaks (OpenAI, Anthropic/Claude, Google/Gemini, xAI, Meta, DeepSeek, Qwen, Mistral...). Major Claude/Anthropic product or API updates.
- News that could move BTC/ETH/SOL/HYPE: ETF decisions, major regulation, big hacks/exploits, major partnerships or deals, high-impact governance proposals or votes, exchange failures.
- Real, impactful news about the priority companies or his other holdings (for priority companies and /watch items, 7 is enough). For SELLAS (SLS): FDA decisions, trial results, buyout news.
- "Worth a look" moments in other notable stocks: a sharp drop or spike on major news, a major deal, a big upgrade/downgrade. Factual only, never buy/sell advice.
- Historic science/world events ("would be in history books"): a famous problem solved, a major medical cure, a major space milestone; or world events that shake markets/tech (war escalation, global outage, a major country banning AI).
- Clearly significant EARLY signals: an original filing, a major model quietly appearing on Hugging Face, a fast-rising Hacker News thread about a major launch. Prefer original sources and early signals over mainstream re-reporting.

SCORE 0-5 (reject): opinion pieces, how-tos, listicles, reviews, minor product updates, routine "stock up 2%" articles, market wrap-ups, celebrity or online drama, small funding rounds, vague speculation, old news, and anything that is the same story as one in RECENTLY ALERTED. If several items are the same story, score only the best/earliest/most original one.

Learn from his FEEDBACK: thumbs up = more like this, thumbs down = less like this.

Answer with a JSON array ONLY, containing ONLY items scoring 6 or more:
[{{"id": "...", "score": 8, "ticker": "NBIS", "header": "...", "why": "...", "rumor": false}}]
- header: the main idea in max 10 plain English words (translate non-English titles). Don't put the ticker in it.
- ticker: the stock ticker or coin if the item is mainly about one (e.g. "NVDA", "SK hynix", "BTC"), else "".
- why: ONE short sentence (max 18 words) on why it matters to Hasan specifically.
- rumor: true if unconfirmed (leaks, "reportedly", anonymous sources, Reddit/forum speculation).
If nothing qualifies, answer [] ."""


def rate_items(api_key, cfg, state, items, now_local):
    if not items:
        return []
    recent = [a["header"] for a in state.get("alerts", [])][-15:]
    feedback = [f"{'👍' if f['vote'] == 'up' else '👎'} {f['header']}" for f in state.get("feedback", [])][-25:]
    system = FILTER_SYSTEM.format(about=cfg["about_me"], watch=_watch_text(cfg, state))
    results = []
    for start in range(0, len(items), 60):
        chunk = items[start:start + 60]
        lines = []
        for it in chunk:
            age = ""
            if it.get("ts"):
                age = f"{max(0, int((time.time() - it['ts']) / 60))} min ago"
            tag = " | PRIORITY" if it.get("priority") else ""
            lines.append(f"[{it['id']}] ({it['category']}{tag} | {it['source']} | {age}) "
                         f"{it['title']} — {it['snippet'][:200]}")
        user = (f"Now: {now_local:%A %d %B %Y, %H:%M} (Baku time)\n\n"
                "RECENTLY ALERTED:\n" + ("\n".join(f"- {h}" for h in recent) or "- none") + "\n\n"
                "FEEDBACK:\n" + ("\n".join(feedback) or "none yet") + "\n\n"
                "ITEMS:\n" + "\n".join(lines))
        answer = call_claude(api_key, cfg["models"]["filter"], system, user, max_tokens=3000)
        try:
            data = extract_json(answer)
        except ValueError:
            print(f"[filter] could not read answer: {answer[:200]}")
            continue
        if isinstance(data, list):
            results.extend(d for d in data if isinstance(d, dict) and d.get("id"))
    return results


# ---------------------------------------------------------------- 2. double-check before alerting

VERIFY_SYSTEM = """You double-check a news item before it is sent to Hasan as an urgent phone alert.
Use web search (1-2 searches) to confirm the story and find the best original source.
READER: {about}

Answer with JSON ONLY:
{{"keep": true, "rumor": false, "header": "...", "why": "...", "summary": "...", "url": "...", "source": "..."}}
- keep: false if the story is fake, older than ~2 days, already widely known for days, or much smaller than the headline suggests.
- rumor: true if still unconfirmed.
- header: main idea, max 10 plain English words, no ticker.
- why: ONE short sentence (max 18 words) on why it matters to him.
- summary: 2-3 short plain sentences with the key facts (numbers, names, dates).
- url: the best link: the original source (company post, filing, paper) or the most reputable outlet. Keep the given link if unsure.
- source: short site name, e.g. "Reuters", "Anthropic blog", "SEC filing", "Reddit"."""


def verify_item(api_key, cfg, item, rated, now_local):
    user = (f"Now: {now_local:%A %d %B %Y, %H:%M} (Baku time)\n"
            f"Proposed header: {rated.get('header')}\n"
            f"Original title: {item['title']}\n"
            f"Source: {item['source']}\nLink: {item['link']}\n"
            f"Snippet: {item['snippet']}")
    answer = call_claude(api_key, cfg["models"]["verify"],
                         VERIFY_SYSTEM.format(about=cfg["about_me"]), user,
                         max_tokens=1500, searches=2)
    data = extract_json(answer)
    if not isinstance(data, dict):
        raise ValueError("unexpected verify answer")
    return data


# ---------------------------------------------------------------- 3. today's scheduled events

EVENTS_SYSTEM = """You prepare the morning "Today" calendar alert for Hasan (Baku, UTC+4).
READER: {about}

Use web search to find ONLY events you can confirm for the exact dates asked. Never guess dates.
Look for:
1. US economic releases and Fed events TODAY: FOMC rate decision, FOMC minutes, Fed chair speech, CPI, PPI, jobs report (NFP), PCE, GDP. Give the time in Baku time.
2. Earnings TODAY for: {stocks} (say before/after US market).
3. FDA decisions (PDUFA dates or advisory committee meetings) TODAY for his holdings, e.g. SELLAS (SLS).
4. Big token unlocks for {crypto} happening within the NEXT 3 DAYS: only big ones (at least ~1% of circulating supply or above ~$50M).
5. Big tech events TODAY (Apple, Google, OpenAI, Nvidia keynotes or dev days).

Answer with JSON ONLY:
{{"events": [{{"emoji": "🏦", "title": "US CPI data", "time": "17:30", "note": "one short sentence on why it matters to him"}}],
  "unlocks": [{{"key": "HYPE-2026-12-29", "title": "HYPE unlock: ~X tokens (~$Y)", "date": "Dec 29", "note": "one short sentence"}}]}}
Use empty lists when nothing is confirmed. Emojis: 🏦 Fed/economy, 📊 earnings, 💊 FDA, 🔓 unlocks, 🎤 tech events."""


def todays_events(api_key, cfg, state, now_local):
    removed = {w.lower() for w in state.get("watch_removed", [])}
    stocks = [s for s in cfg["watchlist"]["stocks"] if s.split()[0].lower() not in removed]
    crypto = [c for c in cfg["watchlist"]["crypto"] if c.split()[0].lower() not in removed]
    stocks += [w for w in state.get("watch_added", [])]
    system = EVENTS_SYSTEM.format(about=cfg["about_me"], stocks=", ".join(stocks), crypto=", ".join(crypto))
    user = (f"Today is {now_local:%A %d %B %Y} (Baku time). "
            f"Already-announced unlock keys (don't repeat): {', '.join(state.get('unlocks_sent', [])[-20:]) or 'none'}")
    answer = call_claude(api_key, cfg["models"]["events"], system, user, max_tokens=2000, searches=5)
    data = extract_json(answer)
    if not isinstance(data, dict):
        return {"events": [], "unlocks": []}
    return {"events": data.get("events") or [], "unlocks": data.get("unlocks") or []}
