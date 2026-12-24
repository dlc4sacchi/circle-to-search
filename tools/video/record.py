#!/usr/bin/env python3
"""Record a scene in the nested shell: record.py SCENE.js OUT  ->  OUT.mkv and OUT.json

The pointer is left out of the video; its path, clicks and keys are in the JSON, on the
same clock as the video (a magenta flash at the start ties the two together)."""
import json, os, subprocess, sys, threading, time
from gi.repository import Gio, GLib

HERE = os.path.dirname(os.path.abspath(__file__))
BOX = os.environ["C2S_BOX"]
scene, out = sys.argv[1:3]
address = open(f"{BOX}/bus").read().strip()
FLAGS = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
bus = Gio.DBusConnection.new_for_address_sync(address, FLAGS, None, None)
CAST = "org.gnome.Mutter.ScreenCast"


def call(path, iface, method, args=None, dest=CAST, timeout=5000):
    return bus.call_sync(dest, path, iface, method, args, None, 0, timeout, None).unpack()


node = []
loop = GLib.MainLoop()
session, = call("/org/gnome/Mutter/ScreenCast", CAST, "CreateSession", GLib.Variant("(a{sv})", ({},)))
stream, = call(session, CAST + ".Session", "RecordMonitor",
               GLib.Variant("(sa{sv})", ("Meta-0", {"cursor-mode": GLib.Variant("u", 0), "is-recording": GLib.Variant("b", True)})))
bus.signal_subscribe(CAST, CAST + ".Stream", "PipeWireStreamAdded", stream, None, 0,
                     lambda *a: (node.append(a[5].unpack()[0]), loop.quit()))
call(session, CAST + ".Session", "Start")
GLib.timeout_add_seconds(5, loop.quit)
loop.run()
print("node", node, flush=True)
# Frames stay on the graphics chip all the way. It encodes about 32 4K frames a second, and
# asking for more makes holes; the shell runs in slow motion, so 30 is still 120 in the film.
gst = subprocess.Popen(["nice", "-n", "5", "gst-launch-1.0", "-e", "-q", "pipewiresrc", f"path={node[0]}",
                        "!", "video/x-raw(memory:DMABuf),max-framerate=30/1", "!", "vapostproc", "!", "video/x-raw(memory:VAMemory),format=NV12,colorimetry=bt709",
                        "!", "queue", "max-size-buffers=8", "max-size-bytes=0", "max-size-time=0",
                        "!", "vah265enc", "rate-control=cqp", "qpi=15", "qpp=16", "key-int-max=30", "target-usage=7", "b-frames=0", "ref-frames=1",
                        "!", "h265parse", "!", "matroskamux", "!", "filesink", f"location={out}.mkv"])
time.sleep(1.2)
code = "".join(open(p).read() + "\n" for p in (f"{HERE}/../../tests/lib.js", f"{HERE}/lib.js", scene)) + "\nreturn REC;"
try:
    r = json.loads(call("/org/c2s/TestDriver", "org.c2s.TestDriver", "Eval", GLib.Variant("(s)", (code,)), "org.c2s.TestDriver", 120000)[0])
finally:
    time.sleep(.3)
    gst.send_signal(2)
    gst.wait(20)
    try:
        call(session, CAST + ".Session", "Stop")
    except GLib.Error:
        pass
if not r["ok"]:
    sys.exit(r["error"])
json.dump(r["value"], open(out + ".json", "w"))
print({k: (len(v) if isinstance(v, list) else v) for k, v in r["value"].items()})
for e in r["value"]["events"]:
    print(" ", *e)
