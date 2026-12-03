#!/usr/bin/env python3
"""voice-sample.py: put one self-announcing sample per VOICEVOX
speaker into the voice queue, so the voices can be compared by
ear through script2voicevox.py.

The speaker list comes from the engine's /speakers endpoint, so
whatever the running engine offers is what gets sampled. By
default there is one sample per character, using its ノーマル
style (or its first style when it has no ノーマル): 44 entries
on the current engine. With --all-styles there is one sample per
style instead (128 entries). The spoken text announces the style
id: "エントリー{style_id}番、{character}です。" (the style name
is added in --all-styles mode), so the number heard is the number
to pass as the speaker when using that voice.

Each wav is written under a temporary name and renamed into
place with a UUIDv7 name, generated in entry order, so the
voice queue's name order plays the entries 1, 2, 3, ...

Synthesis is the VOICEVOX ENGINE's HTTP API (default
http://localhost:50021): /audio_query, then /synthesis.
Standard library only; no Python dependencies.

Usage:
  uv run voice-sample.py [--out DIR] [--engine URL] [--all-styles]

Exit codes: 0 all samples written, 1 engine or synthesis failure.
"""
import argparse
import json
import os
import secrets
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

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


def get_speakers(engine: str) -> list[dict]:
    with urllib.request.urlopen(f"{engine}/speakers",
                                timeout=TIMEOUT) as r:
        return json.load(r)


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


def entries(speakers: list[dict],
            all_styles: bool) -> list[tuple[str, str, int]]:
    """(character, style, style_id) per sample, in /speakers order."""
    result = []
    for speaker in speakers:
        styles = speaker["styles"]
        if not all_styles:
            normal = [s for s in styles if s["name"] == "ノーマル"]
            styles = normal[:1] or styles[:1]
        for style in styles:
            result.append((speaker["name"], style["name"],
                           style["id"]))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Write one self-announcing sample wav per "
                    "VOICEVOX speaker into the queue folder.")
    parser.add_argument("--out", dest="out_dir",
                        default="./voice_queue",
                        help="voice queue folder to write into "
                             "(default ./voice_queue)")
    parser.add_argument("--engine", default="http://localhost:50021",
                        help="VOICEVOX ENGINE base URL "
                             "(default http://localhost:50021)")
    parser.add_argument("--all-styles", action="store_true",
                        help="one sample per style, not per character")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        speakers = get_speakers(args.engine)
    except Exception as e:
        print(f"cannot reach the engine at {args.engine}: {e}",
              file=sys.stderr)
        return 1
    names = Uuid7()
    for i, (character, style, style_id) in enumerate(
            entries(speakers, args.all_styles), start=1):
        if args.all_styles:
            text = f"エントリー{style_id}番、{character}、{style}です。"
        else:
            text = f"エントリー{style_id}番、{character}です。"
        try:
            wav = synthesize(args.engine, style_id, text)
        except Exception as e:
            print(f"synthesis failed at entry {i} "
                  f"({character}): {e}", file=sys.stderr)
            return 1
        filename = f"{names.next()}.wav"
        tmp = out_dir / f".tmp-{filename}"
        tmp.write_bytes(wav)
        os.rename(tmp, out_dir / filename)
        print(f"entry {i}: {character} / {style} (id {style_id}) "
              f"-> {out_dir / filename}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
