#!/usr/bin/env python3
import json
import os
import re
import shutil
import signal
import sqlite3
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib import request as urllib_request
from urllib.parse import parse_qs, unquote

try:
    from onvif_client import (
        OnvifError,
        allowed_endpoint_hosts as onvif_allowed_endpoint_hosts,
        cacheable_discovery,
        discover as discover_onvif,
        goto_preset_body,
        payload_credentials as onvif_payload_credentials,
        redacted_discovery,
        redact_url as redact_onvif_url,
        soap_post as onvif_soap_post,
    )
except ModuleNotFoundError:
    from app.onvif_client import (
        OnvifError,
        allowed_endpoint_hosts as onvif_allowed_endpoint_hosts,
        cacheable_discovery,
        discover as discover_onvif,
        goto_preset_body,
        payload_credentials as onvif_payload_credentials,
        redacted_discovery,
        redact_url as redact_onvif_url,
        soap_post as onvif_soap_post,
    )


try:
    from app.auth import (
        AUTH_HASH_ITERATIONS,
        password_hash,
        validate_password,
        validate_username,
        verify_password,
    )
    from app.cameras import (
        add_event as add_event_impl,
        camera_dir as camera_dir_impl,
        camera_from_row as camera_from_row_impl,
        create_camera as create_camera_impl,
        delete_camera as delete_camera_impl,
        discover_camera_onvif as discover_camera_onvif_impl,
        ensure_recording_directory as ensure_recording_directory_impl,
        get_camera as get_camera_impl,
        list_cameras as list_cameras_impl,
        normalize_grayscale_mode,
        normalize_live_view_mode,
        normalize_ptz_profile_token as normalize_ptz_profile_token_impl,
        normalize_ptz_speed,
        normalize_ptz_type as normalize_ptz_type_impl,
        normalize_ptz_zoom_mode,
        normalize_view_rotation,
        save_onvif_discovery as save_onvif_discovery_impl,
        stable_camera_value,
        unique_slug as unique_slug_impl,
        update_camera as update_camera_impl,
        validate_camera_payload as validate_camera_payload_impl,
    )
    from app.common import (
        bounded_int,
        env_float,
        iso_now,
        optional_bounded_int,
        slugify,
        utcnow,
    )
    from app.http_utils import (
        MAX_JSON_BODY_BYTES,
        normalize_bool,
        parse_json_body,
        query_bool,
    )
    from app.schedule import (
        DAY_KEYS,
        default_schedule,
        normalize_schedule,
        schedule_active,
        time_to_minutes,
    )
    from app.tapo_control import (
        TapoControlError,
        control_request as tapo_control_request,
    )
    from app.media_relay import (
        Go2RTCManager as BaseGo2RTCManager,
        Go2RTCSourceManager,
    )
    from app.night_mode import (
        NightModeManager as BaseNightModeManager,
        analyze_rgb_frame,
    )
    from app.recording import (
        RecorderSupervisor as BaseRecorderSupervisor,
        recording_coverage as recording_coverage_impl,
        scan_segments as scan_segments_impl,
        segment_start as segment_start_impl,
    )
    from app.diagnostics import (
        camera_compatibility_report as camera_compatibility_report_impl,
        compatibility_recommendations as compatibility_recommendations_impl,
        live_diagnostics as live_diagnostics_impl,
        probe_stream_url as probe_stream_url_impl,
        redact_camera_text as redact_camera_text_impl,
        stream_summary as stream_summary_impl,
        test_stream as test_stream_impl,
    )
    from app.http_server import NvrHTTPServer
    from app.http_handler import NvrHandler as BaseNvrHandler
    from app.http_auth import (
        LoginLimiter,
        basic_auth_credentials,
        bearer_token,
        parse_cookie_header,
        valid_app_auth as valid_app_auth_impl,
    )
    from app.media_commands import (
        add_video_filters as add_video_filters_impl,
        build_ffmpeg_command as build_ffmpeg_command_impl,
        build_snapshot_command as build_snapshot_command_impl,
        ffmpeg_input_args as ffmpeg_input_args_impl,
    )
    from app.persistence import (
        APP_SETTING_DEFAULTS,
        LOG_LEVEL_ORDER,
        LOG_LEVELS,
        authenticate_user as authenticate_user_impl,
        bootstrap_auth_from_env as bootstrap_auth_from_env_impl,
        cleanup_expired_sessions as cleanup_expired_sessions_impl,
        create_session as create_session_impl,
        create_user as create_user_impl,
        current_session_user as current_session_user_impl,
        db_conn as db_conn_impl,
        delete_session as delete_session_impl,
        delete_user as delete_user_impl,
        get_user_role as get_user_role_impl,
        ensure_camera_schema,
        ensure_stream_token as ensure_stream_token_impl,
        get_app_settings as get_app_settings_impl,
        get_db as get_db_impl,
        init_db as init_db_impl,
        list_users as list_users_impl,
        normalize_log_level,
        setting_bool,
        setup_required as setup_required_impl,
        update_app_settings as update_app_settings_impl,
        update_user_role as update_user_role_impl,
    )
    from app.ptz import (
        camera_time as camera_time_impl,
        clean_control_url,
        dvrip_login as dvrip_login_impl,
        dvrip_parse_json,
        dvrip_parse_session,
        dvrip_query_time as dvrip_query_time_impl,
        dvrip_recv_exact,
        dvrip_recv_packet as dvrip_recv_packet_impl,
        dvrip_send_packet as dvrip_send_packet_impl,
        dvrip_step_from_speed,
        dvrip_target as dvrip_target_impl,
        dvrip_url_for_parse,
        http_admin_url_for_parse,
        netloc_without_credentials,
        normalize_requested_camera_time,
        onvif_home_body,
        onvif_move_body as onvif_move_body_impl,
        onvif_stop_body,
        ptz_url_candidates,
        redact_url_credentials,
        run_ptz_command as run_ptz_command_impl,
        run_victure_direct_ptz_command as run_victure_direct_ptz_command_impl,
        run_victure_dvrip_ptz_command as run_victure_dvrip_ptz_command_impl,
        url_credentials,
        victure_direct_step_from_speed,
        victure_direct_target as victure_direct_target_impl,
    )
