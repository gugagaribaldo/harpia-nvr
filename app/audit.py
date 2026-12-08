"""User activity audit log.

Entries live in their own SQLite database (audit.sqlite3) so the log can be
retained, exported and purged independently of the configuration database.
The HTTP API offers no way to edit an entry: the only removal paths are the
retention sweep and an administrator's explicit purge, which is itself
recorded.

Bursty actions are coalesced into one entry: a press-and-hold PTZ gesture
issues many move/stop requests, and playing an hour of footage fetches dozens
of segments with many Range requests each. Within a short window, repeats of
the same (user, action, camera) extend the existing entry instead of adding
rows.
"""

import csv
import io
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

DEFAULT_RETENTION_DAYS = 365
MAX_RETENTION_DAYS = 3650
MAX_PAGE_SIZE = 500

# Coalescing windows in seconds, by action.
COALESCE_WINDOWS = {
    "ptz.move": 8,
    "ptz.zoom": 8,
    "recording.view": 300,
    "live.view": 900,
}

ACTION_LABELS = {
    "auth.login": "Signed in",
    "auth.login_failed": "Failed sign-in",
    "auth.locked": "Account locked",
    "auth.logout": "Signed out",
    "auth.setup": "Created first administrator",
    "auth.password_changed": "Changed own password",
    "auth.totp_enabled": "Enabled two-factor",
    "auth.totp_disabled": "Disabled two-factor",
    "auth.totp_failed": "Failed two-factor code",
    "access.denied": "Request denied",
    "live.view": "Watched live",
    "recording.view": "Watched recording",
    "recording.download": "Downloaded recording",
    "recording.export": "Exported clip",
    "ptz.move": "Moved PTZ",
    "ptz.zoom": "Zoomed PTZ",
    "ptz.home": "PTZ home",
    "ptz.preset": "Went to PTZ preset",
    "ptz.preset_saved": "Saved PTZ preset",
    "ptz.stop": "Stopped PTZ",
    "tapo.control": "Camera device control",
    "recorder.control": "Recorder control",
    "live.control": "Live relay control",
    "camera.created": "Created camera",
    "camera.updated": "Updated camera",
    "camera.deleted": "Deleted camera",
    "camera.time_set": "Set camera clock",
    "camera.discovery": "ONVIF discovery",
    "camera.compatibility": "Compatibility report",
    "user.created": "Created user",
    "user.deleted": "Deleted user",
    "user.role_changed": "Changed user role",
    "user.password_reset": "Reset user password",
    "user.cameras_changed": "Changed user cameras",
    "user.sessions_revoked": "Signed user out everywhere",
    "user.totp_reset": "Reset user two-factor",
    "settings.updated": "Updated settings",
    "settings.integration_token_rotated": "Rotated integration token",
    "audit.settings_updated": "Changed audit retention",
    "audit.purged": "Purged audit log",
    "audit.exported": "Exported audit log",
}


def utc_now():
    return datetime.now(timezone.utc)


