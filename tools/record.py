#!/usr/bin/env python3
"""Record the nested shell while running a script: record.py OUT.webm script.js"""
import os, sys
from gi.repository import Gio, GLib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drive import BOX, ev, LIB

bus = Gio.DBusConnection.new_for_address_sync(
    open(f"{BOX}/bus").read().strip(),
    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
def call(method, args=None):
    return bus.call_sync("org.gnome.Shell.Screencast", "/org/gnome/Shell/Screencast",
                         "org.gnome.Shell.Screencast", method, args, None, 0, 15000, None).unpack()
ok, path = call("Screencast", GLib.Variant("(sa{sv})", (os.path.abspath(sys.argv[1]), {
    "draw-cursor": GLib.Variant("b", True), "framerate": GLib.Variant("i", 30)})))
print(ok, path)
try:
    print(ev(LIB + open(sys.argv[2]).read()))
finally:
    print(call("StopScreencast"))
