// Moves like a person and writes down what it does. Times are in ms on the monotonic clock.
const REC = {pointer: [], events: [], flash: 0};
// Recording 4K drops frames when things move fast, so the shell runs slower
// than normal and the edit speeds it up again. Everything the shell times goes
// through these two; what other apps do (loading a page) is recorded at 1.
let slow = 1;
const addOnce = GLib._addOnce ??= GLib.timeout_add_once.bind(GLib);
GLib.timeout_add_once = (priority, ms, f) => addOnce(priority, ms * slow, f);
const speed = k => {
    slow = k;
    St.Settings.get().slow_down_factor = k;
    note('slow', k);
};
const clock = () => GLib.get_monotonic_time() / 1000;
const note = (kind, ...rest) => REC.events.push([Math.round(clock() * 10) / 10, kind, ...rest]);
const put = (x, y) => {
    T.pointer.notify_absolute_motion(GLib.get_monotonic_time(), x, y);
    T.pos = [x, y];
    REC.pointer.push([Math.round(clock() * 10) / 10, Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
};
/** Run f(0…1) for `ms`, as often as the display refreshes, on time even when a tick is late. */
const during = async (ms, f) => {
    const t0 = clock();
    for (let t = 0; t < 1;) {
        await sleep(6 / slow);
        t = Math.min(1, (clock() - t0) / ms / slow);
        f(t);
    }
};
const smooth = t => t * t * t * (10 + t * (6 * t - 15));
/** Reach a point the way a hand does: in a slight arc, slowing down at the end. */
const go = async (x, y, ms = 600, bow = 0.06) => {
    const [sx, sy] = T.pos;
    await during(ms, t => {
        const e = smooth(Math.pow(t, 0.82)), b = Math.sin(Math.PI * e) * bow;
        put(sx + (x - sx) * e - (y - sy) * b, sy + (y - sy) * e + (x - sx) * b);
    });
};
const press = () => { note('down'); T.down(); };
const release = () => { note('up'); T.up(); };
const tap = async () => { press(); await sleep(70); release(); };
/** Draw round something by hand: not quite an ellipse, and past where it started. */
const circle = async (cx, cy, rx, ry, ms = 900, turns = 1.1, from = -2.2) => {
    const at = t => {
        const a = from + 2 * Math.PI * turns * t;
        const r = 1 + 0.035 * Math.sin(2 * a + 0.6) + 0.02 * Math.sin(3 * a) - 0.05 * t;
        return [cx + rx * r * Math.cos(a), cy + ry * r * Math.sin(a)];
    };
    await go(...at(0), 420);
    await sleep(60);
    press();
    await during(ms, t => put(...at(0.35 * t + 0.65 * smooth(t))));
    release();
};
const keys = async (label, ...syms) => {
    note('keys', label);
    for (const s of syms) {
        T.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter[`KEY_${s}`], Clutter.KeyState.PRESSED);
        await sleep(25);
    }
    await sleep(60);
    for (const s of syms.reverse())
        T.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter[`KEY_${s}`], Clutter.KeyState.RELEASED);
};
const type = async text => {
    note('type', text);
    let i = 0;
    for (const c of text) {
        const v = Clutter.unicode_to_keysym(c.codePointAt(0));
        T.keyboard.notify_keyval(GLib.get_monotonic_time(), v, Clutter.KeyState.PRESSED);
        T.keyboard.notify_keyval(GLib.get_monotonic_time(), v, Clutter.KeyState.RELEASED);
        note('letter');
        await sleep(48 + 26 * Math.sin(++i * 1.7) + (c === ' ' ? 30 : 0));
    }
};
const win = title => global.get_window_actors().map(a => a.meta_window).find(w => w.title?.includes(title));
/** Wait for the shell to settle, put `title` in front and flash the clock mark. */
const scene = async (title, x, y) => {
    await until(() => !Main.layoutManager._startingUp);
    for (let calm = 0; calm < 8; calm++) {
        if (Main.overview.visible) {
            Main.overview.hide();
            calm = 0;
        }
        await sleep(100);
    }
    await until(() => win(title));
    // Not part of what is shown: the browser waits behind the window, and the
    // dot in the top bar that says the screen is being recorded.
    Main.panel.statusArea.quickSettings._remoteAccess?.hide();
    for (const w of global.get_window_actors().map(a => a.meta_window)) {
        if (w === win(title))
            w.move_resize_frame(true, 300, 96, 1320, 920);
        else if (w === win('Chrome'))
            w.move_resize_frame(true, 304, 100, 1312, 912); // no corners showing
        else
            w.minimize();
    }
    Main.screenshotUI._areaSelector.resetArea();
    await sleep(500);
    win(title).activate(global.get_current_time());
    put(x, y);
    await sleep(900);
    const flash = new St.Widget({style: 'background: #ff00ff', width: global.stage.width, height: global.stage.height});
    const id = global.stage.connect('after-paint', () => (REC.flash ||= clock()));
    Main.uiGroup.add_child(flash);
    await sleep(120);
    global.stage.disconnect(id);
    flash.destroy();
    await sleep(700);
    speed(4);
    note('start');
};
const overlay = async () => {
    const o = await until(() => ext._overlay, 4000);
    note('overlay');
    const canvas = o._canvas, set = canvas.set_cursor_type;
    canvas.set_cursor_type = function (type) {
        if (type !== this._noted)
            note('cursor', this._noted = type);
        return set.call(this, type);
    };
    note('cursor', Clutter.CursorType.CROSSHAIR);
    o.connect('closed', () => { note('cursor', 0); speed(1); });
    return o;
};
const browser = async () => {
    await until(() => /Chrome/.test(global.display.focus_window?.title ?? ''), 15000);
    note('browser');
    await until(() => slow === 1);
    return global.display.focus_window;
};
/** Scroll like two fingers on a touchpad. */
const scroll = async (distance, ms) => {
    let done = 0;
    await during(ms, t => {
        const now = distance * smooth(Math.pow(t, 0.7));
        T.pointer.notify_scroll_continuous(GLib.get_monotonic_time(), 0, now - done,
            Clutter.ScrollSource.FINGER, Clutter.ScrollFinishFlags.NONE);
        done = now;
    });
};
