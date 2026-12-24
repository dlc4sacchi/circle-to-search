#!/usr/bin/env bash
# Unit tests, then tests in isolated headless GNOME Shells. One shell runs at a
# time, on a core or two and at low priority, so the computer stays usable.
#   tests/run.sh                 everything
#   C2S_ONLY=text tests/run.sh   only end-to-end tests whose name contains "text"
set -uo pipefail
cd "$(dirname "$0")/.."
gjs -m tests/unit.js || exit 1
glib-compile-schemas --strict schemas
export C2S_CPU=${C2S_CPU:-200%}
results() { python3 -c 'import json,sys; print("\n".join(json.load(sys.stdin)))' || echo "FAIL  $1 stopped early"; }

e2e() {
    export C2S_BOX=/tmp/c2s-test-$UID
    export C2S_BOX_LOG=$C2S_BOX/opened C2S_BROWSER=$PWD/tests/fake-browser.sh C2S_TESTS=$PWD/tests
    trap 'tools/nested.sh stop' EXIT
    tools/nested.sh start 1920x1200 > /dev/null || { echo "FAIL  the shell did not start"; return; }
    tools/nested.sh run gjs -m tests/page.js
    tools/drive.py -f tests/e2e.js | results e2e
    if [[ -z ${C2S_ONLY:-} && -x $HOME/.local/share/circle-to-search/venv/bin/python ]]; then
        pkill -f 'gjs -m tests/page.js$'
        tools/nested.sh run gjs -m tests/page.js text
        tools/drive.py -f tests/reading.js | results reading
    fi
    tools/nested.sh log | grep -A8 'JS ERROR' | sed 's/^/FAIL  shell log: /' | head -30
}
scaling() {
    export C2S_BOX=/tmp/c2s-test-$UID-scaling
    trap 'tools/nested.sh stop' EXIT
    tools/nested.sh start 1920x1200 2560x1440 > /dev/null || { echo "FAIL  the scaling shell did not start"; return; }
    (eval "$(tools/nested.sh env)"
     gdctl set -L --primary --scale 1.5 -M Meta-0 -L --scale 1.0 -M Meta-1 --right-of Meta-0) > /dev/null
    tools/drive.py -f tests/scaling.js | results scaling
}
out=$( (e2e) 2>&1; [[ -n ${C2S_ONLY:-} ]] || (scaling) 2>&1)
echo "$out"
echo "$(grep -c '^ok' <<< "$out") passed, $(grep -c '^FAIL' <<< "$out") failed"
! grep -q '^FAIL' <<< "$out"
