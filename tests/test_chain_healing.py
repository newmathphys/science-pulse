"""Тесты самозаживления цепочки силлабуса (D-029).

Инцидент 19.12.2026: посты § 30.3 «Эффект Доплера» и § 34.3 «Закон Ома и
мощность» молча потерялись при добыче (доменному фильтру и антидублю), из-за
чего все 74 готовых поста ждали отсутствующего родителя и публикации встали
на 2 дня. Здесь проверяется, что:

* звенья цепочки не режутся антидублем хранилища;
* добыча записывает отброшенные темы силлабуса в kv skipped_curriculum;
* harvest транзитивно восстанавливает отсутствующие звенья цепочки;
* каждая из тем силлабуса даёт валидный пост, который хранилище принимает.
"""
import json
import tempfile
import unittest
from pathlib import Path

from science_pulse.config import Config
from science_pulse.curriculum import missing_chain_sections, open_posts, published_ids
from science_pulse.pipeline import Pipeline
from science_pulse.storage import Storage
from science_pulse.syllabus_tree import find_topic, syllabus_topics
from science_pulse.sources.curriculum_crawler import CurriculumCrawlerSource
from science_pulse.sources.manager import SourceManager


def chain_post(section, prereqs):
    """Пост-звено силлабуса по реальной теме с заданными пререквизитами."""
    topic = find_topic(section)
    post = CurriculumCrawlerSource().post_for_topic(topic)
    post.meta["prereq_ids"] = list(prereqs)
    return post


class EmptySources:
    def __init__(self):
        self.sources = {}

    def fetch(self, limit_per_source=2, domains=None, include_offline=True):
        return []

    def status(self):
        return []


class EmptyPublishers:
    def __init__(self, storage):
        self.storage = storage

    def available_platforms(self):
        return []

    def status(self):
        return []


class ChainStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = Storage(Path(self.temp.name) / "test.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_chain_links_are_not_treated_as_duplicates(self):
        """Соседи одной ветви с шаблонным текстом — не дубли друг друга."""
        parent = chain_post("30.1", [])
        child = chain_post("30.2", ["30.1"])
        self.assertTrue(self.storage.add_post(parent))
        self.assertTrue(self.storage.add_post(child))
        self.assertEqual(self.storage.count(), 2)

    def test_near_duplicate_without_prereq_still_rejected_and_logged(self):
        # Пара 34.1/34.3 эмпирически проходит пороги антидубля
        # (title_ratio=0.61 ≥ 0.55, body_ratio=0.87 ≥ 0.85 — инцидент D-029).
        parent = chain_post("34.1", [])
        parent.meta.pop("prereq_ids")
        self.assertTrue(self.storage.add_post(parent))
        clone = chain_post("34.3", ["34.2"])
        clone.meta.pop("prereq_ids")
        with self.assertLogs("science_pulse.storage", level="WARNING"):
            self.assertFalse(self.storage.add_post(clone))

    def test_all_syllabus_topics_validate_and_add(self):
        """Покрытие: каждая тема силлабуса даёт валидный пост, который
        хранилище принимает (звено цепочки не режется антидублем)."""
        source = CurriculumCrawlerSource()
        topics = syllabus_topics()
        self.assertGreater(len(topics), 100)
        for topic in topics:
            post = source.post_for_topic(topic)
            self.assertEqual(post.validate(), [], f"{topic['section_num']}: {post.validate()}")
            self.assertTrue(self.storage.add_post(post), topic["section_num"])
        self.assertEqual(self.storage.count(), len(topics))


class ChainGapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config = Config(raw={"data_dir": "data", "dist_dir": "dist"}, root=root)
        self.storage = Storage(root / "test.db")
        self.pipeline = Pipeline(
            self.config, self.storage, EmptySources(), EmptyPublishers(self.storage)
        )

    def tearDown(self):
        self.temp.cleanup()

    def _seed_chain(self):
        """Фоновая цепочка 30.1 → 30.2 (30.2 опубликован) и пост 31.1,
        ждущий отсутствующего § 30.3 — ровно боевая картина инцидента."""
        self.storage.add_post(chain_post("30.1", []))
        second = chain_post("30.2", ["30.1"])
        self.storage.add_post(second)
        self.storage.mark_published(second.id)
        self.storage.add_post(chain_post("31.1", ["30.3"]))

    def test_missing_chain_sections_detects_gap(self):
        self._seed_chain()
        self.assertEqual(missing_chain_sections(self.storage), ["30.3"])

    def test_harvest_restores_gap_and_opens_next_link(self):
        self._seed_chain()
        self.assertIsNone(self.storage.get_post("cce4eb6d8bd93dcb"))  # § 30.3 отсутствует
        restored = self.pipeline._harvest_chain_gaps()
        self.assertEqual(restored, 1)
        self.assertEqual(missing_chain_sections(self.storage), [])
        restored_post = self.storage.get_post("cce4eb6d8bd93dcb")
        self.assertIsNotNone(restored_post)
        self.assertEqual(restored_post.title, "§ 30.3 Эффект Доплера")
        # Родитель § 30.2 опубликован → § 30.3 открыт к выпуску в ближайший слот.
        ready = self.storage.list_posts(status="ready", limit=100)
        open_titles = [p.title for p in open_posts(ready, published_ids(self.storage))]
        self.assertIn("§ 30.3 Эффект Доплера", open_titles)

    def test_harvest_restores_transitive_gap(self):
        """Восстановленное звено с отсутствующим родителем добирает его само."""
        self.storage.add_post(chain_post("31.1", ["30.3"]))
        self.assertEqual(missing_chain_sections(self.storage), ["30.3"])
        restored = self.pipeline._harvest_chain_gaps()
        # Каскад: 30.3 ← 30.2 ← 30.1 ← 29.3 ← … до корня силлабуса.
        self.assertGreaterEqual(restored, 3)
        self.assertEqual(missing_chain_sections(self.storage), [])

    def test_skipped_curriculum_is_consumed(self):
        """Тема, записанная добычей в skipped_curriculum, восстанавливается
        и убирается из списка пропусков."""
        self._seed_chain()
        self.storage.kv_set("skipped_curriculum", json.dumps(["30.3"], ensure_ascii=False))
        restored = self.pipeline._harvest_chain_gaps()
        self.assertEqual(restored, 1)
        self.assertEqual(json.loads(self.storage.kv_get("skipped_curriculum") or "[]"), [])


class ManagerSkippedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.config = Config(raw={"data_dir": "data", "dist_dir": "dist"}, root=root)
        self.storage = Storage(root / "test.db")
        self.manager = SourceManager(self.config, self.storage)
        self.manager.sources = {"curriculum": self.manager.sources["curriculum"]}

    def tearDown(self):
        self.temp.cleanup()

    def test_dropped_curriculum_topic_recorded_in_skipped(self):
        """Физика-тема, попавшая в окно добычи math-слота, не теряется:
        попадает в kv skipped_curriculum с WARNING в логе."""
        topics = syllabus_topics()
        idx = next(i for i, t in enumerate(topics) if t["section_num"] == "30.3")
        self.storage.kv_set("cycle:curriculum", idx)
        with self.assertLogs("science_pulse.sources.manager", level="WARNING"):
            posts = self.manager.fetch(limit_per_source=2, domains=["math"], include_offline=False)
        self.assertEqual(posts, [])
        skipped = json.loads(self.storage.kv_get("skipped_curriculum") or "[]")
        self.assertTrue(skipped, "отброшенные темы силлабуса должны быть записаны")
        for section in skipped:
            self.assertEqual(find_topic(section)["domain"], "physics")

    def test_full_domain_harvest_keeps_posts(self):
        """Контроль: в слоте всех доменов тот же window отдаёт посты."""
        topics = syllabus_topics()
        idx = next(i for i, t in enumerate(topics) if t["section_num"] == "30.3")
        self.storage.kv_set("cycle:curriculum", idx)
        posts = self.manager.fetch(limit_per_source=2, domains=None, include_offline=False)
        self.assertEqual(len(posts), 2)
        self.assertEqual(self.storage.kv_get("skipped_curriculum", ""), "")


if __name__ == "__main__":
    unittest.main()
