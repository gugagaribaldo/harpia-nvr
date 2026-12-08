import json
import mimetypes
import re
import select
import shutil
import socket
import subprocess
import time
from http import HTTPStatus
from urllib import error as urllib_error, request as urllib_request
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse


def do_GET(handler, app):
    parsed = urlparse(handler.path)
    if not handler.ensure_authorized(parsed):
        return

    if (
        parsed.path == "/login.html"
        and handler.auth_user()
        and not app.setup_required()
    ):
        handler.redirect("/")
        return

    if parsed.path.startswith("/api/"):
        handler.handle_api_get(parsed)
        return
    if parsed.path.startswith("/go2rtc/"):
        handler.handle_go2rtc_proxy(parsed)
        return
    if parsed.path.startswith("/ha/"):
        handler.handle_home_assistant(parsed)
        return
    if parsed.path.startswith("/live/"):
        handler.handle_live_hls(parsed)
        return
    if parsed.path.startswith("/media/"):
        handler.handle_media(parsed.path)
        return
    if parsed.path.startswith("/export/"):
        handle_export_download(handler, app, parsed)
        return
    handler.serve_static(parsed.path)


def do_HEAD(handler, app):
    parsed = urlparse(handler.path)
    if not handler.ensure_authorized(parsed):
        return

    if parsed.path.startswith("/ha/"):
        handler.handle_home_assistant_head(parsed)
        return
    if parsed.path.startswith("/live/"):
        handler.handle_live_hls_head(parsed)
        return
    if parsed.path.startswith("/media/"):
        handler.handle_media(
            parsed.path,
            head_only=True,
        )
        return
    if parsed.path.startswith("/export/"):
        handle_export_download(handler, app, parsed, head_only=True)
        return
    if parsed.path.startswith("/api/"):
        handler.send_response(
            HTTPStatus.METHOD_NOT_ALLOWED
        )
        handler.send_header(
            "Content-Length", "0"
        )
        handler.end_headers()
        return
    if parsed.path.startswith("/go2rtc/"):
        handler.handle_go2rtc_proxy(
            parsed,
            head_only=True,
        )
        return
    handler.serve_static(
        parsed.path,
        head_only=True,
    )


