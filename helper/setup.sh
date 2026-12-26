#!/usr/bin/env bash
# Install (or with --remove uninstall) the on-device vision helper for this user.
# It finds text but reads none until languages are added: --add <id>, from languages.json.
# Deleting a language's file from the models directory removes it again.
# stdout: "PROGRESS <0-100> <message>" lines; on failure the last line is "ERROR <reason>".
set -uo pipefail

HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
DATA=${XDG_DATA_HOME:-$HOME/.local/share}/circle-to-search
VENV=$DATA/venv
MODELS=$DATA/models
DETECTOR=PP-OCRv6_det_tiny.onnx
DETECTOR_URL=https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/det/$DETECTOR
DETECTOR_SHA=f42c0fbd294d95eac1a550e131b277dac97462c8025fa4b6c3cec1b7894bd3d5

TICKER=
progress() { printf 'PROGRESS %s %s\n' "$1" "$2"; }
die() { stop_ticker; [ -d "$VENV.old" ] && rm -rf -- "$VENV" && mv -- "$VENV.old" "$VENV"; printf 'ERROR %s\n' "$1"; exit 1; }
stop_ticker() { [ -n "$TICKER" ] && kill "$TICKER" 2>/dev/null && wait "$TICKER" 2>/dev/null; TICKER=; }
ticker() { # from to message: keep the progress bar alive during one long step
    ( p=$1; while sleep 1.5; do [ "$p" -lt "$2" ] && p=$((p + 1)); progress "$p" "$3"; done ) &
    TICKER=$!
}
trap 'stop_ticker' EXIT
trap 'die "interrupted"' INT TERM

[ "${HOME:-}" ] || die "HOME is not set"
[ "$(id -u)" != 0 ] || die "do not run this as root; it installs for the current user"

case "${1:-}" in
--remove)
    progress 10 "Removing the vision helper"
    rm -rf -- "$VENV" "$VENV.old" "$MODELS" || die "could not remove $DATA"
    rm -f -- "$DATA/.setup.lock"
    rmdir -- "$DATA" 2>/dev/null
    progress 100 "Removed"
    exit 0 ;;
--add) LANGUAGE=${2:-}; [ "$LANGUAGE" ] || die "which language?" ;;
"") LANGUAGE= ;;
*) die "unknown option $1 (only --remove and --add are supported)" ;;
esac

[ "$(uname -s)-$(uname -m)" = Linux-x86_64 ] || die "only x86_64 Linux is supported (this is $(uname -s) $(uname -m))"
command -v curl >/dev/null || die "curl is not installed"
command -v sha256sum >/dev/null || die "sha256sum is not installed"
mkdir -p "$DATA" "$MODELS" || die "cannot create $DATA"
exec 9>"$DATA/.setup.lock"

ok() { [ -f "$1" ] && [ "$(sha256sum "$1" | cut -d' ' -f1)" = "$2" ]; }
fetch() { # file url sha256
    ok "$MODELS/$1" "$3" && return
    rm -f -- "$MODELS/$1.part"
    curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 --retry-delay 2 --connect-timeout 20 --max-time 600 -A curl -o "$MODELS/$1.part" "$2" 9>&- || die "could not download $1 (network problem?)"
    ok "$MODELS/$1.part" "$3" || { rm -f -- "$MODELS/$1.part"; die "checksum mismatch for $1"; }
    mv -f -- "$MODELS/$1.part" "$MODELS/$1" || die "cannot write to $MODELS"
}
patience=0; [ "$LANGUAGE" ] && patience=1800           # several languages at once take turns
progress 1 "Waiting"
command -v flock >/dev/null && { flock -w "$patience" 9 || die "another setup is already running"; }

free=$(df -Pk "$DATA" | awk 'NR==2 {print $4}')
[ -x "$VENV/bin/python" ] || [ "${free:-9999999}" -gt 1200000 ] || die "not enough disk space in $DATA (about 1 GB is needed)"

