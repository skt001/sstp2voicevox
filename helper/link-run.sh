#!/bin/bash
# link-run.sh -- find the VOICEVOX ENGINE's "run" and link it here.
#
# The engine the editor installed lives under
#   ~/.config/voicevox/vvpp-engines/VOICEVOX_Engine+<engine id>/
# with its standalone launcher "run" beside engine_manifest.json.
# This helper finds it (the manifest is the marker) and makes a
# symbolic link ./voicevox-run pointing at it, so the engine can
# be started from the current folder as:
#
#   ./voicevox-run --port 50021
#
#   link-run.sh [--force] [<part of the engine id>]
#
# With several engines installed, the id part chooses one.
# --force replaces an existing ./voicevox-run that points
# somewhere else; without it, a link in the way is an error.
#
# Exit codes: 0 linked (or already linked), 2 usage error,
# 1 not found, ambiguous, or a link in the way.
set -u

LINK_NAME="voicevox-run"
FORCE=0
SELECT=""

while [ $# -gt 0 ]; do
    case "$1" in
        --force) FORCE=1; shift ;;
        -h|--help)
            awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
            exit 0 ;;
        -*) echo "link-run.sh: unknown option: $1" >&2; exit 2 ;;
        *)
            [ -z "$SELECT" ] || {
                echo "link-run.sh: give at most one engine id part" >&2
                exit 2
            }
            SELECT="$1"; shift ;;
    esac
done

ROOT="$HOME/.config/voicevox/vvpp-engines"
MANIFESTS=()
if [ -d "$ROOT" ]; then
    for m in "$ROOT"/*/engine_manifest.json; do
        [ -f "$m" ] && MANIFESTS+=("$m")
    done
fi
if [ ${#MANIFESTS[@]} -eq 0 ]; then
    while IFS= read -r m; do
        MANIFESTS+=("$m")
    done < <(find "$HOME" -name engine_manifest.json \
        -path "*vvpp-engines*" 2>/dev/null)
fi

if [ -n "$SELECT" ]; then
    KEPT=()
    for m in "${MANIFESTS[@]}"; do
        case "$m" in *"$SELECT"*) KEPT+=("$m") ;; esac
    done
    MANIFESTS=("${KEPT[@]}")
fi

if [ ${#MANIFESTS[@]} -eq 0 ]; then
    echo "link-run.sh: no VOICEVOX engine found under $ROOT" >&2
    exit 1
fi
if [ ${#MANIFESTS[@]} -gt 1 ]; then
    echo "link-run.sh: several engines found; name one by id part:" >&2
    for m in "${MANIFESTS[@]}"; do
        echo "  $(basename "$(dirname "$m")")" >&2
    done
    exit 1
fi

TARGET="$(dirname "${MANIFESTS[0]}")/run"
if [ ! -f "$TARGET" ]; then
    echo "link-run.sh: no run beside ${MANIFESTS[0]}" >&2
    exit 1
fi

if [ -L "$LINK_NAME" ]; then
    CURRENT="$(readlink "$LINK_NAME")"
    if [ "$CURRENT" = "$TARGET" ]; then
        echo "link-run.sh: $LINK_NAME already points at $TARGET"
        exit 0
    fi
    if [ "$FORCE" -ne 1 ]; then
        echo "link-run.sh: $LINK_NAME already points at $CURRENT (use --force to replace)" >&2
        exit 1
    fi
    rm "$LINK_NAME"
elif [ -e "$LINK_NAME" ]; then
    echo "link-run.sh: $LINK_NAME exists and is not a symbolic link" >&2
    exit 1
fi

ln -s "$TARGET" "$LINK_NAME"
echo "link-run.sh: $LINK_NAME -> $TARGET"
