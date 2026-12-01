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
    server_version = "HarpiaNVR/0.1"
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

    def end_headers(self):
        self.send_header(
            "X-Frame-Options",
            "DENY",
        )
        self.send_header(
            "Content-Security-Policy",
            (
                "frame-ancestors 'none'; "
                "base-uri 'self'"
            ),
        )
        self.send_header(
            "Referrer-Policy",
            "same-origin",
        )
        super().end_headers()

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
        return cookies.get(
            self.app.AUTH_COOKIE_NAME,
            cookies.get(
                self.app.LEGACY_AUTH_COOKIE_NAME,
                "",
            ),
        )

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
        return self._auth_user

    def auth_role(self):
        if not hasattr(self, "_auth_role"):
            self._auth_role = (
                self.app.get_user_role(
                    self.auth_user()
                )
                if self.auth_user()
                else None
            )
        return self._auth_role

    def is_public_path(self, parsed):
        public_paths = {
            "/login.html",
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
        }
        return parsed.path in public_paths

    def ensure_authorized(self, parsed):
        if self.is_public_path(parsed):
            return True

        if parsed.path.startswith("/api/apps/"):
            if self.app.valid_app_auth(self):
                return True
            self.send_error_json(
                HTTPStatus.UNAUTHORIZED,
                "Harpia NVR app token required.",
            )
            return False

        if parsed.path.startswith(
            (
                "/ha/",
                "/live/",
                "/media/",
            )
        ):
            if self.app.valid_stream_auth(
                self,
                parsed,
            ):
                return True
            if parsed.path.startswith("/ha/"):
                self.send_basic_auth_required()
                return False

        username = self.auth_user()
        if username:
            role = self.auth_role()
            admin_only = (
                parsed.path.startswith("/api/users")
                or parsed.path == "/api/settings"
            )
            if admin_only and role != "admin":
                self.send_error_json(
                    HTTPStatus.FORBIDDEN,
                    "Administrator access required.",
                )
                return False
            camera_configuration = (
                parsed.path == "/api/cameras"
                and self.command == "POST"
            ) or (
                re.fullmatch(
                    r"/api/cameras/[a-f0-9]+",
                    parsed.path,
                )
                and self.command in ("PUT", "DELETE")
            ) or (
                parsed.path in (
                    "/api/test-stream",
                    "/api/onvif/discover",
                )
                and self.command == "POST"
            ) or (
                re.fullmatch(
                    r"/api/cameras/[a-f0-9]+/"
                    r"onvif/discover",
                    parsed.path,
                )
                and self.command == "POST"
            )
            if role == "user" and camera_configuration:
                self.send_error_json(
                    HTTPStatus.FORBIDDEN,
                    "Administrators manage camera configuration.",
                )
                return False
            if (
                role == "viewer"
                and self.command not in ("GET", "HEAD")
                and parsed.path != "/api/auth/logout"
            ):
                self.send_error_json(
                    HTTPStatus.FORBIDDEN,
                    "Viewer accounts are read-only.",
                )
                return False
            if role == "viewer" and (
                parsed.path.startswith("/api/cameras/")
                or parsed.path in ("/api/cameras",)
                or parsed.path in (
                    "/api/coverage",
                    "/api/segments",
                )
            ):
                if parsed.path not in (
                    "/api/cameras",
                ):
                    self.send_error_json(
                        HTTPStatus.FORBIDDEN,
                        "Viewer accounts are limited to live camera viewing.",
                    )
                    return False
            return True

        if parsed.path.startswith("/api/"):
            self.send_error_json(
                HTTPStatus.UNAUTHORIZED,
                "Authentication required.",
            )
        else:
            self.redirect("/login.html")
        return False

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

    def session_cookie(self, session_id):
        return (
            f"{self.app.AUTH_COOKIE_NAME}="
            f"{session_id}; Path=/; "
            "HttpOnly; SameSite=Lax; "
            f"Max-Age="
            f"{self.app.AUTH_SESSION_TTL_SECONDS}"
        )

    def session_cookies(self, session_id):
        current = self.session_cookie(session_id)
        legacy = current.replace(
            self.app.AUTH_COOKIE_NAME,
            self.app.LEGACY_AUTH_COOKIE_NAME,
            1,
        )
        return (
            ("Set-Cookie", current),
            ("Set-Cookie", legacy),
        )

    def expired_session_cookie(self):
        return (
            f"{self.app.AUTH_COOKIE_NAME}=; "
            "Path=/; HttpOnly; "
            "SameSite=Lax; Max-Age=0"
        )

    def expired_session_cookies(self):
        current = self.expired_session_cookie()
        legacy = current.replace(
            self.app.AUTH_COOKIE_NAME,
            self.app.LEGACY_AUTH_COOKIE_NAME,
            1,
        )
        return (
            ("Set-Cookie", current),
            ("Set-Cookie", legacy),
        )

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
