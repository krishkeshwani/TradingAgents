"""Tiny Telegram sender for the TradingAgents dashboard.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the environment (.env).
Named tg_notify (not 'telegram') to avoid clashing with the PyPI package.
"""
from __future__ import annotations
import os
import requests


def _creds():
    return (os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
            os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def is_configured() -> bool:
    token, chat = _creds()
    return bool(token and not token.startswith("your") and chat)


def send_telegram(text: str, chat_id: str | None = None, parse_mode: str | None = None):
    """Send a message. Returns (ok: bool, detail: str)."""
    token, default_chat = _creds()
    chat_id = chat_id or default_chat
    if not token or token.startswith("your"):
        return False, "No TELEGRAM_BOT_TOKEN set in .env"
    if not chat_id:
        return False, "No TELEGRAM_CHAT_ID set in .env"
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json=payload, timeout=15)
        if r.status_code == 200 and r.json().get("ok"):
            return True, "sent"
        return False, f"Telegram API {r.status_code}: {r.text[:180]}"
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