def do_POST(handler, app):
    if not handler.ensure_same_origin():
        return

    parsed = urlparse(handler.path)
    if not handler.ensure_authorized(parsed):
        return

    if (
        parsed.path
        in (
            "/api/auth/login",
            "/api/auth/setup",
            "/api/auth/totp",
        )
        and not app.login_limiter.allow(
            handler.client_address[0]
        )
    ):
        handler.send_json(
            {
                "error": (
                    "Too many login attempts. "
                    "Try again in a minute."
                )
            },
            HTTPStatus.TOO_MANY_REQUESTS,
            headers={"Retry-After": "60"},
        )
        return

    try:
        payload = app.parse_json_body(handler)
    except ValueError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return

    if parsed.path == "/api/auth/setup":
        handler.handle_auth_setup(payload)
        return
    if parsed.path == "/api/auth/login":
        handler.handle_auth_login(payload)
        return
    if parsed.path == "/api/auth/totp":
        handler.handle_auth_totp(payload)
        return
    if parsed.path == "/api/auth/logout":
        app.audit_record(handler, "auth.logout")
        app.delete_session(
            handler.session_id()
        )
        handler.send_json(
            {"ok": True},
            headers=handler.expired_session_cookies(),
        )
        return
    if parsed.path == "/api/auth/password":
        handle_change_own_password(handler, app, payload)
        return
    match = re.fullmatch(r"/api/auth/totp/(setup|enable|disable)", parsed.path)
    if match:
        handle_totp_self(handler, app, match.group(1), payload)
        return

    if parsed.path == "/api/apps/events":
        handler.handle_app_event(payload)
        return

    if parsed.path == "/api/cameras":
        try:
            camera = app.create_camera(payload)
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return
        app.audit_record(
            handler,
            "camera.created",
            target_type="camera",
            target_id=camera["id"],
            target_name=camera.get("name", ""),
        )
        handler.send_json(
            camera,
            HTTPStatus.CREATED,
        )
        return

    if parsed.path == "/api/onvif/discover":
        handler.handle_onvif_discovery(
            payload
        )
        return

    match = re.match(
        (
            r"^/api/cameras/([a-f0-9]+)/"
            r"(onvif/discover|compatibility)$"
        ),
        parsed.path,
    )
    if match:
        if match.group(2) == "onvif/discover":
            handler.handle_camera_onvif_discovery(
                match.group(1),
                payload,
            )
        else:
            handler.handle_camera_compatibility(
                match.group(1)
            )
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)/ptz$",
        parsed.path,
    )
    if match:
        handler.handle_camera_ptz(
            match.group(1),
            payload,
        )
        return

    match = re.match(
        (
            r"^/api/cameras/([a-f0-9]+)/"
            r"tapo/(probe|control)$"
        ),
        parsed.path,
    )
    if match:
        handler.handle_camera_tapo(
            match.group(1),
            match.group(2),
            payload,
        )
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)/time$",
        parsed.path,
    )
    if match:
        handler.handle_camera_time(
            match.group(1),
            payload,
        )
        return

    match = re.match(
        (
            r"^/api/cameras/([a-f0-9]+)/"
            r"(recorder|live)/(start|stop|restart)$"
        ),
        parsed.path,
    )
    if match:
        handler.handle_camera_control(
            match.group(1),
            match.group(2),
            match.group(3),
        )
        return

    if parsed.path == "/api/exports":
        handle_export_create(handler, app, payload)
        return

    if parsed.path == "/api/notifications/test":
        settings = app.load_notification_settings()
        alert = {
            "trigger": "test",
            "title": "Harpia NVR test alert",
            "message": f"Sent by {handler.auth_user()} from the Settings page.",
            "level": "info",
            "at": app.iso_now(),
        }
        results = app.notifier.send_now(settings, alert)
        handler.send_json({"results": results})
        return

    if parsed.path == "/api/test-stream":
        try:
            handler.send_json(
                app.test_stream(payload)
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
        return

    if parsed.path == "/api/users":
        try:
            username = app.create_user(
                payload.get("username"),
                payload.get("password"),
                payload.get("role"),
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return
        app.audit_record(
            handler,
            "user.created",
            target_type="user",
            target_id=username,
            target_name=username,
            details={"role": app.get_user_role(username)},
        )
        handler.send_json(
            {
                "ok": True,
                "username": username,
            },
            HTTPStatus.CREATED,
        )
        return

    match = re.fullmatch(r"/api/users/([^/]+)/(sessions/revoke|totp/reset)", parsed.path)
    if match:
        username = unquote(match.group(1))
        if match.group(2) == "totp/reset":
            if not app.clear_user_totp(username):
                handler.send_error_json(HTTPStatus.NOT_FOUND, "User not found.")
                return
            app.audit_record(handler, "user.totp_reset", target_type="user", target_id=username, target_name=username)
            handler.send_json({"ok": True})
            return
        keep = handler.session_id() if username == handler.auth_user() else None
        revoked = app.revoke_user_sessions(username, keep_session_id=keep)
        app.audit_record(
            handler,
            "user.sessions_revoked",
            target_type="user",
            target_id=username,
            target_name=username,
            details={"sessions_revoked": revoked},
        )
        handler.send_json({"ok": True, "sessions_revoked": revoked})
        return

    if parsed.path == "/api/settings/integration-token/rotate":
        try:
            token = app.rotate_integration_token()
        except ValueError as exc:
            handler.send_error_json(HTTPStatus.CONFLICT, str(exc))
            return
        app.audit_record(handler, "settings.integration_token_rotated", target_type="settings")
        handler.send_json({"ok": True, "token": token})
        return

    if parsed.path == "/api/audit/purge":
        before = str(payload.get("before") or "").strip()
        try:
            deleted = app.audit_log().purge(before or None)
        except ValueError as exc:
            handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        app.audit_record(
            handler,
            "audit.purged",
            target_type="audit",
            details={"before": before or "all", "deleted": deleted},
        )
        handler.send_json({"ok": True, "deleted": deleted})
        return

    handler.send_error_json(
        HTTPStatus.NOT_FOUND,
        "Not found.",
    )


def do_PUT(handler, app):
    if not handler.ensure_same_origin():
        return

    parsed = urlparse(handler.path)
    if not handler.ensure_authorized(parsed):
        return

    try:
        payload = app.parse_json_body(handler)
    except ValueError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return

    if parsed.path == "/api/settings":
        previous = app.get_app_settings()
        try:
            settings = app.update_app_settings(
                payload
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return

        changed = {
            key: {"from": previous.get(key), "to": value}
            for key, value in settings.items()
            if previous.get(key) != value
        }
        if changed:
            app.audit_record(
                handler,
                "settings.updated",
                target_type="settings",
                details={"changed": changed},
            )

        if (
            settings["log_level"]
            != previous["log_level"]
        ):
            app.go2rtc.shutdown()
            with app.go2rtc.lock:
                app.go2rtc.stream_keys.clear()
                app.go2rtc.media_states.clear()
            app.go2rtc.start(
                app.list_cameras()
            )

        handler.send_json(
            {"settings": settings}
        )
        return

    if parsed.path == "/api/notifications":
        try:
            settings = app.save_notification_settings(payload)
        except (ValueError, TypeError) as exc:
            handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        app.audit_record(
            handler,
            "settings.updated",
            target_type="notifications",
            details={
                "notifications_enabled": settings["enabled"],
                "channels": [channel["type"] for channel in settings["channels"]],
            },
        )
        handler.send_json({"notifications": app.notifications_module.redacted(settings)})
        return

    if parsed.path == "/api/audit/settings":
        try:
            days = app.audit_log().set_retention_days(payload.get("retention_days"))
        except ValueError as exc:
            handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        app.audit_record(
            handler,
            "audit.settings_updated",
            target_type="audit",
            details={"retention_days": days},
        )
        handler.send_json({"ok": True, "retention_days": days})
        return

    match = re.fullmatch(
        r"/api/users/([^/]+)(?:/(password|cameras))?",
        parsed.path,
    )
    if match:
        handle_user_update(handler, app, unquote(match.group(1)), match.group(2) or "role", payload)
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)$",
        parsed.path,
    )
    if match:
        before = app.get_camera(match.group(1))
        try:
            camera = app.update_camera(
                match.group(1),
                payload,
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return

        if not camera:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
            return
        app.audit_record(
            handler,
            "camera.updated",
            target_type="camera",
            target_id=camera["id"],
            target_name=camera.get("name", ""),
            details={"changed": camera_changes(before or {}, camera)},
        )
        handler.send_json(camera)
        return

    handler.send_error_json(
        HTTPStatus.NOT_FOUND,
        "Not found.",
    )


SECRET_CAMERA_FIELDS = ("rtsp_url", "audio_url", "onvif_url", "ptz_url", "tapo_password_set", "tapo_username", "tapo_host")
IGNORED_CAMERA_FIELDS = ("updated_at", "created_at", "onvif", "onvif_updated_at", "ptz_features", "ptz_presets", "ptz_profiles", "time_sync_supported")


def camera_changes(before, after):
    """Describe a camera edit without copying credentials into the log."""
    changes = {}
    for key in sorted(set(before) | set(after)):
        if key in IGNORED_CAMERA_FIELDS or before.get(key) == after.get(key):
            continue
        if key in SECRET_CAMERA_FIELDS:
            changes[key] = "changed"
        else:
            changes[key] = {"from": before.get(key), "to": after.get(key)}
    return changes


def handle_user_update(handler, app, username, field, payload):
    try:
        if field == "password":
            updated = app.set_user_password(username, payload.get("password"))
            action, details = "user.password_reset", {}
        elif field == "cameras":
            camera_ids = payload.get("camera_ids")
            if payload.get("all_cameras") or camera_ids is None:
                camera_ids = None
            elif not isinstance(camera_ids, list):
                raise ValueError("camera_ids must be a list.")
            updated = app.set_user_camera_scope(username, camera_ids)
            action = "user.cameras_changed"
            details = {"cameras": "all" if camera_ids is None else sorted(camera_ids)}
        else:
            previous = app.get_user_role(username)
            updated = app.update_user_role(username, payload.get("role"))
            action = "user.role_changed"
            details = {"from": previous, "to": app.get_user_role(username)}
    except ValueError as exc:
        handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        return
    if not updated:
        handler.send_error_json(HTTPStatus.NOT_FOUND, "User not found.")
        return
    revoked = 0
    if field == "password" or (field == "role" and details["from"] != details["to"]):
        # A new password or role must take effect now, not when old sessions expire.
        keep = handler.session_id() if username == handler.auth_user() else None
        revoked = app.revoke_user_sessions(username, keep_session_id=keep)
        details["sessions_revoked"] = revoked
    app.audit_record(
        handler,
        action,
        target_type="user",
        target_id=username,
        target_name=username,
        details=details,
    )
    handler.send_json({"ok": True, "sessions_revoked": revoked})


def viewer_camera(camera):
    return {
        "id": camera["id"],
        "name": camera["name"],
        "enabled": camera["enabled"],
        "view_rotation": camera.get(
            "view_rotation", 0
        ),
        "ptz_enabled": False,
        "tapo_enabled": False,
    }


# Fields an operator may see. Stream, ONVIF, PTZ and Tapo endpoints and
# credentials stay with administrators.
OPERATOR_CAMERA_FIELDS = (
    "id",
    "name",
    "slug",
    "enabled",
    "segment_seconds",
    "retention_days",
    "record_audio",
    "grayscale_mode",
    "live_view_mode",
    "view_rotation",
    "schedule",
    "ptz_enabled",
    "ptz_type",
    "ptz_speed",
    "ptz_zoom_mode",
    "ptz_features",
    "ptz_presets",
    "time_sync_supported",
    "tapo_enabled",
)


def operator_camera(camera):
    return {
        key: camera[key]
        for key in OPERATOR_CAMERA_FIELDS
        if key in camera
    }


def camera_for_role(camera, role):
    if role == "admin":
        return camera
    if role == "user":
        return operator_camera(camera)
    return viewer_camera(camera)


def cameras_for_request(handler, app, cameras=None):
    role = handler.auth_role()
    return [
        camera_for_role(camera, role)
        for camera in app.visible_cameras(
            handler.auth_user(),
            role,
            cameras,
        )
    ]


def do_DELETE(handler, app):
    if not handler.ensure_same_origin():
        return

    parsed = urlparse(handler.path)
    if not handler.ensure_authorized(parsed):
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)$",
        parsed.path,
    )
    if match:
        camera = app.get_camera(match.group(1))
        if app.delete_camera(match.group(1)):
            app.audit_record(
                handler,
                "camera.deleted",
                target_type="camera",
                target_id=match.group(1),
                target_name=(camera or {}).get("name", ""),
            )
            handler.send_json({"ok": True})
        else:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
        return

    match = re.match(
        r"^/api/users/([^/]+)$",
        parsed.path,
    )
    if match:
        try:
            deleted = app.delete_user(
                match.group(1),
                handler.auth_user(),
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return

        if deleted:
            app.audit_record(
                handler,
                "user.deleted",
                target_type="user",
                target_id=unquote(match.group(1)),
                target_name=unquote(match.group(1)),
            )
            handler.send_json({"ok": True})
        else:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "User not found.",
            )
        return

    handler.send_error_json(
        HTTPStatus.NOT_FOUND,
        "Not found.",
    )


