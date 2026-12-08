"""RFC 6238 time-based one-time passwords, standard library only."""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote

DIGITS = 6
PERIOD = 30
DRIFT_STEPS = 1
CHALLENGE_TTL_SECONDS = 300


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret):
    secret = str(secret or "").strip().replace(" ", "").upper()
    padding = "=" * (-len(secret) % 8)
    return base64.b32decode(secret + padding, casefold=True)


def code_at(secret, step):
    digest = hmac.new(_key(secret), struct.pack(">Q", int(step)), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** DIGITS)).zfill(DIGITS)


def current_step(now=None):
    return int((now if now is not None else time.time()) // PERIOD)


def verify(secret, code, *, last_step=0, now=None):
    """Return the matched time step, or None.

    A step at or before last_step is refused so a code cannot be replayed.
    """
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(code) != DIGITS or not secret:
        return None
    try:
        step = current_step(now)
        for candidate in range(step - DRIFT_STEPS, step + DRIFT_STEPS + 1):
            if candidate <= int(last_step or 0):
                continue
            if hmac.compare_digest(code_at(secret, candidate), code):
                return candidate
    except (ValueError, TypeError):
        return None
    return None


def provisioning_uri(secret, username, issuer="Harpia NVR"):
    label = quote(f"{issuer}:{username}")
    return (
        f"otpauth://totp/{label}?secret={secret}"
        f"&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"
    )


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_challenge(server_secret, username, now=None):
    """A signed, short-lived proof that the password step succeeded."""
    expires = int(now if now is not None else time.time()) + CHALLENGE_TTL_SECONDS
    body = _b64(json.dumps({"u": username, "e": expires}).encode("utf-8"))
    signature = hmac.new(
        str(server_secret).encode("utf-8"),
        b"totp-challenge." + body.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{body}.{_b64(signature)}"


def read_challenge(server_secret, challenge, now=None):
    try:
        body, signature = str(challenge or "").split(".", 1)
        expected = hmac.new(
            str(server_secret).encode("utf-8"),
            b"totp-challenge." + body.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(expected, _unb64(signature)):
            return None
        payload = json.loads(_unb64(body))
    except (ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get("u"), str):
        return None
    if int(payload.get("e", 0)) <= int(now if now is not None else time.time()):
        return None
    return payload["u"]
