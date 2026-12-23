"""D-034 (шаг 3): условная досылка ссылок в Threads-реплаи.

Контрактные тесты без сети:
- replies 0 и 2 -> реплай со ссылками не вызывается;
- replies 3 -> ровно один реплай + флаг threads_link_replied записан;
- повторный прогон при replies 5 -> дубль не отправляется;
- ошибка API метрик (status="error") -> без исключений, реплай не уходит;
- пост старше 48ч -> реплай не уходит;
- шаблон подводки детерминирован (один post_id -> один шаблон).

Поведение публикатора (только основной пост без авто-реплея) проверяется
в tests/test_threads_launch.py::test_growth_chain_when_enabled.
"""

import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from science_pulse.config import Config
from science_pulse.link_reply import (
    FLAG_KEY,
    parse_published_at,
    render_reply,
    run_link_reply_pass,
    template_for,
)
from science_pulse.metrics import MetricsSample
from science_pulse.models import Post, PublishResult
from science_pulse.storage import Storage


def make_post():
    return Post(
        id="p1",
        domain="physics",
        title="Квантовый осциллятор",
        hook="Как устроен спектр?",
        body="Спектр квантуется: каждая орбита имеет свою энергию.",
        formula_latex="E_n=\\hbar\\omega(n+1/2)",
        formula_plain="E_n = hbar*omega*(n+1/2)",
        source_name="test",
    )


class FakePublisher:
    """Публикатор-заглушка: записывает отправленные реплаи."""

    def __init__(self, available: bool = True):
        self._available = available
        self.sent = []

    def available(self) -> bool:
        return self._available

    def publish_text_reply(self, parent_id, text):
        self.sent.append({"parent_id": parent_id, "text": text})
        return PublishResult(platform="threads", ok=True, external_id="reply-1")


class LinkReplyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(
            raw={
                "data_dir": "data",
                "dist_dir": "dist",
                "site_base_url": "https://example.org",
                "telegram": {"channel_id": "@newmathphys"},
            },
            root=self.root,
        )
        self.config.ensure_dirs()
        self.storage = Storage(self.config.db_path)
        self.post = make_post()
        self.storage.add_post(self.post)
        self.storage.mark_published(self.post.id)
        self.storage.record_publication(
            self.post.id,
            PublishResult(platform="threads", ok=True, external_id="t-parent"),
        )
        self.publisher = FakePublisher()

    def tearDown(self):
        self.temp.cleanup()

    def _sample(self, replies: int, status: str = "ok") -> MetricsSample:
        return MetricsSample(
            post_id=self.post.id, platform="threads",
            views=100, likes=9, replies=replies, status=status,
            error="API down" if status == "error" else "",
        )

    def _run(self, samples):
        return run_link_reply_pass(self.config, self.storage, samples, publisher=self.publisher)

    def test_no_reply_below_threshold(self):
        for replies in (0, 2):
            summary = self._run([self._sample(replies)])
            self.assertEqual(summary["sent"], 0)
            self.assertEqual(self.publisher.sent, [])
            self.assertIsNone(self.storage.get_post(self.post.id).meta.get(FLAG_KEY))

    def test_reply_at_threshold_and_flag_written(self):
        summary = self._run([self._sample(3)])
        self.assertEqual(summary["sent"], 1)
        self.assertEqual(len(self.publisher.sent), 1)
        sent = self.publisher.sent[0]
        self.assertEqual(sent["parent_id"], "t-parent")
        self.assertIn("example.org", sent["text"])
        self.assertIn("t.me/newmathphys", sent["text"])
        self.assertIn("physics", sent["text"])
        self.assertIsNotNone(self.storage.get_post(self.post.id).meta.get(FLAG_KEY))

    def test_no_duplicate_on_second_run(self):
        self._run([self._sample(5)])
        self._run([self._sample(5)])
        self.assertEqual(len(self.publisher.sent), 1)

    def test_metrics_error_sends_nothing(self):
        summary = self._run([self._sample(5, status="error")])
        self.assertEqual(summary["candidates"], 0)
        self.assertEqual(self.publisher.sent, [])

    def test_old_post_skipped(self):
        with sqlite3.connect(self.config.db_path) as connection:
            connection.execute(
                "UPDATE posts SET published_at = ? WHERE id = ?",
                ("2020-01-01T00:00:00+00:00", self.post.id),
            )
        summary = self._run([self._sample(5)])
        self.assertEqual(summary["sent"], 0)
        self.assertEqual(self.publisher.sent, [])

    def test_publisher_unavailable_sends_nothing(self):
        publisher = FakePublisher(available=False)
        summary = run_link_reply_pass(
            self.config, self.storage, [self._sample(5)], publisher=publisher
        )
        self.assertEqual(summary["sent"], 0)
        self.assertEqual(publisher.sent, [])

    def test_template_deterministic(self):
        self.assertEqual(template_for("p1"), template_for("p1"))
        texts = {template_for(f"post-{i}") for i in range(50)}
        self.assertGreater(len(texts), 1)  # вариативность между разными постами

    def test_render_reply_drops_empty_link_lines(self):
        post = make_post()
        text = render_reply(template_for(post.id), post, "", "https://t.me/newmathphys")
        self.assertNotIn("example.org", text)
        self.assertIn("t.me/newmathphys", text)
        self.assertTrue(all(not line.rstrip().endswith(":") for line in text.splitlines()))
        self.assertEqual(render_reply(template_for(post.id), post, "", ""), "")

    def test_parse_published_at_robust(self):
        self.assertIsNone(parse_published_at(""))
        self.assertIsNone(parse_published_at("битая дата"))
        parsed = parse_published_at("2026-12-20T10:00:00+00:00")
        self.assertEqual(parsed.tzinfo, timezone.utc)
        parsed_z = parse_published_at("2026-12-20T10:00:00Z")
        self.assertEqual(parsed_z, parsed)


if __name__ == "__main__":
    unittest.main()