def handle_auth_setup(handler, app, payload):
    if not app.setup_required():
        handler.send_error_json(
            HTTPStatus.CONFLICT,
            "Admin account already exists.",
        )
        return

    try:
        username = app.create_user(
            payload.get("username"),
            payload.get("password"),
            initial_setup=True,
        )
    except ValueError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return

    session_id = start_session(handler, app, username)
    app.audit_record(handler, "auth.setup", username=username, role="admin")
    handler.send_json(
        {
            "ok": True,
            "username": username,
            "role": app.get_user_role(username),
        },
        HTTPStatus.CREATED,
        headers=handler.session_cookies(session_id),
    )


def start_session(handler, app, username):
    return app.create_session(
        username,
        ip=handler.client_ip(),
        user_agent=handler.headers.get("User-Agent", ""),
    )


def send_locked(handler, app, username):
    remaining = max(1, app.account_lockout.remaining(username))
    handler.send_json(
        {
            "error": (
                "Too many failed sign-in attempts. "
                f"Try again in {remaining} seconds."
            ),
            "locked": True,
            "retry_after": remaining,
        },
        HTTPStatus.TOO_MANY_REQUESTS,
        headers={"Retry-After": str(remaining)},
    )


def record_login_failure(handler, app, attempted, action="auth.login_failed"):
    locked_now = app.account_lockout.failure(attempted)
    app.audit_record(
        handler,
        action,
        username=str(attempted or "")[:80],
        role="",
        result="failed",
    )
    if locked_now:
        app.audit_record(
            handler,
            "auth.locked",
            username=str(attempted or "")[:80],
            role="",
            result="locked",
            details={"seconds": app.account_lockout.lock_seconds},
        )


def complete_login(handler, app, username):
    app.account_lockout.success(username)
    session_id = start_session(handler, app, username)
    role = app.get_user_role(username)
    app.audit_record(handler, "auth.login", username=username, role=role)
    handler.send_json(
        {
            "ok": True,
            "username": username,
            "role": role,
        },
        headers=handler.session_cookies(session_id),
    )


def handle_auth_login(handler, app, payload):
    attempted = str(payload.get("username") or "").strip()
    if app.account_lockout.locked(attempted):
        send_locked(handler, app, attempted)
        return

    username = app.authenticate_user(
        attempted,
        payload.get("password"),
    )
    if not username:
        record_login_failure(handler, app, attempted)
        if app.account_lockout.locked(attempted):
            send_locked(handler, app, attempted)
            return
        handler.send_error_json(
            HTTPStatus.UNAUTHORIZED,
            "Invalid username or password.",
        )
        return

    if app.user_totp_enabled(username):
        handler.send_json(
            {
                "ok": False,
                "totp_required": True,
                "challenge": app.issue_totp_challenge(username),
            }
        )
        return

    complete_login(handler, app, username)


def handle_auth_totp(handler, app, payload):
    """Second sign-in step: a valid password challenge plus a TOTP code."""
    username = app.read_totp_challenge(payload.get("challenge"))
    if not username:
        handler.send_error_json(
            HTTPStatus.UNAUTHORIZED,
            "The sign-in step expired. Enter your password again.",
        )
        return
    if app.account_lockout.locked(username):
        send_locked(handler, app, username)
        return
    if not app.verify_user_totp(username, payload.get("code")):
        record_login_failure(handler, app, username, action="auth.totp_failed")
        if app.account_lockout.locked(username):
            send_locked(handler, app, username)
            return
        handler.send_error_json(
            HTTPStatus.UNAUTHORIZED,
            "Invalid verification code.",
        )
        return
    complete_login(handler, app, username)


def handle_change_own_password(handler, app, payload):
    username = handler.auth_user()
    if not app.authenticate_user(username, payload.get("current_password")):
        app.audit_record(handler, "auth.password_changed", result="failed")
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "Current password is incorrect.",
        )
        return
    try:
        app.set_user_password(username, payload.get("new_password"))
    except ValueError as exc:
        handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        return
    revoked = app.revoke_user_sessions(username, keep_session_id=handler.session_id())
    app.audit_record(handler, "auth.password_changed", details={"other_sessions_revoked": revoked})
    handler.send_json({"ok": True, "sessions_revoked": revoked})


def handle_totp_self(handler, app, action, payload):
    username = handler.auth_user()
    if action == "setup":
        if app.user_totp_enabled(username):
            handler.send_error_json(HTTPStatus.CONFLICT, "Two-factor sign-in is already enabled.")
            return
        secret = app.begin_totp_enrollment(username)
        handler.send_json(
            {
                "secret": secret,
                "uri": app.totp_module.provisioning_uri(secret, username),
            }
        )
        return
    if action == "enable":
        if not app.confirm_totp_enrollment(username, payload.get("code")):
            handler.send_error_json(HTTPStatus.BAD_REQUEST, "Invalid verification code.")
            return
        app.audit_record(handler, "auth.totp_enabled")
        handler.send_json({"ok": True, "totp_enabled": True})
        return
    # disable: require the password and a current code
    if not app.authenticate_user(username, payload.get("password")) or not app.verify_user_totp(
        username, payload.get("code")
    ):
        app.audit_record(handler, "auth.totp_disabled", result="failed")
        handler.send_error_json(HTTPStatus.BAD_REQUEST, "Password or verification code is incorrect.")
        return
    app.clear_user_totp(username)
    app.audit_record(handler, "auth.totp_disabled")
    handler.send_json({"ok": True, "totp_enabled": False})


AUDIT_FILTERS = ("username", "action", "target_id", "result", "since", "until", "text")


def handle_audit_get(handler, app, parsed, query):
    filters = {
        key: query.get(key, [""])[0].strip()
        for key in AUDIT_FILTERS
        if query.get(key, [""])[0].strip()
    }
    log = app.audit_log()
    try:
        if parsed.path.endswith(".csv"):
            body = log.export_csv(**filters).encode("utf-8-sig")
            app.audit_record(
                handler,
                "audit.exported",
                target_type="audit",
                details={"filters": filters},
            )
            stamp = app.iso_now()[:10]
            handler.send_response(HTTPStatus.OK)
            handler.send_header("Content-Type", "text/csv; charset=utf-8")
            handler.send_header("Content-Length", str(len(body)))
            handler.send_header(
                "Content-Disposition",
                f'attachment; filename="harpia-nvr-audit-{stamp}.csv"',
            )
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("X-Content-Type-Options", "nosniff")
            handler.end_headers()
            handler.wfile.write(body)
            return
        result = log.query(
            limit=query.get("limit", ["100"])[0],
            offset=query.get("offset", ["0"])[0],
            **filters,
        )
    except ValueError as exc:
        handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        return
    result["facets"] = log.facets()
    handler.send_json(result)


SSE_HEARTBEAT_SECONDS = 15
SSE_MAX_SECONDS = 30 * 60


