import unittest
from pathlib import Path
import tempfile
from unittest import mock

from science_pulse.config import Config
from science_pulse.sources import onthisday as otd


class FakeHttp:
    """Герметичный HTTP: отдаёт заготовленные ответы по URL, без сети (D-012)."""

    def __init__(self, events=None, births=None):
        self.events = events or []
        self.births = births or []

    def get_json(self, url, **kwargs):
        if "/births/" in url:
            return {"births": self.births}
        return {"events": self.events}


EINSTEIN_BIRTH = {
    "year": 1879,
    "text": "Альберт Эйнштейн (ум. 1955), немецкий физик-теоретик, автор теории относительности.",
}


class OnThisDayTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = Config(raw={"data_dir": "data"}, root=Path(self.temp.name))
        self.config.ensure_dirs()

    def tearDown(self):
        self.temp.cleanup()

    def _source(self, http):
        return otd.OnThisDaySource(self.config, http=http)

    def test_einstein_birthday_builds_valid_post(self):
        """День рождения учёного канона → пост с формулой узла канона."""
        http = FakeHttp(births=[EINSTEIN_BIRTH])
        with mock.patch.object(otd, "_today", return_value=(3, 14)):
            posts = self._source(http).fetch(limit=2)
        self.assertEqual(len(posts), 1)
        post = posts[0]
        self.assertEqual(post.meta.get("canon_id"), "einstein_relativity")
        self.assertTrue(post.formula_latex)
        self.assertEqual(post.validate(), [])
        self.assertEqual(post.tier, "online")

    def test_deterministic_id_per_day_and_node(self):
        http = FakeHttp(births=[EINSTEIN_BIRTH])
        with mock.patch.object(otd, "_today", return_value=(3, 14)):
            first = self._source(http).fetch(limit=2)
            second = self._source(http).fetch(limit=2)
        self.assertEqual([p.id for p in first], [p.id for p in second])

    def test_quiet_day_returns_empty_without_formula_loss(self):
        with mock.patch.object(otd, "_today", return_value=(1, 1)):
            posts = self._source(FakeHttp()).fetch(limit=2)
        self.assertEqual(posts, [])

    def test_non_science_event_skipped(self):
        """Событие без науки и без учёного канона не превращается в пост."""
        http = FakeHttp(events=[{"year": 1999, "text": "В городе открыли новый мост."}])
        with mock.patch.object(otd, "_today", return_value=(3, 14)):
            self.assertEqual(self._source(http).fetch(limit=2), [])


if __name__ == "__main__":
    unittest.main()