class AuditLog:
    def __init__(self, path, *, clock=time.monotonic, now=utc_now):
        self.path = path
        self.clock = clock
        self.now = now
        self.lock = threading.Lock()
        self.recent = {}
        self._stop = threading.Event()
        self._thread = None

    # Storage -------------------------------------------------------------
    @contextmanager
    def conn(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self):
        with self.conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    ended_at TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT '',
                    via TEXT NOT NULL DEFAULT '',
                    ip TEXT NOT NULL DEFAULT '',
                    user_agent TEXT NOT NULL DEFAULT '',
                    action TEXT NOT NULL,
                    target_type TEXT NOT NULL DEFAULT '',
                    target_id TEXT NOT NULL DEFAULT '',
                    target_name TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT 'ok',
                    count INTEGER NOT NULL DEFAULT 1,
                    details TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            for column in ("created_at", "username", "action", "target_id"):
                conn.execute(
                    f"CREATE INDEX IF NOT EXISTS audit_log_{column} "
                    f"ON audit_log({column})"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    # Settings ------------------------------------------------------------
    def retention_days(self):
        with self.conn() as conn:
            row = conn.execute(
                "SELECT value FROM audit_settings WHERE key = 'retention_days'"
            ).fetchone()
        try:
            return int(row["value"]) if row else DEFAULT_RETENTION_DAYS
        except (TypeError, ValueError):
            return DEFAULT_RETENTION_DAYS

    def set_retention_days(self, days):
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise ValueError("Retention must be a whole number of days.") from None
        if days < 1 or days > MAX_RETENTION_DAYS:
            raise ValueError(f"Retention must be between 1 and {MAX_RETENTION_DAYS} days.")
        with self.conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO audit_settings (key, value) VALUES ('retention_days', ?)",
                (str(days),),
            )
        return days

    # Writing -------------------------------------------------------------
    def record(
        self,
        action,
        *,
        username="",
        role="",
        via="",
        ip="",
        user_agent="",
        target_type="",
        target_id="",
        target_name="",
        result="ok",
        details=None,
        coalesce_key=None,
    ):
        details = dict(details or {})
        now = self.now().isoformat()
        window = COALESCE_WINDOWS.get(action)
        key = None
        if window and result == "ok":
            key = (username, action, target_id, coalesce_key)
        with self.lock:
            if key is not None:
                entry = self.recent.get(key)
                if entry and self.clock() - entry["seen"] < window:
                    entry["seen"] = self.clock()
                    entry["count"] += 1
                    merged = merge_details(entry["details"], details)
                    entry["details"] = merged
                    with self.conn() as conn:
                        conn.execute(
                            "UPDATE audit_log SET ended_at = ?, count = ?, details = ? WHERE id = ?",
                            (now, entry["count"], json.dumps(merged, sort_keys=True), entry["id"]),
                        )
                    return entry["id"]
            with self.conn() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO audit_log (
                        created_at, ended_at, username, role, via, ip,
                        user_agent, action, target_type, target_id,
                        target_name, result, count, details
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    (
                        now,
                        now,
                        str(username or "")[:80],
                        str(role or "")[:20],
                        str(via or "")[:20],
                        str(ip or "")[:64],
                        str(user_agent or "")[:256],
                        action,
                        str(target_type or "")[:40],
                        str(target_id or "")[:200],
                        str(target_name or "")[:200],
                        result,
                        json.dumps(details, sort_keys=True),
                    ),
                )
                row_id = cursor.lastrowid
            if key is not None:
                if len(self.recent) > 2048:
                    cutoff = self.clock() - max(COALESCE_WINDOWS.values())
                    self.recent = {k: v for k, v in self.recent.items() if v["seen"] >= cutoff}
                self.recent[key] = {
                    "id": row_id,
                    "seen": self.clock(),
                    "count": 1,
                    "details": details,
                }
            return row_id

    # Reading -------------------------------------------------------------
    def query(
        self,
        *,
        username="",
        action="",
        target_id="",
        result="",
        since="",
        until="",
        text="",
        limit=100,
        offset=0,
    ):
        clauses, params = [], []
        if username:
            clauses.append("username = ?")
            params.append(username)
        if action:
            if action.endswith("."):
                clauses.append("action LIKE ?")
                params.append(action.replace("%", "") + "%")
            else:
                clauses.append("action = ?")
                params.append(action)
        if target_id:
            clauses.append("target_id = ?")
            params.append(target_id)
        if result:
            clauses.append("result = ?")
            params.append(result)
        if since:
            clauses.append("created_at >= ?")
            params.append(normalize_bound(since))
        if until:
            clauses.append("created_at <= ?")
            params.append(normalize_bound(until, end=True))
        if text:
            like = "%" + str(text).replace("%", "").replace("_", "")[:80] + "%"
            clauses.append(
                "(username LIKE ? OR target_name LIKE ? OR target_id LIKE ? OR ip LIKE ? OR details LIKE ?)"
            )
            params.extend([like] * 5)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        limit = max(1, min(int(limit or 100), MAX_PAGE_SIZE))
        offset = max(0, int(offset or 0))
        with self.conn() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS count FROM audit_log {where}", params
            ).fetchone()["count"]
            rows = conn.execute(
                f"SELECT * FROM audit_log {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
        return {"total": total, "entries": [entry_dict(row) for row in rows]}

    def iter_rows(self, **filters):
        offset = 0
        while True:
            page = self.query(limit=MAX_PAGE_SIZE, offset=offset, **filters)
            if not page["entries"]:
                return
            yield from page["entries"]
            offset += len(page["entries"])
            if offset >= page["total"]:
                return

    def export_csv(self, **filters):
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "id", "started_at", "ended_at", "username", "role", "via", "ip",
                "action", "description", "target_type", "target_id",
                "target_name", "result", "count", "details", "user_agent",
            ]
        )
        for entry in self.iter_rows(**filters):
            writer.writerow(
                [
                    entry["id"], entry["created_at"], entry["ended_at"],
                    csv_safe(entry["username"]), entry["role"], entry["via"], entry["ip"],
                    entry["action"], ACTION_LABELS.get(entry["action"], entry["action"]),
                    entry["target_type"], csv_safe(entry["target_id"]),
                    csv_safe(entry["target_name"]), entry["result"], entry["count"],
                    csv_safe(json.dumps(entry["details"], sort_keys=True)),
                    csv_safe(entry["user_agent"]),
                ]
            )
        return buffer.getvalue()

    def facets(self):
        with self.conn() as conn:
            users = [
                row["username"]
                for row in conn.execute(
                    "SELECT DISTINCT username FROM audit_log WHERE username != '' ORDER BY username"
                ).fetchall()
            ]
            count = conn.execute("SELECT COUNT(*) AS count FROM audit_log").fetchone()["count"]
            oldest = conn.execute("SELECT MIN(created_at) AS ts FROM audit_log").fetchone()["ts"]
        return {
            "users": users,
            "actions": ACTION_LABELS,
            "count": count,
            "oldest": oldest or "",
            "retention_days": self.retention_days(),
            "size_bytes": self.path.stat().st_size if self.path.exists() else 0,
        }

    # Removal -------------------------------------------------------------
    def purge(self, before=None):
        """Delete entries older than `before` (ISO date/time), or all entries."""
        with self.lock:
            with self.conn() as conn:
                if before:
                    cursor = conn.execute(
                        "DELETE FROM audit_log WHERE created_at < ?",
                        (normalize_bound(before),),
                    )
                else:
                    cursor = conn.execute("DELETE FROM audit_log")
                deleted = cursor.rowcount
            self.recent.clear()
        if not before:
            with self.conn() as conn:
                conn.execute("VACUUM")
        return deleted

    def apply_retention(self):
        cutoff = self.now() - timedelta(days=self.retention_days())
        with self.lock:
            with self.conn() as conn:
                cursor = conn.execute(
                    "DELETE FROM audit_log WHERE created_at < ?",
                    (cutoff.isoformat(),),
                )
            return cursor.rowcount

    def start(self, interval_seconds=3600):
        def loop():
            while not self._stop.wait(interval_seconds):
                try:
                    self.apply_retention()
                except sqlite3.Error as exc:
                    print(f"Audit retention failed: {exc}")

        try:
            self.apply_retention()
        except sqlite3.Error as exc:
            print(f"Audit retention failed: {exc}")
        self._thread = threading.Thread(target=loop, name="audit-retention", daemon=True)
        self._thread.start()

    def shutdown(self):
        self._stop.set()


