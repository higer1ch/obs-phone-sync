# obs-phone-sync

**Film on your phone, record your mic in OBS, get one synced video.**

Phones shoot great video but record mediocre sound. A good microphone in OBS
records great sound but no picture of you. This tool puts them together:
it listens to both files, finds the exact offset (±1 ms) and writes a video
with the phone's picture and the OBS sound. The picture is copied untouched,
so nothing is re-encoded and it takes seconds.

[Русская версия](README.ru.md)

## What it does

- **Finds the offset by sound.** The phone records its own (worse) sound too;
  the tool matches it against the OBS recording. No clapperboard, no timecode.
- **Pairs files on its own.** Throw all phone takes and all OBS recordings in
  two folders: every take finds the recording it was filmed with, even if one
  long OBS recording covers several takes.
- **Refuses to guess.** If a take has no matching recording, it says so and
  writes nothing instead of producing an out-of-sync file.
- **Checks drift.** It measures the offset at the start and the end of each
  take and warns if the sound slides out of sync.
- **No terminal needed on Windows.** Double-click `sync.bat`, or drop files on it.

## Requirements

- [Python](https://www.python.org/downloads/) 3.10 or newer
- [ffmpeg](https://ffmpeg.org/download.html) in PATH
  (Windows: `winget install ffmpeg`, macOS: `brew install ffmpeg`)

## Quick start (Windows)

1. Download this repository (Code → Download ZIP) and unpack it.
2. Copy `config.example.ini` to `config.ini` and set three folders:
   where phone videos land, where OBS saves recordings, where results go.
3. Double-click `sync.bat`. The first run sets up Python packages by itself.

Or skip the config: **drag a phone video and an OBS recording onto `sync.bat`**.

## Command line (any OS)

```bash
pip install -r requirements.txt
python -m obs_phone_sync IMG_0001.MOV "2026-11-24 16-18-35.mkv"   # files, any order
python -m obs_phone_sync --videos phone/ --audio obs/ -o synced/   # whole folders
python -m obs_phone_sync --dry-run                                 # only show offsets
```

| Option | Meaning |
|---|---|
| `-o DIR` | where to write results (default: next to each video) |
| `--dry-run` | show what would be done, write nothing |
| `--force` | redo takes that already have a result |
| `--audio-track N` | which audio track of the OBS file to use (0 = first) |
| `--min-confidence X` | how many times the best match must beat the next best (default 1.5) |

Results are named `<video>_synced.mp4`. In folder mode with an output folder,
every run is also logged to `sync-report.txt` there.

## Reading the output

```
[OK] IMG_7310.MOV  <-  09-golos.mp4
     offset +3.313 s (audio time = video time - offset), confidence 9.0x, similarity 0.54, drift -2 ms
```

- **confidence**: how many times the best match beats any other. Right pairs
  usually score 2–10, unrelated files 1.0–1.3. Below 1.5 nothing is written.
- **similarity**: how alike the two sounds are at that offset (0–1).
- **drift**: how much the offset changes from start to end of the take.
  Over ±40 ms you will see it; record with a fixed frame rate to avoid it.

## Tips for recording

- Keep the phone's sound on (iPhone: Stereo, not Spatial Audio).
- Keep the phone within a couple of metres of you and don't cover its mic.
- Fixed frame rate on the phone (iPhone: turn off Auto FPS) — no drift.
- A clap at the start of a take is not needed, but makes matching even surer.

## How it works

Both sound tracks are decoded at 16 kHz and turned into loudness envelopes
(1 value per millisecond, log scale, slow background removed). Envelopes
ignore the difference between a phone mic and a studio mic far better than raw
waveforms. The envelopes are cross-correlated with an FFT over every possible
offset; the peak is refined with parabolic interpolation. The result is written
with ffmpeg: video stream copied, OBS sound delayed or trimmed, encoded to AAC.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Tests generate synthetic "speech" and real files through ffmpeg, then check that
the sound in the result sits within 10 ms of the phone's own sound.

## License

MIT