def handle_event_stream(handler, app, query):
    """Server-Sent Events: camera events, status hints and audit pings."""
    role = handler.auth_role()
    username = handler.auth_user()
    camera_ids = None if role == "admin" else app.user_camera_ids(username)
    try:
        last = int(handler.headers.get("Last-Event-ID") or query.get("after", ["0"])[0] or 0)
    except ValueError:
        last = 0
    latest = app.bus.latest()
    if last <= 0 or last > latest:
        last = latest

    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Accel-Buffering", "no")
    handler.send_header("Connection", "close")
    handler.end_headers()
    handler.close_connection = True

    started = time.monotonic()
    try:
        handler.wfile.write(b"retry: 3000\n: connected\n\n")
        handler.wfile.flush()
        while time.monotonic() - started < SSE_MAX_SECONDS:
            messages = app.bus.wait(last, SSE_HEARTBEAT_SECONDS)
            if not messages:
                handler.wfile.write(b": ping\n\n")
                handler.wfile.flush()
                continue
            # A user's session may end while the stream is open.
            if not app.current_session_user(handler.session_id()):
                return
            chunks = []
            for message in messages:
                last = message["id"]
                if not app.event_bus_module.visible_to(message, role=role, camera_ids=camera_ids):
                    continue
                if message["kind"] == "camera_event" and role == "viewer":
                    continue
                data = json.dumps(message["data"], separators=(",", ":"))
                chunks.append(f"id: {message['id']}\nevent: {message['kind']}\ndata: {data}\n\n")
            if chunks:
                handler.wfile.write("".join(chunks).encode("utf-8"))
                handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
        return


def handle_events_feed(handler, app, query):
    role = handler.auth_role()
    visible = app.visible_cameras(handler.auth_user(), role)
    names = {camera["id"]: camera["name"] for camera in visible}
    camera_id = query.get("camera_id", [""])[0]
    if camera_id and camera_id not in names:
        handler.send_error_json(HTTPStatus.NOT_FOUND, "Camera not found.")
        return
    ids = [camera_id] if camera_id else list(names)
    if not ids:
        handler.send_json({"events": [], "total": 0})
        return
    clauses = [f"camera_id IN ({','.join('?' for _ in ids)})"]
    params = list(ids)
    for key, column in (("level", "level"), ("kind", "kind")):
        value = query.get(key, [""])[0]
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    try:
        for key, operator, end in (("since", ">=", False), ("until", "<=", True)):
            value = query.get(key, [""])[0]
            if value:
                clauses.append(f"created_at {operator} ?")
                params.append(app.audit_module.normalize_bound(value, end=end))
        limit = max(1, min(int(query.get("limit", ["100"])[0]), 500))
        offset = max(0, int(query.get("offset", ["0"])[0]))
    except ValueError as exc:
        handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        return
    where = " AND ".join(clauses)
    with app.db_conn() as conn:
        total = conn.execute(f"SELECT COUNT(*) AS count FROM recorder_events WHERE {where}", params).fetchone()["count"]
        rows = conn.execute(
            f"SELECT * FROM recorder_events WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [limit, offset],
        ).fetchall()
    events = []
    for row in rows:
        event = dict(row)
        event["camera_name"] = names.get(event["camera_id"], event["camera_id"])
        try:
            moment = app.datetime.fromisoformat(event["created_at"]).astimezone().replace(tzinfo=None)
            event["local_time"] = moment.strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            event["local_time"] = ""
        events.append(event)
    handler.send_json({"events": events, "total": total})


def handle_camera_control(
    handler,
    app,
    camera_id,
    target,
    action,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    app.audit_record(
        handler,
        f"{target}.control",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
        details={"action": action},
    )
    if target == "recorder":
        handler.handle_recorder_control(
            camera,
            action,
        )
        return
    handler.handle_live_control(
        camera,
        action,
    )


def handle_recorder_control(
    handler,
    app,
    camera,
    action,
):
    if action == "stop":
        app.recorder.pause(camera["id"])
    elif action == "start":
        if not camera["enabled"]:
            handler.send_error_json(
                HTTPStatus.CONFLICT,
                "Camera is disabled.",
            )
            return
        app.recorder.resume(camera)
    elif action == "restart":
        if not camera["enabled"]:
            handler.send_error_json(
                HTTPStatus.CONFLICT,
                "Camera is disabled.",
            )
            return
        app.recorder.restart_now(camera)

    handler.send_json(
        {
            "ok": True,
            "recorders": (
                app.recorder.status()
            ),
            "events": (
                app.get_recent_events()
            ),
        }
    )


def handle_live_control(
    handler,
    app,
    camera,
    action,
):
    handler.send_json(
        {
            "ok": True,
            "scope": "viewer",
        }
    )


def handle_camera_ptz(
    handler,
    app,
    camera_id,
    payload,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    try:
        result = app.run_ptz_command(
            camera,
            payload,
        )
    except ValueError as exc:
        audit_ptz(handler, app, camera, payload, "invalid")
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return
    except RuntimeError as exc:
        audit_ptz(handler, app, camera, payload, "error")
        handler.send_error_json(
            HTTPStatus.BAD_GATEWAY,
            app.redact_camera_text(
                str(exc),
                camera,
            ),
        )
        return
    audit_ptz(handler, app, camera, payload, "ok")
    handler.send_json(result)


def audit_ptz(handler, app, camera, payload, result):
    """Log a PTZ command; a press-and-hold gesture coalesces into one entry."""
    action = str((payload or {}).get("action", "")).strip().lower().replace("-", "_")
    if action == "stop":
        return  # the end of a gesture, already covered by its move entry
    details = {}
    if action in ("zoom_in", "zoom_out"):
        audit_action = "ptz.zoom"
        details["directions"] = [action.removeprefix("zoom_")]
    elif action == "home":
        audit_action = "ptz.home"
    elif action == "set_home":
        audit_action = "ptz.preset_saved"
        details["preset"] = "main"
    elif action == "preset":
        audit_action = "ptz.preset"
        details["preset"] = str((payload or {}).get("preset_token") or "")[:64]
    elif action:
        audit_action = "ptz.move"
        details["directions"] = [action[:20]]
    else:
        return
    app.audit_record(
        handler,
        audit_action,
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
        result=result,
        details=details,
    )


def handle_camera_tapo(
    handler,
    app,
    camera_id,
    action,
    payload=None,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    try:
        if action == "control":
            payload = payload or {}
            app.audit_record(
                handler,
                "tapo.control",
                target_type="camera",
                target_id=camera["id"],
                target_name=camera.get("name", ""),
                details={
                    "control": str(payload.get("control") or "")[:40],
                    "value": str(payload.get("value"))[:40],
                },
            )
            result = app.run_tapo_control(
                camera,
                "set",
                str(payload.get("control") or ""),
                payload.get("value"),
            )
        else:
            result = app.run_tapo_control(
                camera,
                "probe",
            )
    except ValueError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return
    except app.TapoControlError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_GATEWAY,
            str(exc),
        )
        return
    handler.send_json(result)


def handle_app_event(handler, app, payload):
    if not isinstance(payload, dict):
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "App event must be a JSON object.",
        )
        return

    camera_id = str(payload.get("camera_id") or "").strip()
    event_type = str(payload.get("event_type") or "").strip().lower()
    state = str(payload.get("state") or "detected").strip().lower()
    source = str(payload.get("source") or "harpia-nvr-app").strip()
    allowed_types = {"motion", "person", "face", "vehicle", "sound"}
    if not re.fullmatch(r"[a-f0-9]{8,64}", camera_id):
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "Invalid camera_id.",
        )
        return
    if event_type not in allowed_types:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "Unsupported app event type.",
        )
        return
    if state not in {"start", "stop", "detected"}:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "Unsupported app event state.",
        )
        return
    if not source or len(source) > 80:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            "Invalid app event source.",
        )
        return

    confidence = payload.get("confidence")
    if confidence is not None:
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = None
        if confidence is None or not 0 <= confidence <= 1:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                "confidence must be between 0 and 1.",
            )
            return

    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    message = f"{source}: {event_type} {state}"
    if confidence is not None:
        message += f" ({confidence:.2f})"
    app.add_event(camera_id, "info", message, kind="detection")
    handler.send_json({"ok": True})


