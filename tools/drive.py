#!/usr/bin/env python3
"""Run JavaScript inside the nested shell: drive.py 'code' | drive.py -f file.js"""
import json, os, sys
from gi.repository import Gio, GLib

BOX = os.environ.get("C2S_BOX", f"/tmp/c2s-nested-{os.getuid()}")

LIB = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../tests/lib.js")).read()

def ev(code, timeout=120):
    bus = Gio.DBusConnection.new_for_address_sync(
        open(f"{BOX}/bus").read().strip(),
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    r = bus.call_sync("org.c2s.TestDriver", "/org/c2s/TestDriver", "org.c2s.TestDriver", "Eval",
                      GLib.Variant("(s)", (code,)), None, 0, timeout * 1000, None)
    d = json.loads(r.unpack()[0])
    if not d["ok"]:
        raise RuntimeError(d["error"])
    return d.get("value")

if __name__ == "__main__":
    src = LIB + (open(sys.argv[2]).read() if sys.argv[1] == "-f" else sys.argv[1])
    try:
        print(json.dumps(ev(src), ensure_ascii=False, indent=1))
    except RuntimeError as e:
        sys.exit(str(e))
