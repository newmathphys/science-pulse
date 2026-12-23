"""Детерминированный источник «тренд × канон» (шаг 1, без побочных эффектов).

Берёт горячие темы из ``trending.py`` и привязывает их к узлам канона
``history_canon.py`` **только по точному matching по границам слова** по
белому списку ``CANON_ALIASES``. Никаких правок ``standards.py``,
``preflight.py`` и публикатора — изолированный адаптер.

Принципы контракта:
* matching только по целому слову или многословному термину
  (lookaround ``(?<!\\w)…(?!\\w)``), поэтому «Лоренцо» не матчит «Лоренца»;
* аббревиатуры (RSA, FFT, NDVI, InSAR) матчатся **с учётом регистра**;
* общие слова (data, model, system, ai, code) в белый список не включены;
* кандидат принимается только при **≥2 независимых маркерах** или **≥1
  составном термине из 2+ слов**, иначе источник возвращает [] и очередь
  штатно идёт по foundation → tier → created_at;
* дедупликация по паре (trend, canon_id): id поста детерминирован, так что
  одна и та же новость не порождает повторы при следующих запусках крона;
* текст поста собирается только из проверенных полей: заголовок и счётчики
  — из trending.py, формула и приложения — из узла канона.

Без LLM: ``cli verify`` проходит без изменений.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from ..models import Post, make_id
from ..text import clean_text, truncate
from .base import Source
from .history_canon import CANON

LOGGER = logging.getLogger(__name__)

# Белый список терминов на узел канона (RU + EN). Общие слова вроде
# data / model / system / ai / code осознанно не включены.
CANON_ALIASES: Dict[str, Tuple[str, ...]] = {
    "pythagoras": ("пифагор", "pythagoras", "теорема пифагора"),
    "euclid_gcd": ("евклид", "euclid", "алгоритм евклида"),
    "archimedes": ("архимед", "archimedes", "закон архимеда"),
    "newton_gravity": ("ньютон", "newton", "всемирного тяготения"),
    "euler_identity": ("эйлер", "euler", "тождество эйлера"),
    "fourier_series": ("фурье", "fourier", "ряд фурье"),
    "maxwell": ("максвелл", "maxwell", "уравнения максвелла"),
    "turing_machine": ("тьюринг", "turing", "машина тьюринга"),
    "shannon_entropy": ("шеннон", "shannon", "энтропия шеннона"),
    "noether_symmetry": ("нётер", "noether", "теорема нётер"),
    "schrodinger": ("шрёдингер", "schrodinger", "уравнение шрёдингера"),
    "insar_ndvi": ("ндви", "ndvi", "insar", "синтез апертуры"),
    "schwarzschild_light": ("шварцшильд", "schwarzschild"),
    "quantum_tunneling": ("гамов", "gamow", "туннелир", "туннельный эффект"),
    "lj_lorenz": ("леннард-джонс", "lenard-jones", "лоренц", "lorenz"),
    "al_khwarizmi": ("хорезми", "al-khwarizmi", "аль-хорезми"),
    "leibniz_boolean": ("лейбниц", "leibniz", "буль", "boolean"),
    "galileo_fall": ("галилей", "galileo", "свободное падение"),
    "newton_calculus": ("ньютон", "newton", "лейбниц", "leibniz", "исчисление бесконечно малых"),
    "lovelace": ("ловлейс", "lovelace", "ада ловлейс"),
    "bernoulli_flow": ("бернулли", "bernoulli", "уравнение бернулли"),
    "gauss_normal": ("гаусс", "gauss", "нормальное распределение"),
    "hoare_sort": ("хоар", "hoare", "сортировка хоара"),
    "boltzmann_entropy": ("больцман", "boltzmann", "энтропия болцмана"),
    "riemann_integral": ("риман", "riemann", "интеграл римана"),
    "dijkstra_shortest": ("дейкстра", "dijkstra", "кратчайший путь"),
    "planck_quantum": ("планк", "planck", "квант энергии", "постоянная планка"),
    "godel_incompleteness": ("гёдель", "гедель", "godel", "теорема гёделя"),
    "rsa_crypto": ("ривест", "rivest", "шамир", "shamir", "адлеман", "adleman", "RSA"),
    "einstein_relativity": ("эйнштейн", "einstein", "теория относительности"),
    "trigonometry": ("гиппарх", "hipparchus", "тригонометрия", "trigonometry"),
    "logarithm": ("непер", "neper", "напир", "логарифм", "logarithm"),
    "vectors": ("гамильтон", "hamilton", "грассман", "grassmann", "скалярное произведение"),
    "matrices": ("кэли", "cayley", "определитель матрицы", "determinant"),
    "binary_memory": ("лейбниц", "leibniz", "двоичная память", "binary memory"),
    "harmonic_oscillator": ("гук", "hooke", "гармонический осциллятор", "harmonic oscillator"),
    "wave_phase": ("гюйгенс", "huygens", "фаза волны", "wave phase"),
    "mcculloch_pitts": ("маккаллок", "mcculloch", "питтс", "pitts", "искусственная нейронная сеть"),
    "complex_numbers": ("кардано", "cardano", "комплексные числа", "complex numbers"),
    "derivative": ("производная", "derivative", "дифференцирование"),
    "number_theory": ("ферма", "fermat", "теория чисел", "number theory"),
    "probability": ("паскаль", "pascal", "вероятность", "probability", "ферма", "fermat"),
    "bayes": ("байес", "bayes", "теорема байеса"),
    "differential_equations": ("дифференциальные уравнения", "differential equations"),
    "dimensional_analysis": ("рэлей", "rayleigh", "размерность", "dimensional analysis"),
    "conservation_energy": ("джоуль", "joule", "гельмгольц", "helmholtz", "сохранение энергии"),
    "thermodynamics": ("карно", "carnot", "цикл карно", "thermodynamics"),
    "electromagnetic_wave": ("герц", "hertz", "электромагнитная волна", "electromagnetic wave"),
    "quantum_uncertainty": ("гейзенберг", "heisenberg", "принцип неопределённости", "uncertainty principle"),
    "gravitational_waves": ("гравитационные волны", "gravitational waves", "LIGO", "Virgo"),
    "boolean_logic": ("буль", "boolean", "булева логика", "boolean logic"),
    "finite_automata": ("мили", "mealy", "мур", "moore", "конечные автоматы", "finite automata"),
    "recursion": ("маккарти", "mccarthy", "рекурсия", "recursion"),
    "hash_table": ("хеш-таблица", "хеш-таблицы", "hash table", "hash-table"),
    "graph_algorithms": ("граф", "graph", "алгоритмы на графах", "graph algorithms"),
    "information_theory": ("теория информации", "information theory", "шеннон"),
    "machine_learning": ("розенблатт", "rosenblatt", "румельхарт", "rumelhart", "хинтон", "hinton", "машинное обучение", "machine learning"),
    "feedback_control": ("вайнер", "wiener", "обратная связь", "feedback control"),
    "homeostasis": ("эшби", "ashby", "амосов", "amosov", "гомеостаз", "homeostasis"),
    "hadamard_matrices": ("адамар", "hadamard", "матрицы адамара", "hadamard matrix"),
    "kalman_filter": ("калман", "kalman", "фильтр калмана", "kalman filter"),
    "a_star": ("а*", "a*", "алгоритм а стар", "a star search", "A*"),
}

# Слова, которые никогда не считаются маркерами (страховка от общих терминов).
STOPWORDS = frozenset({"data", "model", "system", "ai", "code", "the", "and", "of"})


def _alias_pattern(alias: str) -> re.Pattern:
    """Точное совпадение по границам слова.

    Аббревиатуры (в_alias есть заглавные буквы: RSA, LIGO, A*) матчатся
    **с учётом регистра**; остальное — без учёта регистра. Lookaround
    вместо ``\\b`` корректно работает и для алиасов с не-словными
    символами на краях (например, ``а*``).
    """
    flags = 0 if any(ch.isupper() for ch in alias) else re.IGNORECASE
    return re.compile(r"(?<![\w])" + re.escape(alias) + r"(?![\w])", flags)


def match_canon_node(text: str, node_id: str) -> Tuple[int, bool]:
    """Возвращает (число независимых маркеров, есть ли составной термин).

    Маркер — алиас узла, найденный как целое слово или многословный
    термин. Общие слова из STOPWORDS игнорируются.
    """
    hits = 0
    compound = False
    for alias in CANON_ALIASES.get(node_id, ()):
        if alias.strip().lower() in STOPWORDS:
            continue
        if _alias_pattern(alias).search(text or ""):
            hits += 1
            if len(alias.split()) >= 2:
                compound = True
    return hits, compound


def match_trend(item: Any) -> Optional[Dict[str, Any]]:
    """Привязывает тренд к узлу канона по контракту порога отсечения.

    Возвращает узел канона или None. Кандидат принимается только при
    ≥2 независимых маркерах одного узла или ≥1 составном термине из 2+
    слов; иначе None — очередь штатно берёт следующий пост.
    """
    text = str(getattr(item, "title", "") or "")
    best: Optional[Dict[str, Any]] = None
    best_hits = 0
    best_compound = False
    for node in CANON:
        node_id = str(node.get("id") or "")
        if not node_id:
            continue
        hits, compound = match_canon_node(text, node_id)
        accepted = hits >= 2 or (hits >= 1 and compound)
        if accepted and (hits > best_hits or (hits == best_hits and compound and not best_compound)):
            best, best_hits, best_compound = node, hits, compound
    return best


class TrendCanonSource(Source):
    """Пост «инфоповод × формула из канона» — детерминированно, без LLM."""

    name = "trend_canon"
    domains = ("math", "physics", "cs")
    tier = "online"

    def __init__(self, config: Any, http: Any = None, items: Optional[List[Any]] = None):
        super().__init__(config, http)
        # Инъекция трендов для детерминированных тестов без сети.
        self._items = items

    def _trend_items(self) -> List[Any]:
        if self._items is not None:
            return list(self._items)
        try:
            from ..trending import TrendingRadar

            radar = TrendingRadar(self.config)
            return radar.scan(top=5, translate=False)
        except Exception as exc:  # радар недоступен — источник молча пуст
            LOGGER.warning("trend_canon: радар недоступен: %s", exc)
            return []

    def fetch(self, limit: int = 2, cycle: int = 0) -> List[Post]:
        posts: List[Post] = []
        for item in self._trend_items():
            if len(posts) >= max(1, int(limit)):
                break
            node = match_trend(item)
            if node is None:
                continue
            post = self._build(item, node)
            if post is not None:
                posts.append(post)
        return posts

    def _build(self, item: Any, node: Dict[str, Any]) -> Optional[Post]:
        trend_key = str(getattr(item, "url", "") or getattr(item, "title", "") or "")
        if not trend_key:
            return None
        title = clean_text(str(getattr(item, "title", "") or ""), max_len=200)
        if len(title) < 8:
            return None
        metrics = (
            f"Источник: {getattr(item, 'source', '') or 'trending'} · "
            f"лайков: {getattr(item, 'likes', 0)} · комментариев: {getattr(item, 'comments', 0)} · "
            f"индекс горячести: {float(getattr(item, 'heat', 0.0) or 0.0):.0f}."
        )
        body = (
            f"{title}\n\n{metrics}\n\n"
            f"Связанный узел канона: {node.get('title', '')}. "
            f"{truncate(str(node.get('body') or ''), 400)}"
        )
        post = Post(
            id=make_id("trend_canon", f"{trend_key}:{node['id']}"),
            domain=str(node.get("domain") or getattr(item, "domain", "cs")),
            title=title,
            hook=str(node.get("hook") or ""),
            body=body,
            formula_latex=str(node.get("formula_latex") or ""),
            formula_plain=str(node.get("formula_plain") or ""),
            code=str(node.get("code") or ""),
            source_name=f"Trending × Канон · {getattr(item, 'source', '') or 'trending'}",
            source_url=str(getattr(item, "url", "") or ""),
            tier=self.tier,
            quality=0.6,
        )
        post.meta.update({
            "canon_id": node["id"],
            "trend_source": getattr(item, "source", ""),
            "trend_heat": float(getattr(item, "heat", 0.0) or 0.0),
            "trend_likes": int(getattr(item, "likes", 0) or 0),
            "trend_comments": int(getattr(item, "comments", 0) or 0),
            "constants_used": node.get("constants_used") or [],
            "modern_application": node.get("modern_application"),
            "concept": node.get("concept"),
        })
        errors = post.validate()
        if errors:
            LOGGER.info("trend_canon: пост отклонён quality gate: %s", "; ".join(errors))
            return None
        return post

    def available(self) -> bool:
        return True

    def summary(self) -> Dict[str, Any]:
        return {"source": "trending.py × history_canon.py", "canon_nodes": len(CANON)}
