"""Finding the time offset between two recordings of the same sound.

Both recordings are turned into loudness envelopes (one value per millisecond),
then cross-correlated with an FFT. Envelopes ignore the differences between
microphones (phone vs. studio mic) much better than raw waveforms do.

Sign convention used everywhere: ``offset`` is in seconds and
    audio time = video time - offset
so a positive offset means the audio recorder was started *after* the phone.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

ENV_RATE = 1000          # envelope samples per second (1 ms resolution)
ANALYSIS_RATE = 16000    # sample rate the audio is decoded at for analysis


def envelope(x: np.ndarray, sample_rate: int = ANALYSIS_RATE) -> np.ndarray:
    """Loudness envelope with slow background removed, normalised to unit std."""
    hop = sample_rate // ENV_RATE
    n = len(x) // hop
    if n == 0:
        return np.zeros(0)
    frames = np.asarray(x[:n * hop], dtype=np.float64).reshape(n, hop)
    e = np.log1p(np.sqrt((frames ** 2).mean(axis=1)) * 1000.0)   # quiet and loud both count
    k = min(ENV_RATE // 2, n)                                      # remove 0.5 s background
    e = e - np.convolve(e, np.ones(k) / k, mode="same")
    std = e.std()
    return e / std if std > 0 else e


def _xcorr(a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, int]:
    """c[k % n] = sum_t a[t + k] * b[t]."""
    n = 1 << int(np.ceil(np.log2(max(len(a) + len(b), 2))))
    c = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
    return c, n


def _overlap(k: np.ndarray, len_v: int, len_a: int) -> np.ndarray:
    return np.minimum(len_a, len_v - k) - np.maximum(0, -k)


def _subsample(vals: np.ndarray, i: int) -> float:
    """Parabolic interpolation of the peak position."""
    if 0 < i < len(vals) - 1:
        y0, y1, y2 = vals[i - 1], vals[i], vals[i + 1]
        d = y0 - 2 * y1 + y2
        if d < 0:
            return float(np.clip(0.5 * (y0 - y2) / d, -0.5, 0.5))
    return 0.0


PEAK_EXCLUSION = 0.2     # s around the best peak ignored when looking for the runner-up


@dataclass
class Peak:
    offset: float        # seconds, audio time = video time - offset
    confidence: float    # best peak / best other peak; ~1 means "no clear answer"
    similarity: float    # correlation of the two envelopes at that offset, 0..1


def find_offset(env_v: np.ndarray, env_a: np.ndarray, *,
                centre: float | None = None, window: float | None = None,
                min_overlap: float = 5.0) -> Peak | None:
    """Best offset of ``env_a`` inside ``env_v``.

    With ``centre``/``window`` only offsets within centre ± window are searched;
    otherwise every offset where the recordings overlap by ``min_overlap`` s.
    """
    len_v, len_a = len(env_v), len(env_a)
    if len_v == 0 or len_a == 0:
        return None
    c, n = _xcorr(env_v, env_a)
    lo, hi = -(len_a - 1), len_v - 1
    if centre is not None and window is not None:
        lo = max(lo, int(round((centre - window) * ENV_RATE)))
        hi = min(hi, int(round((centre + window) * ENV_RATE)))
    if lo > hi:
        return None
    lags = np.arange(lo, hi + 1)
    need = min(min_overlap * ENV_RATE, 0.5 * min(len_v, len_a))
    lags = lags[_overlap(lags, len_v, len_a) >= need]
    if len(lags) < 3:
        return None
    vals = c[lags % n]
    i = int(np.argmax(vals))
    k = int(lags[i])

    far = np.abs(lags - k) > PEAK_EXCLUSION * ENV_RATE
    runner_up = vals[far].max() if far.any() else 0.0
    conf = float(vals[i] / runner_up) if runner_up > 0 else 0.0

    s, e = max(0, -k), min(len_a, len_v - k)      # overlapping part at this offset
    a_part, v_part = env_a[s:e], env_v[s + k:e + k]
    sim = 0.0
    if len(a_part) > 1 and a_part.std() > 0 and v_part.std() > 0:
        sim = float(np.corrcoef(a_part, v_part)[0, 1])
    return Peak((k + _subsample(vals, i)) / ENV_RATE, conf, sim)


def masked_offset(env_v: np.ndarray, env_a: np.ndarray, offset: float,
                  video_from: float, video_to: float, window: float = 0.5) -> Peak | None:
    """Re-measure the offset using only video[video_from:video_to] (for drift checks)."""
    s = max(0, int(video_from * ENV_RATE))
    e = min(len(env_v), int(video_to * ENV_RATE))
    if e - s < ENV_RATE:
        return None
    part = np.zeros_like(env_v)
    part[s:e] = env_v[s:e]
    return find_offset(part, env_a, centre=offset, window=window, min_overlap=0.5)


@dataclass
class Alignment:
    offset: float          # seconds, audio time = video time - offset
    confidence: float      # see Peak
    similarity: float      # see Peak
    drift_ms: float | None  # change of the offset from start to end of the take
    overlap: float          # seconds of the video that the audio covers


def align(env_v: np.ndarray, env_a: np.ndarray, *, centre: float | None = None,
          window: float | None = None, drift_part: float = 30.0) -> Alignment | None:
    peak = find_offset(env_v, env_a, centre=centre, window=window)
    if peak is None:
        return None
    dur_v, dur_a = len(env_v) / ENV_RATE, len(env_a) / ENV_RATE
    ov_from = max(0.0, peak.offset)
    ov_to = min(dur_v, dur_a + peak.offset)
    overlap = max(0.0, ov_to - ov_from)

    drift = None
    if overlap >= 2 * min(drift_part, overlap / 3) and overlap >= 6:
        part = min(drift_part, overlap / 3)
        first = masked_offset(env_v, env_a, peak.offset, ov_from, ov_from + part)
        last = masked_offset(env_v, env_a, peak.offset, ov_to - part, ov_to)
        if first and last:
            drift = (last.offset - first.offset) * 1000.0
    return Alignment(peak.offset, peak.confidence, peak.similarity, drift, overlap)
