#!/usr/bin/env python3
"""sstp2script.py: receive SSTP and write what the ghost says as
plain-text files for script2voicevox.py.

Listens for SSTP requests and forwards them to SSP at
127.0.0.1:9821 by default. SEND requests with a Script header
are also queued for speech. In the Script header, the tags that
take effect are the casting tags \\0 and \\1: they
choose the voice. The escapes \\\\ and \\% become the literal
characters they stand for. Each run of text under one scope
becomes one file in --out (default txt_queue in the current
working directory, or beside the executable when frozen), named
<uuid>_<modelid>.txt and holding the plain text;
<uuid> is a monotonic UUIDv7, so name order is arrival order. The
model id is resolved here, where the script is seen: --main
(default 108, Tohoku Kiritan normal) speaks \\0 and --sub
(default 3, Zundamon normal) speaks \\1. Text before any casting
tag belongs to \\0, as in SakuraScript.

Files are written under a temporary name and renamed into place.
After queueing, SSP's response is relayed as bytes. If SSP does
not respond, a SEND with a Script header receives 200 and other
requests receive 400. Synthesis happens later in
script2voicevox.py.

Usage:
  uv run sstp2script.py [--host H] [--port P] [--ssp-port P]
                        [--out DIR] [--main ID] [--sub ID]

Exit codes: 0 stopped by Ctrl-C, 1 bind failure or bad folder.
"""
import argparse
import secrets
import socket
import sys
import time
from pathlib import Path

from queue_paths import default_queue_path

