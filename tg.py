"""Talking to Telegram: sending alerts, buttons, and reading your commands."""
import html
import re

import requests


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def call(self, method, **params):
        try:
            resp = requests.post(self.base + method, json=params, timeout=30)
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise TelegramError(f"{method}: {exc}") from exc
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', 'unknown error')}")
        return data["result"]

    def send(self, chat_id, text, buttons=None, silent=False):
        params = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
            "disable_notification": silent,
        }
        if buttons:
            params["reply_markup"] = {"inline_keyboard": buttons}
        try:
            return self.call("sendMessage", **params)
        except TelegramError as exc:
            if "parse" not in str(exc).lower():
                raise
            # formatting problem: send it as plain text instead of losing the alert
            params.pop("parse_mode")
            params["text"] = html.unescape(re.sub(r"<[^>]+>", "", text))
            return self.call("sendMessage", **params)


def esc(text):
    return html.escape(str(text or ""), quote=False)


def format_alerts(alerts):
    """alerts: list of dicts with header, why, summary, url, source, rumor, ticker, aid.
    Returns (html_text, buttons). Several alerts go in ONE message (one notification)."""
    many = len(alerts) > 1
    blocks, buttons = [], []
    for n, a in enumerate(alerts, 1):
        header = a["header"]
        if a.get("ticker"):
            header = f"{a['ticker']}: {header}"
        if a.get("rumor"):
            header = f"(rumor) {header}"
        number = f"{n}. " if many else ""
        mark = "🚨" if a.get("kind") == "historic" else "🔴"
        lines = [f"{mark} <b>{number}{esc(header)}</b>"]
        if a.get("why"):
            lines.append(f"<i>{esc(a['why'])}</i>")
        if a.get("summary"):
            lines.append(f"<blockquote expandable>{esc(a['summary'])}</blockquote>")
        url = html.escape(a.get("url") or "", quote=True)
        lines.append(f'<a href="{url}">🔗 Open · {esc(a.get("source") or "link")}</a>')
        blocks.append("\n".join(lines))
        label = f" {n}" if many else ""
        buttons.append([
            {"text": f"👍{label}", "callback_data": f"fb|{a['aid']}|up"},
            {"text": f"👎{label}", "callback_data": f"fb|{a['aid']}|down"},
        ])
    return "\n\n".join(blocks), buttons
