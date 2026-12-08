"""Recording timeline, calendar and clip export.

Segments are MP4 files named by their local start time (YYYYMMDDTHHMMSS.mp4,
the recorder's strftime pattern). A segment's real end is its file's
modification time, which also reveals gaps when the recorder was stopped.
All times here are the NVR's local wall-clock time, the same clock the file
names use, so the timeline lines up with what the camera overlay shows.
"""

import json
import os
import re
import secrets
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

SEGMENT_NAME = re.compile(r"^(\d{8})T(\d{6})\.mp4$")
MAX_EXPORT_SECONDS = 2 * 60 * 60
EXPORT_TTL_SECONDS = 2 * 60 * 60
MERGE_TOLERANCE_SECONDS = 3


def parse_day(value):
    try:
        return datetime.strptime(str(value or ""), "%Y-%m-%d")
    except ValueError:
        raise ValueError("Use a date in YYYY-MM-DD format.") from None


def parse_month(value):
    try:
        return datetime.strptime(str(value or ""), "%Y-%m")
    except ValueError:
        raise ValueError("Use a month in YYYY-MM format.") from None


def parse_local_time(value):
    text = str(value or "").strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    raise ValueError("Use a local time in YYYY-MM-DDTHH:MM:SS format.")


def segment_start(name):
    match = SEGMENT_NAME.match(name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def iter_segments(root, prefix=""):
    """Yield (start, entry) for segment files whose names start with prefix."""
    try:
        entries = list(os.scandir(root))
    except (FileNotFoundError, NotADirectoryError):
        return
    for entry in entries:
        name = entry.name
        if prefix and not name.startswith(prefix):
            continue
        start = segment_start(name)
        if start is not None:
            yield start, entry


def segment_duration(start, entry, nominal_seconds):
    """Real length from the file's last write, bounded to sane values."""
    try:
        stat = entry.stat()
    except OSError:
        return None, 0
    end_epoch = stat.st_mtime
    start_epoch = time.mktime(start.timetuple())
    duration = end_epoch - start_epoch
    upper = max(nominal_seconds * 2, nominal_seconds + 30)
    if duration <= 0 or duration > upper:
        duration = nominal_seconds
    return float(round(duration, 2)), stat.st_size


def day_timeline(camera_root, day, nominal_seconds, *, now=None):
    """Return the segments and merged spans of one local day."""
    day = parse_day(day) if not isinstance(day, datetime) else day
    prefixes = [
        (day - timedelta(days=1)).strftime("%Y%m%d"),
        day.strftime("%Y%m%d"),
    ]
    day_start = day
    day_end = day + timedelta(days=1)
    segments = []
    for prefix in prefixes:
        for start, entry in iter_segments(camera_root, prefix):
            duration, size = segment_duration(start, entry, nominal_seconds)
            if duration is None:
                continue
            end = start + timedelta(seconds=duration)
            if end <= day_start or start >= day_end:
                continue
            segments.append(
                {
                    "file": entry.name,
                    "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
                    "offset": round((start - day_start).total_seconds(), 2),
                    "duration": duration,
                    "size": size,
                }
            )
    segments.sort(key=lambda item: item["offset"])

    # A segment still being written ends "now", not at its nominal length.
    if segments and now is not None:
        last = segments[-1]
        live_end = (now - day_start).total_seconds()
        if last["offset"] < live_end < last["offset"] + nominal_seconds * 2:
            last["duration"] = round(max(last["duration"], live_end - last["offset"]), 2)
            last["recording"] = True

    spans = []
    for segment in segments:
        begin = segment["offset"]
        finish = begin + segment["duration"]
        if spans and begin <= spans[-1][1] + MERGE_TOLERANCE_SECONDS:
            spans[-1][1] = max(spans[-1][1], finish)
        else:
            spans.append([begin, finish])
    recorded = sum(min(end, 86400) - max(begin, 0) for begin, end in spans)
    return {
        "date": day.strftime("%Y-%m-%d"),
        "segments": segments,
        "spans": [[round(max(b, 0), 2), round(min(e, 86400), 2)] for b, e in spans],
        "recorded_seconds": round(max(recorded, 0), 1),
    }


def recording_days(camera_root, month, nominal_seconds):
    """Recorded seconds per local day of a month, for the calendar."""
    month = parse_month(month) if not isinstance(month, datetime) else month
    prefix = month.strftime("%Y%m")
    days = {}
    for start, _entry in iter_segments(camera_root, prefix):
        key = start.strftime("%Y-%m-%d")
        days[key] = days.get(key, 0) + nominal_seconds
    return {
        "month": month.strftime("%Y-%m"),
        "days": {key: min(value, 86400) for key, value in sorted(days.items())},
    }


def recording_range(camera_root):
    first = last = None
    for start, _entry in iter_segments(camera_root):
        if first is None or start < first:
            first = start
        if last is None or start > last:
            last = start
    fmt = "%Y-%m-%dT%H:%M:%S"
    return {
        "first": first.strftime(fmt) if first else None,
        "last": last.strftime(fmt) if last else None,
    }


def segments_between(camera_root, start, end, nominal_seconds):
    """Segments overlapping [start, end), ordered, with in/out points."""
    chosen = []
    day = datetime(start.year, start.month, start.day)
    while day <= end:
        for segment in day_timeline(camera_root, day, nominal_seconds)["segments"]:
            seg_start = segment_start(segment["file"])
            seg_end = seg_start + timedelta(seconds=segment["duration"])
            if seg_end <= start or seg_start >= end:
                continue
            if any(item["file"] == segment["file"] for item in chosen):
                continue
            chosen.append(
                {
                    "file": segment["file"],
                    "path": str(Path(camera_root) / segment["file"]),
                    "inpoint": max(0.0, (start - seg_start).total_seconds()),
                    "outpoint": min(segment["duration"], (end - seg_start).total_seconds()),
                    "start": seg_start,
                }
            )
        day += timedelta(days=1)
    chosen.sort(key=lambda item: item["start"])
    return chosen


class ExportStore:
    """Short-lived clip exports, each readable only by the user who made it."""

    def __init__(self, directory_provider, ffmpeg_bin="ffmpeg", runner=subprocess.run):
        self.directory_provider = directory_provider
        self.ffmpeg_bin = ffmpeg_bin
        self.runner = runner
        self.lock = threading.Lock()

    @property
    def directory(self):
        path = Path(self.directory_provider())
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cleanup(self, now=None):
        now = now if now is not None else time.time()
        removed = 0
        for meta in self.directory.glob("*.json"):
            try:
                info = json.loads(meta.read_text(encoding="utf-8"))
                expired = float(info.get("expires", 0)) < now
            except (OSError, ValueError):
                expired = True
            if expired:
                for path in (meta, meta.with_suffix(".mp4"), meta.with_suffix(".txt")):
                    try:
                        path.unlink()
                        removed += 1
                    except FileNotFoundError:
                        pass
        return removed

    def create(self, camera, camera_root, start, end, owner, nominal_seconds):
        if end <= start:
            raise ValueError("The clip end must be after its start.")
        if (end - start).total_seconds() > MAX_EXPORT_SECONDS:
            raise ValueError("Clips are limited to 2 hours. Export longer periods in parts.")
        segments = segments_between(camera_root, start, end, nominal_seconds)
        if not segments:
            raise ValueError("There is no recording in the selected period.")
        self.cleanup()
        export_id = secrets.token_urlsafe(18)
        base = self.directory / export_id
        list_path = base.with_suffix(".txt")
        output = base.with_suffix(".mp4")
        lines = ["ffconcat version 1.0"]
        for segment in segments:
            path = segment["path"].replace("'", "'\\''")
            lines.append(f"file '{path}'")
            if segment["inpoint"] > 0.05:
                lines.append(f"inpoint {segment['inpoint']:.3f}")
            lines.append(f"outpoint {segment['outpoint']:.3f}")
        list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        command = [
            self.ffmpeg_bin,
            "-hide_banner",
            "-loglevel", "error",
            "-nostdin",
            "-f", "concat",
            "-safe", "0",
            "-protocol_whitelist", "file",
            "-i", str(list_path),
            "-map", "0",
            "-c", "copy",
            "-movflags", "+faststart",
            "-y", str(output),
        ]
        try:
            result = self.runner(command, capture_output=True, timeout=300)
        finally:
            try:
                list_path.unlink()
            except FileNotFoundError:
                pass
        if getattr(result, "returncode", 1) != 0 or not output.exists():
            try:
                output.unlink()
            except FileNotFoundError:
                pass
            raise RuntimeError("The clip could not be assembled from the recording.")
        info = {
            "id": export_id,
            "owner": owner,
            "camera_id": camera["id"],
            "camera_name": camera.get("name", ""),
            "start": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "expires": time.time() + EXPORT_TTL_SECONDS,
            "size": output.stat().st_size,
            "segments": len(segments),
        }
        base.with_suffix(".json").write_text(json.dumps(info), encoding="utf-8")
        return info

    def get(self, export_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", str(export_id or "")):
            return None, None
        meta = self.directory / f"{export_id}.json"
        output = self.directory / f"{export_id}.mp4"
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, None
        if float(info.get("expires", 0)) < time.time() or not output.exists():
            return None, None
        return info, output