except ModuleNotFoundError:
    from auth import (
        AUTH_HASH_ITERATIONS,
        password_hash,
        validate_password,
        validate_username,
        verify_password,
    )
    from cameras import (
        add_event as add_event_impl,
        camera_dir as camera_dir_impl,
        camera_from_row as camera_from_row_impl,
        create_camera as create_camera_impl,
        delete_camera as delete_camera_impl,
        discover_camera_onvif as discover_camera_onvif_impl,
        ensure_recording_directory as ensure_recording_directory_impl,
        get_camera as get_camera_impl,
        list_cameras as list_cameras_impl,
        normalize_grayscale_mode,
        normalize_live_view_mode,
        normalize_ptz_profile_token as normalize_ptz_profile_token_impl,
        normalize_ptz_speed,
        normalize_ptz_type as normalize_ptz_type_impl,
        normalize_ptz_zoom_mode,
        normalize_view_rotation,
        save_onvif_discovery as save_onvif_discovery_impl,
        stable_camera_value,
        unique_slug as unique_slug_impl,
        update_camera as update_camera_impl,
        validate_camera_payload as validate_camera_payload_impl,
    )
    from common import (
        bounded_int,
        env_float,
        iso_now,
        optional_bounded_int,
        slugify,
        utcnow,
    )
    from http_utils import (
        MAX_JSON_BODY_BYTES,
        normalize_bool,
        parse_json_body,
        query_bool,
    )
    from schedule import (
        DAY_KEYS,
        default_schedule,
        normalize_schedule,
        schedule_active,
        time_to_minutes,
    )
    from tapo_control import (
        TapoControlError,
        control_request as tapo_control_request,
    )
    from media_relay import (
        Go2RTCManager as BaseGo2RTCManager,
        Go2RTCSourceManager,
    )
    from night_mode import (
        NightModeManager as BaseNightModeManager,
        analyze_rgb_frame,
    )
    from recording import (
        RecorderSupervisor as BaseRecorderSupervisor,
        recording_coverage as recording_coverage_impl,
        scan_segments as scan_segments_impl,
        segment_start as segment_start_impl,
    )
    from diagnostics import (
        camera_compatibility_report as camera_compatibility_report_impl,
        compatibility_recommendations as compatibility_recommendations_impl,
        live_diagnostics as live_diagnostics_impl,
        probe_stream_url as probe_stream_url_impl,
        redact_camera_text as redact_camera_text_impl,
        stream_summary as stream_summary_impl,
        test_stream as test_stream_impl,
    )
    from http_server import NvrHTTPServer
    from http_handler import NvrHandler as BaseNvrHandler
    from http_auth import (
        LoginLimiter,
        basic_auth_credentials,
        bearer_token,
        parse_cookie_header,
        valid_app_auth as valid_app_auth_impl,
    )
    from media_commands import (
        add_video_filters as add_video_filters_impl,
        build_ffmpeg_command as build_ffmpeg_command_impl,
        build_snapshot_command as build_snapshot_command_impl,
        ffmpeg_input_args as ffmpeg_input_args_impl,
    )
    from persistence import (
        APP_SETTING_DEFAULTS,
        LOG_LEVEL_ORDER,
        LOG_LEVELS,
        authenticate_user as authenticate_user_impl,
        bootstrap_auth_from_env as bootstrap_auth_from_env_impl,
        cleanup_expired_sessions as cleanup_expired_sessions_impl,
        create_session as create_session_impl,
        create_user as create_user_impl,
        current_session_user as current_session_user_impl,
        db_conn as db_conn_impl,
        delete_session as delete_session_impl,
        delete_user as delete_user_impl,
        get_user_role as get_user_role_impl,
        ensure_camera_schema,
        ensure_stream_token as ensure_stream_token_impl,
        get_app_settings as get_app_settings_impl,
        get_db as get_db_impl,
        init_db as init_db_impl,
        list_users as list_users_impl,
        normalize_log_level,
        setting_bool,
        setup_required as setup_required_impl,
        update_app_settings as update_app_settings_impl,
        update_user_role as update_user_role_impl,
    )
    from ptz import (
        camera_time as camera_time_impl,
        clean_control_url,
        dvrip_login as dvrip_login_impl,
        dvrip_parse_json,
        dvrip_parse_session,
        dvrip_query_time as dvrip_query_time_impl,
        dvrip_recv_exact,
        dvrip_recv_packet as dvrip_recv_packet_impl,
        dvrip_send_packet as dvrip_send_packet_impl,
        dvrip_step_from_speed,
        dvrip_target as dvrip_target_impl,
        dvrip_url_for_parse,
        http_admin_url_for_parse,
        netloc_without_credentials,
        normalize_requested_camera_time,
        onvif_home_body,
        onvif_move_body as onvif_move_body_impl,
        onvif_stop_body,
        ptz_url_candidates,
        redact_url_credentials,
        run_ptz_command as run_ptz_command_impl,
        run_victure_direct_ptz_command as run_victure_direct_ptz_command_impl,
        run_victure_dvrip_ptz_command as run_victure_dvrip_ptz_command_impl,
        url_credentials,
        victure_direct_step_from_speed,
        victure_direct_target as victure_direct_target_impl,
    )

try:
    from app import access
    from app import event_bus as event_bus_module
    from app import notifications as notifications_module
    from app import playback
    from app import secret_box
    from app import audit as audit_module
    from app import totp as totp_module
    from app import http_auth as http_auth_module
    from app import media_tokens
    from app import persistence as persistence_module
except ModuleNotFoundError:
    import access
    import event_bus as event_bus_module
    import notifications as notifications_module
    import playback
    import secret_box
    import audit as audit_module
    import totp as totp_module
    import http_auth as http_auth_module
    import media_tokens
    import persistence as persistence_module


