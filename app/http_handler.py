import json
import re
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
from urllib.parse import urlparse

try:
    from app import http_api
except ModuleNotFoundError:
    import http_api


class NvrHandler(SimpleHTTPRequestHandler):
    # No version number: the Server header should not advertise what to attack.
    server_version = "HarpiaNVR"
    sys_version = ""

    def version_string(self):
        return self.server_version
    app = None

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def ensure_same_origin(self):
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlparse(origin)
            if (
                parsed.scheme not in ("http", "https")
                or parsed.netloc.lower()
                != self.headers.get(
                    "Host", ""
                ).lower()
            ):
                self.send_error_json(
                    HTTPStatus.FORBIDDEN,
                    "Cross-origin request denied.",
                )
                return False

        if (
            self.headers.get("Sec-Fetch-Site")
            == "cross-site"
        ):
            self.send_error_json(
                HTTPStatus.FORBIDDEN,
                "Cross-site request denied.",
            )
            return False
        return True

    CONTENT_SECURITY_POLICY = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "worker-src 'self'; "
        "manifest-src 'self'; "
        "object-src 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'"
    )

    def connect_sources(self):
        """WebSocket origins for the same host (Safari does not map 'self' to ws:)."""
        host = self.headers.get("Host", "") if getattr(self, "headers", None) else ""
        if not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]{1,255}", host or ""):
            return ""
        return f" ws://{host} wss://{host}"

    def end_headers(self):
        self.send_header(
            "X-Frame-Options",
            "DENY",
        )
        self.send_header(
            "Content-Security-Policy",
            self.CONTENT_SECURITY_POLICY.replace(
                "connect-src 'self'",
                "connect-src 'self'" + self.connect_sources(),
            ),
        )
        self.send_header(
            "Referrer-Policy",
            "same-origin",
        )
        self.send_header(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        self.send_header(
            "Cross-Origin-Opener-Policy",
            "same-origin",
        )
        if self.app is not None and self.is_https():
            self.send_header(
                "Strict-Transport-Security",
                "max-age=31536000",
            )
        super().end_headers()

    def client_ip(self):
        if not hasattr(self, "_client_ip"):
            self._client_ip = self.app.client_ip(self)
        return self._client_ip

    def is_https(self):
        if not hasattr(self, "_is_https"):
            try:
                self._is_https = bool(self.app.request_is_https(self))
            except AttributeError:
                self._is_https = False
        return self._is_https

    def log_message(self, fmt, *args):
        message = fmt % args
        message = re.sub(
            r"([?&]token=)[^\s&]+",
            r"\1<redacted>",
            message,
        )
        print(
            f"{self.address_string()} - "
            f"{message}"
        )

    def send_json(
        self,
        value,
        status=HTTPStatus.OK,
        headers=None,
        indent=None,
    ):
        data = json.dumps(
            value,
            indent=indent,
        ).encode("utf-8")
        self.send_response(status)
        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8",
        )
        self.send_header(
            "Content-Length",
            str(len(data)),
        )
        self.send_header(
            "X-Content-Type-Options",
            "nosniff",
        )
        self.send_header(
            "Cache-Control",
            "no-store",
        )
        header_items = headers or {}
        if hasattr(header_items, "items"):
            header_items = header_items.items()
        for key, header_value in header_items:
            self.send_header(
                key,
                header_value,
            )
        self.end_headers()
        if (
            getattr(
                self,
                "command",
                "GET",
            )
            != "HEAD"
        ):
            self.wfile.write(data)

    def send_error_json(
        self,
        status,
        message,
    ):
        self.send_json(
            {"error": message},
            status,
        )

    def session_id(self):
        cookies = self.app.parse_cookie_header(
            self.headers.get("Cookie", "")
        )
        return cookies.get(self.app.AUTH_COOKIE_NAME, "")

    def auth_user(self):
        if not hasattr(
            self,
            "_auth_user",
        ):
            self._auth_user = (
                self.app.current_session_user(
                    self.session_id()
                )
            )
            self._auth_via = "session" if self._auth_user else ""
        return self._auth_user

    def auth_role(self):
        if not hasattr(self, "_auth_role"):
            user = self.auth_user()
            self._auth_role = (
                self.app.get_user_role(user)
                if user
                else None
            )
        return self._auth_role

    def auth_via(self):
        self.auth_user()
        return getattr(self, "_auth_via", "")

    def is_public_path(self, parsed):
        public_paths = {
            "/login.html",
            "/login.js",
            "/boot.js",
            "/styles.css",
            "/favicon.ico",
            "/favicon.svg",
            "/manifest.webmanifest",
            "/service-worker.js",
            "/pwa-icon-192.png",
            "/pwa-icon-512.png",
            "/api/health",
            "/api/auth/state",
            "/api/auth/login",
            "/api/auth/setup",
            "/api/auth/totp",
        }
        return parsed.path in public_paths

    def authenticate_stream_request(self, parsed):
        """Resolve a cookieless identity for media paths (token or Basic)."""
        identity = self.app.stream_identity(self, parsed)
        if not identity:
            return False
        self._auth_user = identity
        if identity == self.app.INTEGRATION_PRINCIPAL:
            self._auth_via = "integration"
            self._auth_role = "integration"
        else:
            self._auth_via = "token"
        return True

    def deny(self, parsed, reason):
        if reason == "unknown":
            self.send_error_json(HTTPStatus.NOT_FOUND, "Not found.")
        else:
            self.send_error_json(
                HTTPStatus.FORBIDDEN,
                "You do not have permission for this action.",
            )
            self.app.audit_denied(self, parsed)
        return False

    def ensure_authorized(self, parsed):
        if self.is_public_path(parsed):
            return True

        if parsed.path.startswith("/api/apps/"):
            if (
                parsed.path == "/api/apps/events"
                and self.app.valid_app_auth(self)
            ):
                self._auth_user = "app"
                self._auth_via = "app_token"
                self._auth_role = "app"
                return True
            self.send_error_json(
                HTTPStatus.UNAUTHORIZED,
                "Harpia NVR app token required.",
            )
            return False

        media_path = parsed.path.startswith(
            ("/ha/", "/live/", "/media/", "/export/")
        )

        username = self.auth_user()
        if not username and media_path:
            self.authenticate_stream_request(parsed)
            username = self._auth_user

        if not username:
            if parsed.path.startswith("/ha/"):
                self.send_basic_auth_required()
            elif self.app.access.is_api_path(parsed.path):
                self.send_error_json(
                    HTTPStatus.UNAUTHORIZED,
                    "Authentication required.",
                )
            else:
                self.redirect("/login.html")
            return False

        role = self.auth_role()
        if role == "integration":
            # The integration token reaches live HLS and snapshots only.
            if parsed.path.startswith(("/ha/", "/live/")) and self.command in ("GET", "HEAD"):
                return True
            return self.deny(parsed, "forbidden")

        if parsed.path.startswith("/ha/"):
            if self.app.access.has_capability(role, self.app.access.VIEW_LIVE):
                camera_id = self.app.camera_id_for_request(parsed)
                if camera_id and not self.app.user_can_access_camera(username, role, camera_id):
                    return self.deny(parsed, "forbidden")
                return True
            return self.deny(parsed, "forbidden")

        allowed, reason = self.app.access.authorize(
            role,
            self.command,
            parsed.path,
        )
        if not allowed:
            return self.deny(parsed, reason)

        camera_id = self.app.camera_id_for_request(parsed)
        if camera_id and not self.app.user_can_access_camera(username, role, camera_id):
            return self.deny(parsed, "forbidden")
        return True

    def redirect(self, location):
        self.send_response(
            HTTPStatus.SEE_OTHER
        )
        self.send_header(
            "Location",
            location,
        )
        self.send_header(
            "Content-Length",
            "0",
        )
        self.send_header(
            "Cache-Control",
            "no-store",
        )
        self.end_headers()

    def send_basic_auth_required(self):
        self.send_response(
            HTTPStatus.UNAUTHORIZED
        )
        self.send_header(
            "WWW-Authenticate",
            'Basic realm="Harpia NVR"',
        )
        self.send_header(
            "Content-Length",
            "0",
        )
        self.send_header(
            "Cache-Control",
            "no-store",
        )
        self.end_headers()

    def cookie_attributes(self):
        secure = "; Secure" if self.is_https() else ""
        return f"Path=/; HttpOnly; SameSite=Lax{secure}"

    def session_cookie(self, session_id):
        return (
            f"{self.app.AUTH_COOKIE_NAME}="
            f"{session_id}; {self.cookie_attributes()}; "
            f"Max-Age={self.app.AUTH_SESSION_TTL_SECONDS}"
        )

    def session_cookies(self, session_id):
        return (("Set-Cookie", self.session_cookie(session_id)),)

    def expired_session_cookie(self):
        return (
            f"{self.app.AUTH_COOKIE_NAME}=; "
            f"{self.cookie_attributes()}; Max-Age=0"
        )

    def expired_session_cookies(self):
        return (("Set-Cookie", self.expired_session_cookie()),)

    def do_GET(self):
        return http_api.do_GET(
            self,
            self.app,
        )

    def do_HEAD(self):
        return http_api.do_HEAD(
            self,
            self.app,
        )

    def do_POST(self):
        return http_api.do_POST(
            self,
            self.app,
        )

    def do_PUT(self):
        return http_api.do_PUT(
            self,
            self.app,
        )

    def do_DELETE(self):
        return http_api.do_DELETE(
            self,
            self.app,
        )

    def handle_auth_setup(self, payload):
        return http_api.handle_auth_setup(
            self,
            self.app,
            payload,
        )

    def handle_auth_totp(self, payload):
        return http_api.handle_auth_totp(
            self,
            self.app,
            payload,
        )

    def handle_auth_login(self, payload):
        return http_api.handle_auth_login(
            self,
            self.app,
            payload,
        )

    def handle_camera_control(
        self,
        camera_id,
        target,
        action,
    ):
        return http_api.handle_camera_control(
            self,
            self.app,
            camera_id,
            target,
            action,
        )

    def handle_recorder_control(
        self,
        camera,
        action,
    ):
        return http_api.handle_recorder_control(
            self,
            self.app,
            camera,
            action,
        )

    def handle_live_control(
        self,
        camera,
        action,
    ):
        return http_api.handle_live_control(
            self,
            self.app,
            camera,
            action,
        )

    def handle_camera_ptz(
        self,
        camera_id,
        payload,
    ):
        return http_api.handle_camera_ptz(
            self,
            self.app,
            camera_id,
            payload,
        )

    def handle_camera_tapo(
        self,
        camera_id,
        action,
        payload=None,
    ):
        return http_api.handle_camera_tapo(
            self,
            self.app,
            camera_id,
            action,
            payload,
        )

    def handle_app_event(self, payload):
        return http_api.handle_app_event(
            self,
            self.app,
            payload,
        )

    def handle_onvif_discovery(
        self,
        payload,
    ):
        return http_api.handle_onvif_discovery(
            self,
            self.app,
            payload,
        )

    def handle_camera_onvif_discovery(
        self,
        camera_id,
        payload=None,
    ):
        return (
            http_api.handle_camera_onvif_discovery(
                self,
                self.app,
                camera_id,
                payload,
            )
        )

    def handle_camera_compatibility(
        self,
        camera_id,
        download=False,
    ):
        return (
            http_api.handle_camera_compatibility(
                self,
                self.app,
                camera_id,
                download,
            )
        )

    def handle_camera_time(
        self,
        camera_id,
        payload=None,
    ):
        return http_api.handle_camera_time(
            self,
            self.app,
            camera_id,
            payload,
        )

    def handle_api_get(self, parsed):
        return http_api.handle_api_get(
            self,
            self.app,
            parsed,
        )

    def handle_go2rtc_proxy(
        self,
        parsed,
        head_only=False,
    ):
        return http_api.handle_go2rtc_proxy(
            self,
            self.app,
            parsed,
            head_only,
        )

    def proxy_go2rtc_websocket(
        self,
        upstream_path,
    ):
        return http_api.proxy_go2rtc_websocket(
            self,
            self.app,
            upstream_path,
        )

    def handle_home_assistant(
        self,
        parsed,
    ):
        return http_api.handle_home_assistant(
            self,
            self.app,
            parsed,
        )

    def handle_home_assistant_head(
        self,
        parsed,
    ):
        return (
            http_api.handle_home_assistant_head(
                self,
                self.app,
                parsed,
            )
        )

    def handle_live_hls(
        self,
        parsed,
        head_only=False,
    ):
        return http_api.handle_live_hls(
            self,
            self.app,
            parsed,
            head_only,
        )

    def handle_live_hls_head(
        self,
        parsed,
    ):
        return http_api.handle_live_hls_head(
            self,
            self.app,
            parsed,
        )

    def proxy_go2rtc_live_hls(
        self,
        upstream_path,
        camera_id,
        token="",
        head_only=False,
    ):
        return http_api.proxy_go2rtc_live_hls(
            self,
            self.app,
            upstream_path,
            camera_id,
            token,
            head_only,
        )

    def send_go2rtc_live_playlist(
        self,
        text,
        camera_id,
        token="",
    ):
        return (
            http_api.send_go2rtc_live_playlist(
                self,
                self.app,
                text,
                camera_id,
                token,
            )
        )

    def handle_snapshot(
        self,
        camera,
        grayscale=False,
    ):
        return http_api.handle_snapshot(
            self,
            self.app,
            camera,
            grayscale,
        )

    def handle_media(
        self,
        path,
        head_only=False,
    ):
        return http_api.handle_media(
            self,
            self.app,
            path,
            head_only,
        )

    def serve_static(
        self,
        path,
        head_only=False,
    ):
        return http_api.serve_static(
            self,
            self.app,
            path,
            head_only,
        )
