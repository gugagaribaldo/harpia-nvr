"""Short-lived, per-user media tokens.

Browsers reach /live/ and /media/ with the session cookie. Native apps and
players that cannot attach cookies use a media token instead: a signed,
expiring token bound to the user's session. Revoking the session (logout,
password change, role change, account deletion) revokes every token minted
from it, and the token carries the user's identity so authorization and
audit work exactly as they do for the cookie.
"""

import base64
import hashlib
import hmac
import json
import time

TOKEN_PREFIX = "m1"
DEFAULT_TTL_SECONDS = 12 * 60 * 60


def _b64encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text):
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _signature(secret, body):
    return hmac.new(
        str(secret).encode("utf-8"),
        body.encode("ascii"),
        hashlib.sha256,
    ).digest()


def mint(secret, username, session_digest, *, ttl_seconds=DEFAULT_TTL_SECONDS, now=None):
    now = int(now if now is not None else time.time())
    payload = {
        "u": str(username),
        "s": str(session_digest),
        "e": now + int(ttl_seconds),
    }
    body = _b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    return f"{TOKEN_PREFIX}.{body}.{_b64encode(_signature(secret, body))}"


def parse(secret, token, *, now=None):
    """Return the token payload when the signature and expiry are valid."""
    token = str(token or "")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX or len(token) > 1024:
        return None
    body, signature = parts[1], parts[2]
    try:
        expected = _signature(secret, body)
        provided = _b64decode(signature)
    except (ValueError, UnicodeEncodeError):
        return None
    if not hmac.compare_digest(expected, provided):
        return None
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    username = payload.get("u")
    digest = payload.get("s")
    expires = payload.get("e")
    if (
        not isinstance(username, str)
        or not isinstance(digest, str)
        or not isinstance(expires, int)
    ):
        return None
    now = int(now if now is not None else time.time())
    if expires <= now:
        return None
    return {"username": username, "session": digest, "expires": expires}


def looks_like_media_token(token):
    return str(token or "").startswith(TOKEN_PREFIX + ".")