APP_HOST = os.environ.get("NVR_HOST", "0.0.0.0")
APP_PORT = int(os.environ.get("NVR_PORT", "8787"))
DATA_DIR = Path(os.environ.get("NVR_DATA_DIR", "/data")).expanduser()
RECORDINGS_DIR = Path(os.environ.get("NVR_RECORDINGS_DIR", "/recordings")).expanduser()
STATIC_DIR = Path(os.environ.get("NVR_STATIC_DIR", "/app/static")).expanduser()
FFMPEG_BIN = os.environ.get("FFMPEG_BIN", "ffmpeg")
FFPROBE_BIN = os.environ.get("FFPROBE_BIN", "ffprobe")
GO2RTC_BIN = os.environ.get("GO2RTC_BIN", "go2rtc")
GO2RTC_API_HOST = os.environ.get("NVR_GO2RTC_API_HOST", "127.0.0.1")
GO2RTC_API_PORT = int(os.environ.get("NVR_GO2RTC_API_PORT", "1984"))
GO2RTC_RTSP_HOST = os.environ.get("NVR_GO2RTC_RTSP_HOST", "127.0.0.1")
GO2RTC_RTSP_PORT = int(os.environ.get("NVR_GO2RTC_RTSP_PORT", "8554"))
GO2RTC_WEBRTC_PORT = int(os.environ.get("NVR_GO2RTC_WEBRTC_PORT", "8555"))
GO2RTC_START_TIMEOUT_SECONDS = max(
    2, env_float("NVR_GO2RTC_START_TIMEOUT_SECONDS", 10)
)
GO2RTC_MEDIA_STALE_SECONDS = max(10, env_float("NVR_GO2RTC_MEDIA_STALE_SECONDS", 30))
RTSP_PROBESIZE = os.environ.get("NVR_RTSP_PROBESIZE", "32768")
RTSP_ANALYZE_DURATION = os.environ.get("NVR_RTSP_ANALYZE_DURATION", "0")
RTSP_LIVE_PROBESIZE = os.environ.get("NVR_RTSP_LIVE_PROBESIZE", "5000000")
RTSP_LIVE_ANALYZE_DURATION = os.environ.get("NVR_RTSP_LIVE_ANALYZE_DURATION", "5000000")
RTSP_THREAD_QUEUE_SIZE = os.environ.get("NVR_RTSP_THREAD_QUEUE_SIZE", "2048")
RTSP_READ_TIMEOUT_SECONDS = max(3, env_float("NVR_RTSP_READ_TIMEOUT_SECONDS", 15))
SCAN_INTERVAL_SECONDS = int(os.environ.get("NVR_SCAN_INTERVAL_SECONDS", "10"))
RETENTION_INTERVAL_SECONDS = int(os.environ.get("NVR_RETENTION_INTERVAL_SECONDS", "3600"))
DEFAULT_SEGMENT_SECONDS = int(os.environ.get("NVR_DEFAULT_SEGMENT_SECONDS", "60"))
RECORDER_START_GRACE_SECONDS = max(15, env_float("NVR_RECORDER_START_GRACE_SECONDS", 45))
RECORDER_STALE_SECONDS = max(30, env_float("NVR_RECORDER_STALE_SECONDS", 90))
NIGHT_SAMPLE_INTERVAL_SECONDS = int(os.environ.get("NVR_NIGHT_SAMPLE_INTERVAL_SECONDS", "20"))
NIGHT_ON_SECONDS = int(os.environ.get("NVR_NIGHT_ON_SECONDS", "45"))
NIGHT_OFF_SECONDS = int(os.environ.get("NVR_NIGHT_OFF_SECONDS", "180"))
NIGHT_ON_BRIGHTNESS = float(os.environ.get("NVR_NIGHT_ON_BRIGHTNESS", "120"))
NIGHT_ON_SATURATION = float(os.environ.get("NVR_NIGHT_ON_SATURATION", "18"))
NIGHT_DARK_BRIGHTNESS = float(os.environ.get("NVR_NIGHT_DARK_BRIGHTNESS", "35"))
NIGHT_OFF_BRIGHTNESS = float(os.environ.get("NVR_NIGHT_OFF_BRIGHTNESS", "155"))
NIGHT_OFF_SATURATION = float(os.environ.get("NVR_NIGHT_OFF_SATURATION", "35"))
DB_PATH = DATA_DIR / "nvr.sqlite3"
AUTH_COOKIE_NAME = "harpia_nvr_session"
AUTH_SESSION_TTL_SECONDS = int(os.environ.get("NVR_SESSION_TTL_SECONDS", str(7 * 24 * 60 * 60)))
SESSION_TOUCH_INTERVAL_SECONDS = max(60, int(os.environ.get("NVR_SESSION_TOUCH_INTERVAL_SECONDS", "900")))
BOOTSTRAP_USERNAME = os.environ.get("NVR_AUTH_USERNAME", "admin").strip() or "admin"
BOOTSTRAP_PASSWORD = os.environ.get("NVR_AUTH_PASSWORD", "")
# The integration token reaches live HLS and snapshots (Home Assistant).
# NVR_STREAM_TOKEN is the 1.x name and is still read.
STREAM_TOKEN_OVERRIDE = (
    os.environ.get("NVR_INTEGRATION_TOKEN", "").strip()
    or os.environ.get("NVR_STREAM_TOKEN", "").strip()
)
MEDIA_TOKEN_TTL_SECONDS = max(300, int(os.environ.get("NVR_MEDIA_TOKEN_TTL_SECONDS", str(12 * 60 * 60))))
TRUSTED_PROXIES = http_auth_module.parse_networks(os.environ.get("NVR_TRUSTED_PROXIES", ""))
COOKIE_SECURE_MODE = os.environ.get("NVR_COOKIE_SECURE", "auto")
LOGIN_LOCKOUT_THRESHOLD = max(1, int(os.environ.get("NVR_LOGIN_LOCKOUT_THRESHOLD", "5")))
LOGIN_LOCKOUT_SECONDS = max(10, int(os.environ.get("NVR_LOGIN_LOCKOUT_SECONDS", "180")))
INTEGRATION_PRINCIPAL = http_auth_module.INTEGRATION_PRINCIPAL
APP_TOKEN = os.environ.get("NVR_APP_TOKEN", "").strip()
DEFAULT_PTZ_PROFILE_TOKEN = os.environ.get("NVR_PTZ_PROFILE_TOKEN", "Profile_1").strip() or "Profile_1"
try:
    DEFAULT_PTZ_SPEED = float(os.environ.get("NVR_PTZ_SPEED", "0.55"))
except ValueError:
    DEFAULT_PTZ_SPEED = 0.55
DEFAULT_PTZ_SPEED = max(0.05, min(DEFAULT_PTZ_SPEED, 1.0))
try:
    PTZ_DEFAULT_DURATION_MS = int(os.environ.get("NVR_PTZ_DURATION_MS", "350"))
except ValueError:
    PTZ_DEFAULT_DURATION_MS = 350
PTZ_DEFAULT_DURATION_MS = max(80, min(PTZ_DEFAULT_DURATION_MS, 1500))

SEGMENT_RE = re.compile(r"^(?P<stamp>\d{8}T\d{6})\.mp4$")
STREAM_URL_PREFIXES = ("rtsp://", "rtsps://", "http://", "https://")
CONTROL_URL_PREFIXES = ("http://", "https://")
DVRIP_URL_PREFIXES = ("dvrip://", "tcp://")
PTZ_TYPES = ("none", "onvif", "victure_dvrip", "victure_direct")
PTZ_MOVE_VECTORS = {
    "up": (0, 1, 0),
    "down": (0, -1, 0),
    "left": (-1, 0, 0),
    "right": (1, 0, 0),
    "up_left": (-1, 1, 0),
    "up_right": (1, 1, 0),
    "down_left": (-1, -1, 0),
    "down_right": (1, -1, 0),
    "zoom_in": (0, 0, 1),
    "zoom_out": (0, 0, -1),
}
DVRIP_DEFAULT_PORT = 34567
DVRIP_DEFAULT_USER = "admin"
DVRIP_DEFAULT_PASSHASH = "nTBCS19C"
DVRIP_HEADER = struct.Struct("<BBHIIBBHI")
VICTURE_DIRECT_DEFAULT_PORT = 8088
VICTURE_DIRECT_ACTIONS = {
    "up",
    "down",
    "left",
    "right",
    "up_left",
    "up_right",
    "down_left",
    "down_right",
}
DVRIP_PTZ_COMMANDS = {
    "up": "DirectionUp",
    "down": "DirectionDown",
    "left": "DirectionLeft",
    "right": "DirectionRight",
    "up_left": "DirectionLeftUp",
    "up_right": "DirectionRightUp",
    "down_left": "DirectionLeftDown",
    "down_right": "DirectionRightDown",
    "zoom_in": "ZoomTile",
    "zoom_out": "ZoomWide",
    "stop": "Stop",
}


def get_db():
    return get_db_impl(
        DATA_DIR,
        DB_PATH,
    )


@contextmanager
def db_conn():
    with db_conn_impl(
        DATA_DIR,
        DB_PATH,
    ) as conn:
        yield conn


def bootstrap_auth_from_env(conn):
    return bootstrap_auth_from_env_impl(
        conn,
        bootstrap_password=BOOTSTRAP_PASSWORD,
        bootstrap_username=BOOTSTRAP_USERNAME,
        validate_username=validate_username,
        validate_password=validate_password,
        password_hash=password_hash,
        iso_now=iso_now,
    )


def ensure_stream_token(conn):
    return ensure_stream_token_impl(
        conn,
        stream_token_override=STREAM_TOKEN_OVERRIDE,
        iso_now=iso_now,
    )


