#!/usr/bin/env python3
"""script2voicevox.py: turn the text queue into speech, and play it.

Resident. The loop works two queues, in the shape autoplay.py had:

  --txt-queue (default ./txt_queue) holds <uuid>_<modelid>.txt
  files written by sstp2script.py, plain Japanese text and nothing
  else. Each one, smallest name first (the names lead with a
  UUIDv7, so name order is arrival order), is synthesized with the
  style id in its name and written to --voice-queue (default
  ./voice_queue) as <uuid>.wav; the text file then moves to
  --txt-done (default ./txt_done).

  --voice-queue holds wav files. Each one, smallest name first, is
  played once with the player command (default aplay) and then
  moved to --voice-done (default ./voice_done).

Synthesis is the VOICEVOX ENGINE's HTTP API (default
http://localhost:50021): /audio_query, then /synthesis, the same
two calls voice-sample.py makes. The engine is the one already
installed on the machine (on deskmini, the vvpp engine run
standalone); this program holds no models of its own. The engine
is needed only at the moment a text is synthesized: playing the
voice queue works without it, as autoplay did on its own.

Nothing is ever deleted; the two done folders keep the evidence
and allow replays. A file whose destination name is already taken
in a done folder is renamed by prepending "_" until its name is
free, so a done file is never overwritten. Wavs are written under
a temporary name and renamed into place, so a wav in the queue is
always complete.

A synthesis or playback failure stops the run with an error,
leaving the file in its queue: a broken audio path should be
noticed, not worked around. Text files whose names do not parse
as <uuid>_<modelid>.txt are not this program's; they are left
alone.

Usage:
  uv run script2voicevox.py [--txt-queue DIR] [--txt-done DIR]
      [--voice-queue DIR] [--voice-done DIR] [--player CMD]
      [--engine URL] [--interval SEC]

Exit codes: 0 stopped by Ctrl-C, 1 synthesis or playback
failure, or bad folders.
"""
import argparse
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

TIMEOUT = 120  # seconds per request; CPU synthesis is slow


def play_one(player: str, path: Path) -> int:
    """Play one wav file; return the player's exit code."""
    return subprocess.run([player, str(path)]).returncode


def free_dest(out_dir: Path, name: str) -> Path:
    """First free destination for name in out_dir, "_" prepended
    to the name as many times as needed to avoid a collision."""
    dest = out_dir / name
    while dest.exists():
        name = "_" + name
        dest = out_dir / name
    return dest


def parse_text_name(name: str) -> tuple[str, int] | None:
    """(uuid, model id) out of a <uuid>_<modelid>.txt name, or
    None when the name is not one of sstp2script.py's."""
    if not name.endswith(".txt"):
        return None
    uuid, sep, model = name[:-4].rpartition("_")
    if not sep or not uuid or not model.isdigit():
        return None
    return uuid, int(model)


def synthesize(engine: str, style_id: int, text: str) -> bytes:
    """One VOICEVOX synthesis: audio_query, then synthesis."""
    q = urllib.parse.urlencode({"text": text, "speaker": style_id})
    req = urllib.request.Request(f"{engine}/audio_query?{q}",
                                 method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        query = r.read()
    req = urllib.request.Request(
        f"{engine}/synthesis?speaker={style_id}", data=query,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def convert(engine: str, txt_queue: Path, txt_done: Path,
            voice_queue: Path) -> bool:
    """Synthesize every queued text, smallest name first. Returns
    False when a synthesis failed and the run must stop."""
    texts = sorted(p for p in txt_queue.iterdir()
                   if p.is_file() and parse_text_name(p.name))
    for path in texts:
        uuid, model_id = parse_text_name(path.name)
        text = path.read_text(encoding="utf-8")
        try:
            wav = synthesize(engine, model_id, text)
        except Exception as e:
            print(f"synthesis failed: {path.name} "
                  f"(style {model_id}): {e} (left in {txt_queue})",
                  file=sys.stderr)
            return False
        filename = f"{uuid}.wav"
        tmp = voice_queue / f".tmp-{filename}"
        tmp.write_bytes(wav)
        tmp.rename(voice_queue / filename)
        dest = free_dest(txt_done, path.name)
        shutil.move(str(path), str(dest))
        print(f"synthesized: {path.name} -> {filename}", flush=True)
    return True


def play(voice_queue: Path, voice_done: Path, player: str) -> bool:
    """Play every queued wav, smallest name first. Returns False
    when a playback failed and the run must stop."""
    wavs = sorted(p for p in voice_queue.iterdir()
                  if p.is_file() and p.suffix == ".wav")
    for path in wavs:
        try:
            code = play_one(player, path)
        except FileNotFoundError:
            print(f"player not found: {player}", file=sys.stderr)
            return False
        except OSError:
            continue  # vanished between listing and playing
        if code != 0:
            print(f"playback failed ({code}): {path.name} "
                  f"(left in {voice_queue})", file=sys.stderr)
            return False
        dest = free_dest(voice_done, path.name)
        shutil.move(str(path), str(dest))
        print(f"played: {path.name} -> {dest}", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Synthesize the text queue through the "
                    "VOICEVOX ENGINE and play the voice queue, "
                    "moving both to done.")
    parser.add_argument("--txt-queue", default="./txt_queue",
                        help="text queue folder (default ./txt_queue)")
    parser.add_argument("--txt-done", default="./txt_done",
                        help="folder synthesized texts move to "
                             "(default ./txt_done)")
    parser.add_argument("--voice-queue", default="./voice_queue",
                        help="voice queue folder "
                             "(default ./voice_queue)")
    parser.add_argument("--voice-done", default="./voice_done",
                        help="folder played wavs move to "
                             "(default ./voice_done)")
    parser.add_argument("--player", default="aplay",
                        help="playback command (default aplay)")
    parser.add_argument("--engine", default="http://localhost:50021",
                        help="VOICEVOX ENGINE base URL "
                             "(default http://localhost:50021)")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="poll interval in seconds (default 1.0)")
    args = parser.parse_args()

    txt_queue = Path(args.txt_queue)
    txt_done = Path(args.txt_done)
    voice_queue = Path(args.voice_queue)
    voice_done = Path(args.voice_done)
    for folder in (txt_queue, txt_done, voice_queue, voice_done):
        folder.mkdir(parents=True, exist_ok=True)
    print(f"script2voicevox: engine at {args.engine}; "
          f"{txt_queue} -> {voice_queue} -> {voice_done} "
          f"via {args.player}", flush=True)
    try:
        while True:
            if not convert(args.engine, txt_queue, txt_done,
                           voice_queue):
                return 1
            if not play(voice_queue, voice_done, args.player):
                return 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("script2voicevox: stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
