"""Звіт у Telegram-бот (для щоденного запуску з термінала)."""

import httpx

from lead_finder.outreach import config


def tg_notify(text: str) -> None:
    if not (config.TG_BOT_TOKEN and config.TG_CHAT_ID):
        return
    try:
        httpx.post(f"https://api.telegram.org/bot{config.TG_BOT_TOKEN}/sendMessage",
                   json={"chat_id": config.TG_CHAT_ID, "text": text[:4000], "disable_web_page_preview": True},
                   timeout=20)
    except Exception as e:
        print(f"⚠ Telegram: {e}")
