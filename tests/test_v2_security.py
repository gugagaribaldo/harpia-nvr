import test_support  # noqa: F401  (isolates data directories)
import base64
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from app import access, audit, http_api, media_tokens, secret_box, server, totp
from app.http_auth import AccountLockout
from test_live_streaming import CapturedHandler


class TempServer:
    """Run a test against a fresh database in a temporary directory."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original = (server.DATA_DIR, server.DB_PATH)
        server.DATA_DIR = Path(self.tmp.name)
        server.DB_PATH = Path(self.tmp.name) / "nvr.sqlite3"
        server.init_db()
        return self

    def __exit__(self, *exc):
        server.DATA_DIR, server.DB_PATH = self.original
        self.tmp.cleanup()


def camera_payload(name="Front"):
    return {
        "name": name,
        "rtsp_url": "rtsp://cam-user:cam-pass@192.0.2.10/stream1",
        "onvif_url": "http://onvif-user:onvif-pass@192.0.2.10/onvif/device_service",
    }


class AccessMatrixTests(unittest.TestCase):
    def test_unknown_routes_are_refused_by_default(self):
        self.assertEqual(access.authorize("admin", "GET", "/api/not-a-route"), (False, "unknown"))
        self.assertEqual(access.authorize("admin", "DELETE", "/api/status"), (False, "unknown"))

    def test_role_capabilities(self):
        cases = [
            ("viewer", "GET", "/live/abc/stream.m3u8", True),
            ("viewer", "GET", "/media/abc/20260101T000000.mp4", False),
            ("viewer", "GET", "/api/timeline", False),
            ("user", "GET", "/media/abc/20260101T000000.mp4", True),
            ("user", "POST", "/api/exports", True),
            ("user", "GET", "/api/audit", False),
            ("user", "POST", "/api/cameras/abc/time", False),
            ("user", "GET", "/api/cameras/abc/compatibility-report", False),
            ("admin", "GET", "/api/audit", True),
            ("admin", "POST", "/api/audit/purge", True),
            ("viewer", "POST", "/api/auth/password", True),
        ]
        for role, method, path, expected in cases:
            with self.subTest(role=role, path=path):
                self.assertEqual(access.authorize(role, method, path)[0], expected)

    def test_static_assets_need_only_a_session(self):
        self.assertTrue(access.authorize("viewer", "GET", "/app.js")[0])
        self.assertFalse(access.authorize("viewer", "POST", "/app.js")[0])


class MediaTokenTests(unittest.TestCase):
    def test_tokens_are_signed_and_expire(self):
        token = media_tokens.mint("secret", "ana", "digest", ttl_seconds=60, now=1000)
        self.assertEqual(media_tokens.parse("secret", token, now=1001)["username"], "ana")
        self.assertIsNone(media_tokens.parse("other", token, now=1001))
        self.assertIsNone(media_tokens.parse("secret", token, now=1061))
        tampered = token.rsplit(".", 1)[0] + ".AAAA"
        self.assertIsNone(media_tokens.parse("secret", tampered, now=1001))

    def test_token_dies_with_the_session(self):
        with TempServer():
            server.create_user("operator1", "operator-password", "user")
            session_id = server.create_session("operator1")
            token = server.mint_media_token("operator1", session_id)
            self.assertEqual(server.resolve_media_token(token), "operator1")
            server.delete_session(session_id)
            self.assertIsNone(server.resolve_media_token(token))

    def test_viewer_cannot_reach_recordings_with_any_token(self):
        with TempServer():
            server.create_user("viewer1", "viewer-password", "viewer")
            session_id = server.create_session("viewer1")
            token = server.mint_media_token("viewer1", session_id)
            handler = CapturedHandler()
            handler.command = "GET"
            handler.client_address = ("127.0.0.1", 1)
            allowed = handler.ensure_authorized(urlparse(f"/media/abc/20260101T000000.mp4?token={token}"))
            self.assertFalse(allowed)
            self.assertEqual(handler.status, 403)

    def test_integration_token_reaches_live_only(self):
        with TempServer():
            token = server.get_integration_token()
            for path, expected in [
                ("/live/abc/stream.m3u8", True),
                ("/media/abc/20260101T000000.mp4", False),
                ("/api/status", False),
            ]:
                with self.subTest(path=path):
                    handler = CapturedHandler()
                    handler.command = "GET"
                    handler.client_address = ("127.0.0.1", 1)
                    self.assertEqual(handler.ensure_authorized(urlparse(f"{path}?token={token}")), expected)


class SessionAndPasswordTests(unittest.TestCase):
    def test_sessions_are_stored_hashed(self):
        with TempServer():
            server.create_user("admin2", "admin-password-1", "admin")
            session_id = server.create_session("admin2")
            with server.db_conn() as conn:
                ids = [row["id"] for row in conn.execute("SELECT id FROM sessions")]
            self.assertNotIn(session_id, ids)
            self.assertEqual(server.current_session_user(session_id), "admin2")

    def test_legacy_plain_sessions_are_migrated_once(self):
        with TempServer():
            server.create_user("admin2", "admin-password-1", "admin")
            now = server.utcnow().isoformat()
            with server.db_conn() as conn:
                conn.execute("DELETE FROM app_settings WHERE key = 'sessions_hashed'")
                conn.execute(
                    "INSERT INTO sessions (id, username, created_at, last_seen_at, expires_at) VALUES ('raw-id', 'admin2', ?, ?, '2999-01-01T00:00:00+00:00')",
                    (now, now),
                )
            server.init_db()
            self.assertEqual(server.current_session_user("raw-id"), "admin2")
            server.init_db()
            self.assertEqual(server.current_session_user("raw-id"), "admin2")

    def test_role_change_and_password_reset_revoke_sessions(self):
        with TempServer():
            server.create_user("op1", "operator-password", "user")
            first = server.create_session("op1")
            server.update_user_role("op1", "viewer")
            self.assertEqual(server.revoke_user_sessions("op1"), 1)
            self.assertIsNone(server.current_session_user(first))
            second = server.create_session("op1")
            self.assertTrue(server.set_user_password("op1", "a-brand-new-password"))
            server.revoke_user_sessions("op1")
            self.assertIsNone(server.current_session_user(second))
            self.assertEqual(server.authenticate_user("op1", "a-brand-new-password"), "op1")


class LockoutTests(unittest.TestCase):
    def test_lockout_after_threshold_and_reset_on_success(self):
        now = [0.0]
        lockout = AccountLockout(threshold=3, lock_seconds=60, clock=lambda: now[0])
        self.assertFalse(lockout.failure("Ana"))
        self.assertFalse(lockout.failure("ana"))
        self.assertTrue(lockout.failure("ANA"))
        self.assertTrue(lockout.locked("ana"))
        now[0] = 61
        self.assertFalse(lockout.locked("ana"))
        lockout.failure("ana")
        lockout.success("ana")
        self.assertEqual(lockout.entries, {})

    def test_unknown_usernames_lock_the_same_way(self):
        lockout = AccountLockout(threshold=2)
        lockout.failure("ghost")
        lockout.failure("ghost")
        self.assertTrue(lockout.locked("ghost"))


class TotpTests(unittest.TestCase):
    def test_rfc6238_reference_vector(self):
        secret = base64.b32encode(b"12345678901234567890").decode()
        # RFC 6238 appendix B, SHA-1, T = 59 s -> 94287082 (last 6 digits).
        self.assertEqual(totp.code_at(secret, 59 // 30), "287082")

    def test_codes_cannot_be_replayed(self):
        secret = totp.new_secret()
        step = totp.current_step(1_000_000)
        code = totp.code_at(secret, step)
        self.assertEqual(totp.verify(secret, code, now=1_000_000), step)
        self.assertIsNone(totp.verify(secret, code, last_step=step, now=1_000_000))

    def test_enrollment_and_login_challenge(self):
        with TempServer():
            server.create_user("ana", "ana-password-123", "user")
            secret = server.begin_totp_enrollment("ana")
            self.assertFalse(server.user_totp_enabled("ana"))
            with server.db_conn() as conn:
                stored = conn.execute("SELECT totp_secret FROM users WHERE username = 'ana'").fetchone()[0]
            self.assertTrue(stored.startswith("enc:v1:"))
            code = totp.code_at(secret, totp.current_step())
            self.assertTrue(server.confirm_totp_enrollment("ana", code))
            self.assertTrue(server.user_totp_enabled("ana"))
            self.assertFalse(server.verify_user_totp("ana", code))  # replay
            challenge = server.issue_totp_challenge("ana")
            self.assertEqual(server.read_totp_challenge(challenge), "ana")
            self.assertIsNone(server.read_totp_challenge(challenge + "x"))


class SecretBoxTests(unittest.TestCase):
    def test_values_are_bound_to_their_field(self):
        box = secret_box.SecretBox(os.urandom(32))
        sealed = box.seal("cameras.rtsp_url", "rtsp://u:p@host/")
        self.assertTrue(sealed.startswith("enc:v1:"))
        self.assertEqual(box.open("cameras.rtsp_url", sealed), "rtsp://u:p@host/")
        with self.assertRaises(secret_box.SecretKeyError):
            box.open("cameras.ptz_url", sealed)

    def test_camera_credentials_are_encrypted_and_legacy_rows_migrated(self):
        with TempServer():
            camera = server.create_camera(camera_payload())
            with server.db_conn() as conn:
                row = conn.execute("SELECT rtsp_url, onvif_url FROM cameras").fetchone()
            self.assertNotIn("cam-pass", row["rtsp_url"])
            self.assertNotIn("onvif-pass", row["onvif_url"])
            self.assertIn("cam-pass", server.get_camera(camera["id"])["rtsp_url"])
            with server.db_conn() as conn:
                conn.execute("UPDATE cameras SET rtsp_url = 'rtsp://a:legacy@h/'")
            server.init_db()
            with server.db_conn() as conn:
                raw = conn.execute("SELECT rtsp_url FROM cameras").fetchone()[0]
            self.assertTrue(raw.startswith("enc:v1:"))
            self.assertEqual(server.get_camera(camera["id"])["rtsp_url"], "rtsp://a:legacy@h/")

    def test_wrong_key_is_detected_at_startup(self):
        with TempServer():
            with patch.dict(os.environ, {"NVR_SECRET_KEY": base64.b64encode(os.urandom(32)).decode()}):
                with self.assertRaises(secret_box.SecretKeyError):
                    server.init_db()


class CameraVisibilityTests(unittest.TestCase):
    def test_operator_payload_has_no_stream_or_control_endpoints(self):
        camera = {
            "id": "abc",
            "name": "Front",
            "rtsp_url": "rtsp://u:p@h/",
            "onvif_url": "http://u:p@h/",
            "ptz_url": "http://u:p@h/",
            "tapo_username": "owner",
            "tapo_host": "192.0.2.1",
            "ptz_features": ["move"],
        }
        operator = http_api.camera_for_role(camera, "user")
        for secret_field in ("rtsp_url", "onvif_url", "ptz_url", "tapo_username", "tapo_host"):
            self.assertNotIn(secret_field, operator)
        self.assertEqual(operator["ptz_features"], ["move"])
        self.assertIs(http_api.camera_for_role(camera, "admin"), camera)

    def test_camera_scope_limits_lists_and_requests(self):
        with TempServer():
            first = server.create_camera(camera_payload("Gate"))
            second = server.create_camera(camera_payload("Garage"))
            server.create_user("guard", "guard-password-1", "user")
            self.assertIsNone(server.user_camera_ids("guard"))
            server.set_user_camera_scope("guard", [first["id"]])
            visible = server.visible_cameras("guard", "user")
            self.assertEqual([camera["id"] for camera in visible], [first["id"]])
            self.assertTrue(server.user_can_access_camera("guard", "user", first["id"]))
            self.assertFalse(server.user_can_access_camera("guard", "user", second["id"]))
            self.assertTrue(server.user_can_access_camera("guard", "admin", second["id"]))

            session_id = server.create_session("guard")
            handler = CapturedHandler({"Cookie": f"harpia_nvr_session={session_id}"})
            handler.command = "POST"
            handler.client_address = ("127.0.0.1", 1)
            self.assertFalse(handler.ensure_authorized(urlparse(f"/api/cameras/{second['id']}/ptz")))
            self.assertEqual(handler.status, 403)

            server.set_user_camera_scope("guard", None)
            self.assertIsNone(server.user_camera_ids("guard"))


class AuditLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = [0.0]
        self.log = audit.AuditLog(Path(self.tmp.name) / "audit.sqlite3", clock=lambda: self.clock[0])
        self.log.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_ptz_gesture_coalesces_into_one_entry(self):
        for direction in ("left", "left", "up"):
            self.log.record("ptz.move", username="ana", target_id="cam1", details={"directions": [direction]})
            self.clock[0] += 1
        page = self.log.query()
        self.assertEqual(page["total"], 1)
        entry = page["entries"][0]
        self.assertEqual(entry["count"], 3)
        self.assertEqual(entry["details"]["directions"], ["left", "up"])

        self.clock[0] += 60
        self.log.record("ptz.move", username="ana", target_id="cam1", details={"directions": ["down"]})
        self.assertEqual(self.log.query()["total"], 2)

    def test_recording_view_tracks_the_watched_span(self):
        for moment in ("2026-12-01T10:01:00", "2026-12-01T10:00:00", "2026-12-01T10:05:00"):
            self.log.record("recording.view", username="ana", target_id="cam1", details={"from": moment, "to": moment})
        entry = self.log.query()["entries"][0]
        self.assertEqual(entry["details"]["from"], "2026-12-01T10:00:00")
        self.assertEqual(entry["details"]["to"], "2026-12-01T10:05:00")

    def test_filters_export_and_purge(self):
        self.log.record("auth.login", username="ana")
        self.log.record("auth.login_failed", username="=cmd()", result="failed")
        self.log.record("camera.deleted", username="admin", target_id="cam1", target_name="Gate")
        self.assertEqual(self.log.query(username="ana")["total"], 1)
        self.assertEqual(self.log.query(action="auth.")["total"], 2)
        self.assertEqual(self.log.query(text="Gate")["total"], 1)
        exported = self.log.export_csv()
        self.assertIn("'=cmd()", exported)  # formula injection neutralised
        self.assertEqual(self.log.purge(), 3)
        self.assertEqual(self.log.query()["total"], 0)

    def test_retention_is_validated_and_applied(self):
        with self.assertRaises(ValueError):
            self.log.set_retention_days(0)
        self.log.set_retention_days(30)
        self.assertEqual(self.log.retention_days(), 30)
        with self.log.conn() as conn:
            conn.execute(
                "INSERT INTO audit_log (created_at, action) VALUES ('2000-01-01T00:00:00+00:00', 'auth.login')"
            )
        self.log.record("auth.login", username="recent")
        self.assertEqual(self.log.apply_retention(), 1)
        self.assertEqual(self.log.query()["total"], 1)

    def test_login_flow_is_audited_end_to_end(self):
        with TempServer():
            server.create_user("ana", "ana-password-123", "user")
            handler = CapturedHandler({"User-Agent": "unit-test"})
            handler.client_address = ("192.0.2.7", 1)
            with patch.object(server, "account_lockout", AccountLockout(threshold=5)):
                http_api.handle_auth_login(handler, server, {"username": "ana", "password": "wrong"})
                self.assertEqual(handler.status, 401)
                handler = CapturedHandler({"User-Agent": "unit-test"})
                handler.client_address = ("192.0.2.7", 1)
                http_api.handle_auth_login(handler, server, {"username": "ana", "password": "ana-password-123"})
                self.assertEqual(handler.status, 200)
            entries = server.audit_log().query()["entries"]
            self.assertEqual([entry["action"] for entry in entries], ["auth.login", "auth.login_failed"])
            self.assertEqual(entries[0]["ip"], "192.0.2.7")
            self.assertEqual(entries[0]["user_agent"], "unit-test")


if __name__ == "__main__":
    unittest.main()
