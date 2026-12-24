#!/usr/bin/env bash
# Runs the extension in an isolated, headless GNOME Shell. Nothing here touches
# your real session: separate bus, runtime dir, dconf, extensions and caches.
#   C2S_WINDOW=--devkit tools/nested.sh start   opens it in a window to try by hand
#   tools/nested.sh start [WxH[@SCALE] ...]   tools/nested.sh stop|log|env|run
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
UUID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["uuid"])' "$ROOT/metadata.json")
BOX=${C2S_BOX:-/tmp/c2s-nested-$UID}
export XDG_RUNTIME_DIR=$BOX/run XDG_CONFIG_HOME=$BOX/config XDG_DATA_HOME=$BOX/data \
       XDG_CACHE_HOME=$BOX/cache XDG_STATE_HOME=$BOX/state C2S_NESTED=1 \
       GSETTINGS_BACKEND=keyfile WAYLAND_DISPLAY=wayland-c2s
unset DISPLAY

UNIT=$(basename "$BOX")
LIMITS=(-p CPUWeight=20 -p Slice=background.slice)

# Everything runs in one capped, low priority unit, so testing can't disturb the
# desktop it runs on, and stopping the unit leaves no stray processes behind.
user() { XDG_RUNTIME_DIR=/run/user/$UID DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$UID/bus "$@"; }
stop() { user systemctl --user stop "$UNIT.scope" "$UNIT-app-*.scope" 2>/dev/null || true; }

case ${1:-start} in
stop) stop ;;
log) cat "$BOX/shell.log" ;;
env) echo "export XDG_RUNTIME_DIR=$XDG_RUNTIME_DIR XDG_CONFIG_HOME=$XDG_CONFIG_HOME XDG_DATA_HOME=$XDG_DATA_HOME XDG_CACHE_HOME=$XDG_CACHE_HOME GSETTINGS_BACKEND=keyfile WAYLAND_DISPLAY=$WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS='$(cat "$BOX/bus")'; unset DISPLAY" ;;
run)
    # tools/nested.sh run COMMAND…: start an app inside the nested session.
    shift
    user systemd-run --user --scope -q --collect --unit="$UNIT-app-$$" "${LIMITS[@]}" -p CPUQuota=250% -p MemoryMax=2G \
        env XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" DBUS_SESSION_BUS_ADDRESS="$(cat "$BOX/bus")" nice -n 15 "$@" \
        >> "$BOX/apps.log" 2>&1 < /dev/null & ;;
start)
    shift || true
    stop
    mkdir -p "$BOX" "$XDG_RUNTIME_DIR" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME/gnome-shell/extensions" "$XDG_CACHE_HOME"
    chmod 700 "$XDG_RUNTIME_DIR"
    rm -f "$XDG_RUNTIME_DIR"/wayland-c2s* "$BOX/bus"
    for s in pipewire-0 pipewire-0-manager; do [[ -S /run/user/$UID/$s ]] && ln -sfn "/run/user/$UID/$s" "$XDG_RUNTIME_DIR/$s"; done
    # C2S_SRC: test a built copy instead of the source. C2S_WITH: other installed
    # extensions to run next to it, C2S_SETTINGS: a keyfile with settings for them.
    ln -sfn "${C2S_SRC:-$ROOT}" "$XDG_DATA_HOME/gnome-shell/extensions/$UUID"
    others=
    for e in ${C2S_WITH:-}; do
        others+="'$e',"
        [[ -d $HOME/.local/share/gnome-shell/extensions/$e ]] && ln -sfn "$HOME/.local/share/gnome-shell/extensions/$e" "$XDG_DATA_HOME/gnome-shell/extensions/$e"
    done
    [[ -n ${C2S_SETTINGS:-} ]] && install -D "$C2S_SETTINGS" "$XDG_CONFIG_HOME/glib-2.0/settings/keyfile"
    ln -sfn "$ROOT/tools/testdriver" "$XDG_DATA_HOME/gnome-shell/extensions/c2s-testdriver@local"
    [[ -d $HOME/.local/share/circle-to-search ]] && ln -sfn "$HOME/.local/share/circle-to-search" "$XDG_DATA_HOME/circle-to-search"
    [[ -d $ROOT/schemas ]] && glib-compile-schemas "$ROOT/schemas"
    # C2S_BROWSER: command line that stands in for the default browser.
    mkdir -p "$XDG_DATA_HOME/applications"
    printf '[Desktop Entry]\nType=Application\nName=Test Browser\nExec=%s %%U\nMimeType=x-scheme-handler/http;x-scheme-handler/https;text/html;\n' \
        "${C2S_BROWSER:-/bin/true}" > "$XDG_DATA_HOME/applications/c2s-browser.desktop"
    printf '[Default Applications]\nx-scheme-handler/http=c2s-browser.desktop\nx-scheme-handler/https=c2s-browser.desktop\ntext/html=c2s-browser.desktop\n' \
        > "$XDG_CONFIG_HOME/mimeapps.list"
    mons=(); for m in "${@:-1920x1200}"; do mons+=(--virtual-monitor "$m"); done
    cat > "$BOX/inner.sh" <<I
echo "\$DBUS_SESSION_BUS_ADDRESS" > "$BOX/bus"
gsettings set org.gnome.shell welcome-dialog-last-shown-version 99
gsettings set org.gnome.shell enabled-extensions "[$others'$UUID','c2s-testdriver@local']"
gsettings set org.gnome.desktop.interface color-scheme "${C2S_SCHEME:-prefer-dark}"
gsettings set org.gnome.desktop.interface accent-color "${C2S_ACCENT:-blue}"
gsettings set org.gnome.desktop.session idle-delay 0
gsettings set org.gnome.desktop.screensaver lock-enabled false
gsettings set org.gnome.mutter experimental-features "['scale-monitor-framebuffer']"
${C2S_WINDOW:+export WAYLAND_DISPLAY=/run/user/$UID/wayland-0}
exec gnome-shell ${C2S_WINDOW:---headless} --no-x11 --wayland-display=wayland-c2s ${mons[*]} ${C2S_SHELL_ARGS:-}
I
    user systemd-run --user --scope -q --collect --unit="$UNIT" "${LIMITS[@]}" -p CPUQuota=${C2S_CPU:-350%} -p MemoryMax=3G \
        env -u DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" nice -n ${C2S_NICE:-15} \
        dbus-run-session -- bash "$BOX/inner.sh" > "$BOX/shell.log" 2>&1 < /dev/null &
    shell=$!
    for _ in $(seq 100); do
        kill -0 "$shell" 2>/dev/null || break
        if [[ -f $BOX/bus ]] && DBUS_SESSION_BUS_ADDRESS=$(cat "$BOX/bus") gdbus call --session --dest org.c2s.TestDriver --object-path /org/c2s/TestDriver --method org.c2s.TestDriver.Eval 'return 1' >/dev/null 2>&1; then echo "nested shell ready"; exit 0; fi
        sleep .2
    done
    echo "nested shell did not come up"; tail -40 "$BOX/shell.log"; exit 1 ;;
esac
