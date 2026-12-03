import unittest
from pathlib import Path
import tempfile

from science_pulse.config import Config
from science_pulse.publishers.base import build_caption
from science_pulse.sources.lab import LABS, LabSource
from science_pulse.standards import brackets_balanced


class LabSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(
            raw={"data_dir": "data", "dist_dir": "dist"}, root=Path(self.temp.name)
        )
        self.config.ensure_dirs()
        self.source = LabSource(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def test_all_labs_produce_valid_posts(self):
        """Каждый стенд даёт пост с формулой и измеренным числом из прогона."""
        for cycle in range(len(LABS)):
            posts = self.source.fetch(limit=1, cycle=cycle)
            self.assertEqual(len(posts), 1, f"стенд #{cycle} не дал пост")
            post = posts[0]
            self.assertEqual(post.validate(), [], post.title)
            self.assertTrue(post.has_verifiable_math, post.title)
            self.assertTrue(post.meta.get("measured"), post.title)
            self.assertEqual(post.meta.get("simulation"), list(LABS)[cycle])

    def test_measured_value_reaches_caption(self):
        post = self.source.fetch(limit=1, cycle=0)[0]
        caption = build_caption(post, limit=1020, html=True)
        self.assertIn("Прогон стенда", caption)
        self.assertTrue(brackets_balanced(caption)[0], caption)

    def test_deterministic_ids(self):
        first = self.source.fetch(limit=2, cycle=0)
        second = self.source.fetch(limit=2, cycle=0)
        self.assertEqual([post.id for post in first], [post.id for post in second])

    def test_no_network_needed(self):
        """Стенды считаются локально: источник доступен без сети."""
        self.assertTrue(self.source.available())
        self.assertEqual(self.source.summary()["labs"], len(LABS))


if __name__ == "__main__":
    unittest.main()
