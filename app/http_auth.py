import base64
import hmac
import ipaddress
import threading
import time
from urllib.parse import parse_qs


def parse_cookie_header(value):
    cookies = {}
    for part in str(value or "").split(";"):
        if "=" not in part:
            continue
        key, raw_value = part.split("=", 1)
        cookies[key.strip()] = raw_value.strip()
    return cookies


def bearer_token(headers):
    value = headers.get("Authorization", "")
    scheme, _, token = value.partition(" ")
    if scheme.lower() == "bearer" and token:
        return token.strip()
    return ""


def valid_app_auth(headers, expected):
    """Validate the dedicated app bearer token without accepting sessions."""
    expected = str(expected or "")
    provided = bearer_token(headers)
    return bool(
        expected
        and provided
        and hmac.compare_digest(
            provided.encode("utf-8"),
            expected.encode("utf-8"),
        )
    )


def basic_auth_credentials(headers):
    value = headers.get("Authorization", "")
    scheme, _, token = value.partition(" ")
    if scheme.lower() != "basic" or not token:
        return None, None
    try:
        decoded = base64.b64decode(
            token,
            validate=True,
        ).decode("utf-8")
    except (
        ValueError,
        UnicodeDecodeError,
    ):
        return None, None
    username, separator, password = decoded.partition(":")
    if not separator:
        return None, None
    return username, password


INTEGRATION_PRINCIPAL = "integration"


def constant_time_equal(provided, expected):
    try:
        return bool(
            expected
            and provided
            and hmac.compare_digest(
                str(provided).encode("utf-8"),
                str(expected).encode("utf-8"),
            )
        )
    except (TypeError, ValueError):
        return False


def stream_identity(
    handler,
    parsed,
    *,
    get_integration_token,
    resolve_media_token,
    authenticate_user,
    basic_failure_limiter,
    account_lockout=None,
):
    """Identify a cookieless media request.

    Returns a username, INTEGRATION_PRINCIPAL for the Home Assistant style
    integration token, or None. The integration token is only ever accepted
    by callers for live and snapshot paths, never for recordings.
    """
    query = parse_qs(parsed.query)
    provided = (
        query.get("token", [""])[0]
        or bearer_token(handler.headers)
    )
    if provided:
        username = resolve_media_token(provided)
        if username:
            return username
        if constant_time_equal(provided, get_integration_token()):
            return INTEGRATION_PRINCIPAL

    username, password = basic_auth_credentials(
        handler.headers
    )
    if not username:
        return None

    peer = handler.client_address[0]
    if basic_failure_limiter.blocked(peer):
        return None
    if account_lockout and account_lockout.locked(username):
        return None

    authenticated = authenticate_user(
        username,
        password,
    )
    if not authenticated:
        basic_failure_limiter.allow(peer)
        if account_lockout:
            account_lockout.failure(username)
        return None
    if account_lockout:
        account_lockout.success(username)
    return authenticated


def parse_networks(value):
    networks = []
    for item in str(value or "").replace(";", ",").split(","):
        item = item.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            print(f"Ignoring invalid trusted proxy network: {item}")
    return tuple(networks)


def _in_networks(address, networks):
    try:
        ip = ipaddress.ip_address(str(address).strip())
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_ip(handler, trusted_networks):
    """Return the real client address.

    X-Forwarded-For is only honoured when the direct peer is a configured
    trusted proxy; the right-most address that is not itself a trusted proxy
    is the client.
    """
    peer = handler.client_address[0]
    if not trusted_networks or not _in_networks(peer, trusted_networks):
        return peer
    forwarded = handler.headers.get("X-Forwarded-For", "")
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    for hop in reversed(hops):
        if not _in_networks(hop, trusted_networks):
            try:
                return str(ipaddress.ip_address(hop))
            except ValueError:
                return peer
    return peer


def request_is_https(handler, trusted_networks, cookie_secure_mode="auto"):
    mode = str(cookie_secure_mode or "auto").strip().lower()
    if mode in ("1", "true", "yes", "on", "always"):
        return True
    if mode in ("0", "false", "no", "off", "never"):
        return False
    peer = handler.client_address[0]
    if trusted_networks and _in_networks(peer, trusted_networks):
        proto = handler.headers.get("X-Forwarded-Proto", "")
        return proto.split(",")[0].strip().lower() == "https"
    return False


class AccountLockout:
    """Temporarily lock a username after repeated failed sign-ins.

    State is keyed by the normalised username whether or not the account
    exists, so the lockout response never reveals which usernames are real.
    """

    def __init__(self, threshold=5, window_seconds=900, lock_seconds=180, clock=time.monotonic):
        self.threshold = max(1, int(threshold))
        self.window_seconds = max(1, int(window_seconds))
        self.lock_seconds = max(1, int(lock_seconds))
        self.clock = clock
        self.lock = threading.Lock()
        self.entries = {}

    @staticmethod
    def key(username):
        return str(username or "").strip().lower()[:80]

    def _prune(self, now):
        if len(self.entries) < 4096:
            return
        self.entries = {
            key: entry
            for key, entry in self.entries.items()
            if entry["locked_until"] > now
            or now - entry["first"] < self.window_seconds
        }

    def locked(self, username):
        with self.lock:
            entry = self.entries.get(self.key(username))
            return bool(entry and entry["locked_until"] > self.clock())

    def remaining(self, username):
        with self.lock:
            entry = self.entries.get(self.key(username))
            if not entry:
                return 0
            return max(0, int(entry["locked_until"] - self.clock() + 0.999))

    def failure(self, username):
        """Record a failure; return True when this failure locks the account."""
        now = self.clock()
        key = self.key(username)
        with self.lock:
            self._prune(now)
            entry = self.entries.get(key)
            if not entry or now - entry["first"] >= self.window_seconds:
                entry = {"first": now, "count": 0, "locked_until": 0}
            entry["count"] += 1
            just_locked = False
            if entry["count"] >= self.threshold:
                entry["locked_until"] = now + self.lock_seconds
                entry["first"] = now
                entry["count"] = 0
                just_locked = True
            self.entries[key] = entry
            return just_locked

    def success(self, username):
        with self.lock:
            self.entries.pop(self.key(username), None)

    def clear(self, username):
        self.success(username)


class LoginLimiter:
    """Bound unauthenticated password work per peer without trusting proxy headers."""

    def __init__(self):
        self.lock = threading.Lock()
        self.attempts = {}

    def blocked(self, peer):
        with self.lock:
            started, count = self.attempts.get(
                peer,
                (0, 0),
            )
            return (
                count >= 20
                and time.monotonic() - started < 60
            )

    def allow(self, peer):
        now = time.monotonic()
        with self.lock:
            self.attempts = {
                key: entry
                for key, entry in self.attempts.items()
                if now - entry[0] < 60
            }
            started, count = self.attempts.get(
                peer,
                (now, 0),
            )
            if (
                count >= 20
                or (
                    peer not in self.attempts
                    and len(self.attempts) >= 4096
                )
            ):
                return False
            self.attempts[peer] = (
                started,
                count + 1,
            )
            return True
