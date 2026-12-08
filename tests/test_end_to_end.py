"""Real files through ffmpeg: make a fake phone take and a fake OBS recording, sync them,
then check the sound in the result lines up with the phone's own sound."""
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from obs_phone_sync import align as al
from obs_phone_sync import cli
from obs_phone_sync.media import load_audio, probe

from test_align import cut, other_mic, speechlike

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
SR = al.ANALYSIS_RATE


def write_wav(path: Path, x: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())


def make_phone_take(path: Path, sound: np.ndarray) -> None:
    wav = path.with_suffix(".wav")
    write_wav(wav, sound)
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=30:duration={len(sound) / SR}",
                    "-i", str(wav), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", "-movflags", "use_metadata_tags",
                    "-metadata", "com.apple.quicktime.make=Apple",
                    "-metadata", "com.apple.quicktime.creationdate=2026-11-24T16:18:33+0200",
                    str(path)], check=True)
    wav.unlink()


def make_obs_recording(path: Path, sound: np.ndarray) -> None:
    wav = path.with_suffix(".wav")
    write_wav(wav, sound)
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=black:size=320x240:rate=30:duration={len(sound) / SR}",
                    "-i", str(wav), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    "-shortest", str(path)], check=True)
    wav.unlink()


@pytest.fixture()
def folders(tmp_path):
    phone, obs, out = tmp_path / "phone", tmp_path / "obs", tmp_path / "out"
    phone.mkdir(), obs.mkdir()
    scene = speechlike(80, seed=11)
    make_phone_take(phone / "IMG_0001.MOV", cut(scene, 6.0, 30))     # phone started at 6.0 s
    make_obs_recording(obs / "2026-11-24 16-18-35.mkv",               # OBS started at 8.5 s
                       other_mic(cut(scene, 8.5, 60), seed=12))
    make_obs_recording(obs / "unrelated.mkv", other_mic(speechlike(40, seed=13), seed=14))
    return phone, obs, out


def test_folder_mode(folders):
    phone, obs, out = folders
    code = cli.main(["--videos", str(phone), "--audio", str(obs), "-o", str(out),
                     "--config", str(out / "none.ini")])
    assert code == 0
    result = out / "IMG_0001_synced.mp4"
    assert result.is_file()

    info = probe(result)
    assert info.has_video and info.has_audio
    assert info.duration == pytest.approx(30, abs=0.2)

    # the new sound must sit exactly where the phone's own sound was
    original = al.envelope(load_audio(phone / "IMG_0001.MOV", SR))
    synced = al.envelope(load_audio(result, SR))
    res = al.align(original, synced, centre=0.0, window=1.0)
    assert abs(res.offset) < 0.010

    # running again skips the finished take
    assert cli.main(["--videos", str(phone), "--audio", str(obs), "-o", str(out),
                     "--config", str(out / "none.ini")]) == 0


def test_dropped_files_any_order(folders):
    phone, obs, out = folders
    files = [obs / "2026-11-24 16-18-35.mkv", phone / "IMG_0001.MOV"]   # audio first on purpose
    code = cli.main([*map(str, files), "-o", str(out), "--config", str(out / "none.ini")])
    assert code == 0
    assert (out / "IMG_0001_synced.mp4").is_file()


def test_take_without_its_recording_is_not_written(folders):
    phone, obs, out = folders
    code = cli.main([str(phone / "IMG_0001.MOV"), str(obs / "unrelated.mkv"),
                     "-o", str(out), "--config", str(out / "none.ini")])
    assert code == 1
    assert not (out / "IMG_0001_synced.mp4").exists()