def cleanup_expired_sessions(conn):
    return cleanup_expired_sessions_impl(
        conn,
        iso_now=iso_now,
    )


secret_box.configure(lambda: DB_PATH.parent)


def init_db():
    result = init_db_impl(
        db_conn=db_conn,
        bootstrap_auth_from_env=bootstrap_auth_from_env,
        ensure_stream_token=ensure_stream_token,
        cleanup_expired_sessions=cleanup_expired_sessions,
    )
    with db_conn() as conn:
        secret_box.migrate(conn)
    audit_log().init()
    return result


_audit_logs = {}


def audit_log():
    """The audit log next to the main database (tests swap DB_PATH)."""
    path = Path(os.environ.get("NVR_AUDIT_DB_PATH", "")) if os.environ.get("NVR_AUDIT_DB_PATH") else DB_PATH.parent / "audit.sqlite3"
    log = _audit_logs.get(path)
    if log is None:
        log = audit_module.AuditLog(path)
        log.init()
        _audit_logs[path] = log
    return log


def audit_record(handler, action, *, username=None, role=None, **fields):
    """Record an audit entry attributed to the request's user."""
    try:
        user = handler.auth_user() if username is None else username
        user_role = (handler.auth_role() if user else "") if role is None else role
        entry_id = audit_log().record(
            action,
            username=user or "",
            role=user_role or "",
            via=handler.auth_via() if hasattr(handler, "auth_via") else "",
            ip=handler.client_ip() if hasattr(handler, "client_ip") else "",
            user_agent=handler.headers.get("User-Agent", "") if getattr(handler, "headers", None) else "",
            **fields,
        )
        bus.publish("audit", {"id": entry_id, "action": action}, audience="admin")
        if action in ("camera.created", "camera.updated", "camera.deleted", "user.cameras_changed"):
            bus.publish("cameras_changed", {"action": action})
        elif action in ("recorder.control", "live.control", "settings.updated"):
            bus.publish("status_changed", {"action": action})
        if action == "auth.locked":
            notifier.notify(
                "auth_lockout",
                "Account locked",
                f"Sign-in for '{user}' was locked after repeated failures from {handler.client_ip()}.",
                level="warn",
                link="/#audit",
            )
        return entry_id
    except Exception as exc:  # auditing must never break the request
        print(f"Audit write failed for {action}: {exc}")
        return None


def get_stream_token():
    if STREAM_TOKEN_OVERRIDE:
        return STREAM_TOKEN_OVERRIDE
    with db_conn() as conn:
        return ensure_stream_token(conn)


def get_app_settings():
    return get_app_settings_impl(
        db_conn=db_conn,
    )


def home_assistant_enabled():
    return bool(
        get_app_settings().get(
            "home_assistant_enabled"
        )
    )


def app_log_level():
    return normalize_log_level(
        get_app_settings().get("log_level")
    )


def event_level_enabled(level):
    level = normalize_log_level(
        level,
        default="info",
    )
    configured = app_log_level()
    return (
        LOG_LEVEL_ORDER[level]
        >= LOG_LEVEL_ORDER[configured]
    )


def update_app_settings(payload):
    return update_app_settings_impl(
        payload,
        get_app_settings=get_app_settings,
        db_conn=db_conn,
        iso_now=iso_now,
    )


def setup_required():
    return setup_required_impl(
        db_conn=db_conn,
    )


def create_user(
    username,
    password,
    role="user",
    initial_setup=False,
):
    return create_user_impl(
        username,
        password,
        role,
        initial_setup,
        validate_username=validate_username,
        validate_password=validate_password,
        password_hash=password_hash,
        db_conn=db_conn,
        iso_now=iso_now,
    )


def list_users():
    return list_users_impl(
        db_conn=db_conn,
    )


def delete_user(
    username,
    current_username=None,
):
    return delete_user_impl(
        username,
        current_username,
        validate_username=validate_username,
        unquote=unquote,
        db_conn=db_conn,
    )


def update_user_role(username, role):
    return update_user_role_impl(
        username,
        role,
        validate_username=validate_username,
        unquote=unquote,
        db_conn=db_conn,
    )


def get_user_role(username):
    return get_user_role_impl(
        username,
        db_conn=db_conn,
    )


def authenticate_user(username, password):
    return authenticate_user_impl(
        username,
        password,
        db_conn=db_conn,
        verify_password=verify_password,
    )


def create_session(username, ip="", user_agent=""):
    return create_session_impl(
        username,
        db_conn=db_conn,
        cleanup_expired_sessions=cleanup_expired_sessions,
        utcnow=utcnow,
        session_ttl_seconds=AUTH_SESSION_TTL_SECONDS,
        ip=ip,
        user_agent=user_agent,
    )


def revoke_user_sessions(username, keep_session_id=None):
    return persistence_module.revoke_user_sessions(
        username,
        db_conn=db_conn,
        keep_session_id=keep_session_id,
    )


def set_user_password(username, password):
    return persistence_module.set_user_password(
        username,
        password,
        validate_username=validate_username,
        validate_password=validate_password,
        password_hash=password_hash,
        unquote=unquote,
        db_conn=db_conn,
        iso_now=iso_now,
    )


def media_token_secret():
    with db_conn() as conn:
        return persistence_module.ensure_secret_setting(conn, "media_token_secret")


def mint_media_token(username, session_id):
    """Return a media token for a signed-in session (native apps, players)."""
    if not username or not session_id:
        return ""
    return media_tokens.mint(
        media_token_secret(),
        username,
        persistence_module.session_key(session_id),
        ttl_seconds=MEDIA_TOKEN_TTL_SECONDS,
    )


def resolve_media_token(token):
    if not media_tokens.looks_like_media_token(token):
        return None
    payload = media_tokens.parse(media_token_secret(), token)
    if not payload:
        return None
    with db_conn() as conn:
        row = conn.execute(
            "SELECT username FROM sessions WHERE id = ? AND expires_at > ?",
            (payload["session"], utcnow().isoformat()),
        ).fetchone()
    if not row or row["username"] != payload["username"]:
        return None
    return payload["username"]


def get_integration_token():
    return get_stream_token()


def rotate_integration_token():
    if STREAM_TOKEN_OVERRIDE:
        raise ValueError(
            "The integration token is set by NVR_INTEGRATION_TOKEN and cannot be rotated here."
        )
    with db_conn() as conn:
        conn.execute("DELETE FROM app_settings WHERE key = 'stream_token'")
        return ensure_stream_token(conn)


account_lockout = http_auth_module.AccountLockout(
    threshold=LOGIN_LOCKOUT_THRESHOLD,
    lock_seconds=LOGIN_LOCKOUT_SECONDS,
)


def client_ip(handler):
    return http_auth_module.client_ip(handler, TRUSTED_PROXIES)


def request_is_https(handler):
    return http_auth_module.request_is_https(handler, TRUSTED_PROXIES, COOKIE_SECURE_MODE)


_CAMERA_PATH = re.compile(r"^/(?:api/cameras|live|media|ha)/([a-f0-9]{1,64})(?:/|$)")


