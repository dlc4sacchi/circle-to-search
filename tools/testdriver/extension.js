// Test-only. Exposes an Eval method on the *nested* session bus so the test
// suite can inject pointer/keyboard events and take screenshots.
import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const IFACE = `<node><interface name="org.c2s.TestDriver">
<method name="Eval"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
</interface></node>`;

Gio._promisify(Shell.Screenshot.prototype, 'screenshot');
const AsyncFunction = (async () => {}).constructor;

const sleep = ms => new Promise(r => GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, ms, r));

export default class {
    enable() {
        if (GLib.getenv('C2S_NESTED') !== '1')
            throw new Error('Refusing to run outside the nested test session');

        const seat = global.stage.context.get_backend().get_default_seat();
        const pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        const keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        const touch = seat.create_virtual_device(Clutter.InputDeviceType.TOUCHSCREEN_DEVICE);
        const now = () => GLib.get_monotonic_time();
        const T = {
            sleep, pointer, keyboard, touch,
            pos: [0, 0],
            async move(x, y, ms = 0) {
                const [sx, sy] = T.pos;
                const steps = Math.max(1, Math.round(ms / 8));
                for (let i = 1; i <= steps; i++) {
                    const t = i / steps, e = t * t * (3 - 2 * t);
                    pointer.notify_absolute_motion(now(), sx + (x - sx) * e, sy + (y - sy) * e);
                    if (ms)
                        await sleep(8);
                }
                T.pos = [x, y];
            },
            down(b = Clutter.BUTTON_PRIMARY) {
                pointer.notify_button(now(), b, Clutter.ButtonState.PRESSED);
            },
            up(b = Clutter.BUTTON_PRIMARY) {
                pointer.notify_button(now(), b, Clutter.ButtonState.RELEASED);
            },
            async click(x, y, n = 1) {
                await T.move(x, y, 60);
                for (let i = 0; i < n; i++) {
                    T.down(); await sleep(20); T.up(); await sleep(40);
                }
            },
            // Follow a list of points at constant-ish speed.
            async path(pts, ms) {
                for (const [x, y] of pts) {
                    pointer.notify_absolute_motion(now(), x, y);
                    T.pos = [x, y];
                    await sleep(ms / pts.length);
                }
            },
            async key(...syms) {
                const vals = syms.map(s => Clutter[`KEY_${s}`]);
                for (const v of vals)
                    keyboard.notify_keyval(now(), v, Clutter.KeyState.PRESSED);
                await sleep(20);
                for (const v of vals.reverse())
                    keyboard.notify_keyval(now(), v, Clutter.KeyState.RELEASED);
                await sleep(30);
            },
            async type(text) {
                for (const c of text) {
                    const v = Clutter.unicode_to_keysym(c.codePointAt(0));
                    keyboard.notify_keyval(now(), v, Clutter.KeyState.PRESSED);
                    keyboard.notify_keyval(now(), v, Clutter.KeyState.RELEASED);
                    await sleep(35);
                }
            },
            async shot(path, cursor = false) {
                const stream = Gio.File.new_for_path(path).replace(null, false, 0, null);
                await new Shell.Screenshot().screenshot(cursor, stream);
                stream.close(null);
                return path;
            },
        };
        const scope = {T, Main, Clutter, Cogl, GLib, Gio, Meta, Shell, St, sleep};

        this._impl = Gio.DBusExportedObject.wrapJSObject(IFACE, {
            async EvalAsync([code], invocation) {
                let out;
                try {
                    const r = await new AsyncFunction(...Object.keys(scope), code)(...Object.values(scope));
                    out = JSON.stringify({ok: true, value: r}) ?? '{"ok":true}';
                } catch (e) {
                    out = JSON.stringify({ok: false, error: `${e}\n${e.stack}`});
                }
                invocation.return_value(new GLib.Variant('(s)', [out]));
            },
        });
        this._impl.export(Gio.DBus.session, '/org/c2s/TestDriver');
        this._name = Gio.DBus.session.own_name('org.c2s.TestDriver', 0, null, null);
    }

    disable() {
        this._impl?.unexport();
        Gio.DBus.session.unown_name(this._name);
    }
}