def handle_onvif_discovery(
    handler,
    app,
    payload,
):
    rtsp_url = str(
        payload.get("rtsp_url") or ""
    ).strip()
    onvif_url = str(
        payload.get("onvif_url") or ""
    ).strip()
    ptz_url = str(
        payload.get("ptz_url") or ""
    ).strip()

    if (
        not rtsp_url
        and not onvif_url
        and not ptz_url
    ):
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            (
                "Enter a stream URL or "
                "ONVIF device URL first."
            ),
        )
        return

    try:
        result = app.discover_camera_onvif(
            payload
        )
    except app.OnvifError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_GATEWAY,
            str(exc),
        )
        return
    handler.send_json(result)


def handle_camera_onvif_discovery(
    handler,
    app,
    camera_id,
    payload=None,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    app.audit_record(
        handler,
        "camera.discovery",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
    )
    try:
        result = app.discover_camera_onvif(
            {
                **camera,
                **(payload or {}),
            },
            camera_id,
        )
    except app.OnvifError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_GATEWAY,
            app.redact_camera_text(
                str(exc),
                camera,
            ),
        )
        return
    handler.send_json(result)


def handle_camera_compatibility(
    handler,
    app,
    camera_id,
    download=False,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    app.audit_record(
        handler,
        "camera.compatibility",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
    )
    report = app.camera_compatibility_report(
        camera,
        refresh_onvif=True,
    )
    headers = None
    if download:
        headers = {
            "Content-Disposition": (
                "attachment; filename="
                f'"harpia-nvr-{camera["slug"]}-'
                'compatibility.json"'
            )
        }

    handler.send_json(
        report,
        headers=headers,
        indent=2 if download else None,
    )


def handle_camera_time(
    handler,
    app,
    camera_id,
    payload=None,
):
    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    if payload is not None:
        app.audit_record(
            handler,
            "camera.time_set",
            target_type="camera",
            target_id=camera["id"],
            target_name=camera.get("name", ""),
            details={"time": str(payload.get("time") or "server")[:40]},
        )
    try:
        result = app.camera_time(
            camera,
            (
                None
                if payload is None
                else payload.get("time")
            ),
        )
    except ValueError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_REQUEST,
            str(exc),
        )
        return
    except RuntimeError as exc:
        handler.send_error_json(
            HTTPStatus.BAD_GATEWAY,
            app.redact_camera_text(
                str(exc),
                camera,
            ),
        )
        return
    handler.send_json(result)


def handle_api_get(handler, app, parsed):
    query = parse_qs(parsed.query)

    if parsed.path == "/api/health":
        handler.send_json(
            {
                "ok": True,
                "now": app.iso_now(),
            }
        )
        return

    if parsed.path == "/api/auth/state":
        username = handler.auth_user()
        handler.send_json(
            {
                "authenticated": bool(
                    username
                ),
                "setup_required": (
                    app.setup_required()
                ),
                "username": username,
                "role": (
                    handler.auth_role()
                    if username
                    else None
                ),
                "capabilities": (
                    app.access.capabilities(handler.auth_role())
                    if username
                    else []
                ),
                "totp_enabled": (
                    app.user_totp_enabled(username)
                    if username
                    else False
                ),
            }
        )
        return

    if parsed.path == "/api/cameras":
        handler.send_json(
            {"cameras": cameras_for_request(handler, app)}
        )
        return

    if parsed.path == "/api/settings":
        handler.send_json(
            {
                "settings": (
                    app.get_app_settings()
                )
            }
        )
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)/time$",
        parsed.path,
    )
    if match:
        handler.handle_camera_time(
            match.group(1)
        )
        return

    match = re.match(
        r"^/api/cameras/([a-f0-9]+)/tapo/state$",
        parsed.path,
    )
    if match:
        camera = app.get_camera(
            match.group(1)
        )
        if not camera:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
            return
        try:
            result = app.run_tapo_control(
                camera,
                "state",
            )
        except ValueError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_REQUEST,
                str(exc),
            )
            return
        except app.TapoControlError as exc:
            handler.send_error_json(
                HTTPStatus.BAD_GATEWAY,
                str(exc),
            )
            return
        handler.send_json(result)
        return

    match = re.match(
        (
            r"^/api/cameras/([a-f0-9]+)/"
            r"live/diagnostics$"
        ),
        parsed.path,
    )
    if match:
        camera = app.get_camera(
            match.group(1)
        )
        if not camera:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
            return

        handler.send_json(
            app.live_diagnostics(
                camera,
                include_audio=app.query_bool(
                    query,
                    "audio",
                    default=True,
                ),
            )
        )
        return

    match = re.match(
        (
            r"^/api/cameras/([a-f0-9]+)/"
            r"compatibility-report$"
        ),
        parsed.path,
    )
    if match:
        handler.handle_camera_compatibility(
            match.group(1),
            download=True,
        )
        return

    if parsed.path == "/api/status":
        role = handler.auth_role()
        visible = app.visible_cameras(handler.auth_user(), role)
        visible_ids = {camera["id"] for camera in visible}
        cameras = [camera_for_role(camera, role) for camera in visible]
        states = (
            {
                key: value
                for key, value in app.recorder.status().items()
                if key in visible_ids
            }
            if role != "viewer"
            else {}
        )
        handler.send_json(
            {
                "cameras": cameras,
                "recorders": states,
                "disk": (
                    app.disk_status()
                    if role != "viewer"
                    else {}
                ),
                "events": (
                    [
                        event
                        for event in app.get_recent_events()
                        if event.get("camera_id") in visible_ids
                    ]
                    if role != "viewer"
                    else []
                ),
                # A per-user media token for native apps and players that
                # cannot send the session cookie. It ends with the session.
                "stream_token": (
                    app.mint_media_token(
                        handler.auth_user(),
                        handler.session_id(),
                    )
                    if handler.auth_via() == "session"
                    else ""
                ),
                "stream_token_ttl": app.MEDIA_TOKEN_TTL_SECONDS,
                "capabilities": app.access.capabilities(role),
                "relays": (
                    app.relay.status(visible)
                ),
                "go2rtc": (
                    app.go2rtc.status()
                ),
                "night_modes": (
                    app.night_modes.status()
                    if role != "viewer"
                    else {}
                ),
                "settings": (
                    app.get_app_settings()
                    if role in ("admin", "user")
                    else {}
                ),
                "users": (
                    app.list_users()
                    if role == "admin"
                    else []
                ),
                "username": (
                    handler.auth_user()
                ),
                "role": role,
                "now": app.iso_now(),
            }
        )
        return

    if parsed.path == "/api/stream":
        handle_event_stream(handler, app, query)
        return

    if parsed.path == "/api/events":
        handle_events_feed(handler, app, query)
        return

    if parsed.path == "/api/notifications":
        handler.send_json(
            {"notifications": app.notifications_module.redacted(app.load_notification_settings())}
        )
        return

    if parsed.path == "/api/system/health":
        handler.send_json(app.system_health())
        return

    if parsed.path == "/api/settings/integration-token":
        handler.send_json(
            {
                "token": app.get_integration_token(),
                "managed_by_environment": bool(app.STREAM_TOKEN_OVERRIDE),
            }
        )
        return

    if parsed.path in ("/api/audit", "/api/audit/export.csv"):
        handle_audit_get(handler, app, parsed, query)
        return

    if parsed.path in ("/api/timeline", "/api/recording-days"):
        camera = app.get_camera(query.get("camera_id", [""])[0])
        if not camera:
            handler.send_error_json(HTTPStatus.NOT_FOUND, "Camera not found.")
            return
        try:
            if parsed.path == "/api/timeline":
                result = app.camera_timeline(
                    camera,
                    query.get("date", [""])[0] or app.local_now().strftime("%Y-%m-%d"),
                )
            else:
                result = app.camera_recording_days(
                    camera,
                    query.get("month", [""])[0] or app.local_now().strftime("%Y-%m"),
                )
        except ValueError as exc:
            handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        result["now"] = app.local_now().strftime("%Y-%m-%dT%H:%M:%S")
        handler.send_json(result)
        return

    if parsed.path == "/api/coverage":
        camera_id = query.get(
            "camera_id", [""]
        )[0]
        camera = app.get_camera(camera_id)
        if not camera:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
            return
        handler.send_json(
            {
                "coverage": (
                    app.recording_coverage(
                        camera
                    )
                )
            }
        )
        return

    if parsed.path == "/api/segments":
        camera_id = query.get(
            "camera_id", [""]
        )[0]
        date_value = (
            query.get("date", [""])[0]
            or None
        )
        camera = app.get_camera(camera_id)
        if not camera:
            handler.send_error_json(
                HTTPStatus.NOT_FOUND,
                "Camera not found.",
            )
            return
        handler.send_json(
            {
                "segments": (
                    app.scan_segments(
                        camera,
                        date_value,
                    )
                )
            }
        )
        return

    handler.send_error_json(
        HTTPStatus.NOT_FOUND,
        "Not found.",
    )