MAX_REQUEST = 1 << 20  # bytes; an SSTP request is a few KB at most
SSP_TIMEOUT = 2.0  # seconds for connecting, sending and receiving
TAG_NAME_CHARS = ("abcdefghijklmnopqrstuvwxyz"
                  "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                  "0123456789_*!-")
CHARSETS = {
    "shift_jis": "cp932",
    "shift-jis": "cp932",
    "sjis": "cp932",
    "utf-8": "utf-8",
    "euc-jp": "euc_jp",
}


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


def segments(script: str) -> list[tuple[int, str]]:
    """Split a SakuraScript into (scope, plain text) runs.

    Only \\0 and \\1 act: they switch the scope and end the current
    run. Every other tag is dropped, including any [...] group that
    follows it. \\\\ and \\% are escapes, not tags, and become the
    literal character. Runs whose text is empty or whitespace only
    are not returned.
    """
    result: list[tuple[int, str]] = []
    scope = 0
    text: list[str] = []

    def flush() -> None:
        run = "".join(text)
        text.clear()
        if run.strip():
            result.append((scope, run))

    i = 0
    while i < len(script):
        c = script[i]
        if c != "\\":
            text.append(c)
            i += 1
            continue
        if i + 1 >= len(script):
            break  # a trailing backslash starts no tag; drop it
        nxt = script[i + 1]
        if nxt == "\\":
            text.append("\\")
            i += 2
            continue
        if nxt == "%":
            text.append("%")
            i += 2
            continue
        if nxt in "01":
            flush()
            scope = int(nxt)
            i += 2
            continue
        # Any other tag: drop the backslash and the tag name, then
        # one [...] group when it follows. Tag names are ASCII;
        # str.isalnum would also eat the Japanese text after a tag
        # like \n, so the characters are named explicitly.
        i += 1
        while i < len(script) and script[i] in TAG_NAME_CHARS:
            i += 1
        if i < len(script) and script[i] == "[":
            end = script.find("]", i)
            i = len(script) if end < 0 else end + 1
    flush()
    return result


def parse_request(data: bytes) -> tuple[str, str] | None:
    """(script, charset) out of a raw SSTP request, or None when
    the request is not a SEND with a Script header."""
    head = data.split(b"\r\n\r\n", 1)[0]
    lines = head.split(b"\r\n")
    if not lines or not lines[0].startswith(b"SEND SSTP/"):
        return None
    raw: dict[bytes, bytes] = {}
    for line in lines[1:]:
        name, sep, value = line.partition(b":")
        if sep:
            raw[name.strip().lower()] = value.strip()
    if b"script" not in raw:
        return None
    charset = raw.get(b"charset", b"Shift_JIS").decode(
        "ascii", errors="replace")
    codec = CHARSETS.get(charset.lower(), "cp932")
    return raw[b"script"].decode(codec, errors="replace"), charset


def forward_to_ssp(conn: socket.socket, request: bytes, port: int) -> bool:
    """Relay SSP's response, returning False if no response was received."""
    deadline = time.monotonic() + SSP_TIMEOUT
    try:
        upstream = socket.create_connection(
            ("127.0.0.1", port), timeout=SSP_TIMEOUT)
    except OSError as e:
        print(f"SSP unavailable on port {port}: {e}", file=sys.stderr)
        return False

    received = False
    with upstream:
        try:
            upstream.settimeout(max(0.001, deadline - time.monotonic()))
            upstream.sendall(request)
        except OSError as e:
            print(f"SSP forwarding failed: {e}", file=sys.stderr)
            return False
        while True:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("response deadline exceeded")
                upstream.settimeout(remaining)
                chunk = upstream.recv(65536)
            except OSError as e:
                print(f"SSP response incomplete or unavailable: {e}",
                      file=sys.stderr)
                return received
            if not chunk:
                if not received:
                    print("SSP closed without a response", file=sys.stderr)
                return received
            conn.sendall(chunk)
            received = True


def handle(conn: socket.socket, out_dir: Path, names: Uuid7,
           main_id: int, sub_id: int, ssp_port: int) -> None:
    conn.settimeout(10)
    data = b""
    while b"\r\n\r\n" not in data and len(data) <= MAX_REQUEST:
        chunk = conn.recv(65536)
        if not chunk:
            break
        data += chunk
    parsed = parse_request(data) if data else None
    if parsed is not None:
        script, _charset = parsed
        for scope, run in segments(script):
            model_id = main_id if scope == 0 else sub_id
            filename = f"{names.next()}_{model_id}.txt"
            tmp = out_dir / f".tmp-{filename}"
            tmp.write_text(run, encoding="utf-8")
            tmp.rename(out_dir / filename)
            print(f"queued: {filename} ({run[:40]})", flush=True)
    else:
        print("not queued: not a SEND request with a Script header",
              flush=True)
    if data and forward_to_ssp(conn, data, ssp_port):
        return
    if parsed is None:
        conn.sendall(b"SSTP/1.1 400 Bad Request\r\n\r\n")
    else:
        conn.sendall(b"SSTP/1.1 200 OK\r\n\r\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Receive SEND SSTP and queue the spoken text "
                    "as <uuid>_<modelid>.txt files.")
    parser.add_argument("--host", default="0.0.0.0",
                        help="listen address (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=9801,
                        help="listen port (default 9801)")
    parser.add_argument("--ssp-port", type=int, default=9821,
                        help="SSP port on 127.0.0.1 (default 9821)")
    parser.add_argument(
        "--out", dest="out_dir", default=default_queue_path("txt_queue"),
        help="text queue folder (default: txt_queue in the working "
             "directory, or beside the frozen executable)")
    parser.add_argument("--main", type=int, default=108,
                        help="style id for \\0 (default 108, "
                             "Tohoku Kiritan normal)")
    parser.add_argument("--sub", type=int, default=3,
                        help="style id for \\1 (default 3, "
                             "Zundamon normal)")
    args = parser.parse_args()

    if not 1 <= args.ssp_port <= 65535:
        parser.error("--ssp-port must be between 1 and 65535")
    if args.port == args.ssp_port:
        parser.error("--port and --ssp-port must be different")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    names = Uuid7()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind((args.host, args.port))
    except OSError as e:
        print(f"cannot listen on {args.host}:{args.port}: {e}",
              file=sys.stderr)
        return 1
    server.listen(5)
    print(f"sstp2script: listening on {args.host}:{args.port}, "
          f"SSP 127.0.0.1:{args.ssp_port}, "
          f"queue {out_dir}, main {args.main}, sub {args.sub}",
          flush=True)
    try:
        while True:
            conn, _addr = server.accept()
            with conn:
                try:
                    handle(conn, out_dir, names,
                           args.main, args.sub, args.ssp_port)
                except OSError as e:
                    print(f"request failed: {e}", file=sys.stderr)
    except KeyboardInterrupt:
        print("sstp2script: stopped")
        return 0


if __name__ == "__main__":
    sys.exit(main())
