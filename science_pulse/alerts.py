"""Best-effort алерты оператору в Telegram.

Pipeline уведомляет владельца об инцидентах (разрыв цепочки силлабуса и др.)
через бота Пульта. Алерт НЕ должен ломать публикацию: все сетевые ошибки
глотаются с WARNING в лог (D-030).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

import requests

from .config import Config

LOGGER = logging.getLogger(__name__)


def send_admin_alert(
    config: Config,
    text: str,
    http_post: Optional[Callable[..., Any]] = None,
) -> bool:
    """Отправляет сообщение владельцу через бота Пульта. Возвращает ok.

    Ключи берутся из окружения/с конфига (`TG_BOT_TOKEN`, `TG_ADMIN_CHAT_ID`),
    как у `AdminBot`. Без ключей алерт молча пропускается.
    """
    token = config.telegram_token
    chat_id = str(config.telegram_admin_chat or "")
    if not token or not chat_id:
        LOGGER.info("Алерт оператору пропущен: нет TG_BOT_TOKEN/TG_ADMIN_CHAT_ID")
        return False
    post = http_post or requests.post
    try:
        response = post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            timeout=20,
        )
        payload = response.json()
    except Exception as exc:  # сеть недоступна — алерт не критичен
        LOGGER.warning("Алерт оператору не отправлен: %s", exc)
        return False
    if not payload.get("ok"):
        LOGGER.warning("Telegram sendMessage: %s", payload)
        return False
    return True