def camera_id_for_request(parsed):
    """Return the camera a request targets, if any, for per-camera access."""
    match = _CAMERA_PATH.match(parsed.path)
    if match:
        return match.group(1)
    query = parse_qs(parsed.query)
    camera_id = query.get("camera_id", [""])[0]
    if camera_id:
        return camera_id
    source = query.get("src", [""])[0]
    match = re.fullmatch(r"harpia_nvr_([a-f0-9]+)", source)
    return match.group(1) if match else ""


def user_camera_ids(username):
    """Return the camera IDs a user is limited to, or None for all cameras."""
    return persistence_module.user_camera_scope(username, db_conn=db_conn)


def user_can_access_camera(username, role, camera_id):
    if role == "admin":
        return True
    allowed = user_camera_ids(username)
    return allowed is None or str(camera_id) in allowed


def set_user_camera_scope(username, camera_ids):
    return persistence_module.set_user_camera_scope(
        username,
        camera_ids,
        validate_username=validate_username,
        unquote=unquote,
        db_conn=db_conn,
        iso_now=iso_now,
    )


def visible_cameras(username, role, cameras=None):
    cameras = list_cameras() if cameras is None else cameras
    if role == "admin":
        return cameras
    allowed = user_camera_ids(username)
    if allowed is None:
        return cameras
    return [camera for camera in cameras if camera["id"] in allowed]


TOTP_FIELD = "users.totp_secret"


def _totp_row(username):
    with db_conn() as conn:
        return conn.execute(
            "SELECT totp_secret, totp_enabled, totp_last_step FROM users WHERE username = ?",
            (str(username or ""),),
        ).fetchone()


def user_totp_enabled(username):
    row = _totp_row(username)
    return bool(row and row["totp_enabled"] and row["totp_secret"])


def issue_totp_challenge(username):
    return totp_module.issue_challenge(media_token_secret(), username)


def read_totp_challenge(challenge):
    return totp_module.read_challenge(media_token_secret(), challenge)


def verify_user_totp(username, code, *, pending=False):
    """Check a code and advance the replay guard; pending checks enrollment."""
    row = _totp_row(username)
    if not row or not row["totp_secret"]:
        return False
    if not pending and not row["totp_enabled"]:
        return False
    secret = secret_box.open_value(TOTP_FIELD, row["totp_secret"])
    step = totp_module.verify(secret, code, last_step=row["totp_last_step"])
    if step is None:
        return False
    with db_conn() as conn:
        updated = conn.execute(
            "UPDATE users SET totp_last_step = ? WHERE username = ? AND totp_last_step < ?",
            (step, username, step),
        ).rowcount
    return updated > 0


def begin_totp_enrollment(username):
    secret = totp_module.new_secret()
    with db_conn() as conn:
        conn.execute(
            "UPDATE users SET totp_secret = ?, totp_enabled = 0, totp_last_step = 0 WHERE username = ?",
            (secret_box.seal(TOTP_FIELD, secret), username),
        )
    return secret


def confirm_totp_enrollment(username, code):
    if not verify_user_totp(username, code, pending=True):
        return False
    with db_conn() as conn:
        conn.execute(
            "UPDATE users SET totp_enabled = 1 WHERE username = ?",
            (username,),
        )
    return True


def clear_user_totp(username):
    with db_conn() as conn:
        return conn.execute(
            "UPDATE users SET totp_secret = '', totp_enabled = 0, totp_last_step = 0 WHERE username = ?",
            (str(username or ""),),
        ).rowcount > 0


def audit_denied(handler, parsed):
    """Record a refused request. Replaced by the audit module once loaded."""
    record = globals().get("audit_record")
    if record:
        record(
            handler,
            "access.denied",
            target_type="route",
            target_id=f"{handler.command} {parsed.path}",
            result="denied",
        )


def delete_session(session_id):
    return delete_session_impl(
        session_id,
        db_conn=db_conn,
    )


def current_session_user(session_id):
    return current_session_user_impl(
        session_id,
        db_conn=db_conn,
        utcnow=utcnow,
        session_touch_interval_seconds=SESSION_TOUCH_INTERVAL_SECONDS,
    )


def normalize_ptz_type(value):
    return normalize_ptz_type_impl(
        value,
        ptz_types=PTZ_TYPES,
    )


def normalize_ptz_profile_token(value):
    return normalize_ptz_profile_token_impl(
        value,
        default_profile_token=DEFAULT_PTZ_PROFILE_TOKEN,
    )


def camera_from_row(row):
    return camera_from_row_impl(
        row,
        normalize_schedule=normalize_schedule,
        normalize_ptz_type=normalize_ptz_type,
        normalize_ptz_profile_token=normalize_ptz_profile_token,
    )


def save_onvif_discovery(camera_id, result):
    return save_onvif_discovery_impl(
        camera_id,
        result,
        cacheable_discovery=cacheable_discovery,
        db_conn=db_conn,
        iso_now=iso_now,
    )


def discover_camera_onvif(
    camera_or_payload,
    camera_id=None,
):
    return discover_camera_onvif_impl(
        camera_or_payload,
        camera_id,
        discover_onvif=discover_onvif,
        save_onvif_discovery=save_onvif_discovery,
    )


def list_cameras():
    return list_cameras_impl(
        db_conn=db_conn,
        camera_from_row=camera_from_row,
    )


def get_camera(camera_id):
    return get_camera_impl(
        camera_id,
        db_conn=db_conn,
        camera_from_row=camera_from_row,
    )


def run_tapo_control(
    camera,
    operation,
    control=None,
    value=None,
):
    with db_conn() as conn:
        row = conn.execute(
            "SELECT tapo_password FROM cameras "
            "WHERE id = ?",
            (camera["id"],),
        ).fetchone()
    if row is None:
        raise ValueError("Camera not found.")
    private_camera = {
        **camera,
        "tapo_password": (
            secret_box.open_value(
                secret_box.camera_field("tapo_password"),
                row["tapo_password"] or "",
            )
        ),
    }
    return tapo_control_request(
        private_camera,
        operation,
        control,
        value,
    )


def unique_slug(
    conn,
    name,
    camera_id=None,
):
    return unique_slug_impl(
        conn,
        name,
        camera_id,
        slugify=slugify,
    )


def validate_camera_payload(
    payload,
    partial=False,
):
    return validate_camera_payload_impl(
        payload,
        partial,
        stream_url_prefixes=STREAM_URL_PREFIXES,
        control_url_prefixes=CONTROL_URL_PREFIXES,
        dvrip_url_prefixes=DVRIP_URL_PREFIXES,
        normalize_bool=normalize_bool,
        normalize_ptz_type=normalize_ptz_type,
    )


def create_camera(payload):
    manager = globals().get("go2rtc")
    return create_camera_impl(
        payload,
        validate_camera_payload=validate_camera_payload,
        iso_now=iso_now,
        normalize_schedule=normalize_schedule,
        default_segment_seconds=DEFAULT_SEGMENT_SECONDS,
        default_ptz_speed=DEFAULT_PTZ_SPEED,
        normalize_ptz_type=normalize_ptz_type,
        normalize_ptz_speed=normalize_ptz_speed,
        db_conn=db_conn,
        unique_slug=unique_slug,
        normalize_bool=normalize_bool,
        normalize_ptz_profile_token=normalize_ptz_profile_token,
        get_camera=get_camera,
        configure_camera=(
            manager.configure_camera
            if manager
            else None
        ),
    )


