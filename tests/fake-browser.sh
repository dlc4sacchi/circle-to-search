#!/usr/bin/env bash
# Stands in for the default browser in tests: records what it was asked to open.
# Local files arrive as a path or a file:// URI, depending on the launcher.
for uri in "$@"; do
    path=${uri#file://}
    [[ $path == /* ]] && cp "$path" "$C2S_BOX_LOG.html"
    echo "$uri" >> "$C2S_BOX_LOG"
done
