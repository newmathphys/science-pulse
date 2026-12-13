"""Источник «Этот день в науке»: Wikipedia onthisday + привязка к канону.

Берёт события дня из официального REST API Википедии (без парсинга HTML, без
LLM), фильтрует научные, и **привязывает к узлу канона** по фамилии учёного.
Только при совпадении с каноном пост получает проверяемую формулу и раздел
сайта — иначе он не создаётся (D-011: онлайн-пост без формулы не публикуется).

Ключ идемпотентности — дата + узел канона: один и тот же день не даст дубль.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from ..models import Post, make_id
from .base import Source, SourceError
from .history_canon import CANON

API = "https://ru.wikipedia.org/api/rest_v1/feed/onthisday/events/{month}/{day}"
API_BIRTHS = "https://ru.wikipedia.org/api/rest_v1/feed/onthisday/births/{month}/{day}"

# Признаки научного события в тексте.
SCIENCE_MARKERS = (
    "учён", "учен", "математик", "физик", "астроном", "химик", "биолог",
    "теорема", "закон", "формул", "открыл", "открытие", "спутник", "ракет",
    "телескоп", "космос", "космич", "нобелевск", "преми", "изобрёл", "изобрет",
    "вычислитель", "алгоритм", "компьютер", "электрон", "квант", "атом",
    "планет", "орбит", "лаборатор", "институт", "экспедиц",
)


def _today() -> tuple[int, int]:
    now = datetime.now(timezone.utc)
    return now.month, now.day


def _canon_by_surname() -> List[tuple[str, Dict[str, Any]]]:
    """Пары (фамилия учёного из канона, узел) для поиска в тексте события."""
    pairs: List[tuple[str, Dict[str, Any]]] = []
    for node in CANON:
        scientist = str(node.get("scientist") or "").strip()
        if not scientist:
            continue
        # «Исаак Ньютон» → «Ньютон»; в тексте Википедии обычно фамилия.
        word = re.split(r"[\s(]+", scientist)[-1].strip("«».,")
        if len(word) < 4:
            continue
        pairs.append((word, node))
    return pairs


class OnThisDaySource(Source):
    """«Этот день в науке»: событие дня + формула узла канона."""

    name = "onthisday"
    domains = ("math", "physics", "cs")
    tier = "online"

    def fetch(self, limit: int = 2, cycle: int = 0) -> List[Post]:
        month, day = _today()
        pairs = _canon_by_surname()
        posts: List[Post] = []
        seen_nodes: set[str] = set()
        # Сначала события дня, затем дни рождения учёных канона. Оба эндпоинта —
        # официальный REST Википедии (без парсинга HTML).
        for url, key in (
            (API.format(month=month, day=day), "events"),
            (API_BIRTHS.format(month=month, day=day), "births"),
        ):
            if len(posts) >= max(1, int(limit)):
                break
            try:
                data = self.http.get_json(url)
            except SourceError:
                continue
            for event in data.get(key) or []:
                if len(posts) >= max(1, int(limit)):
                    break
                text = str(event.get("text") or "")
                year = event.get("year")
                low = text.lower()
                if key == "events" and not any(marker in low for marker in SCIENCE_MARKERS):
                    continue
                match = next((node for word, node in pairs if word and word in text), None)
                if match is None or match["id"] in seen_nodes:
                    continue
                seen_nodes.add(match["id"])
                posts.append(self._build(event, text, year, match))
        return posts

    def _build(self, event: Dict[str, Any], text: str, year: Any, node: Dict[str, Any]) -> Post:
        stamp = f"{year}" if year else "дата неизвестна"
        title = f"Этот день в науке: {node['title']}"
        post = Post(
            id=make_id("onthisday", f"{_today()[0]:02d}-{_today()[1]:02d}:{node['id']}"),
            domain=str(node.get("domain") or "math"),
            title=title,
            hook=str(node.get("hook") or ""),
            body=(
                f"{stamp}: {text.strip()}\n\n"
                f"Связанный узел канона: {node['title']}. "
                f"{str(node.get('body') or '')[:400]}"
            ),
            formula_latex=str(node.get("formula_latex") or ""),
            formula_plain=str(node.get("formula_plain") or ""),
            source_name="Википедия · «Этот день в науке»",
            source_url=str(node.get("source_url") or ""),
            tier=self.tier,
            quality=0.6,
        )
        post.meta.update({
            "onthisday": True,
            "canon_id": node["id"],
            "foundation_id": node.get("id"),
            "era": node.get("era"),
            "constants_used": node.get("constants_used") or [],
            "modern_application": node.get("modern_application"),
            "prereq_ids": node.get("prereq_ids") or [],
            "post_mode": "pure_knowledge",
        })
        return post

    def summary(self) -> Dict[str, Any]:
        return {"events_source": "ru.wikipedia onthisday", "canon_nodes": len(CANON)}