def update_camera(camera_id, payload):
    manager = globals().get("go2rtc")
    return update_camera_impl(
        camera_id,
        payload,
        get_camera=get_camera,
        validate_camera_payload=validate_camera_payload,
        normalize_schedule=normalize_schedule,
        default_segment_seconds=DEFAULT_SEGMENT_SECONDS,
        default_ptz_speed=DEFAULT_PTZ_SPEED,
        normalize_ptz_type=normalize_ptz_type,
        normalize_ptz_speed=normalize_ptz_speed,
        db_conn=db_conn,
        unique_slug=unique_slug,
        normalize_bool=normalize_bool,
        normalize_ptz_profile_token=normalize_ptz_profile_token,
        iso_now=iso_now,
        configure_camera=(
            manager.configure_camera
            if manager
            else None
        ),
        recorder_restart=recorder.restart,
        relay_stop=relay.stop,
    )


def delete_camera(camera_id):
    manager = globals().get("go2rtc")
    return delete_camera_impl(
        camera_id,
        recorder_stop=recorder.stop,
        relay_stop=relay.stop,
        manager_delete_camera=(
            manager.delete_camera
            if manager
            else None
        ),
        db_conn=db_conn,
    )


bus = event_bus_module.EventBus()
SERVER_STARTED_AT = time.time()
VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"


def server_version():
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return os.environ.get("HARPIA_NVR_VERSION", "2.0.0")


def add_event(camera_id, level, message, kind="recorder"):
    event = add_event_impl(
        camera_id,
        level,
        message,
        event_level_enabled=event_level_enabled,
        db_conn=db_conn,
        utcnow=utcnow,
        iso_now=iso_now,
        sqlite_error=sqlite3.Error,
        kind=kind,
    )
    if event:
        bus.publish("camera_event", event, camera_id=camera_id)
        try:
            alert_for_event(event)
        except Exception as exc:  # alerts must never break recording
            print(f"Alert dispatch failed: {exc}")
    return event


PROBLEM_HINTS = ("stopped producing", "exited", "could not start", "waiting for go2rtc", "error")


def alert_for_event(event):
    camera = get_camera(event["camera_id"]) or {}
    name = camera.get("name") or event["camera_id"]
    message = event["message"]
    if message.startswith("Recording stopped: less than"):
        notifier.notify(
            "storage_low", "Recording storage low", message,
            camera_id=None, level="error", link="/#dashboard",
        )
    elif event.get("kind") == "detection":
        notifier.notify(
            "detection", f"Detection on {name}", message,
            camera_id=event["camera_id"], camera_name=name, level="info",
            link=f"/#recordings?camera={event['camera_id']}&at={event['created_at']}",
        )
    elif event["level"] == "error" or (
        event["level"] == "warn" and any(hint in message.lower() for hint in PROBLEM_HINTS)
    ):
        notifier.notify(
            "camera_problem", f"{name}: recorder problem", message,
            camera_id=event["camera_id"], camera_name=name,
            level=event["level"], link="/#events",
        )


NOTIFICATION_SECRET_FIELD = "settings.notifications"


def load_notification_settings():
    with db_conn() as conn:
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'notifications'"
        ).fetchone()
    if not row:
        return json.loads(json.dumps(notifications_module.DEFAULTS))
    try:
        settings = json.loads(secret_box.open_value(NOTIFICATION_SECRET_FIELD, row["value"]))
    except (ValueError, secret_box.SecretKeyError):
        return json.loads(json.dumps(notifications_module.DEFAULTS))
    return settings


def save_notification_settings(payload):
    settings = notifications_module.normalize(payload, load_notification_settings())
    sealed = secret_box.seal(NOTIFICATION_SECRET_FIELD, json.dumps(settings))
    with db_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value, updated_at) VALUES ('notifications', ?, ?)",
            (sealed, iso_now()),
        )
    return settings


notifier = notifications_module.Notifier(load_notification_settings)


def system_health():
    """A single snapshot for the administrator health dashboard."""
    disk = disk_status()
    cameras = list_cameras()
    recorder_states = recorder.status()
    healthy = sum(1 for state in recorder_states.values() if state.get("running"))
    data_files = {}
    for name in ("nvr.sqlite3", "audit.sqlite3"):
        path = DB_PATH.parent / name
        try:
            data_files[name] = path.stat().st_size
        except OSError:
            data_files[name] = 0
    key_source = (
        "environment" if os.environ.get("NVR_SECRET_KEY")
        else "file" if os.environ.get("NVR_SECRET_KEY_FILE")
        else "data volume"
    )
    warnings = []
    if key_source == "data volume":
        warnings.append(
            "The credential encryption key is stored on the data volume. "
            "Set NVR_SECRET_KEY to keep it out of backups of /data."
        )
    if not TRUSTED_PROXIES and COOKIE_SECURE_MODE == "auto":
        warnings.append(
            "Harpia NVR is served over plain HTTP. Put it behind an HTTPS reverse proxy "
            "and set NVR_TRUSTED_PROXIES for remote access."
        )
    if disk.get("total") and disk.get("free", 0) / disk["total"] < 0.1:
        warnings.append("Recording storage has less than 10% free space.")
    return {
        "version": server_version(),
        "uptime_seconds": int(time.time() - SERVER_STARTED_AT),
        "disk": disk,
        "cameras": {
            "total": len(cameras),
            "enabled": sum(1 for camera in cameras if camera.get("enabled")),
            "recording": healthy,
        },
        "recorders": recorder_states,
        "go2rtc": go2rtc.status(),
        "data_files": data_files,
        "audit": audit_log().facets(),
        "security": {
            "key_source": key_source,
            "trusted_proxies": [str(network) for network in TRUSTED_PROXIES],
            "cookie_secure": COOKIE_SECURE_MODE,
            "integration_token_from_env": bool(STREAM_TOKEN_OVERRIDE),
            "totp_users": sum(1 for user in list_users() if user.get("totp_enabled")),
        },
        "notifications": {
            "enabled": bool(load_notification_settings().get("enabled")),
        },
        "warnings": warnings,
        "now": iso_now(),
    }


def camera_dir(camera):
    return camera_dir_impl(
        camera,
        RECORDINGS_DIR,
    )


def ensure_recording_directory(camera):
    return ensure_recording_directory_impl(
        camera,
        camera_dir=camera_dir,
    )


class Go2RTCManager(BaseGo2RTCManager):
    def __init__(self):
        super().__init__(
            data_dir=DATA_DIR,
            binary=GO2RTC_BIN,
            api_host=GO2RTC_API_HOST,
            api_port=GO2RTC_API_PORT,
            rtsp_host=GO2RTC_RTSP_HOST,
            rtsp_port=GO2RTC_RTSP_PORT,
            webrtc_port=GO2RTC_WEBRTC_PORT,
            ffmpeg_bin=FFMPEG_BIN,
            start_timeout_seconds=GO2RTC_START_TIMEOUT_SECONDS,
            media_stale_seconds=GO2RTC_MEDIA_STALE_SECONDS,
            stream_url_prefixes=STREAM_URL_PREFIXES,
            log_level_provider=app_log_level,
        )