# --- Python packages -------------------------------------------------------
progress 2 "Checking Python"
UV=$(command -v uv || true)
[ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV=$HOME/.local/bin/uv
good_python() { "$1" -c 'import sys, sysconfig; sys.exit(not ((3, 12) <= sys.version_info[:2] <= (3, 15) and not sysconfig.get_config_var("Py_GIL_DISABLED")))' 2>/dev/null; }
PY=
for c in python3 python3.15 python3.14 python3.13 python3.12; do
    p=$(command -v "$c") && good_python "$p" && { PY=$p; break; }
done
want=$(sha256sum "$HERE/requirements.txt" | cut -d' ' -f1)
works() { "$1/bin/python" -I -c 'import cv2, numpy, openvino, tesserocr, zxingcpp' >/dev/null 2>&1; }

if [ "$(cat "$VENV/.requirements" 2>/dev/null)" = "$want" ] && works "$VENV"; then
    progress 60 "Python packages are up to date"
else
    rm -rf -- "$VENV.old"
    [ -d "$VENV" ] && mv -- "$VENV" "$VENV.old"            # die puts it back
    progress 5 "Creating the Python environment"
    log=$(mktemp) || die "cannot create a temporary file"
    if [ -n "$UV" ]; then
        # any supported Python; uv fetches one if the system has none
        "$UV" venv -q --no-project --no-config --python "${PY:-3.14}" "$VENV" >"$log" 2>&1 9>&- || die "uv could not create the environment: $(tail -n1 "$log")"
        ticker 8 58 "Downloading Python packages"
        "$UV" pip install -q --no-config --python "$VENV/bin/python" --no-deps --require-hashes --only-binary :all: -r "$HERE/requirements.txt" >"$log" 2>&1 9>&- || die "package installation failed: $(grep -v '^ *$' "$log" | tail -n1)"
    else
        [ -n "$PY" ] || die "Python 3.12 to 3.15 is needed (found: $(python3 -V 2>&1)); there are no packages for other versions. Installing uv also solves this."
        "$PY" -m venv "$VENV" >"$log" 2>&1 9>&- || die "python3 -m venv failed: $(tail -n1 "$log")"
        ticker 8 58 "Downloading Python packages"
        "$VENV/bin/python" -m pip install -q --disable-pip-version-check --no-input --no-deps --require-hashes --only-binary :all: -r "$HERE/requirements.txt" >"$log" 2>&1 9>&- || die "package installation failed: $(grep -v '^ *$' "$log" | tail -n1)"
    fi
    stop_ticker
    works "$VENV" || die "the installed packages do not load on this machine: $("$VENV/bin/python" -I -c 'import cv2, numpy, openvino, tesserocr, zxingcpp' 2>&1 | tail -n1)"
    printf '%s\n' "$want" >"$VENV/.requirements"
    rm -rf -- "$VENV.old"
    rm -f -- "$log"
fi

# --- Models ----------------------------------------------------------------
progress 62 "Downloading the text finder"
fetch "$DETECTOR" "$DETECTOR_URL" "$DETECTOR_SHA"
if [ "$LANGUAGE" ]; then
    read -r file url sum < <("$VENV/bin/python" -I -c '
import json, sys
for e in json.load(open(sys.argv[1], encoding="utf-8")):
    if e["id"] == sys.argv[2]:
        print(e["file"], e["url"], e["sha256"])' "$HERE/languages.json" "$LANGUAGE")
    [ "${file:-}" ] || die "unknown language $LANGUAGE"
    ticker 65 98 "Downloading"
    fetch "$file" "$url" "$sum"
    stop_ticker
    progress 100 "Ready"
    exit 0
fi

# --- Does it start? --------------------------------------------------------
progress 95 "Starting the helper once"
log=$(mktemp) || die "cannot create a temporary file"
reply=$(printf '{"op":"quit"}\n' | timeout -s ABRT 40 "$VENV/bin/python" -X faulthandler "$HERE/c2s_helper.py" 2>"$log" 9>&- | head -n1)
case "$reply" in
*'"ready"'*) rm -f -- "$log" ;;
*) cat -- "$log" >&2; die "the helper does not start: ${reply:-$(grep -v '^ *$' "$log" | tail -n1)}" ;;
esac
progress 100 "Ready"