def merge_details(existing, update):
    merged = dict(existing)
    for key, value in update.items():
        if key in ("from", "first") and key in merged:
            merged[key] = min(str(merged[key]), str(value))
        elif key in ("to", "last") and key in merged:
            merged[key] = max(str(merged[key]), str(value))
        elif key == "directions" and key in merged:
            merged[key] = sorted(set(merged[key]) | set(value))
        elif key == "segments" and key in merged:
            merged[key] = int(merged[key]) + int(value)
        else:
            merged[key] = value
    return merged


def entry_dict(row):
    entry = dict(row)
    try:
        entry["details"] = json.loads(entry.get("details") or "{}")
    except ValueError:
        entry["details"] = {}
    entry["description"] = ACTION_LABELS.get(entry["action"], entry["action"])
    return entry


def csv_safe(value):
    """Neutralise spreadsheet formula injection in exported text cells."""
    text = str(value or "")
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def normalize_bound(value, end=False):
    """Accept YYYY-MM-DD or an ISO timestamp; dates widen to the whole day.

    Local dates are interpreted in the server's local time zone and converted
    to UTC, matching how timestamps are stored.
    """
    text = str(value or "").strip()
    try:
        if len(text) == 10:
            day = datetime.strptime(text, "%Y-%m-%d")
            if end:
                day = day + timedelta(days=1) - timedelta(microseconds=1)
            return day.astimezone().astimezone(timezone.utc).isoformat()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ValueError("Use YYYY-MM-DD or an ISO date and time.") from None
