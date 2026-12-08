import test_support  # noqa: F401  (isolates data directories)
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

from app import http_api, playback, server
from test_live_streaming import CapturedHandler


def make_segment(root, start, seconds, size=1024):
    path = Path(root) / start.strftime("%Y%m%dT%H%M%S.mp4")
    path.write_bytes(b"\0" * size)
    end = time.mktime((start + timedelta(seconds=seconds)).timetuple())
    os.utime(path, (end, end))
    return path


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_spans_merge_contiguous_segments_and_show_gaps(self):
        day = datetime(2026, 12, 1)
        for minute in (0, 1, 2):
            make_segment(self.root, day + timedelta(hours=10, minutes=minute), 60)
        make_segment(self.root, day + timedelta(hours=11), 60)
        (self.root / "notes.txt").write_text("ignored")
        timeline = playback.day_timeline(self.root, "2026-12-01", 60)
        self.assertEqual(len(timeline["segments"]), 4)
        self.assertEqual(timeline["spans"], [[36000.0, 36180.0], [39600.0, 39660.0]])
        self.assertEqual(timeline["recorded_seconds"], 240.0)

    def test_segment_crossing_midnight_appears_on_both_days(self):
        make_segment(self.root, datetime(2026, 12, 1, 23, 59, 30), 60)
        self.assertEqual(len(playback.day_timeline(self.root, "2026-12-01", 60)["segments"]), 1)
        next_day = playback.day_timeline(self.root, "2026-12-02", 60)
        self.assertEqual(len(next_day["segments"]), 1)
        self.assertEqual(next_day["segments"][0]["offset"], -30.0)
        self.assertEqual(next_day["spans"], [[0, 30.0]])

    def test_unreasonable_mtime_falls_back_to_nominal_length(self):
        path = make_segment(self.root, datetime(2026, 12, 1, 8), 60)
        os.utime(path, (0, 0))
        segment = playback.day_timeline(self.root, "2026-12-01", 60)["segments"][0]
        self.assertEqual(segment["duration"], 60)

    def test_calendar_and_range(self):
        make_segment(self.root, datetime(2026, 11, 30, 23, 0), 60)
        make_segment(self.root, datetime(2026, 12, 1, 8, 0), 60)
        make_segment(self.root, datetime(2026, 12, 3, 8, 0), 60)
        days = playback.recording_days(self.root, "2026-12", 60)
        self.assertEqual(days["days"], {"2026-12-01": 60, "2026-12-03": 60})
        self.assertEqual(playback.recording_range(self.root)["first"], "2026-11-30T23:00:00")

    def test_rejects_bad_dates(self):
        for value in ("2026-13-01", "../etc", ""):
            with self.assertRaises(ValueError):
                playback.day_timeline(self.root, value, 60)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "cam"
        self.root.mkdir()
        self.exports_dir = Path(self.tmp.name) / "exports"
        self.commands = []

        def runner(command, **kwargs):
            self.commands.append(command)
            Path(command[-1]).write_bytes(b"clip")
            listing = Path(command[command.index("-i") + 1]).read_text()
            self.listing = listing
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        self.store = playback.ExportStore(lambda: self.exports_dir, runner=runner)

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_uses_copy_and_in_out_points(self):
        day = datetime(2026, 12, 1, 10)
        for minute in range(3):
            make_segment(self.root, day + timedelta(minutes=minute), 60)
        info = self.store.create(
            {"id": "cam1", "name": "Gate"},
            self.root,
            day + timedelta(seconds=30),
            day + timedelta(minutes=2, seconds=15),
            "ana",
            60,
        )
        command = self.commands[0]
        self.assertIn("copy", command)
        self.assertEqual(command[command.index("-protocol_whitelist") + 1], "file")
        self.assertIn("inpoint 30.000", self.listing)
        self.assertIn("outpoint 15.000", self.listing)
        self.assertEqual(self.listing.count("file '"), 3)
        found, path = self.store.get(info["id"])
        self.assertEqual(found["owner"], "ana")
        self.assertEqual(path.read_bytes(), b"clip")

    def test_export_limits(self):
        start = datetime(2026, 12, 1, 10)
        with self.assertRaises(ValueError):
            self.store.create({"id": "c"}, self.root, start, start, "ana", 60)
        with self.assertRaises(ValueError):
            self.store.create({"id": "c"}, self.root, start, start + timedelta(hours=3), "ana", 60)
        with self.assertRaises(ValueError):
            self.store.create({"id": "c"}, self.root, start, start + timedelta(minutes=5), "ana", 60)

    def test_expired_exports_are_removed(self):
        make_segment(self.root, datetime(2026, 12, 1, 10), 60)
        info = self.store.create(
            {"id": "cam1"},
            self.root,
            datetime(2026, 12, 1, 10),
            datetime(2026, 12, 1, 10, 0, 30),
            "ana",
            60,
        )
        self.assertEqual(self.store.cleanup(now=info["expires"] + 1), 2)
        self.assertEqual(self.store.get(info["id"]), (None, None))
        self.assertEqual(self.store.get("../../etc/passwd"), (None, None))

    def test_only_the_owner_or_an_admin_downloads_an_export(self):
        make_segment(self.root, datetime(2026, 12, 1, 10), 60)
        info = self.store.create(
            {"id": "cam1", "name": "Gate"},
            self.root,
            datetime(2026, 12, 1, 10),
            datetime(2026, 12, 1, 10, 0, 30),
            "ana",
            60,
        )
        app = SimpleNamespace(
            exports=self.store,
            audit_record=lambda *args, **kwargs: None,
        )
        for user, role, status in (("ana", "user", 200), ("bob", "user", 404), ("root", "admin", 200)):
            with self.subTest(user=user):
                handler = CapturedHandler()
                handler.command = "GET"
                handler._auth_user = user
                handler._auth_role = role
                handler.send_error = lambda code, *a: setattr(handler, "status", int(code))
                http_api.handle_export_download(handler, app, urlparse(f"/export/{info['id']}.mp4"))
                self.assertEqual(handler.status, status)


class TimelineApiTests(unittest.TestCase):
    def test_timeline_endpoint_includes_events_in_local_time(self):
        with tempfile.TemporaryDirectory() as directory:
            original = (server.DATA_DIR, server.DB_PATH, server.RECORDINGS_DIR)
            server.DATA_DIR = Path(directory)
            server.DB_PATH = Path(directory) / "nvr.sqlite3"
            server.RECORDINGS_DIR = Path(directory) / "recordings"
            try:
                server.init_db()
                camera = server.create_camera({"name": "Gate", "rtsp_url": "rtsp://192.0.2.1/stream"})
                root = server.camera_dir(camera)
                root.mkdir(parents=True, exist_ok=True)
                day = datetime(2026, 12, 1)
                make_segment(root, day + timedelta(hours=9), 60)
                moment = (day + timedelta(hours=9, seconds=20)).astimezone()
                with server.db_conn() as conn:
                    conn.execute(
                        "INSERT INTO recorder_events (camera_id, level, message, created_at) VALUES (?, 'warn', 'motion', ?)",
                        (camera["id"], moment.astimezone(tz=__import__("datetime").timezone.utc).isoformat()),
                    )
                timeline = server.camera_timeline(camera, "2026-12-01")
                self.assertEqual(timeline["spans"], [[32400.0, 32460.0]])
                self.assertEqual(timeline["events"][0]["offset"], 32420.0)
                self.assertEqual(timeline["events"][0]["time"], "2026-12-01T09:00:20")
            finally:
                server.DATA_DIR, server.DB_PATH, server.RECORDINGS_DIR = original


if __name__ == "__main__":
    unittest.main()