go2rtc = Go2RTCManager()
relay = Go2RTCSourceManager(go2rtc)


def build_ffmpeg_command(
    camera,
    source_camera=None,
):
    return build_ffmpeg_command_impl(
        camera,
        source_camera=(
            source_camera
            or relay.source_camera(camera)
        ),
        ensure_recording_directory=ensure_recording_directory,
        ffmpeg_bin=FFMPEG_BIN,
        ffmpeg_input_args=ffmpeg_input_args,
        default_segment_seconds=DEFAULT_SEGMENT_SECONDS,
    )


def ffmpeg_input_args(
    camera_or_payload,
    url_key="rtsp_url",
    low_latency=True,
):
    return ffmpeg_input_args_impl(
        camera_or_payload,
        url_key,
        low_latency,
        rtsp_probesize=RTSP_PROBESIZE,
        rtsp_analyze_duration=RTSP_ANALYZE_DURATION,
        rtsp_live_probesize=RTSP_LIVE_PROBESIZE,
        rtsp_live_analyze_duration=RTSP_LIVE_ANALYZE_DURATION,
        rtsp_thread_queue_size=RTSP_THREAD_QUEUE_SIZE,
        rtsp_read_timeout_seconds=RTSP_READ_TIMEOUT_SECONDS,
    )


def grayscale_enabled(camera):
    mode = normalize_grayscale_mode(
        camera.get("grayscale_mode")
    )
    if mode == "always":
        return True
    if mode == "auto":
        return night_modes.is_night(
            camera["id"]
        )
    return False


def add_video_filters(command, filters):
    return add_video_filters_impl(
        command,
        filters,
    )


def build_snapshot_command(
    camera,
    grayscale=False,
):
    return build_snapshot_command_impl(
        camera,
        source_camera=relay.source_camera(camera),
        ffmpeg_bin=FFMPEG_BIN,
        ffmpeg_input_args=ffmpeg_input_args,
        grayscale_enabled=grayscale_enabled,
        grayscale=grayscale,
    )


def dvrip_send_packet(
    sock,
    session,
    number,
    packet_type,
    payload,
):
    return dvrip_send_packet_impl(
        sock,
        session,
        number,
        packet_type,
        payload,
        header=DVRIP_HEADER,
    )


def dvrip_recv_packet(sock):
    return dvrip_recv_packet_impl(
        sock,
        header=DVRIP_HEADER,
    )


def dvrip_login(sock, target):
    return dvrip_login_impl(
        sock,
        target,
        header=DVRIP_HEADER,
    )


def dvrip_query_time(sock, session, number=4):
    return dvrip_query_time_impl(
        sock,
        session,
        number=number,
        header=DVRIP_HEADER,
    )


def dvrip_target(camera):
    return dvrip_target_impl(
        camera,
        default_profile_token=DEFAULT_PTZ_PROFILE_TOKEN,
        default_port=DVRIP_DEFAULT_PORT,
        default_user=DVRIP_DEFAULT_USER,
        default_passhash=DVRIP_DEFAULT_PASSHASH,
    )


def dvrip_time_target(camera):
    target_camera = dict(camera)
    if normalize_ptz_type(camera.get("ptz_type")) != "victure_dvrip":
        target_camera["ptz_url"] = ""
    return dvrip_target(target_camera)


def camera_time(camera, requested=None):
    return camera_time_impl(
        camera,
        requested,
        normalize_ptz_type=normalize_ptz_type,
        default_profile_token=DEFAULT_PTZ_PROFILE_TOKEN,
        default_port=DVRIP_DEFAULT_PORT,
        default_user=DVRIP_DEFAULT_USER,
        default_passhash=DVRIP_DEFAULT_PASSHASH,
        header=DVRIP_HEADER,
    )


def run_victure_dvrip_ptz_command(
    camera,
    action,
    speed,
    duration_ms,
):
    return run_victure_dvrip_ptz_command_impl(
        camera,
        action,
        speed,
        duration_ms,
        commands=DVRIP_PTZ_COMMANDS,
        move_vectors=PTZ_MOVE_VECTORS,
        default_profile_token=DEFAULT_PTZ_PROFILE_TOKEN,
        default_port=DVRIP_DEFAULT_PORT,
        default_user=DVRIP_DEFAULT_USER,
        default_passhash=DVRIP_DEFAULT_PASSHASH,
        header=DVRIP_HEADER,
    )


def victure_direct_target(camera):
    return victure_direct_target_impl(
        camera,
        default_port=VICTURE_DIRECT_DEFAULT_PORT,
    )


def run_victure_direct_ptz_command(
    camera,
    action,
    speed,
):
    return run_victure_direct_ptz_command_impl(
        camera,
        action,
        speed,
        direct_actions=VICTURE_DIRECT_ACTIONS,
        default_port=VICTURE_DIRECT_DEFAULT_PORT,
    )


def onvif_move_body(
    action,
    speed,
    duration_ms,
    profile_token,
    continuous=False,
):
    return onvif_move_body_impl(
        action,
        speed,
        duration_ms,
        profile_token,
        move_vectors=PTZ_MOVE_VECTORS,
        continuous=continuous,
    )


def run_ptz_command(camera, payload):
    return run_ptz_command_impl(
        camera,
        payload,
        normalize_ptz_type=normalize_ptz_type,
        normalize_ptz_speed=normalize_ptz_speed,
        normalize_bool=normalize_bool,
        bounded_int=bounded_int,
        default_ptz_speed=DEFAULT_PTZ_SPEED,
        default_duration_ms=PTZ_DEFAULT_DURATION_MS,
        move_vectors=PTZ_MOVE_VECTORS,
        run_victure_dvrip=run_victure_dvrip_ptz_command,
        run_victure_direct=run_victure_direct_ptz_command,
        discover_camera_onvif=discover_camera_onvif,
        onvif_error=OnvifError,
        normalize_ptz_profile_token=normalize_ptz_profile_token,
        onvif_payload_credentials=onvif_payload_credentials,
        onvif_allowed_endpoint_hosts=onvif_allowed_endpoint_hosts,
        onvif_soap_post=onvif_soap_post,
        goto_preset_body=goto_preset_body,
    )


class NightModeManager(BaseNightModeManager):
    def __init__(self):
        super().__init__(
            ffmpeg_bin=FFMPEG_BIN,
            ffmpeg_input_args=ffmpeg_input_args,
            list_cameras=list_cameras,
            iso_now=iso_now,
            sample_interval_seconds=NIGHT_SAMPLE_INTERVAL_SECONDS,
            on_seconds=NIGHT_ON_SECONDS,
            off_seconds=NIGHT_OFF_SECONDS,
            on_brightness=NIGHT_ON_BRIGHTNESS,
            on_saturation=NIGHT_ON_SATURATION,
            dark_brightness=NIGHT_DARK_BRIGHTNESS,
            off_brightness=NIGHT_OFF_BRIGHTNESS,
            off_saturation=NIGHT_OFF_SATURATION,
        )


night_modes = NightModeManager()


