"""Тесты алертов оператору (D-030): best-effort, никогда не ломают pipeline."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from science_pulse.alerts import send_admin_alert
from science_pulse.config import Config
from science_pulse.pipeline import Pipeline
from science_pulse.storage import Storage
from tests.test_chain_healing import EmptyPublishers, EmptySources


def fake_response(ok=True):
    response = mock.Mock()
    response.json.return_value = {"ok": ok} if ok else {"ok": False, "description": "Bad Request"}
    return response


class SendAdminAlertTests(unittest.TestCase):
    def setUp(self):
        self.config = Config(raw={"telegram": {"admin_chat_id": "123"}})

    def test_no_tokens_skips_without_http(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            post = mock.Mock()
            self.assertFalse(send_admin_alert(self.config, "test", http_post=post))
            post.assert_not_called()

    def test_send_success(self):
        env = {"TG_BOT_TOKEN": "token123", "TG_ADMIN_CHAT_ID": "123"}
        with mock.patch.dict(os.environ, env, clear=True):
            post = mock.Mock(return_value=fake_response(ok=True))
            self.assertTrue(send_admin_alert(self.config, "Привет", http_post=post))
            post.assert_called_once()
            url = post.call_args[0][0]
            self.assertEqual(url, "https://api.telegram.org/bottoken123/sendMessage")
            self.assertEqual(post.call_args[1]["data"]["chat_id"], "123")
            self.assertEqual(post.call_args[1]["data"]["text"], "Привет")

    def test_network_error_is_swallowed(self):
        env = {"TG_BOT_TOKEN": "token123", "TG_ADMIN_CHAT_ID": "123"}
        with mock.patch.dict(os.environ, env, clear=True):
            post = mock.Mock(side_effect=ConnectionError("network down"))
            self.assertFalse(send_admin_alert(self.config, "test", http_post=post))

    def test_api_error_returns_false(self):
        env = {"TG_BOT_TOKEN": "token123", "TG_ADMIN_CHAT_ID": "123"}
        with mock.patch.dict(os.environ, env, clear=True):
            post = mock.Mock(return_value=fake_response(ok=False))
            self.assertFalse(send_admin_alert(self.config, "test", http_post=post))


class ChainGapAlertTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.env = mock.patch.dict(
            os.environ,
            {"TG_BOT_TOKEN": "token123", "TG_ADMIN_CHAT_ID": "123"},
            clear=True,
        )
        self.env.start()
        self.config = Config(raw={"data_dir": "data", "dist_dir": "dist"}, root=root)
        self.storage = Storage(root / "test.db")
        self.pipeline = Pipeline(
            self.config, self.storage, EmptySources(), EmptyPublishers(self.storage)
        )
        self.post = mock.Mock(return_value=fake_response(ok=True))
        self.patcher = mock.patch("science_pulse.alerts.requests.post", self.post)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.env.stop()
        self.temp.cleanup()

    def test_alert_once_per_section(self):
        self.pipeline._alert_chain_gaps(["30.3"])
        self.assertEqual(self.post.call_count, 1)
        text = self.post.call_args[1]["data"]["text"]
        self.assertIn("30.3", text)
        self.assertEqual(self.storage.kv_get("alert_gap_30.3"), "1")
        # Повторный алерт по тому же звену не шлёт.
        self.pipeline._alert_chain_gaps(["30.3"])
        self.assertEqual(self.post.call_count, 1)

    def test_new_section_alerts_separately(self):
        self.pipeline._alert_chain_gaps(["30.3"])
        self.pipeline._alert_chain_gaps(["30.3", "34.3"])
        self.assertEqual(self.post.call_count, 2)
        text = self.post.call_args[1]["data"]["text"]
        self.assertIn("34.3", text)
        self.assertNotIn("30.3", text.replace("alert_gap", ""))

    def test_alert_failure_does_not_break_pipeline(self):
        self.post.side_effect = ConnectionError("network down")
        # Не должно бросать исключение.
        self.pipeline._alert_chain_gaps(["30.3"])
        self.assertEqual(self.storage.kv_get("alert_gap_30.3"), "1")

    def test_harvest_restores_gap_and_alerts(self):
        from tests.test_chain_healing import chain_post

        self.storage.add_post(chain_post("31.1", ["30.3"]))
        restored = self.pipeline._harvest_chain_gaps()
        self.assertGreaterEqual(restored, 1)
        self.assertEqual(self.post.call_count, 1)
        self.assertIn("30.3", self.post.call_args[1]["data"]["text"])


if __name__ == "__main__":
    unittest.main()