def handle_go2rtc_proxy(
    handler,
    app,
    parsed,
    head_only=False,
):
    if not app.go2rtc.running():
        handler.send_error_json(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "go2rtc is unavailable.",
        )
        return

    query = parse_qs(
        parsed.query,
        keep_blank_values=True,
    )
    source = query.get("src", [""])
    match = (
        re.fullmatch(
            r"harpia_nvr_([a-f0-9]+)",
            source[0],
        )
        if len(source) == 1
        else None
    )
    if (
        parsed.path != "/go2rtc/api/ws"
        or set(query) != {"src"}
        or not match
    ):
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Not found.",
        )
        return

    camera = app.get_camera(
        match.group(1)
    )
    if (
        not camera
        or not camera.get("enabled")
    ):
        handler.send_error_json(
            HTTPStatus.NOT_FOUND,
            "Camera not found.",
        )
        return

    if not handler.ensure_same_origin():
        return

    if (
        not app.go2rtc.can_restream(camera)
        or not app.go2rtc.configure_camera(
            camera
        )
    ):
        handler.send_error_json(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "Stream unavailable.",
        )
        return

    upstream_path = (
        "/api/ws?"
        + urlencode(
            {
                "src": app.go2rtc.stream_name(
                    camera
                )
            }
        )
    )
    if (
        handler.headers.get(
            "Upgrade", ""
        ).lower()
        == "websocket"
        and not head_only
    ):
        audit_live_view(handler, app, camera, "webrtc")
        handler.proxy_go2rtc_websocket(
            upstream_path
        )
        return

    handler.send_error_json(
        HTTPStatus.BAD_REQUEST,
        "WebSocket upgrade required.",
    )


def proxy_go2rtc_websocket(
    handler,
    app,
    upstream_path,
):
    upstream = None
    response_sent = False

    try:
        upstream = socket.create_connection(
            (
                app.GO2RTC_API_HOST,
                app.GO2RTC_API_PORT,
            ),
            timeout=10,
        )
        headers = [
            (
                f"GET {upstream_path} "
                "HTTP/1.1"
            ),
            (
                "Host: "
                f"{app.GO2RTC_API_HOST}:"
                f"{app.GO2RTC_API_PORT}"
            ),
            "Connection: Upgrade",
            "Upgrade: websocket",
        ]
        for key in (
            "Sec-WebSocket-Key",
            "Sec-WebSocket-Version",
            "Sec-WebSocket-Protocol",
            "Sec-WebSocket-Extensions",
            "Origin",
            "User-Agent",
        ):
            value = handler.headers.get(key)
            if value:
                headers.append(
                    f"{key}: {value}"
                )

        upstream.sendall(
            (
                "\r\n".join(headers)
                + "\r\n\r\n"
            ).encode("latin-1")
        )

        response = bytearray()
        while (
            b"\r\n\r\n"
            not in response
            and len(response) < 64 * 1024
        ):
            chunk = upstream.recv(4096)
            if not chunk:
                break
            response.extend(chunk)

        if not response:
            raise RuntimeError(
                "go2rtc closed the "
                "WebSocket handshake."
            )

        handler.connection.sendall(
            response
        )
        response_sent = True
        status_line = bytes(
            response
        ).split(b"\r\n", 1)[0]
        if b" 101 " not in status_line:
            return

        handler.close_connection = True
        upstream.settimeout(None)
        handler.connection.settimeout(None)
        sockets = (
            handler.connection,
            upstream,
        )

        while True:
            readable, _, exceptional = (
                select.select(
                    sockets,
                    [],
                    sockets,
                    30,
                )
            )
            if exceptional:
                break
            if not readable:
                continue

            for source in readable:
                data = source.recv(
                    64 * 1024
                )
                if not data:
                    return
                target = (
                    upstream
                    if source
                    is handler.connection
                    else handler.connection
                )
                target.sendall(data)

    except (
        OSError,
        RuntimeError,
    ) as exc:
        if not response_sent:
            handler.send_error_json(
                HTTPStatus.BAD_GATEWAY,
                (
                    "go2rtc WebSocket "
                    f"proxy failed: {exc}"
                ),
            )
    finally:
        if upstream:
            try:
                upstream.close()
            except OSError:
                pass


def handle_home_assistant(
    handler,
    app,
    parsed,
):
    match = re.match(
        (
            r"^/ha/([a-f0-9]+)/"
            r"(snapshot\.jpg|stream\.mjpeg)$"
        ),
        parsed.path,
    )
    if not match:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    if not app.home_assistant_enabled():
        handler.send_error(
            HTTPStatus.NOT_FOUND,
            (
                "Home Assistant bridge "
                "is disabled."
            ),
        )
        return

    camera = app.get_camera(
        match.group(1)
    )
    if not camera:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    query = parse_qs(parsed.query)
    if match.group(2) == "snapshot.jpg":
        handler.handle_snapshot(
            camera,
            grayscale=app.query_bool(
                query,
                "grayscale",
            ),
        )
        return

    handler.send_error(
        HTTPStatus.GONE,
        (
            "MJPEG live streaming is disabled. "
            "Use the go2rtc-backed HLS URL "
            "under /live/."
        ),
    )


