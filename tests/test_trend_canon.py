"""Тесты адаптера «тренд × канон» (шаг 1, изолированный, без сети).

Контракт:
* точный matching по границам слова (Лоренцо ≠ Лоренц);
* белый список алиасов без общих слов (data/model/system/ai/code);
* порог: ≥2 независимых маркера или ≥1 составной термин из 2+ слов;
* дедупликация по паре (тренд, canon_id);
* пустой/недоступный радар → [] без исключений.
"""
import unittest
from unittest import mock

from science_pulse.sources.history_canon import CANON
from science_pulse.sources.trend_canon import (
    CANON_ALIASES,
    TrendCanonSource,
    match_canon_node,
    match_trend,
)
from science_pulse.trending import TrendItem


def make_config():
    return type("Cfg", (), {"domains": ("math", "physics", "cs"), "translate": False, "raw": {}})()


def trend(title, url="https://news.ycombinator.com/item?id=1", **kwargs):
    return TrendItem(title=title, url=url, source="Hacker News", **kwargs)


class TrendCanonTests(unittest.TestCase):
    def test_positive_kalman_binds_and_valid_post(self):
        """Тренд про навигацию и фильтр Калмана → ровно узел Калмана,
        валидный Post с заполненной формулой; дедуп по (тренд, canon_id)."""
        item = trend("NASA navigation uses Kalman filter for GPS guidance", url="https://hn/123")
        posts = TrendCanonSource(make_config(), items=[item]).fetch(limit=2)
        self.assertEqual(len(posts), 1)
        post = posts[0]
        self.assertEqual(post.meta.get("canon_id"), "kalman_filter")
        self.assertTrue(post.formula_latex)
        self.assertEqual(post.validate(), [])
        again = TrendCanonSource(make_config(), items=[item]).fetch(limit=2)
        self.assertEqual(again[0].id, post.id, "дедуп по паре (тренд, canon_id)")

    def test_false_positive_lorenzo_does_not_match(self):
        """«Лоренцо» (композитор) не матчит узел Лоренца — защита от подстрок."""
        item = trend("Лоренцо Перози, итальянский композитор, умер в 1956")
        self.assertIsNone(match_trend(item))
        self.assertEqual(TrendCanonSource(make_config(), items=[item]).fetch(limit=2), [])

    def test_common_words_do_not_match(self):
        """data / model / system / ai / code не являются маркерами."""
        item = trend("New data model and system for AI code")
        self.assertIsNone(match_trend(item))

    def test_weak_single_marker_rejected_by_threshold(self):
        """Одиночный маркер без составного термина не проходит порог."""
        item = trend("Kalman")
        self.assertIsNone(match_trend(item))

    def test_abbreviation_case_sensitive(self):
        """Аббревиатура RSA матчит только в верхнем регистре."""
        self.assertEqual(match_canon_node("RSA encryption broken", "rsa_crypto")[0] >= 1, True)
        self.assertEqual(match_canon_node("rsa encryption broken", "rsa_crypto")[0], 0)

    def test_empty_items_returns_empty(self):
        self.assertEqual(TrendCanonSource(make_config(), items=[]).fetch(limit=2), [])

    def test_unavailable_radar_returns_empty_without_exception(self):
        source = TrendCanonSource(make_config())
        with mock.patch(
            "science_pulse.trending.TrendingRadar.scan",
            side_effect=RuntimeError("network down"),
        ):
            self.assertEqual(source.fetch(limit=2), [])

    def test_all_canon_nodes_have_aliases(self):
        ids = {node["id"] for node in CANON}
        self.assertEqual(ids, set(CANON_ALIASES))


if __name__ == "__main__":
    unittest.main()
