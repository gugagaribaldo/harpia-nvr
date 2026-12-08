import test_support  # noqa: F401  (isolates data directories)
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from app import event_bus, http_api, notifications, server
from test_live_streaming import CapturedHandler


class EventBusTests(unittest.TestCase):
    def test_wait_returns_new_messages_and_times_out(self):
        bus = event_bus.EventBus()
        self.assertEqual(bus.wait(0, 0.01), [])
        bus.publish("camera_event", {"x": 1}, camera_id="a")
        messages = bus.wait(0, 0.01)
        self.assertEqual([m["kind"] for m in messages], ["camera_event"])
        self.assertEqual(bus.wait(messages[-1]["id"], 0.01), [])

    def test_waiters_wake_on_publish(self):
        bus = event_bus.EventBus()
        received = []
        thread = threading.Thread(target=lambda: received.extend(bus.wait(0, 2)))
        thread.start()
        bus.publish("status_changed")
        thread.join(2)
        self.assertEqual(len(received), 1)

    def test_visibility_rules(self):
        admin_only = {"audience": "admin", "camera_id": None}
        scoped = {"audience": "all", "camera_id": "cam2"}
        self.assertFalse(event_bus.visible_to(admin_only, role="user", camera_ids=None))
        self.assertTrue(event_bus.visible_to(admin_only, role="admin", camera_ids=None))
        self.assertFalse(event_bus.visible_to(scoped, role="user", camera_ids={"cam1"}))
        self.assertTrue(event_bus.visible_to(scoped, role="user", camera_ids=None))


