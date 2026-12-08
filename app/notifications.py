"""Outbound alerts: generic webhook, ntfy and Telegram.

Alerts are queued and sent from a worker thread so a slow endpoint never
delays the recorder or a request. Repeats of the same alert (trigger and
camera) are suppressed for a cool-down period.
"""

import json
import queue
import threading
import time
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import quote, urlparse

CHANNEL_TYPES = ("webhook", "ntfy", "telegram")
TRIGGERS = {
    "camera_problem": "Camera or recorder problem",
    "storage_low": "Recording storage low",
    "detection": "Detection event from an app",
    "auth_lockout": "Account locked after failed sign-ins",
}
# Fields that hold credentials; sealed at rest and never sent back to the UI.
SECRET_FIELDS = {"webhook": ("secret",), "ntfy": ("token",), "telegram": ("bot_token",)}
DEFAULTS = {
    "enabled": False,
    "cooldown_minutes": 10,
    "triggers": {key: key != "detection" for key in TRIGGERS},
    "channels": [],
}
MAX_CHANNELS = 8


def _http_url(value, field):
    value = str(value or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{field} must be an http:// or https:// URL.")
    if parsed.username or parsed.password:
        raise ValueError(f"{field} must not embed credentials; use the token field.")
    return value


def normalize(payload, previous=None):
    """Validate settings from the UI; blank secret fields keep the old value."""
    previous = previous or DEFAULTS
    payload = payload if isinstance(payload, dict) else {}
    result = {
        "enabled": bool(payload.get("enabled", previous.get("enabled", False))),
        "cooldown_minutes": max(1, min(int(payload.get("cooldown_minutes") or previous.get("cooldown_minutes") or 10), 1440)),
        "triggers": {
            key: bool((payload.get("triggers") or {}).get(key, previous.get("triggers", {}).get(key, False)))
            for key in TRIGGERS
        },
        "channels": [],
    }
    old_channels = {channel.get("id"): channel for channel in previous.get("channels", [])}
    channels = payload.get("channels", previous.get("channels", []))
    if not isinstance(channels, list) or len(channels) > MAX_CHANNELS:
        raise ValueError(f"Configure at most {MAX_CHANNELS} notification channels.")
    for index, raw in enumerate(channels):
        if not isinstance(raw, dict):
            raise ValueError("Each channel must be an object.")
        kind = str(raw.get("type") or "")
        if kind not in CHANNEL_TYPES:
            raise ValueError(f"Unsupported channel type: {kind or 'missing'}.")
        channel_id = str(raw.get("id") or f"{kind}-{index}")[:40]
        old = old_channels.get(channel_id, {})
        channel = {
            "id": channel_id,
            "type": kind,
            "name": str(raw.get("name") or kind.title())[:60],
            "enabled": bool(raw.get("enabled", True)),
        }
        if kind == "webhook":
            channel["url"] = _http_url(raw.get("url"), "Webhook URL")
        elif kind == "ntfy":
            channel["url"] = _http_url(raw.get("url") or "https://ntfy.sh/", "ntfy server")
            topic = str(raw.get("topic") or "").strip()
            if not topic or "/" in topic or len(topic) > 64:
                raise ValueError("ntfy topic is required and must not contain '/'.")
            channel["topic"] = topic
        elif kind == "telegram":
            chat_id = str(raw.get("chat_id") or "").strip()
            if not chat_id or len(chat_id) > 40:
                raise ValueError("Telegram chat ID is required.")
            channel["chat_id"] = chat_id
        for field in SECRET_FIELDS[kind]:
            value = str(raw.get(field) or "").strip()
            if raw.get(f"clear_{field}"):
                value = ""
            elif not value:
                value = old.get(field, "")
            channel[field] = value
        if kind == "telegram" and not channel.get("bot_token"):
            raise ValueError("Telegram bot token is required.")
        result["channels"].append(channel)
    return result


def redacted(settings):
    """Settings for the UI: secrets replaced by a flag."""
    copy = json.loads(json.dumps(settings))
    for channel in copy.get("channels", []):
        for field in SECRET_FIELDS.get(channel.get("type"), ()):
            channel[f"{field}_set"] = bool(channel.pop(field, ""))
    copy["available_triggers"] = TRIGGERS
    return copy


def build_request(channel, alert):
    title = alert["title"]
    body = alert["message"]
    kind = channel["type"]
    if kind == "webhook":
        payload = json.dumps(
            {
                "source": "harpia-nvr",
                "trigger": alert["trigger"],
                "title": title,
                "message": body,
                "camera_id": alert.get("camera_id"),
                "camera_name": alert.get("camera_name"),
                "level": alert.get("level", "warn"),
                "at": alert["at"],
                "link": alert.get("link"),
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "HarpiaNVR"}
        if channel.get("secret"):
            headers["Authorization"] = f"Bearer {channel['secret']}"
        return urllib_request.Request(channel["url"], data=payload, headers=headers, method="POST")
    if kind == "ntfy":
        url = channel["url"].rstrip("/") + "/" + quote(channel["topic"])
        headers = {
            "Title": title.encode("ascii", "replace").decode("ascii")[:200],
            "Tags": "rotating_light" if alert.get("level") == "error" else "warning",
            "Priority": "high" if alert.get("level") == "error" else "default",
            "User-Agent": "HarpiaNVR",
        }
        if alert.get("link"):
            headers["Click"] = alert["link"]
        if channel.get("token"):
            headers["Authorization"] = f"Bearer {channel['token']}"
        return urllib_request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    if kind == "telegram":
        url = f"https://api.telegram.org/bot{quote(channel['bot_token'], safe=':')}/sendMessage"
        text = f"{title}\n{body}"
        if alert.get("link"):
            text += f"\n{alert['link']}"
        payload = json.dumps({"chat_id": channel["chat_id"], "text": text[:4000]}).encode("utf-8")
        return urllib_request.Request(
            url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "HarpiaNVR"}, method="POST"
        )
    raise ValueError(f"Unsupported channel type: {kind}")


class Notifier:
    def __init__(self, load_settings, *, opener=urllib_request.urlopen, clock=time.monotonic):
        self.load_settings = load_settings
        self.opener = opener
        self.clock = clock
        self.queue = queue.Queue(maxsize=200)
        self.last_sent = {}
        self.lock = threading.Lock()
        self.thread = None
        self.stop_event = threading.Event()

    def start(self):
        if self.thread:
            return
        self.thread = threading.Thread(target=self._run, name="notifications", daemon=True)
        self.thread.start()

    def shutdown(self):
        self.stop_event.set()

    def notify(self, trigger, title, message, *, camera_id=None, camera_name=None, level="warn", link=None, force=False):
        """Queue an alert; return False when disabled, filtered or cooling down."""
        settings = self.load_settings()
        if not force and (not settings.get("enabled") or not settings.get("triggers", {}).get(trigger)):
            return False
        key = (trigger, camera_id)
        cooldown = int(settings.get("cooldown_minutes") or 10) * 60
        with self.lock:
            last = self.last_sent.get(key)
            if not force and last is not None and self.clock() - last < cooldown:
                return False
            self.last_sent[key] = self.clock()
        alert = {
            "trigger": trigger,
            "title": title,
            "message": message,
            "camera_id": camera_id,
            "camera_name": camera_name,
            "level": level,
            "link": link,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        try:
            self.queue.put_nowait((alert, settings))
        except queue.Full:
            return False
        return True

    def send_now(self, settings, alert):
        """Deliver to every enabled channel; return per-channel results."""
        results = []
        for channel in settings.get("channels", []):
            if not channel.get("enabled", True):
                continue
            try:
                request = build_request(channel, alert)
                with self.opener(request, timeout=10) as response:
                    status = getattr(response, "status", 200)
                results.append({"channel": channel["name"], "ok": 200 <= status < 300, "status": status})
            except (urllib_error.URLError, OSError, ValueError) as exc:
                reason = getattr(exc, "reason", exc)
                results.append({"channel": channel["name"], "ok": False, "error": str(reason)[:200]})
        return results

    def _run(self):
        while not self.stop_event.is_set():
            try:
                alert, settings = self.queue.get(timeout=1)
            except queue.Empty:
                continue
            for result in self.send_now(settings, alert):
                if not result["ok"]:
                    print(f"Notification to {result['channel']} failed: {result.get('error') or result.get('status')}")
