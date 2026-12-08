"""Command line: `python -m obs_phone_sync [files...]`."""
from __future__ import annotations

import argparse
import configparser
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .media import MediaError, check_tools
from .pairing import DEFAULT_MIN_CONFIDENCE, classify, list_media, load_infos, match_all
from .render import output_path, render

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.ini"


def _read_config(path: Path) -> dict:
    if not path.is_file():
        return {}
    cp = configparser.ConfigParser()
    cp.read(path, encoding="utf-8")
    base = path.parent
    cfg: dict = {}
    for key in ("videos", "audio", "output"):
        val = cp.get("folders", key, fallback="").strip()
        if val:
            p = Path(val).expanduser()
            cfg[key] = p if p.is_absolute() else (base / p)
    if cp.has_option("sync", "min_confidence"):
        cfg["min_confidence"] = cp.getfloat("sync", "min_confidence")
    if cp.has_option("sync", "audio_track"):
        cfg["audio_track"] = cp.getint("sync", "audio_track")
    return cfg


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="obs-phone-sync",
        description="Put the sound you recorded in OBS (or any recorder) under the video "
                    "you filmed on your phone. The offset is found automatically by sound.")
    p.add_argument("files", nargs="*", type=Path,
                   help="phone videos and audio recordings, in any order; "
                        "if none are given, the folders from the config are used")
    p.add_argument("--videos", type=Path, help="folder with phone videos")
    p.add_argument("--audio", type=Path, help="folder with OBS / recorder files")
    p.add_argument("-o", "--output", type=Path,
                   help="where to write results (default: next to each video)")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="config file (default: config.ini)")
    p.add_argument("--min-confidence", type=float,
                   help="how many times the best match must beat the next best "
                        f"to be written (default {DEFAULT_MIN_CONFIDENCE:g})")
    p.add_argument("--audio-track", type=int, help="audio track of the recorder file to use (0 = first)")
    p.add_argument("--dry-run", action="store_true", help="only show what would be done")
    p.add_argument("--force", action="store_true", help="redo takes that already have a result")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _fmt_offset(x: float) -> str:
    return f"{x:+.3f} s"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cfg = _read_config(args.config)
    min_conf = args.min_confidence if args.min_confidence is not None else cfg.get("min_confidence", DEFAULT_MIN_CONFIDENCE)
    track = args.audio_track if args.audio_track is not None else cfg.get("audio_track", 0)
    out_dir = args.output or cfg.get("output")

    try:
        check_tools()
        if args.files:
            missing = [f for f in args.files if not f.is_file()]
            if missing:
                print("Not a file: " + ", ".join(str(m) for m in missing))
                return 2
            videos, audios = classify(load_infos(args.files))
        else:
            vdir, adir = args.videos or cfg.get("videos"), args.audio or cfg.get("audio")
            if not vdir or not adir:
                print("Nothing to do: drop files onto the script, pass them as arguments,\n"
                      "or set the folders in config.ini (see config.example.ini).")
                return 2
            print(f"Phone videos: {vdir}\nAudio:        {adir}")
            videos = [i for i in load_infos(list_media(vdir)) if i.has_video and i.has_audio]
            audios = [i for i in load_infos(list_media(adir)) if i.has_audio]

        if not videos:
            print("No phone videos found (they need their own sound to be matched).")
            return 2
        if not args.force:
            done = [v for v in videos if output_path(v, out_dir).exists()]
            for v in done:
                print(f"skip {v.path.name}: already done")
            videos = [v for v in videos if v not in done]
            if not videos:
                print("\nEverything is already synced. Use --force to redo.")
                return 0
        if not audios:
            print("No audio recordings found.")
            return 2

        print(f"\n{len(videos)} take(s), {len(audios)} audio file(s)\n")
        matches = match_all(videos, audios, min_confidence=min_conf, audio_track=track, progress=print)

        print()
        lines = []
        for m in matches:
            res = m.result
            name = m.video.path.name
            if m.audio is None or res is None:
                lines.append(f"[--] {name}: {m.note}")
                continue
            drift = "n/a" if res.drift_ms is None else f"{res.drift_ms:+.0f} ms"
            tag = "OK" if m.ok else "??"
            line = (f"[{tag}] {name}  <-  {m.audio.path.name}\n"
                    f"     offset {_fmt_offset(res.offset)} (audio time = video time - offset), "
                    f"confidence {res.confidence:.1f}x, similarity {res.similarity:.2f}, drift {drift}")
            if m.note:
                line += f"\n     note: {m.note}"
            lines.append(line)
        print("\n".join(lines))

        written = 0
        if not args.dry_run:
            for m in matches:
                if not m.ok:
                    continue
                out = output_path(m.video, out_dir)
                print(f"\nwriting {out} ...")
                render(m.video, m.audio, m.result.offset, out, audio_track=track)
                written += 1
            if out_dir and written:
                report = Path(out_dir) / "sync-report.txt"
                with report.open("a", encoding="utf-8") as f:
                    f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n" + "\n".join(lines) + "\n\n")

        bad = sum(1 for m in matches if not m.ok)
        print(f"\nDone: {written} written, {bad} need a look." if not args.dry_run
              else f"\nDry run: {len(matches) - bad} would be written, {bad} need a look.")
        if bad:
            print("Takes marked ?? or -- were not written. Usually the take has no matching\n"
                  "recording, or the phone was too far / covered. A clap at the start helps.")
        return 1 if bad else 0
    except MediaError as e:
        print(f"Error: {e}")
        return 2
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
