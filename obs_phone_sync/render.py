"""Writing the result: phone picture + recorder sound, picture copied untouched."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .media import MediaError, MediaInfo


def output_path(video: MediaInfo, out_dir: Path | None) -> Path:
    folder = out_dir or video.path.parent
    return folder / f"{video.path.stem}_synced.mp4"


def audio_filter(offset: float, video: MediaInfo) -> str:
    """Filter that shifts the recorder's sound so it lines up with the picture.

    ``offset`` was measured between the decoded sound tracks; the phone's picture
    keeps its container timing, so correct for where the phone's sound starts.
    """
    delay = offset + (video.audio_start - video.format_start)
    chain = ["asetpts=PTS-STARTPTS"]
    if delay >= 0:
        chain.append(f"adelay={delay * 1000:.2f}:all=1")
    else:
        chain += [f"atrim=start={-delay:.5f}", "asetpts=PTS-STARTPTS"]
    chain.append("apad")
    return ",".join(chain)


def render(video: MediaInfo, audio: MediaInfo, offset: float, out: Path,
           audio_track: int = 0, audio_bitrate: str = "320k") -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-i", str(video.path), "-i", str(audio.path),
           "-map", "0:v:0", "-map", f"1:a:{audio_track}",
           "-c:v", "copy", "-af", audio_filter(offset, video),
           "-c:a", "aac", "-b:a", audio_bitrate, "-ar", "48000",
           "-shortest", "-map_metadata", "0", "-movflags", "+faststart"]
    if video.video_codec == "hevc":
        cmd += ["-tag:v", "hvc1"]      # so QuickTime / iOS / Premiere play it
    tmp = out.with_name(out.stem + ".part" + out.suffix)
    cmd.append(str(tmp))
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except subprocess.CalledProcessError as e:
        tmp.unlink(missing_ok=True)
        raise MediaError(f"ffmpeg failed: {e.stderr.decode('utf-8', 'replace').strip()[-500:]}") from None
    tmp.replace(out)