def handle_home_assistant_head(
    handler,
    app,
    parsed,
):
    match = re.match(
        (
            r"^/ha/([a-f0-9]+)/"
            r"(snapshot\.jpg|stream\.mjpeg)$"
        ),
        parsed.path,
    )
    if (
        not match
        or not app.home_assistant_enabled()
    ):
        handler.send_response(
            HTTPStatus.NOT_FOUND
        )
        handler.send_header(
            "Content-Length", "0"
        )
        handler.end_headers()
        return

    if not app.get_camera(match.group(1)):
        handler.send_response(
            HTTPStatus.NOT_FOUND
        )
        handler.send_header(
            "Content-Length", "0"
        )
        handler.end_headers()
        return

    if match.group(2) == "snapshot.jpg":
        handler.send_response(
            HTTPStatus.OK
        )
        handler.send_header(
            "Content-Type",
            "image/jpeg",
        )
    else:
        handler.send_response(
            HTTPStatus.GONE
        )
        handler.send_header(
            "Content-Type",
            "text/plain; charset=utf-8",
        )

    handler.send_header(
        "Cache-Control", "no-store"
    )
    handler.send_header(
        "Content-Length", "0"
    )
    handler.end_headers()


def handle_live_hls(
    handler,
    app,
    parsed,
    head_only=False,
):
    match = re.match(
        (
            r"^/live/([a-f0-9]+)/"
            r"(stream\.m3u8|hls/"
            r"(?:playlist\.m3u8|init\.mp4|"
            r"segment\.(?:ts|m4s)))$"
        ),
        parsed.path,
    )
    if not match:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    camera = app.get_camera(
        match.group(1)
    )
    if not camera:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    token = parse_qs(
        parsed.query
    ).get("token", [""])[0]

    if match.group(2) == "stream.m3u8":
        if not head_only:
            audit_live_view(handler, app, camera, "hls")
        if (
            not app.go2rtc.can_restream(
                camera
            )
            or not app.go2rtc.configure_camera(
                camera
            )
        ):
            handler.send_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                (
                    "go2rtc stream "
                    "is unavailable."
                ),
            )
            return

        upstream_path = (
            "/api/stream.m3u8?"
            + urlencode(
                {
                    "src": (
                        app.go2rtc.stream_name(
                            camera
                        )
                    )
                }
            )
        )
    else:
        rest = match.group(2)[
            len("hls/") :
        ]
        query = parse_qs(
            parsed.query,
            keep_blank_values=True,
        )
        query.pop("token", None)
        upstream_path = (
            f"/api/hls/{rest}"
        )
        encoded_query = urlencode(
            query,
            doseq=True,
        )
        if encoded_query:
            upstream_path = (
                f"{upstream_path}?"
                f"{encoded_query}"
            )

    handler.proxy_go2rtc_live_hls(
        upstream_path,
        camera["id"],
        token,
        head_only=head_only,
    )


def handle_live_hls_head(
    handler,
    app,
    parsed,
):
    handler.handle_live_hls(
        parsed,
        head_only=True,
    )


def proxy_go2rtc_live_hls(
    handler,
    app,
    upstream_path,
    camera_id,
    token="",
    head_only=False,
):
    headers = {
        "Accept": handler.headers.get(
            "Accept", "*/*"
        )
    }
    if handler.headers.get("Range"):
        headers["Range"] = (
            handler.headers["Range"]
        )

    request = urllib_request.Request(
        (
            "http://"
            f"{app.GO2RTC_API_HOST}:"
            f"{app.GO2RTC_API_PORT}"
            f"{upstream_path}"
        ),
        headers=headers,
        method=(
            "HEAD"
            if head_only
            else "GET"
        ),
    )

    try:
        response = urllib_request.urlopen(
            request,
            timeout=10,
        )
    except urllib_error.HTTPError as exc:
        response = exc
    except (
        OSError,
        urllib_error.URLError,
    ) as exc:
        handler.send_error(
            HTTPStatus.BAD_GATEWAY,
            (
                "go2rtc HLS proxy "
                f"failed: {exc}"
            ),
        )
        return

    with response:
        content_type = response.headers.get(
            "Content-Type", ""
        )
        is_playlist = (
            "mpegurl" in content_type
            or upstream_path.split(
                "?", 1
            )[0].endswith(".m3u8")
        )
        if (
            is_playlist
            and response.status
            == HTTPStatus.OK
            and not head_only
        ):
            text = response.read().decode(
                "utf-8", "replace"
            )
            handler.send_go2rtc_live_playlist(
                text,
                camera_id,
                token,
            )
            return

        handler.send_response(
            response.status
        )
        for key in (
            "Content-Type",
            "Content-Length",
            "Content-Range",
            "Accept-Ranges",
            "Cache-Control",
            "Retry-After",
        ):
            value = response.headers.get(key)
            if value:
                handler.send_header(
                    key,
                    value,
                )

        handler.send_header(
            "X-Content-Type-Options",
            "nosniff",
        )
        handler.end_headers()

        if not head_only:
            shutil.copyfileobj(
                response,
                handler.wfile,
                length=64 * 1024,
            )


def send_go2rtc_live_playlist(
    handler,
    app,
    text,
    camera_id,
    token="",
):
    def rewrite_uri(uri):
        if re.match(
            (
                r"^[a-zA-Z]"
                r"[a-zA-Z0-9+.-]*://"
            ),
            uri,
        ):
            return uri

        if uri.startswith("/api/hls/"):
            uri = uri[
                len("/api/hls/") :
            ]
        elif uri.startswith("hls/"):
            uri = uri[
                len("hls/") :
            ]

        uri = (
            f"/live/{camera_id}/"
            f"hls/{uri}"
        )
        if token:
            separator = (
                "&"
                if "?" in uri
                else "?"
            )
            uri = (
                f"{uri}{separator}"
                f"token={quote(token)}"
            )
        return uri

    lines = []
    for line in text.splitlines():
        if (
            line.startswith("#")
            and 'URI="' in line
        ):
            line = re.sub(
                r'URI="([^"]+)"',
                lambda match: (
                    'URI="'
                    + rewrite_uri(
                        match.group(1)
                    )
                    + '"'
                ),
                line,
            )
            lines.append(line)
        elif (
            not line
            or line.startswith("#")
        ):
            lines.append(line)
        else:
            lines.append(
                rewrite_uri(
                    line.strip()
                )
            )

    text = "\n".join(lines) + "\n"
    payload = text.encode("utf-8")
    handler.send_response(HTTPStatus.OK)
    handler.send_header(
        "Content-Type",
        "application/vnd.apple.mpegurl",
    )
    handler.send_header(
        "Content-Length",
        str(len(payload)),
    )
    handler.send_header(
        "Cache-Control",
        "no-store",
    )
    handler.end_headers()
    handler.wfile.write(payload)


def handle_snapshot(
    handler,
    app,
    camera,
    grayscale=False,
):
    try:
        result = subprocess.run(
            app.build_snapshot_command(
                camera,
                grayscale=grayscale,
            ),
            capture_output=True,
            timeout=20,
        )
    except RuntimeError as exc:
        handler.send_error(
            HTTPStatus.BAD_GATEWAY,
            app.redact_camera_text(
                str(exc),
                camera,
            ),
        )
        return
    except subprocess.TimeoutExpired:
        handler.send_error(
            HTTPStatus.GATEWAY_TIMEOUT,
            "Snapshot timed out.",
        )
        return

    if (
        result.returncode != 0
        or not result.stdout
    ):
        message = (
            result.stderr.decode(
                "utf-8",
                "replace",
            )
            .strip()
            .splitlines()
        )
        handler.send_error(
            HTTPStatus.BAD_GATEWAY,
            (
                message[-1]
                if message
                else "Snapshot failed."
            ),
        )
        return

    handler.send_response(HTTPStatus.OK)
    handler.send_header(
        "Content-Type",
        "image/jpeg",
    )
    handler.send_header(
        "Content-Length",
        str(len(result.stdout)),
    )
    handler.send_header(
        "Cache-Control",
        "no-store",
    )
    handler.end_headers()
    try:
        handler.wfile.write(
            result.stdout
        )
    except (
        BrokenPipeError,
        ConnectionResetError,
    ):
        pass


