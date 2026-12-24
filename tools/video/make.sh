#!/usr/bin/env bash
# Makes the film in an isolated headless shell and a throwaway Chrome profile.
#   tools/video/make.sh record [SCENE…]   film the scenes (needs assets/room.jpg and assets/menu.jpg)
#   tools/video/make.sh edit              cut them into out/wide.mp4 and out/tall.mp4, with and without sound
# Work files go to C2S_FILM, ~/.cache/c2s-video by default. What each scene does is in
# N-*.js; what the film shows of it, and the camera, in film.py.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$HERE/../..
V=${C2S_FILM:-$HOME/.cache/c2s-video}
PY=$HOME/.local/share/circle-to-search/venv/bin/python
PORT=9377
mkdir -p "$V"/{assets,takes,out}

record() {
    export C2S_CPU=1000% C2S_BOX=$V/box C2S_BROWSER=$V/browser.sh C2S_SCHEME=default C2S_ACCENT=blue C2S_SETTINGS=$V/settings.ini
    unset C2S_WITH
    printf '#!/usr/bin/env bash\nexec google-chrome --user-data-dir=%q --remote-debugging-port=%s --ozone-platform=wayland --no-first-run --no-default-browser-check --hide-crash-restore-bubble --disable-features=Translate,MediaRouter --password-store=basic --lang=en-US "$@"\n' \
        "$V/chrome" $PORT > "$C2S_BROWSER"
    chmod +x "$C2S_BROWSER"
    cat > "$C2S_SETTINGS" <<I
[org/gnome/desktop/background]
picture-uri='file:///usr/share/backgrounds/gnome/adwaita-l.jxl'
picture-uri-dark='file:///usr/share/backgrounds/gnome/adwaita-d.jxl'
[org/gnome/desktop/interface]
enable-hot-corners=false
clock-show-date=true
[org/gnome/desktop/peripherals/keyboard]
repeat=false
I
    trap '"$ROOT/tools/nested.sh" stop' EXIT
    "$ROOT/tools/nested.sh" start 3840x2160@60
    (eval "$("$ROOT/tools/nested.sh" env)"; gdctl set -L --primary --scale 2 -M Meta-0) > /dev/null
    "$ROOT/tools/nested.sh" run "$C2S_BROWSER" chrome://newtab
    until curl -s 127.0.0.1:$PORT/json/version > /dev/null; do sleep .2; done
    node "$HERE/region.mjs" $PORT &
    "$ROOT/tools/nested.sh" run gjs -m "$HERE/magazine.js" "$V/assets/room.jpg"
    "$ROOT/tools/nested.sh" run loupe "$V/assets/menu.jpg"
    sleep 3
    for scene in "${@:-1-circle 2-ask 3-translate 4-screenshot}"; do
        for s in $scene; do
            # close the last scene's results
            curl -s 127.0.0.1:$PORT/json/list | python3 -c 'import json,sys
for t in json.load(sys.stdin):
    if t["type"] == "page" and "newtab" not in t["url"] and "new-tab" not in t["url"]: print(t["id"])' |
                while read -r t; do curl -s "127.0.0.1:$PORT/json/close/$t" > /dev/null; done
            python3 "$HERE/record.py" "$HERE/$s.js" "$V/takes/$s"
            ffprobe -v error -select_streams v -show_entries frame=pts_time -of csv=p=0 "$V/takes/$s.mkv" > "$V/takes/$s.pts"
        done
    done
}

edit() {
    python3 "$HERE/art.py" "$V/art"
    python3 "$HERE/art.py" "$V/art-tall" --tall
    for v in wide tall; do
        nice -n 12 "$PY" "$HERE/cut.py" "$V" "$V/out/$v.mp4" $([[ $v == tall ]] && echo --tall)
        nice "$PY" "$HERE/sound.py" "$V/out/$v.mp4.json" "$V/out/$v.wav"
        ffmpeg -v error -y -i "$V/out/$v.mp4" -i "$V/out/$v.wav" -c:v copy -c:a aac -b:a 256k -shortest -movflags +faststart "$V/out/$v-sound.mp4"
    done
}

"$@"
