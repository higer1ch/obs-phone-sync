"""Offset finding on synthetic sound: no files, no ffmpeg needed."""
import numpy as np
import pytest

from obs_phone_sync import align as al

SR = al.ANALYSIS_RATE


def speechlike(seconds: float, seed: int) -> np.ndarray:
    """Noise switched on and off in syllable-sized bursts, like talking."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    gate = np.zeros(n)
    t = 0
    while t < n:
        on = int(rng.uniform(0.08, 0.4) * SR)
        off = int(rng.uniform(0.05, 0.6) * SR)
        gate[t:t + on] = rng.uniform(0.2, 1.0)
        t += on + off
    return (rng.standard_normal(n) * gate).astype(np.float32)


def other_mic(x: np.ndarray, seed: int, noise: float = 0.05) -> np.ndarray:
    """Same sound through a different microphone: filtered, quieter, noisier."""
    rng = np.random.default_rng(seed)
    y = np.convolve(x, np.ones(8) / 8, mode="same") * 0.4
    return (y + rng.standard_normal(len(y)) * noise).astype(np.float32)


def cut(x: np.ndarray, start: float, length: float) -> np.ndarray:
    return x[int(start * SR):int((start + length) * SR)]


@pytest.mark.parametrize("phone_start,audio_start", [(10.0, 13.3), (13.3, 10.0), (0.0, 0.0)])
def test_offset_found(phone_start, audio_start):
    scene = speechlike(120, seed=1)
    video = cut(scene, phone_start, 90)
    audio = other_mic(cut(scene, audio_start, 95), seed=2)
    res = al.align(al.envelope(video), al.envelope(audio))
    expected = audio_start - phone_start          # audio time = video time - offset
    assert res is not None
    assert res.offset == pytest.approx(expected, abs=0.002)
    assert res.confidence > 2 and res.similarity > 0.5
    assert abs(res.drift_ms) < 5


@pytest.mark.parametrize("take", [8, 40])
def test_take_inside_long_recording(take):
    scene = speechlike(600, seed=3)
    video = cut(scene, 412.25, take)              # one take in the middle of a 10 min OBS file
    audio = other_mic(scene, seed=4)
    res = al.align(al.envelope(video), al.envelope(audio))
    assert res.offset == pytest.approx(-412.25, abs=0.002)
    assert res.confidence > 1.5 and res.similarity > 0.5


@pytest.mark.parametrize("take", [8, 60])
def test_unrelated_sound_is_not_trusted(take):
    video = speechlike(take, seed=5)
    audio = other_mic(speechlike(600, seed=6), seed=7)
    res = al.align(al.envelope(video), al.envelope(audio))
    assert res.confidence < 1.5


def test_silence_gives_nothing_useful():
    video = speechlike(30, seed=8)
    audio = np.zeros(SR * 30, dtype=np.float32)
    res = al.align(al.envelope(video), al.envelope(audio))
    assert res is None or res.confidence < 1.5 or res.similarity < 0.3


def test_drift_is_reported():
    scene = speechlike(130, seed=9)
    video = cut(scene, 5, 120)
    audio = cut(scene, 5, 120)
    # recorder clock 0.1 % fast: 120 ms over two minutes
    idx = np.arange(0, len(audio) - 1, 1.001)
    stretched = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    res = al.align(al.envelope(video), al.envelope(stretched))
    assert res.drift_ms is not None and abs(res.drift_ms) > 60
