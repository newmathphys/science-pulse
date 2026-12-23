"""Условная досылка ссылок в Threads-реплаи (D-034, шаг 3).

Контракт:
1. Безусловный автореплай со ссылками при публикации убран из
   publishers/threads.py — выходит только основной пост.
2. Ссылки досылаются отдельным проходом по метрикам: свежие посты
   Threads (не старше REPLY_MAX_AGE_HOURS) с replies >= REPLY_MIN_REPLIES.
3. Идемпотентность: флаг threads_link_replied в meta поста (D1/SQLite).
4. Детерминированная вариативность подводки: template_for(post_id)
   через CRC32 (hash() в Python солён на процесс — не подходит).
5. Fallback: ошибка API метрик даёт sample со status="error" — такой
   сэмпл отсекается, реплай не отправляется. Любое исключение прохода
   только пишется в лог и не ломает сбор метрик.

Контент без LLM: шаблоны статичны, Links собираются из конфига.
"""

from __future__ import annotations

import logging
import zlib
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Sequence

from .growth import ThreadsGrowthEngine, telegram_url, utm_url
from .models import Post, utc_now

LOGGER = logging.getLogger(__name__)

REPLY_MIN_REPLIES = 3
REPLY_MAX_AGE_HOURS = 48
FLAG_KEY = "threads_link_replied"

# Короткий список предметных шаблонов. {topic} — дисциплина поста,
# {site}/{tg} — ссылки; строка с пустой ссылкой отбрасывается.
TEMPLATES = (
    "Полный разбор «{topic}» с формулой и первоисточниками: {site}\n\nПродолжение — в Telegram: {tg}",
    "Формула и задача по теме «{topic}» разбираются подробнее здесь: {site}\n\nTelegram-канал проекта: {tg}",
    "Хотите разобрать этот пост шаг за шагом? Сайт: {site}\n\nАнонсы и серия постов — в Telegram: {tg}",
)


def template_for(post_id: str) -> str:
    """Детерминированный выбор шаблона: один и тот же post_id всегда
    получает один и тот же шаблон во всех процессах и запусках."""
    return TEMPLATES[zlib.crc32(str(post_id).encode("utf-8")) % len(TEMPLATES)]


def render_reply(template: str, post: Post, site_url: str, tg_url: str) -> str:
    """Подставляет ссылки и дисциплину; строки с пустой ссылкой отбрасывает.

    Возвращает "" если не задан ни один URL — тогда реплай не отправляется.
    """
    if not site_url and not tg_url:
        return ""
    topic = post.domain or "наука"
    text = template.format(site=site_url or "", tg=tg_url or "", topic=topic)
    lines = [
        line for line in text.splitlines()
        if line.strip() and not line.rstrip().endswith(":")
    ]
    return "\n".join(lines)


def parse_published_at(value: Any) -> Optional[datetime]:
    """Надёжный разбор published_at; None при пустой/битой дате."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def is_fresh(published_at: Optional[datetime], now: datetime) -> bool:
    """Пост должен быть свежим (последние REPLY_MAX_AGE_HOURS); лёгкая
    погрешность часов в будущем tolerate-ится, большой сдвиг — отсев."""
    if published_at is None:
        return False
    age = (now - published_at).total_seconds()
    return -3600 <= age <= REPLY_MAX_AGE_HOURS * 3600


def run_link_reply_pass(
    config: Any,
    storage: Any,
    samples: Sequence[Any],
    publisher: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Один проход досылки ссылок по свежим замерам метрик Threads.

    publisher инъектируется в тестах; в проде создаётся ThreadsPublisher
    из конфига. При недоступном Threads Publisher ничего не отправляется.
    Возвращает сводку {"candidates", "sent", "skipped"}.
    """
    now = now or datetime.now(timezone.utc)
    candidates = [
        sample for sample in samples
        if getattr(sample, "platform", "") == "threads"
        and getattr(sample, "status", "") == "ok"
        and int(getattr(sample, "replies", 0) or 0) >= REPLY_MIN_REPLIES
    ]
    summary: Dict[str, Any] = {"candidates": len(candidates), "sent": 0, "skipped": 0}
    if not candidates:
        return summary

    if publisher is None:
        from .publishers.threads import ThreadsPublisher

        publisher = ThreadsPublisher(config)
    if not publisher.available():
        summary["skipped"] = len(candidates)
        summary["reason"] = "threads publisher not configured"
        return summary

    # parent_id (external_id Threads-поста) берём из реестра публикаций.
    targets = {
        str(row["post_id"]): str(row["external_id"] or "")
        for row in storage.metrics_targets(limit=200, platforms=["threads"])
    }
    engine = ThreadsGrowthEngine(config)

    for sample in candidates:
        post_id = str(getattr(sample, "post_id", ""))
        try:
            post: Optional[Post] = storage.get_post(post_id)
            if post is None:
                summary["skipped"] += 1
                continue
            if post.meta.get(FLAG_KEY):
                summary["skipped"] += 1  # idem-потентность: уже досылали
                continue
            if not is_fresh(parse_published_at(post.published_at), now):
                summary["skipped"] += 1
                continue
            parent_id = targets.get(post_id, "")
            if not parent_id:
                summary["skipped"] += 1
                continue

            site = ThreadsGrowthEngine._post_url(config.site_base_url, post)
            tg = telegram_url(config)
            if engine.with_utm:
                site = utm_url(site, content=post.id) if site else ""
                tg = utm_url(tg, medium="social", campaign="scm_telegram", content=post.id) if tg else ""
            text = render_reply(template_for(post_id), post, site, tg)
            if not text:
                summary["skipped"] += 1
                continue

            result = publisher.publish_text_reply(parent_id, text)
            if result.ok:
                storage.set_post_meta(post_id, FLAG_KEY, utc_now())
                summary["sent"] += 1
            else:
                summary["skipped"] += 1
                LOGGER.warning("Link reply не удался для %s: %s", post_id, result.error)
        except Exception as exc:  # pragma: no cover - один пост не ломает проход
            summary["skipped"] += 1
            LOGGER.warning("Link reply pass пост %s: %s", post_id, exc)
    return summary
