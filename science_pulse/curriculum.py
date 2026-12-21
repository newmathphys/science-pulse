"""Бесконечная лестница сложности: порядок выхода от фундамента к сложному.

Каждому посту присваивается `complexity_tier` (1..100):

* **1..10** — узлы фундаментального канона: tier = номер ступени, поэтому они
  ВСЕГДА выходят первыми, строго по порядку 1 → 2 → 3 …;
* **11..100** — всё остальное (Wikipedia, OEIS, Rosetta, StackExchange, бункер):
  tier считается по сложности формулы, кода и глубине понятий, чтобы и после
  канона канал шёл от простых понятий к сложным, а не вразнобой.

Порядок очереди: `foundation → tier → created_at` (стабильно и детерминированно).
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Tuple

# Признаки «глубоких» понятий: чем больше, тем выше tier.
DEEP_MARKERS: Tuple[str, ...] = (
    "тензор", "tensor", "многообразие", "manifold", "тополог", "тополог",
    "квантов", "quantum", "шрёдингер", "schrodinger", "гильберт", "hilbert",
    "функционал", "вариац", "лагранж", "гамильтон", "ковариант", "геодезич",
    "хромодинамик", "ренорм", "перенорм", "стохаст", "мартингал", "итō", "ито",
    "нейросет", "обратн", "градиентн", "байес", "энтроп", "фрактал", "хаос",
    "криптограф", "эллипт", "гипербол", "комплексн", "риман", "гёдель", "гедель",
    "неразрешим", "np-полн", "асимптот", "лемма", "теорема", "доказательств",
)

# Признаки «простого»: базовые операции и понятия.
SIMPLE_MARKERS: Tuple[str, ...] = (
    "сумма", "произведен", "площадь", "периметр", "число", "делен", "остаток",
    "простое", "чётн", "нечётн", "треугольник", "прямоугольник", "скорост",
    "сила", "масса", "равновеси", "двоичн", "алгоритм", "сортировк", "поиск",
)


def _formula_complexity(formula: str) -> int:
    """Сложность формулы: длина, вложенность, интегралы, тензоры."""
    text = formula or ""
    score = 0
    score += min(len(text) // 12, 12)
    for marker, weight in (
        (r"\\int|∫", 6), (r"\\sum|∑", 3), (r"\\prod", 3), (r"\\nabla|∇", 4),
        (r"\\partial|∂", 4), (r"\\frac|/", 2), (r"\^|²|³|\*\*", 1),
        (r"\\sqrt|√", 2), (r"\\infty|∞", 2), (r"\\hbar|ℏ", 3),
        (r"\\mathbb|\\mathcal|\\otimes|⊗", 5),
    ):
        score += weight * len(re.findall(marker, text))
    return score


def _text_complexity(text: str) -> int:
    """Сложность текста: глубина понятий минус простота формулировок."""
    low = (text or "").lower()
    score = 0
    for marker in DEEP_MARKERS:
        if marker in low:
            score += 3
    for marker in SIMPLE_MARKERS:
        if marker in low:
            score -= 1
    return score


def complexity_tier(post: Any) -> int:
    """Уровень сложности поста (1..100). Узлы канона получают 1..10 по ступени."""
    meta = getattr(post, "meta", {}) or {}
    step = meta.get("step")
    if step:
        try:
            return max(1, min(10, int(step)))
        except (TypeError, ValueError):
            pass
    base = 20
    formula = f"{getattr(post, 'formula_latex', '') or ''} {getattr(post, 'formula_plain', '') or ''}"
    body = f"{getattr(post, 'title', '')} {getattr(post, 'hook', '')} {getattr(post, 'body', '')}"
    score = _formula_complexity(formula) + _text_complexity(body)
    if getattr(post, "code", ""):
        score += min(len(post.code) // 60, 5)
    if getattr(post, "tier", "") in ("offline", "foundation"):
        score -= 2
    return max(11, min(100, base + score))


def is_foundation(post: Any) -> bool:
    """Узел фундаментального канона (выходит первым)."""
    meta = getattr(post, "meta", {}) or {}
    return bool(meta.get("step")) or getattr(post, "tier", "") == "foundation"


def sort_key(post: Any) -> Tuple[int, int, int, str]:
    """Ключ сортировки: приоритет → фундамент → ступень/tier → время создания."""
    meta = getattr(post, "meta", {}) or {}
    try:
        priority = max(0, int(meta.get("priority", 0) or 0))
    except (TypeError, ValueError):
        priority = 0
    foundation_rank = 0 if is_foundation(post) else 1
    return (-priority, foundation_rank, complexity_tier(post), str(getattr(post, "created_at", "")))


def order_posts(posts: Iterable[Any]) -> List[Any]:
    """Стабильный порядок: фундамент по ступеням, затем остальное по сложности."""
    return sorted(posts, key=sort_key)


def prerequisites_resolved(prereqs: Iterable[Any], published_ids: Any) -> bool:
    """Пререквизиты указывают на уже опубликованные посты.

    Принимаем оба вида ключей, которые встречаются в meta:
    * canon_id (`newton_calculus`) — узел фундамента;
    * §-номер (`11.1`) — тема университетского силлабуса (её id —
      ``make_id("curriculum", syllabus_id)``, а не ``post_id_for("11.1")``).
    Неизвестный ключ ищем и как сырой post_id (прямая ссылка).
    """
    from .models import make_id
    from .sources.foundation import FoundationSource
    from .syllabus_tree import syllabus_topics

    section_by_id: Dict[str, str] = {}
    for topic in syllabus_topics():
        section_by_id.setdefault(str(topic["section_num"]), str(topic["id"]))
    for value in prereqs:
        key = str(value).strip()
        if not key:
            continue
        candidates = {FoundationSource.post_id_for(key), key}
        syllabus_id = section_by_id.get(key)
        if syllabus_id:
            candidates.add(make_id("curriculum", syllabus_id))
        if not (candidates & published_ids):
            return False
    return True


def prereqs_open(post: Any, published_ids: Any) -> bool:
    """Закон причинности: узел открыт, только если ВСЕ родители уже опубликованы.

    Корни (без `prereq_ids`) открыты всегда. Иначе сложный прикладной стенд
    (например, `§ 6.4 InSAR`, требующий преобразования Фурье) не может выйти
    раньше своего фундамента — ни в утреннем слоте, ни в вечернем синтезе.
    """
    meta = getattr(post, "meta", {}) or {}
    return prerequisites_resolved(meta.get("prereq_ids") or [], published_ids)


def open_posts(posts: Iterable[Any], published_ids: Any) -> List[Any]:
    """Только те посты, чьи родители уже опубликованы (для выбора выпуска)."""
    return [post for post in posts if prereqs_open(post, published_ids)]


def published_ids(storage: Any) -> set:
    """id постов, чья публикация уже состоялась.

    Включаем `publishing`: публикация УЖЕ идёт (результат будет записан), поэтому
    держать потомков закрытыми из-за этого — значит навсегда заблокировать цепочку,
    если запуск прервался на середине (реальный случай: `riemann_integral`).
    """
    done: set = set()
    for status in ("published", "publishing"):
        done.update(post.id for post in storage.list_posts(status=status, limit=5000))
    return done


def annotate(post: Any) -> Any:
    """Записывает вычисленный tier в meta (для отчётов и /queue)."""
    meta = getattr(post, "meta", None)
    if isinstance(meta, dict):
        meta["complexity_tier"] = complexity_tier(post)
    return post


def format_curriculum(posts: Iterable[Any], limit: int = 10) -> List[Dict[str, Any]]:
    """Краткая сводка порядка выхода (для `cli status` / отчётов)."""
    rows: List[Dict[str, Any]] = []
    for index, post in enumerate(order_posts(posts)[:limit], start=1):
        meta = getattr(post, "meta", {}) or {}
        rows.append({
            "position": index,
            "id": getattr(post, "id", ""),
            "title": getattr(post, "title", ""),
            "domain": getattr(post, "domain", ""),
            "foundation": is_foundation(post),
            "step": meta.get("step"),
            "tier": complexity_tier(post),
        })
    return rows

_SECTION_RE = re.compile(r"^\d+\.\d+$")


def missing_chain_sections(storage: Any) -> List[str]:
    """§-номера тем силлабуса, на которые ссылаются пререквизиты существующих
    постов, но чьих собственных постов нет в базе ни в одном статусе.

    Такой разрыв рвёт линейную цепочку публикаций: все потомки ждут отсутствующий
    родительский пост навсегда («Все готовые посты ждут родителей», инцидент
    19.12.2026 — § 30.3 и § 34.3, см. docs/DECISIONS.md D-029). Самозаживляющий
    harvest использует этот список для восстановления звеньев.
    """
    from .syllabus_tree import find_topic

    existing: set = set()
    referenced: set = set()
    for post in storage.list_posts(status=None, limit=5000):
        meta = getattr(post, "meta", {}) or {}
        section = str(meta.get("section_num") or "").strip()
        if section:
            existing.add(section)
        for prereq in meta.get("prereq_ids") or []:
            key = str(prereq).strip()
            if _SECTION_RE.match(key):
                referenced.add(key)
    return sorted(
        section for section in referenced - existing
        if find_topic(section) is not None
    )
