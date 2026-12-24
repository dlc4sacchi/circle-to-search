// Shared by the scripts that tools/drive.py runs inside the nested shell.
const until = async (f, ms = 10000) => {
    const start = Date.now();
    while (Date.now() - start < ms) {
        try {
            const r = await f();
            if (r)
                return r;
        } catch {}
        await sleep(40);
    }
    throw new Error(`timeout: ${f}`);
};
const ext = Main.extensionManager.lookup('circle-to-search@saint.local').stateObj;
const loop = (cx, cy, rx, ry, n = 60) => Array.from({length: n}, (_, i) => {
    const a = -2 + 6.5 * i / (n - 1);
    return [cx + rx * (1 + .03 * Math.sin(3 * a)) * Math.cos(a), cy + ry * (1 + .04 * Math.cos(2 * a)) * Math.sin(a)];
});
const page = async () => {
    // The shell opens the overview by itself while it starts.
    await until(() => !Main.layoutManager._startingUp);
    Main.overview.hide();
    const w = await until(() => global.get_window_actors().map(a => a.meta_window).find(w => w.title === 'Field Notes'));
    await until(() => !Main.overview.visible);
    if (!w.is_maximized()) {
        w.maximize();
        await sleep(700);
    }
    w.activate(global.get_current_time());
    return w;
};
const openOverlay = async () => {
    ext.start();
    const o = await until(() => ext._overlay);
    await sleep(550);
    return o;
};
const GdkPixbuf = (await import('gi://GdkPixbuf')).default;
const keyboardDown = k => T.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter[`KEY_${k}`], Clutter.KeyState.PRESSED);
const keyboardUp = k => T.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter[`KEY_${k}`], Clutter.KeyState.RELEASED);
