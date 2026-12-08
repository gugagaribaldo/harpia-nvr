"""Encryption at rest for camera credentials and other stored secrets.

Values are sealed with AES-256-GCM. A sealed value looks like
``enc:v1:<base64(nonce || ciphertext || tag)>`` and is bound to the name of
the field it belongs to, so a ciphertext copied into another column fails
to open.

Key sources, first match wins:

1. ``NVR_SECRET_KEY``: 32 bytes as base64 or hex.
2. ``NVR_SECRET_KEY_FILE``: path to a file holding such a key.
3. ``<data dir>/secret.key``: generated on first start with mode 0600.

Keeping the key outside the data volume (options 1 or 2) means a copy of
the database or its backups does not reveal camera passwords. The default
key file still protects against leaks of the database file alone.
"""

import base64
import binascii
import os
import secrets
import threading
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "enc:v1:"
KEY_FILE_NAME = "secret.key"
CHECK_FIELD = "secret_box.check"
CHECK_VALUE = "harpia-nvr"


class SecretKeyError(RuntimeError):
    pass


def decode_key(text):
    text = str(text or "").strip()
    candidates = []
    try:
        candidates.append(base64.b64decode(text, validate=True))
    except (binascii.Error, ValueError):
        pass
    if "-" in text or "_" in text:
        try:
            candidates.append(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))
        except (binascii.Error, ValueError):
            pass
    try:
        candidates.append(bytes.fromhex(text))
    except ValueError:
        pass
    for key in candidates:
        if len(key) == 32:
            return key
    raise SecretKeyError("The secret key must be 32 bytes encoded as base64 or hex.")


def load_key(data_dir, environ=os.environ):
    value = environ.get("NVR_SECRET_KEY", "").strip()
    if value:
        return decode_key(value), "NVR_SECRET_KEY"
    path_value = environ.get("NVR_SECRET_KEY_FILE", "").strip()
    if path_value:
        path = Path(path_value)
        try:
            return decode_key(path.read_text(encoding="ascii")), str(path)
        except OSError as exc:
            raise SecretKeyError(f"Cannot read NVR_SECRET_KEY_FILE: {exc}") from None
    path = Path(data_dir) / KEY_FILE_NAME
    if path.exists():
        return decode_key(path.read_text(encoding="ascii")), str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        return decode_key(path.read_text(encoding="ascii")), str(path)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(base64.b64encode(key).decode("ascii") + "\n")
    print(f"Generated encryption key for stored credentials: {path}")
    return key, str(path)


class SecretBox:
    def __init__(self, key):
        if len(key) != 32:
            raise SecretKeyError("The secret key must be 32 bytes.")
        self._aead = AESGCM(key)

    def seal(self, field, value):
        value = "" if value is None else str(value)
        if not value or value.startswith(PREFIX):
            return value
        nonce = secrets.token_bytes(12)
        sealed = self._aead.encrypt(nonce, value.encode("utf-8"), field.encode("utf-8"))
        return PREFIX + base64.b64encode(nonce + sealed).decode("ascii")

    def open(self, field, value):
        value = "" if value is None else str(value)
        if not value.startswith(PREFIX):
            return value  # plaintext written before 2.0.0, sealed on migration
        try:
            raw = base64.b64decode(value[len(PREFIX):], validate=True)
            plain = self._aead.decrypt(raw[:12], raw[12:], field.encode("utf-8"))
        except (InvalidTag, binascii.Error, ValueError):
            raise SecretKeyError(
                f"A stored secret ({field}) cannot be decrypted with the configured key."
            ) from None
        return plain.decode("utf-8")


_lock = threading.Lock()
_boxes = {}
_data_dir_provider = None


def configure(data_dir_provider):
    """Set how to find the data directory (the server passes a callable)."""
    global _data_dir_provider
    with _lock:
        _data_dir_provider = data_dir_provider
        _boxes.clear()


def box():
    if _data_dir_provider is None:
        raise SecretKeyError("Secret storage is not configured.")
    data_dir = Path(_data_dir_provider())
    env_key = (os.environ.get("NVR_SECRET_KEY", ""), os.environ.get("NVR_SECRET_KEY_FILE", ""))
    cache_key = (str(data_dir), env_key)
    with _lock:
        existing = _boxes.get(cache_key)
        if existing is None:
            key, _source = load_key(data_dir)
            existing = SecretBox(key)
            _boxes[cache_key] = existing
        return existing


def seal(field, value):
    return box().seal(field, value)


def open_value(field, value):
    if not str(value or "").startswith(PREFIX):
        return "" if value is None else str(value)
    return box().open(field, value)


def is_sealed(value):
    return str(value or "").startswith(PREFIX)


# Camera columns that can carry credentials.
CAMERA_SECRET_FIELDS = ("rtsp_url", "audio_url", "onvif_url", "ptz_url", "tapo_password")


def camera_field(name):
    return f"cameras.{name}"


def seal_camera_values(values):
    """Seal the credential columns of a camera dict in place and return it."""
    for name in CAMERA_SECRET_FIELDS:
        if name in values:
            values[name] = seal(camera_field(name), values[name])
    return values


def open_camera_values(values):
    for name in CAMERA_SECRET_FIELDS:
        if name in values:
            values[name] = open_value(camera_field(name), values[name])
    return values


def migrate(conn):
    """Seal plaintext secrets left by 1.x and verify the configured key."""
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'secret_key_check'"
    ).fetchone()
    if row:
        if open_value(CHECK_FIELD, row["value"]) != CHECK_VALUE:
            raise SecretKeyError("The configured secret key does not match this database.")
    else:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value, updated_at) "
            "VALUES ('secret_key_check', ?, datetime('now'))",
            (seal(CHECK_FIELD, CHECK_VALUE),),
        )

    sealed = 0
    columns = ", ".join(CAMERA_SECRET_FIELDS)
    for camera in conn.execute(f"SELECT id, {columns} FROM cameras").fetchall():
        updates = {}
        for name in CAMERA_SECRET_FIELDS:
            value = camera[name] or ""
            if value and not is_sealed(value):
                updates[name] = seal(camera_field(name), value)
        if updates:
            assignments = ", ".join(f"{name} = ?" for name in updates)
            conn.execute(
                f"UPDATE cameras SET {assignments} WHERE id = ?",
                (*updates.values(), camera["id"]),
            )
            sealed += len(updates)

    for user in conn.execute(
        "SELECT username, totp_secret FROM users WHERE totp_secret != ''"
    ).fetchall():
        if not is_sealed(user["totp_secret"]):
            conn.execute(
                "UPDATE users SET totp_secret = ? WHERE username = ?",
                (seal("users.totp_secret", user["totp_secret"]), user["username"]),
            )
            sealed += 1
    if sealed:
        print(f"Encrypted {sealed} stored credential value(s).")
    return sealed
