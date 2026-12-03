#!/bin/bash
# voicevox.sh -- hand a text to the VOICEVOX ENGINE, get a wav.
#
# The engine's API is two steps (POST /audio_query for a query,
# then POST /synthesis with it); this helper runs both, so the
# caller only passes text. The text comes from, as the call says:
#
#   arguments        voicevox.sh こんにちは、テストです
#   a file           voicevox.sh -f text.txt
#   standard input   echo こんにちは | voicevox.sh
#
#   -s <style-id>   style id (default 3)
#   -o <file>       write the wav to this file
#                   (default: standard output, ready to pipe)
#   --engine <url>  engine base URL (default: $VOICEVOX_ENGINE,
#                   else http://localhost:50021)
#   -h, --help      this text
#
# Exit codes: 0 ok, 2 usage error, 1 an engine call failed.
set -o pipefail

ENGINE="${VOICEVOX_ENGINE:-http://localhost:50021}"
SPEAKER=3
OUT=""
FILE=""
TEXT_ARGS=()

usage() {
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
}

while [ $# -gt 0 ]; do
    case "$1" in
        -s)
            [ $# -ge 2 ] || { echo "voicevox.sh: -s needs a value" >&2; exit 2; }
            SPEAKER="$2"; shift 2 ;;
        -o)
            [ $# -ge 2 ] || { echo "voicevox.sh: -o needs a value" >&2; exit 2; }
            OUT="$2"; shift 2 ;;
        -f)
            [ $# -ge 2 ] || { echo "voicevox.sh: -f needs a value" >&2; exit 2; }
            FILE="$2"; shift 2 ;;
        --engine)
            [ $# -ge 2 ] || { echo "voicevox.sh: --engine needs a value" >&2; exit 2; }
            ENGINE="$2"; shift 2 ;;
        -h|--help)
            usage; exit 0 ;;
        --)
            shift; while [ $# -gt 0 ]; do TEXT_ARGS+=("$1"); shift; done ;;
        -*)
            echo "voicevox.sh: unknown option: $1" >&2; exit 2 ;;
        *)
            TEXT_ARGS+=("$1"); shift ;;
    esac
done

if [ -n "$FILE" ] && [ ${#TEXT_ARGS[@]} -gt 0 ]; then
    echo "voicevox.sh: give the text by arguments or by -f, not both" >&2
    exit 2
fi

TEXT=""
if [ -n "$FILE" ]; then
    [ -f "$FILE" ] || { echo "voicevox.sh: no such file: $FILE" >&2; exit 2; }
    TEXT="$(cat "$FILE")"
elif [ ${#TEXT_ARGS[@]} -gt 0 ]; then
    TEXT="${TEXT_ARGS[*]}"
elif [ ! -t 0 ]; then
    TEXT="$(cat)"
fi

if [ -z "$TEXT" ]; then
    echo "voicevox.sh: no text given" >&2
    usage >&2
    exit 2
fi

QUERY="$(curl -sSf -X POST "$ENGINE/audio_query?speaker=$SPEAKER" \
    --get --data-urlencode "text=$TEXT")" || {
    echo "voicevox.sh: audio_query failed (engine at $ENGINE, style $SPEAKER)" >&2
    exit 1
}

if [ -n "$OUT" ]; then
    printf '%s' "$QUERY" | curl -sSf -X POST \
        -H "Content-Type: application/json" -d @- \
        "$ENGINE/synthesis?speaker=$SPEAKER" -o "$OUT" || {
        echo "voicevox.sh: synthesis failed (style $SPEAKER)" >&2
        exit 1
    }
else
    printf '%s' "$QUERY" | curl -sSf -X POST \
        -H "Content-Type: application/json" -d @- \
        "$ENGINE/synthesis?speaker=$SPEAKER" || {
        echo "voicevox.sh: synthesis failed (style $SPEAKER)" >&2
        exit 1
    }
fi