class RecorderSupervisor(BaseRecorderSupervisor):
    def __init__(self):
        super().__init__(
            relay=relay,
            build_ffmpeg_command=build_ffmpeg_command,
            add_event=add_event,
            redact_camera_text=lambda text, camera: redact_camera_text(
                text, camera
            ),
            get_camera=get_camera,
            camera_dir=camera_dir,
            list_cameras=list_cameras,
            schedule_active=schedule_active,
            iso_now=iso_now,
            scan_interval_seconds=SCAN_INTERVAL_SECONDS,
            retention_interval_seconds=RETENTION_INTERVAL_SECONDS,
            start_grace_seconds=RECORDER_START_GRACE_SECONDS,
            stale_seconds=RECORDER_STALE_SECONDS,
            recordings_dir=RECORDINGS_DIR,
            get_app_settings=get_app_settings,
        )


recorder = RecorderSupervisor()


def scan_segments(camera, date_value=None):
    return scan_segments_impl(
        camera,
        date_value,
        camera_dir=camera_dir,
        segment_re=SEGMENT_RE,
    )


def segment_start(path):
    return segment_start_impl(path, SEGMENT_RE)


def recording_coverage(camera):
    return recording_coverage_impl(
        camera,
        camera_dir=camera_dir,
        segment_re=SEGMENT_RE,
    )


def camera_nominal_seconds(camera):
    try:
        return max(5, int(camera.get("segment_seconds") or DEFAULT_SEGMENT_SECONDS))
    except (TypeError, ValueError):
        return 60


def local_now():
    return datetime.now().replace(microsecond=0)


def camera_timeline(camera, day):
    result = playback.day_timeline(
        camera_dir(camera),
        day,
        camera_nominal_seconds(camera),
        now=local_now(),
    )
    result["camera_id"] = camera["id"]
    result["events"] = camera_events_for_day(camera["id"], result["date"])
    return result


def camera_recording_days(camera, month):
    result = playback.recording_days(
        camera_dir(camera),
        month,
        camera_nominal_seconds(camera),
    )
    result["camera_id"] = camera["id"]
    result["range"] = playback.recording_range(camera_dir(camera))
    return result


def camera_events_for_day(camera_id, day):
    """Recorder and detection events of one local day, for timeline markers."""
    start = playback.parse_day(day).astimezone(timezone.utc)
    end = (playback.parse_day(day) + timedelta(days=1)).astimezone(timezone.utc)
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT id, level, message, created_at, kind FROM recorder_events "
            "WHERE camera_id = ? AND created_at >= ? AND created_at < ? "
            "ORDER BY created_at LIMIT 500",
            (camera_id, start.isoformat(), end.isoformat()),
        ).fetchall()
    events = []
    day_start = playback.parse_day(day)
    for row in rows:
        try:
            moment = datetime.fromisoformat(row["created_at"]).astimezone().replace(tzinfo=None)
        except ValueError:
            continue
        events.append(
            {
                "id": row["id"],
                "level": row["level"],
                "kind": row["kind"],
                "message": row["message"],
                "time": moment.strftime("%Y-%m-%dT%H:%M:%S"),
                "offset": round((moment - day_start).total_seconds(), 1),
            }
        )
    return events


exports = playback.ExportStore(lambda: DB_PATH.parent / "exports", ffmpeg_bin=FFMPEG_BIN)


def create_export(camera, start, end, owner):
    return exports.create(
        camera,
        camera_dir(camera),
        playback.parse_local_time(start),
        playback.parse_local_time(end),
        owner,
        camera_nominal_seconds(camera),
    )


def probe_stream_url(
    url,
    payload,
    select_streams,
    show_entries,
    low_latency=True,
):
    return probe_stream_url_impl(
        url,
        payload,
        select_streams,
        show_entries,
        stream_url_prefixes=STREAM_URL_PREFIXES,
        ffprobe_bin=FFPROBE_BIN,
        rtsp_probesize=RTSP_PROBESIZE,
        rtsp_analyze_duration=RTSP_ANALYZE_DURATION,
        rtsp_live_probesize=RTSP_LIVE_PROBESIZE,
        rtsp_live_analyze_duration=RTSP_LIVE_ANALYZE_DURATION,
        low_latency=low_latency,
    )


def test_stream(payload):
    return test_stream_impl(
        payload,
        stream_url_prefixes=STREAM_URL_PREFIXES,
        normalize_bool=normalize_bool,
        probe_stream_url=probe_stream_url,
    )


def redact_camera_text(text, camera):
    return redact_camera_text_impl(text, camera)


def stream_summary(probe):
    return stream_summary_impl(probe)


def live_diagnostics(camera, include_audio=True):
    return live_diagnostics_impl(
        camera,
        include_audio,
        probe_stream_url=probe_stream_url,
        go2rtc=go2rtc,
        redact_camera_text=redact_camera_text,
    )


def compatibility_recommendations(stream_result, discovery):
    return compatibility_recommendations_impl(
        stream_result,
        discovery,
    )


def camera_compatibility_report(
    camera,
    refresh_onvif=True,
):
    return camera_compatibility_report_impl(
        camera,
        refresh_onvif,
        test_stream=test_stream,
        discover_camera_onvif=discover_camera_onvif,
        onvif_error=OnvifError,
        iso_now=iso_now,
        server_version=f"HarpiaNVR/{server_version()}",
        go2rtc=go2rtc,
        redact_onvif_url=redact_onvif_url,
        redacted_discovery=redacted_discovery,
        relay=relay,
        recorder=recorder,
        recording_coverage=recording_coverage,
        compatibility_recommendations=compatibility_recommendations,
        redact_camera_text=redact_camera_text,
    )


def get_recent_events(camera_id=None):
    with db_conn() as conn:
        if camera_id:
            rows = conn.execute(
                "SELECT * FROM recorder_events WHERE camera_id = ? ORDER BY id DESC LIMIT 20",
                (camera_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM recorder_events ORDER BY id DESC LIMIT 50").fetchall()
    return [dict(row) for row in rows]


def disk_status():
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(RECORDINGS_DIR)
    return {"total": usage.total, "used": usage.used, "free": usage.free}


def stream_identity(handler, parsed):
    return http_auth_module.stream_identity(
        handler,
        parsed,
        get_integration_token=get_integration_token,
        resolve_media_token=resolve_media_token,
        authenticate_user=authenticate_user,
        basic_failure_limiter=basic_failure_limiter,
        account_lockout=account_lockout,
    )


def valid_stream_auth(handler, parsed):
    """1.x compatibility: whether a cookieless media request is authenticated."""
    return bool(stream_identity(handler, parsed))


def valid_app_auth(handler):
    return valid_app_auth_impl(
        handler.headers,
        APP_TOKEN,
    )


login_limiter = LoginLimiter()
basic_failure_limiter = LoginLimiter()


class NvrHandler(BaseNvrHandler):
    app = sys.modules[__name__]



def main():
    os.umask(0o077)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    audit_log().start()
    notifier.start()
    go2rtc.start(list_cameras())
    recorder.start()
    server = NvrHTTPServer((APP_HOST, APP_PORT), NvrHandler)

    def handle_signal(signum, _frame):
        print(f"Received signal {signum}, shutting down.")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    print(f"Harpia NVR listening on http://{APP_HOST}:{APP_PORT}")
    try:
        server.serve_forever()
    finally:
        recorder.shutdown()
        audit_log().shutdown()
        go2rtc.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
