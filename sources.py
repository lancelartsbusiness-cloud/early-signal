"""Reads all news sources (RSS feeds, Google News searches, SEC filings, trending lists)."""
import calendar
import hashlib
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus

import feedparser
import requests

UA = "Mozilla/5.0 (compatible; EarlySignalBot/1.0; personal news alerts)"
TIMEOUT = 20
DEFAULT_LIMIT = 20


def gnews_url(query, lang="en"):
    q = quote_plus(f"{query} when:1d")
    if lang == "ko":
        return f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def sec_url(ticker, form):
    return ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
            f"&CIK={quote_plus(ticker)}&type={quote_plus(form)}&dateb=&owner=include&count=10&output=atom")


def make_id(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def clean_text(raw, limit=300):
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def entry_time(entry):
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if value:
            try:
                return calendar.timegm(value)
            except (TypeError, ValueError):
                pass
    return None


def _get(url, user_agent=UA):
    resp = requests.get(url, headers={"User-Agent": user_agent}, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp


def _rss_items(feed, url, user_agent=UA):
    resp = _get(url, user_agent)
    parsed = feedparser.parse(resp.content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"not a valid feed ({parsed.bozo_exception})")
    items = []
    for entry in parsed.entries[: feed.get("limit", DEFAULT_LIMIT)]:
        title = clean_text(entry.get("title", ""), 250)
        link = entry.get("link", "")
        if not title:
            continue
        source = feed["name"]
        src = entry.get("source")
        if src and src.get("title"):                       # Google News gives the real outlet
            source = src["title"]
            suffix = f" - {source}"
            if title.endswith(suffix):
                title = title[: -len(suffix)].strip()
        prefix = "gh:" if feed.get("long_memory") else ""
        items.append({
            "id": prefix + make_id(link or title),
            "title": title,
            "link": link,
            "source": source,
            "ts": entry_time(entry),
            "snippet": clean_text(entry.get("summary", ""), 300),
        })
    return items


def _hf_trending(feed):
    resp = _get("https://huggingface.co/api/models?sort=trendingScore&limit=30")
    now = time.time()
    items = []
    for model in resp.json():
        created = model.get("createdAt", "")
        try:
            created_ts = calendar.timegm(time.strptime(created[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            created_ts = None
        if created_ts and now - created_ts > 21 * 86400:      # only new models
            continue
        mid = model.get("id") or model.get("modelId")
        if not mid:
            continue
        items.append({
            "id": "hf:" + mid,
            "title": f"New model trending on Hugging Face: {mid}",
            "link": f"https://huggingface.co/{mid}",
            "source": "Hugging Face",
            "ts": None,
            "snippet": (f"{model.get('likes', 0)} likes, {model.get('downloads', 0)} downloads, "
                        f"task: {model.get('pipeline_tag', 'n/a')}"),
        })
        if len(items) >= feed.get("limit", 10):
            break
    return items


def fetch_feed(feed, cfg):
    """Returns (items, error_text_or_None) for one source."""
    try:
        kind = feed.get("type", "rss")
        if kind == "hf_trending":
            items = _hf_trending(feed)
        elif kind == "sec":
            items = _rss_items(feed, sec_url(feed["ticker"], feed.get("form", "8-K")),
                               cfg.get("sec_user_agent", UA))
            for it in items:
                it["title"] = f"{feed['ticker']} SEC filing: {it['title']}"
                it["source"] = "SEC filing"
        elif "gnews" in feed:
            items = _rss_items(feed, gnews_url(feed["gnews"], feed.get("lang", "en")))
        else:
            items = _rss_items(feed, feed["url"])
    except Exception as exc:  # one broken source must never stop the bot
        return [], f"{type(exc).__name__}: {str(exc)[:120]}"
    for it in items:
        it["category"] = feed.get("category", "other")
        it["feed"] = feed["name"]
        it["priority"] = bool(feed.get("priority"))
    return items, None


def all_feeds(cfg, state):
    feeds = list(cfg["feeds"])
    for term in state.get("watch_added", []):          # things added with /watch
        feeds.append({"name": f"Watch: {term}", "gnews": f'"{term}"', "category": "watch", "priority": True})
    return feeds


def fetch_all(cfg, state):
    feeds = all_feeds(cfg, state)
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(lambda f: fetch_feed(f, cfg), feeds))
    items, status = [], {}
    seen_ids = set()
    for feed, (feed_items, error) in zip(feeds, results):
        status[feed["name"]] = error or "ok"
        for it in feed_items:
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                items.append(it)
    return items, status