class NotificationTests(unittest.TestCase):
    def test_normalize_validates_and_keeps_secrets_when_blank(self):
        first = notifications.normalize(
            {
                "enabled": True,
                "channels": [
                    {"id": "t", "type": "telegram", "chat_id": "42", "bot_token": "123:abc"},
                    {"id": "n", "type": "ntfy", "url": "https://ntfy.sh", "topic": "gate"},
                ],
            }
        )
        second = notifications.normalize(
            {"channels": [{"id": "t", "type": "telegram", "chat_id": "42", "bot_token": ""}]},
            first,
        )
        self.assertEqual(second["channels"][0]["bot_token"], "123:abc")
        view = notifications.redacted(second)
        self.assertNotIn("bot_token", view["channels"][0])
        self.assertTrue(view["channels"][0]["bot_token_set"])
        for bad in (
            {"channels": [{"type": "webhook", "url": "file:///etc/passwd"}]},
            {"channels": [{"type": "webhook", "url": "http://user:pw@host/"}]},
            {"channels": [{"type": "ntfy", "url": "https://ntfy.sh", "topic": "a/b"}]},
            {"channels": [{"type": "sms"}]},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                notifications.normalize(bad)

    def test_requests_for_each_channel(self):
        alert = {"trigger": "camera_problem", "title": "Gate", "message": "Recorder exited.", "level": "error", "at": "now", "link": "/#events"}
        hook = notifications.build_request({"type": "webhook", "url": "https://hook.example/x", "secret": "s"}, alert)
        self.assertEqual(hook.get_header("Authorization"), "Bearer s")
        self.assertEqual(json.loads(hook.data)["trigger"], "camera_problem")
        ntfy = notifications.build_request({"type": "ntfy", "url": "https://ntfy.sh/", "topic": "gate"}, alert)
        self.assertEqual(ntfy.full_url, "https://ntfy.sh/gate")
        self.assertEqual(ntfy.get_header("Priority"), "high")
        telegram = notifications.build_request({"type": "telegram", "bot_token": "1:a", "chat_id": "9"}, alert)
        self.assertTrue(telegram.full_url.startswith("https://api.telegram.org/bot1:a/"))

    def test_cooldown_and_disabled_settings(self):
        clock = [0.0]
        settings = {"enabled": True, "cooldown_minutes": 10, "triggers": {"camera_problem": True}, "channels": []}
        notifier = notifications.Notifier(lambda: settings, clock=lambda: clock[0])
        self.assertTrue(notifier.notify("camera_problem", "t", "m", camera_id="a"))
        self.assertFalse(notifier.notify("camera_problem", "t", "m", camera_id="a"))
        self.assertTrue(notifier.notify("camera_problem", "t", "m", camera_id="b"))
        clock[0] = 601
        self.assertTrue(notifier.notify("camera_problem", "t", "m", camera_id="a"))
        settings["enabled"] = False
        self.assertFalse(notifier.notify("camera_problem", "t", "m", camera_id="c"))

    def test_settings_are_sealed_at_rest(self):
        with tempfile.TemporaryDirectory() as directory:
            original = (server.DATA_DIR, server.DB_PATH)
            server.DATA_DIR = Path(directory)
            server.DB_PATH = Path(directory) / "nvr.sqlite3"
            try:
                server.init_db()
                server.save_notification_settings(
                    {"enabled": True, "channels": [{"type": "telegram", "chat_id": "1", "bot_token": "999:secret"}]}
                )
                with server.db_conn() as conn:
                    raw = conn.execute("SELECT value FROM app_settings WHERE key = 'notifications'").fetchone()[0]
                self.assertNotIn("999:secret", raw)
                self.assertEqual(server.load_notification_settings()["channels"][0]["bot_token"], "999:secret")
            finally:
                server.DATA_DIR, server.DB_PATH = original


class StreamAndFeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = (server.DATA_DIR, server.DB_PATH)
        server.DATA_DIR = Path(self.tmp.name)
        server.DB_PATH = Path(self.tmp.name) / "nvr.sqlite3"
        server.init_db()
        self.gate = server.create_camera({"name": "Gate", "rtsp_url": "rtsp://192.0.2.1/a"})
        self.yard = server.create_camera({"name": "Yard", "rtsp_url": "rtsp://192.0.2.2/a"})
        server.create_user("guard", "guard-password-1", "user")
        server.set_user_camera_scope("guard", [self.gate["id"]])

    def tearDown(self):
        server.DATA_DIR, server.DB_PATH = self.original
        self.tmp.cleanup()

    def handler_for(self, username, role):
        session_id = server.create_session(username)
        handler = CapturedHandler({"Cookie": f"harpia_nvr_session={session_id}"})
        handler.command = "GET"
        handler.client_address = ("127.0.0.1", 1)
        handler._auth_user = username
        handler._auth_role = role
        handler._auth_via = "session"
        return handler

    def test_events_feed_respects_camera_scope(self):
        server.add_event(self.gate["id"], "warn", "Recorder exited.")
        server.add_event(self.yard["id"], "warn", "Recorder exited.")
        handler = self.handler_for("guard", "user")
        http_api.handle_events_feed(handler, server, {})
        body = json.loads(handler.wfile.getvalue())
        self.assertEqual([event["camera_name"] for event in body["events"]], ["Gate"])
        handler = self.handler_for("guard", "user")
        http_api.handle_events_feed(handler, server, {"camera_id": [self.yard["id"]]})
        self.assertEqual(handler.status, 404)

    def test_stream_sends_only_visible_events(self):
        start = server.bus.latest()
        server.add_event(self.yard["id"], "error", "Could not start FFmpeg: boom")
        server.add_event(self.gate["id"], "error", "Could not start FFmpeg: boom")
        handler = self.handler_for("guard", "user")
        with patch.object(http_api, "SSE_MAX_SECONDS", 0.2), patch.object(http_api, "SSE_HEARTBEAT_SECONDS", 0.05):
            http_api.handle_event_stream(handler, server, {"after": [str(start)]})
        text = handler.wfile.getvalue().decode()
        self.assertIn("event: camera_event", text)
        self.assertIn(self.gate["id"], text)
        self.assertNotIn(self.yard["id"], text)
        self.assertEqual(handler.response_headers["Content-Type"], "text/event-stream; charset=utf-8")

    def test_events_are_kept_beyond_the_old_fifty_limit(self):
        for index in range(80):
            server.add_event(self.gate["id"], "info", f"event {index}")
        with server.db_conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM recorder_events WHERE camera_id = ?", (self.gate["id"],)).fetchone()[0]
        self.assertEqual(count, 80)

    def test_health_snapshot(self):
        health = server.system_health()
        self.assertEqual(health["cameras"]["total"], 2)
        self.assertEqual(health["security"]["key_source"], "data volume")
        self.assertTrue(any("NVR_SECRET_KEY" in warning for warning in health["warnings"]))


if __name__ == "__main__":
    unittest.main()