def handle_media(
    handler,
    app,
    path,
    head_only=False,
):
    parts = path.split("/")
    if len(parts) != 4:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    camera_id = parts[2]
    filename = unquote(parts[3])
    if not app.SEGMENT_RE.match(filename):
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    camera = app.get_camera(camera_id)
    if not camera:
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    target = (
        app.camera_dir(camera)
        / filename
    ).resolve()
    root = app.camera_dir(
        camera
    ).resolve()
    if (
        root not in target.parents
        or not target.exists()
    ):
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    download = app.query_bool(
        parse_qs(urlparse(getattr(handler, "path", "") or "").query),
        "download",
    )
    if not head_only and not range_is_continuation(handler):
        audit_recording_access(handler, app, camera, filename, download)
    send_video_file(
        handler,
        target,
        head_only=head_only,
        filename=f'{camera.get("slug", camera["id"])}-{filename}' if download else None,
    )


def range_is_continuation(handler):
    """True for follow-up Range reads of a file already being played."""
    header = handler.headers.get("Range", "") if getattr(handler, "headers", None) else ""
    match = re.fullmatch(r"bytes=(\d+)-\d*", header or "")
    return bool(match and int(match.group(1)) > 0)


def send_video_file(handler, target, *, head_only=False, filename=None):
    size = target.stat().st_size
    start = 0
    end = size - 1
    status = HTTPStatus.OK

    range_header = handler.headers.get(
        "Range"
    )
    if range_header:
        match = re.fullmatch(
            r"bytes=(\d*)-(\d*)",
            range_header,
        )
        if (
            not match
            or not any(match.groups())
        ):
            match = None

        if match:
            first, last = match.groups()
            if first:
                start = int(first)
                end = (
                    min(
                        int(last),
                        size - 1,
                    )
                    if last
                    else size - 1
                )
            else:
                start = max(
                    0,
                    size - int(last),
                )

            if (
                start >= size
                or start > end
            ):
                handler.send_response(
                    HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
                )
                handler.send_header(
                    "Content-Range",
                    f"bytes */{size}",
                )
                handler.send_header(
                    "Content-Length",
                    "0",
                )
                handler.end_headers()
                return
            status = (
                HTTPStatus.PARTIAL_CONTENT
            )

    handler.send_response(status)
    handler.send_header(
        "Content-Type",
        "video/mp4",
    )
    handler.send_header(
        "Content-Length",
        str(end - start + 1),
    )
    handler.send_header(
        "Accept-Ranges",
        "bytes",
    )
    handler.send_header("Cache-Control", "private, max-age=300")
    if filename:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:120]
        handler.send_header(
            "Content-Disposition",
            f'attachment; filename="{safe_name}"',
        )
    if status == HTTPStatus.PARTIAL_CONTENT:
        handler.send_header(
            "Content-Range",
            (
                f"bytes {start}-{end}/"
                f"{size}"
            ),
        )
    handler.end_headers()

    if head_only:
        return

    with target.open("rb") as src:
        src.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = src.read(
                min(
                    1024 * 1024,
                    remaining,
                )
            )
            if not chunk:
                break
            handler.wfile.write(chunk)
            remaining -= len(chunk)


def handle_export_download(handler, app, parsed, head_only=False):
    match = re.fullmatch(r"/export/([A-Za-z0-9_-]{8,64})\.mp4", parsed.path)
    info, target = app.exports.get(match.group(1)) if match else (None, None)
    if not info or (
        info.get("owner") != handler.auth_user()
        and handler.auth_role() != "admin"
    ):
        handler.send_error(HTTPStatus.NOT_FOUND)
        return
    if not head_only and not range_is_continuation(handler):
        app.audit_record(
            handler,
            "recording.download",
            target_type="camera",
            target_id=info["camera_id"],
            target_name=info.get("camera_name", ""),
            details={"from": info["start"], "to": info["end"], "export": True},
        )
    stamp = info["start"].replace(":", "").replace("-", "")
    send_video_file(
        handler,
        target,
        head_only=head_only,
        filename=f'{info.get("camera_name") or info["camera_id"]}-{stamp}.mp4',
    )


def handle_export_create(handler, app, payload):
    camera = app.get_camera(str(payload.get("camera_id") or ""))
    if not camera or not app.user_can_access_camera(handler.auth_user(), handler.auth_role(), camera["id"]):
        handler.send_error_json(HTTPStatus.NOT_FOUND, "Camera not found.")
        return
    try:
        info = app.create_export(camera, payload.get("start"), payload.get("end"), handler.auth_user())
    except ValueError as exc:
        handler.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        return
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        handler.send_error_json(HTTPStatus.BAD_GATEWAY, str(exc))
        return
    app.audit_record(
        handler,
        "recording.export",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
        details={"from": info["start"], "to": info["end"], "bytes": info["size"]},
    )
    handler.send_json(
        {
            "id": info["id"],
            "url": f"/export/{info['id']}.mp4",
            "start": info["start"],
            "end": info["end"],
            "size": info["size"],
            "expires": info["expires"],
        },
        HTTPStatus.CREATED,
    )


def segment_time_label(filename):
    """20261130T222032.mp4 -> 2026-11-30T22:20:32 (local recording time)."""
    stamp = filename.split(".", 1)[0]
    try:
        return (
            f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}"
            f"T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}"
        )
    except IndexError:
        return stamp


def audit_recording_access(handler, app, camera, filename, download):
    moment = segment_time_label(filename)
    if download:
        app.audit_record(
            handler,
            "recording.download",
            target_type="camera",
            target_id=camera["id"],
            target_name=camera.get("name", ""),
            details={"segment": moment},
        )
        return
    # Range requests for continuous playback coalesce into one viewing entry
    # covering the footage span that was watched.
    app.audit_record(
        handler,
        "recording.view",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
        details={"from": moment, "to": moment},
    )


def audit_live_view(handler, app, camera, transport):
    app.audit_record(
        handler,
        "live.view",
        target_type="camera",
        target_id=camera["id"],
        target_name=camera.get("name", ""),
        details={"transport": transport},
        coalesce_key=transport,
    )


def serve_static(
    handler,
    app,
    path,
    head_only=False,
):
    if path in ("", "/", "/wall"):
        path = "/index.html"

    target = (
        app.STATIC_DIR
        / path.lstrip("/")
    ).resolve()
    root = app.STATIC_DIR.resolve()

    if (
        root not in target.parents
        and target != root
    ):
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return
    if (
        not target.exists()
        or not target.is_file()
    ):
        handler.send_error(
            HTTPStatus.NOT_FOUND
        )
        return

    content_type = (
        mimetypes.guess_type(
            str(target)
        )[0]
        or "application/octet-stream"
    )
    handler.send_response(HTTPStatus.OK)
    handler.send_header(
        "Content-Type",
        content_type,
    )
    handler.send_header(
        "Content-Length",
        str(target.stat().st_size),
    )
    handler.end_headers()

    if head_only:
        return

    with target.open("rb") as src:
        shutil.copyfileobj(
            src,
            handler.wfile,
        )
