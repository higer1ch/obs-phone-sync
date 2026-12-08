"""Deciding which files are phone videos, which are audio recordings, and pairing them."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import align as al
from .media import MEDIA_EXTS, MediaInfo, load_audio, probe

DEFAULT_MIN_CONFIDENCE = 1.5    # best peak must be 1.5x higher than any other
MIN_SIMILARITY = 0.3            # and the two sounds must actually look alike there


def list_media(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in MEDIA_EXTS
                  and not p.stem.endswith("_synced"))


def classify(infos: list[MediaInfo]) -> tuple[list[MediaInfo], list[MediaInfo]]:
    """Split files into (phone videos, audio recordings).

    Phone videos are recognised by the camera tags phones write. If no file has
    them, a lone .mov among the inputs is taken as the phone video. Files with
    no sound are dropped (there is nothing to sync with).
    """
    usable = [i for i in infos if i.has_audio]
    phone = [i for i in usable if i.is_phone and i.has_video]
    if not phone:
        movs = [i for i in usable if i.has_video and i.path.suffix.lower() == ".mov"]
        if len(movs) == 1 and len(usable) > 1:
            phone = movs
    rest = [i for i in usable if i not in phone]
    return phone, rest


@dataclass
class Match:
    video: MediaInfo
    audio: MediaInfo | None
    result: al.Alignment | None
    time_hint: float | None      # offset the clocks suggest, seconds
    ok: bool
    note: str = ""


def _clock_offset(video: MediaInfo, audio: MediaInfo) -> float | None:
    if video.start is None or audio.start is None:
        return None
    return (audio.start - video.start).total_seconds()


class EnvelopeCache:
    def __init__(self, audio_track: int = 0):
        self.audio_track = audio_track
        self._cache: dict[Path, np.ndarray] = {}

    def get(self, info: MediaInfo, is_video: bool) -> np.ndarray:
        if info.path not in self._cache:
            track = 0 if is_video else self.audio_track
            self._cache[info.path] = al.envelope(load_audio(info.path, al.ANALYSIS_RATE, track))
        return self._cache[info.path]


def match_all(videos: list[MediaInfo], audios: list[MediaInfo], *,
              min_confidence: float = DEFAULT_MIN_CONFIDENCE, audio_track: int = 0,
              progress: Callable[[str], None] = lambda s: None) -> list[Match]:
    """For every phone video find the audio recording it was filmed alongside.

    One long audio recording may serve several takes. The sound decides; the
    clocks (file names, metadata, file dates) are only used to break ties.
    """
    cache = EnvelopeCache(audio_track)
    matches: list[Match] = []
    for v in videos:
        progress(f"Listening to {v.path.name} ...")
        env_v = cache.get(v, True)
        best: tuple[float, MediaInfo, al.Alignment, float | None] | None = None
        for a in audios:
            env_a = cache.get(a, False)
            res = al.align(env_v, env_a)
            if res is None:
                continue
            hint = _clock_offset(v, a)
            score = res.confidence
            if hint is not None and abs(hint - res.offset) < 120:
                score += 0.05         # clocks agree: small bonus, only matters for ties
            if best is None or score > best[0]:
                best = (score, a, res, hint)
        if best is None:
            matches.append(Match(v, None, None, None, False, "no audio recording to compare with"))
            continue
        _, a, res, hint = best
        ok = res.confidence >= min_confidence and res.similarity >= MIN_SIMILARITY
        note = "" if ok else "no recording sounds like this take"
        if ok and res.overlap < 0.5 * v.duration:
            note = f"audio covers only {res.overlap:.0f} of {v.duration:.0f} s"
        if ok and res.drift_ms is not None and abs(res.drift_ms) > 40:
            note = f"drift {res.drift_ms:+.0f} ms: sound slides out of sync towards the end"
        matches.append(Match(v, a, res, hint, ok, note))
    return matches


def load_infos(paths: list[Path]) -> list[MediaInfo]:
    return [probe(p) for p in paths]
