#!/usr/bin/env python3
"""script2voicevox.py: turn the text queue into speech, and play it.

Resident. The loop works two queues:

  Default queue and done folders are relative to the working
  directory, or to the executable's directory when frozen.

  --txt-queue (default ./txt_queue) holds <uuid>_<modelid>.txt
  files written by sstp2script.py, holding plain Japanese text.
  Each one, smallest name first (the names lead with a
  UUIDv7, so name order is arrival order), is split into sentences
  and synthesized sentence by sentence with the style id in its
  name; each sentence's wav is written to --voice-queue (default
  ./voice_queue) under a fresh monotonic UUIDv7 name, so name
  order there is sentence order. The text file then moves to
  --txt-done (default ./txt_done).

  The split is there because synthesis is per-utterance work: a
  whole long text in one call can exhaust the engine. Sentences
  end at 。, ！ or ？; a ". " (period and space) also splits, as
  the separator between items in a longer manuscript.

  --voice-queue holds wav files. Each one, smallest name first, is
  played once with the platform player (winsound on Windows,
  aplay elsewhere) and then moved to --voice-done
  (default ./voice_done). --player overrides the default.

Synthesis is the VOICEVOX ENGINE's HTTP API (default
http://localhost:50021): /audio_query, then /synthesis, the same
two calls voice-sample.py makes. The engine is the one already
installed on the machine (on deskmini, the vvpp engine run
standalone), and its models do the synthesis. The engine is
needed only at the moment a text is synthesized; the voice
queue plays on the player alone.

Every processed file moves to its done folder and stays there,
ready to replay. A file whose destination name is already taken
in a done folder is renamed by prepending "_" until its name is
free. Each text is synthesized in a temporary subdirectory of the
voice queue; its wavs are moved into the queue only after all its
sentences have been synthesized.

A synthesis or playback failure stops the run with an error,
leaving the file in its queue, so a broken audio path surfaces
at once. If synthesis fails partway through a text, its staged
wav files are discarded and the text stays in the text queue, so
a later run can retry without duplicating already queued sentences.
The program handles the text files named <uuid>_<modelid>.txt;
every other file in the folder stays as it is.

Usage:
  uv run script2voicevox.py [--txt-queue DIR] [--txt-done DIR]
      [--voice-queue DIR] [--voice-done DIR] [--player CMD]
      [--engine URL] [--interval SEC]

Exit codes: 0 stopped by Ctrl-C, 1 synthesis or playback
failure, or bad folders.
"""
import argparse
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from queue_paths import default_queue_path

TIMEOUT = 120  # seconds per request; CPU synthesis is slow


class Uuid7:
    """Monotonic UUIDv7 generator: the millisecond timestamp leads,
    a per-millisecond sequence in the rand_a field keeps values
    strictly increasing within the same millisecond."""

    def __init__(self) -> None:
        self.last_ms = 0
        self.seq = 0

    def next(self) -> str:
        ms = time.time_ns() // 1_000_000
        if ms == self.last_ms:
            self.seq += 1
        else:
            self.last_ms = ms
            self.seq = 0
        value = ((ms & 0xFFFFFFFFFFFF) << 80
                 | 0x7 << 76
                 | (self.seq & 0xFFF) << 64
                 | 0x2 << 62
                 | secrets.randbits(62))
        h = f"{value:032x}"
        return (f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}")


def split_sentences(text: str) -> list[str]:
    """Split a text into sentences. A sentence ends at 。, ！ or
    ？; a ". " (period and following whitespace) also splits.
    The punctuation stays with its sentence; empty pieces and
    surrounding whitespace are dropped."""
    parts = re.split(r"(?<=[。！？])\s*|(?<=\.)\s+", text)
    return [p.strip() for p in parts if p.strip()]


def selected_player(player: str) -> str:
    """Resolve the automatic player name for the current platform."""
    if player == "auto":
        return "winsound" if platform.system() == "Windows" else "aplay"
    return player


def play_one(player: str, path: Path) -> int:
    """Play one wav file; return zero on success or the player's exit code."""
    resolved_player = selected_player(player)
    if player == "auto" and resolved_player == "winsound":
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME)
        return 0
    return subprocess.run(
        [resolved_player, str(path)]).returncode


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
            voice_queue: Path, names: Uuid7) -> bool:
    """Synthesize every queued text, smallest name first, one
    sentence at a time under fresh UUIDv7 names. Returns False
    when a synthesis failed and the run must stop."""
    texts = sorted(p for p in txt_queue.iterdir()
                   if p.is_file() and parse_text_name(p.name))
    for path in texts:
        _, model_id = parse_text_name(path.name)
        text = path.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(
                prefix=".staging-", dir=voice_queue) as staging:
            for sentence in split_sentences(text):
                try:
                    wav = synthesize(engine, model_id, sentence)
                except Exception as e:
                    print(f"synthesis failed: {path.name} "
                          f"(style {model_id}): {e} "
                          f"(left in {txt_queue})", file=sys.stderr)
                    return False
                filename = f"{names.next()}.wav"
                (Path(staging) / filename).write_bytes(wav)
            for staged_wav in sorted(Path(staging).glob("*.wav")):
                staged_wav.rename(voice_queue / staged_wav.name)
                print(f"synthesized: {path.name} -> {staged_wav.name}",
                      flush=True)
        dest = free_dest(txt_done, path.name)
        shutil.move(str(path), str(dest))
    return True


def play(voice_queue: Path, voice_done: Path, player: str) -> bool:
    """Play every queued wav, smallest name first. Returns False
    when a playback failed and the run must stop."""
    player_name = selected_player(player)
    wavs = sorted(p for p in voice_queue.iterdir()
                  if p.is_file() and p.suffix == ".wav")
    for path in wavs:
        try:
            code = play_one(player, path)
        except FileNotFoundError:
            print(f"player not found: {player_name}", file=sys.stderr)
            return False
        except OSError as e:
            print(f"cannot start player {player_name}: {e}", file=sys.stderr)
            return False
        except RuntimeError as e:
            print(f"playback failed ({player_name}): {e}", file=sys.stderr)
            return False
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
    parser.add_argument("--txt-queue", default=default_queue_path("txt_queue"),
                        help="text queue folder (default txt_queue)")
    parser.add_argument("--txt-done", default=default_queue_path("txt_done"),
                        help="folder synthesized texts move to "
                             "(default txt_done)")
    parser.add_argument("--voice-queue", default=default_queue_path("voice_queue"),
                        help="voice queue folder "
                             "(default voice_queue)")
    parser.add_argument("--voice-done", default=default_queue_path("voice_done"),
                        help="folder played wavs move to "
                             "(default voice_done)")
    parser.add_argument(
        "--player", default="auto",
        help="playback command (default: winsound on Windows, "
             "aplay elsewhere; use auto to select automatically)")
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
          f"via {selected_player(args.player)}", flush=True)
    names = Uuid7()
    try:
        while True:
            if not convert(args.engine, txt_queue, txt_done,
                           voice_queue, names):
                return 1
            if not play(voice_queue, voice_done, args.player):
                return 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("script2voicevox: stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
