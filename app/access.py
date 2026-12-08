"""Central role and route authorization for Harpia NVR.

Every authenticated route must appear in ROUTES. A request whose method and
path match no entry is refused, so a new endpoint is unreachable until it is
given a capability here. Roles are granted capabilities, never routes.
"""

import re

ROLES = ("admin", "user", "viewer")

# Capabilities -----------------------------------------------------------
SELF = "self"                      # own session, password, status
VIEW_LIVE = "view_live"            # live wall, HLS, WebRTC/MSE
VIEW_RECORDINGS = "view_recordings"  # timeline, playback, download, export
OPERATE = "operate"                # PTZ, Tapo, recorder and live controls
MANAGE_CAMERAS = "manage_cameras"  # create/edit/delete/discover cameras
MANAGE_USERS = "manage_users"
MANAGE_SETTINGS = "manage_settings"
VIEW_AUDIT = "view_audit"
MANAGE_AUDIT = "manage_audit"      # retention and manual purge

ROLE_CAPABILITIES = {
    "admin": frozenset(
        {
            SELF,
            VIEW_LIVE,
            VIEW_RECORDINGS,
            OPERATE,
            MANAGE_CAMERAS,
            MANAGE_USERS,
            MANAGE_SETTINGS,
            VIEW_AUDIT,
            MANAGE_AUDIT,
        }
    ),
    "user": frozenset({SELF, VIEW_LIVE, VIEW_RECORDINGS, OPERATE}),
    "viewer": frozenset({SELF, VIEW_LIVE}),
}

CAMERA = r"[a-f0-9]{1,64}"
USERNAME = r"[^/]{1,80}"

# (methods, path pattern, capability). Patterns are full matches.
ROUTES = (
    # Session and identity
    (("POST",), r"/api/auth/logout", SELF),
    (("POST",), r"/api/auth/password", SELF),
    (("POST",), r"/api/auth/totp/(?:setup|enable|disable)", SELF),
    (("GET",), r"/api/status", SELF),
    (("GET",), r"/api/cameras", SELF),
    (("GET",), r"/api/stream", SELF),
    # Live
    (("GET", "HEAD"), r"/go2rtc/api/ws", VIEW_LIVE),
    (("GET", "HEAD"), rf"/live/{CAMERA}/[^/]+", VIEW_LIVE),
    # Recordings
    (("GET",), r"/api/events", VIEW_RECORDINGS),
    (("GET",), r"/api/coverage", VIEW_RECORDINGS),
    (("GET",), r"/api/segments", VIEW_RECORDINGS),
    (("GET",), r"/api/timeline", VIEW_RECORDINGS),
    (("GET",), r"/api/recording-days", VIEW_RECORDINGS),
    (("GET", "HEAD"), rf"/media/{CAMERA}/[^/]+", VIEW_RECORDINGS),
    (("GET", "HEAD"), r"/export/[A-Za-z0-9_-]{8,64}\.mp4", VIEW_RECORDINGS),
    (("POST",), r"/api/exports", VIEW_RECORDINGS),
    # Operation
    (("POST",), rf"/api/cameras/{CAMERA}/ptz", OPERATE),
    (("POST",), rf"/api/cameras/{CAMERA}/tapo/(?:probe|control)", OPERATE),
    (("GET",), rf"/api/cameras/{CAMERA}/tapo/state", OPERATE),
    (("POST",), rf"/api/cameras/{CAMERA}/(?:recorder|live)/(?:start|stop|restart)", OPERATE),
    (("GET",), rf"/api/cameras/{CAMERA}/time", OPERATE),
    (("GET",), rf"/api/cameras/{CAMERA}/live/diagnostics", OPERATE),
    # Camera configuration
    (("POST",), r"/api/cameras", MANAGE_CAMERAS),
    (("PUT", "DELETE"), rf"/api/cameras/{CAMERA}", MANAGE_CAMERAS),
    (("POST",), rf"/api/cameras/{CAMERA}/(?:onvif/discover|compatibility|time)", MANAGE_CAMERAS),
    (("GET",), rf"/api/cameras/{CAMERA}/compatibility-report", MANAGE_CAMERAS),
    (("POST",), r"/api/test-stream", MANAGE_CAMERAS),
    (("POST",), r"/api/onvif/discover", MANAGE_CAMERAS),
    # Users
    (("GET", "POST"), r"/api/users", MANAGE_USERS),
    (("PUT", "DELETE"), rf"/api/users/{USERNAME}", MANAGE_USERS),
    (("PUT",), rf"/api/users/{USERNAME}/password", MANAGE_USERS),
    (("PUT",), rf"/api/users/{USERNAME}/cameras", MANAGE_USERS),
    (("POST",), rf"/api/users/{USERNAME}/sessions/revoke", MANAGE_USERS),
    (("POST",), rf"/api/users/{USERNAME}/totp/reset", MANAGE_USERS),
    # Settings
    (("GET", "PUT"), r"/api/settings", MANAGE_SETTINGS),
    (("POST",), r"/api/settings/integration-token/rotate", MANAGE_SETTINGS),
    (("GET",), r"/api/settings/integration-token", MANAGE_SETTINGS),
    (("GET", "PUT"), r"/api/notifications", MANAGE_SETTINGS),
    (("POST",), r"/api/notifications/test", MANAGE_SETTINGS),
    (("GET",), r"/api/system/health", MANAGE_SETTINGS),
    # Audit
    (("GET",), r"/api/audit", VIEW_AUDIT),
    (("GET",), r"/api/audit/export\.csv", VIEW_AUDIT),
    (("PUT",), r"/api/audit/settings", MANAGE_AUDIT),
    (("POST",), r"/api/audit/purge", MANAGE_AUDIT),
)

_COMPILED = tuple(
    (frozenset(methods), re.compile(pattern), capability)
    for methods, pattern, capability in ROUTES
)

# Static assets need a session but no capability beyond being signed in.
_STATIC = re.compile(r"/(?:[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)?")


def has_capability(role, capability):
    return capability in ROLE_CAPABILITIES.get(role, frozenset())


def required_capability(method, path):
    """Return the capability a route needs, or None for an unknown route."""
    for methods, pattern, capability in _COMPILED:
        if method in methods and pattern.fullmatch(path):
            return capability
    return None


def is_api_path(path):
    return path.startswith(("/api/", "/go2rtc/", "/live/", "/media/", "/export/", "/ha/"))


def authorize(role, method, path):
    """Decide whether a signed-in role may call a route.

    Returns (allowed, reason). reason is "unknown" when no route matches, so
    callers can answer 404 instead of revealing which routes exist.
    """
    if not is_api_path(path):
        if method in ("GET", "HEAD") and _STATIC.fullmatch(path):
            return True, ""
        return False, "unknown"
    capability = required_capability(method, path)
    if capability is None:
        return False, "unknown"
    if not has_capability(role, capability):
        return False, "forbidden"
    return True, ""


def capabilities(role):
    return sorted(ROLE_CAPABILITIES.get(role, frozenset()))
