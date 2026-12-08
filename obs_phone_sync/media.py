"""Talking to ffmpeg / ffprobe: probing files and decoding audio."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".mkv", ".avi", ".webm"}
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus"}
MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS

# OBS default file name: 2026-11-24 15-37-30.mkv / 2026-11-24_15-37-30.mkv
_NAME_TIME = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ _T](\d{2})[-.:](\d{2})[-.:](\d{2})")
# Tags that phones put into their videos
_PHONE_TAGS = ("com.apple.quicktime.make", "com.apple.quicktime.model",
               "com.android.version", "com.android.manufacturer", "com.android.model")


class MediaError(RuntimeError):
    pass


def check_tools() -> None:
    missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        raise MediaError(
            f"{' and '.join(missing)} not found in PATH. Install ffmpeg "
            "(Windows: `winget install ffmpeg`, macOS: `brew install ffmpeg`, "
            "Linux: your package manager) and open a new terminal.")


def _run(cmd: list[str], text: bool = False) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, check=True, text=text)
    except subprocess.CalledProcessError as e:
        err = e.stderr if isinstance(e.stderr, str) else (e.stderr or b"").decode("utf-8", "replace")
        raise MediaError(f"{cmd[0]} failed: {err.strip()[-500:]}") from None


@dataclass
class MediaInfo:
    path: Path
    duration: float
    has_video: bool
    has_audio: bool
    video_codec: str | None
    is_phone: bool
    start: datetime | None          # wall-clock time the recording started (aware)
    start_source: str               # where `start` came from
    audio_start: float = 0.0        # start_time of the first audio stream
    format_start: float = 0.0       # start_time of the container
    tags: dict = field(default_factory=dict, repr=False)


def _parse_iso(value: str) -> datetime | None:
    v = value.strip().replace("Z", "+00:00")
    m = re.match(r"(.*[+-]\d{2})(\d{2})$", v)        # +0200 -> +02:00
    if m and ":" not in v[-6:]:
        v = f"{m.group(1)}:{m.group(2)}"
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        try:
            dt = datetime.fromisoformat(v.split(".")[0])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _local(dt_naive: datetime) -> datetime:
    return dt_naive.astimezone()  # naive -> treated as local time


def probe(path: Path) -> MediaInfo:
    out = _run(["ffprobe", "-v", "error", "-print_format", "json",
                "-show_streams", "-show_format", str(path)], text=True).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    video = [s for s in streams if s.get("codec_type") == "video"
             and not (s.get("disposition") or {}).get("attached_pic")]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    duration = float(fmt.get("duration") or 0.0)
    is_phone = any(t in tags for t in _PHONE_TAGS)

    start, source = None, "unknown"
    if "com.apple.quicktime.creationdate" in tags:       # iPhone, local time with offset
        start = _parse_iso(tags["com.apple.quicktime.creationdate"])
        source = "metadata"
    if start is None:
        m = _NAME_TIME.search(path.stem)
        if m:
            start = _local(datetime(*map(int, m.groups())))
            source = "file name"
    if start is None and "creation_time" in tags:
        start = _parse_iso(tags["creation_time"])
        source = "metadata"
    if start is None:
        try:   # file modified time is roughly the end of the recording
            end = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
            start = end - timedelta(seconds=duration)
            source = "file date"
        except OSError:
            pass

    def _f(x) -> float:
        try:
            return float(x)
        except (TypeError, ValueError):
            return 0.0

    return MediaInfo(
        path=path, duration=duration, has_video=bool(video), has_audio=bool(audio),
        video_codec=video[0].get("codec_name") if video else None,
        is_phone=is_phone, start=start, start_source=source,
        audio_start=_f(audio[0].get("start_time")) if audio else 0.0,
        format_start=_f(fmt.get("start_time")), tags=tags)


def load_audio(path: Path, sample_rate: int, track: int = 0) -> np.ndarray:
    """Decode one audio track to mono float32."""
    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-map", f"0:a:{track}",
                "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, dtype=np.float32)
