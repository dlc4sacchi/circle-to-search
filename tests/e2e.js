// Runs inside the nested shell through tools/drive.py; see tests/run.sh.
const LOG = GLib.getenv('C2S_BOX_LOG');
const results = [];
const read = p => { try { return new TextDecoder().decode(GLib.file_get_contents(p)[1]); } catch { return ''; } };
const opened = () => read(LOG).trim().split('\n').filter(Boolean);
const resetLog = () => { for (const f of [LOG, `${LOG}.html`]) try { Gio.File.new_for_path(f).delete(null); } catch {} };
const clip = () => new Promise(r => St.Clipboard.get_default().get_text(St.ClipboardType.CLIPBOARD, (_c, t) => r(t)));
const check = (cond, what) => { if (!cond) throw new Error(what); };
const near = (a, b, tolerance = 3) => ['x', 'y', 'width', 'height'].every(k => Math.abs(a[k] - b[k]) <= tolerance);
const closed = () => until(() => !ext._overlay && Main.modalCount === 0, 3000);
const settings = ext._settings;
const only = GLib.getenv('C2S_ONLY');
const [shard, shards] = (GLib.getenv('C2S_SHARD') ?? '0/1').split('/').map(Number);
let index = 0;
const test = async (name, f) => {
    if (index++ % shards !== shard || (only && !name.includes(only)))
        return;
    settings.set_boolean('instant-search', false);
    resetLog();
    const t = Date.now();
    try {
        await f();
        results.push(`ok    ${name} (${Date.now() - t} ms)`);
    } catch (e) {
        results.push(`FAIL  ${name}: ${e.message} [pointer ${global.get_pointer().slice(0, 2).map(Math.round)}, sent to ${T.pos.map(Math.round)}]`);
        await T.shot(`${LOG}-${name.replace(/\W+/g, '-')}.png`, true);
        T.up();
    }
    ext._overlay?.close(true);
    if (Main.screenshotUI.visible)
        Main.screenshotUI.close(true);
    await sleep(60);
};
// Known text and objects, so these tests don't depend on recognition quality.
const recognise = o => {
    let n = 0;
    const line = (block, x, y, text) => {
        let cx = x;
        const words = text.split(' ').map(t => {
            const w = {text: t, box: {x: cx, y, width: t.length * 8, height: 18}};
            cx += t.length * 8 + 5;
            return w;
        });
        n++;
        return {block, box: {x, y, width: cx - x - 5, height: 18}, words};
    };
    o._objects.push({x: 48, y: 153, width: 714, height: 270}, {x: 788, y: 153, width: 529, height: 270});
    o._addLines([
        line('a', 72, 640, 'Late in the evening the streets are empty'),
        line('a', 72, 663, 'and the lamps shine in the wet stone'),
        line('b', 1367, 640, 'hello@example.org'),
        line('b', 1367, 663, 'https://www.gnome.org/get-involved'),
    ]);
    return n;
};
const start = async () => { const o = await openOverlay(); recognise(o); return o; };
const stroke = async (pts, ms = 250) => { await T.move(...pts[0], 30); T.down(); await T.path(pts, ms); T.up(); await sleep(330); };

await page();
// The test pointer starts at the left edge, where a hidden Dash to Dock holds it.
await until(async () => { await T.move(960, 600, 60); await sleep(40); return Math.abs(global.get_pointer()[0] - 960) < 3; });

const pictureSent = async () => {
    await until(() => opened().length === 1 && /upload/.test(read(`${LOG}.html`)), 5000);
    const loader = GdkPixbuf.PixbufLoader.new();
    loader.write_bytes(new GLib.Bytes(GLib.base64_decode(read(`${LOG}.html`).match(/atob\("([^"]+)/)[1])));
    loader.close();
    return loader.get_pixbuf();
};
const clickLens = async () => {
    const b = ext._button._button;
    const [x, y] = b.get_transformed_position();
    await T.click(x + b.width / 2, y + b.height / 2);
};
const openScreenshotTool = async () => {
    await T.key('Print');
    await until(() => Main.screenshotUI.visible && Main.screenshotUI.opacity === 255);
};

// First, because the extension waits for the browser for ten seconds after each search.
await test('the browser comes to the front after a search, and only then', async () => {
    const here = global.display.focus_window;
    const file = `${GLib.getenv('C2S_TESTS')}/browser.js`;
    const browser = Gio.Subprocess.new(['gjs', '-m', file], Gio.SubprocessFlags.NONE);
    try {
        const w = await until(() => global.get_window_actors().map(a => a.meta_window).find(w => w.title === 'Browser'));
        const app = Shell.WindowTracker.get_default().get_window_app(w);
        check(app.app_info?.get_supported_types()?.includes('x-scheme-handler/https'), `not a browser: ${app.id}`);
        await until(() => w.has_focus());
        here.activate(global.get_current_time());
        await until(() => here.has_focus());

        browser.send_signal(10);
        await until(() => w.demands_attention, 1500);
        await sleep(200);
        check(here.has_focus(), 'came to the front without a search');

        await start();
        await T.click(82, 649);
        await T.key('Return');
        await closed();
        await until(() => opened().length, 3000);
        browser.send_signal(10);
        await until(() => w.has_focus(), 1500).catch(() => { throw new Error('stayed in the background'); });
    } finally {
        browser.force_exit();
        await until(() => !global.get_window_actors().some(a => a.meta_window.title === 'Browser'));
        here.activate(global.get_current_time());
        await sleep(100);
    }
});

await test('screenshot tool: the selected area goes straight to Lens', async () => {
    await openScreenshotTool();
    await T.move(300, 200, 40); T.down(); await T.move(600, 420, 120); T.up(); await sleep(60);
    await clickLens();
    const p = await pictureSent();
    // GNOME's own selection includes the last pixel
    check(p.width === 301 && p.height === 221, `size ${p.width}x${p.height}`);
    await until(() => !Main.screenshotUI.visible, 1000);
    check(!ext._overlay, 'the overlay opened too');
});

await test('screenshot tool: a whole screen and a window', async () => {
    await openScreenshotTool();
    Main.screenshotUI._screenButton.checked = true;
    await clickLens();
    let p = await pictureSent();
    check(p.width === 1600 && p.height === 1000, `screen ${p.width}x${p.height}`);
    resetLog();
    await until(() => !Main.screenshotUI.visible);
    await openScreenshotTool();
    Main.screenshotUI._windowButton.checked = true;
    await sleep(300);
    Main.screenshotUI._windowSelectors.flatMap(s => s.windows())[0].checked = true;
    await clickLens();
    p = await pictureSent();
    const r = (await page()).get_frame_rect();
    check(Math.abs(p.width / p.height - r.width / r.height) < 0.02, `window ${p.width}x${p.height}, not like ${r.width}x${r.height}`);
});

await test('top bar button opens the overlay', async () => {
    const b = Main.panel.statusArea['circle-to-search@saint.local'];
    const [x, y] = b.get_transformed_position();
    await T.click(x + b.width / 2, y + b.height / 2);
    await until(() => ext._overlay);
    await T.key('Escape');
    await closed();
    settings.set_boolean('show-indicator', false);
    check(!Main.panel.statusArea['circle-to-search@saint.local'], 'cannot be hidden');
    settings.set_boolean('show-indicator', true);
    check(Main.panel.statusArea['circle-to-search@saint.local'], 'did not come back');
});

await test('nothing keeps running once the overlay is closed', async () => {
    const o = await openOverlay();
    const pid = o._vision?._process?.get_identifier();
    check(pid && GLib.file_test(`/proc/${pid}`, GLib.FileTest.EXISTS), 'recognition did not start');
    await until(() => [...o._screens.values()].every(s => !s.busy), 15000);
    await T.key('Escape');
    await until(() => !GLib.file_test(`/proc/${pid}`, GLib.FileTest.EXISTS), 1000);
    const dir = Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_runtime_dir(), 'circle-to-search']));
    const left = dir.enumerate_children('standard::name', 0, null);
    for (let f = left.next_file(null); f; f = left.next_file(null))
        check(!f.get_name().startsWith('screen-'), `left ${f.get_name()} behind`);
});

await test('button is off while recording is selected', async () => {
    await T.key('Print');
    await until(() => Main.screenshotUI.visible);
    Main.screenshotUI._castButton.checked = true;
    check(!ext._button._button.reactive, 'still reactive');
    Main.screenshotUI._shotButton.checked = true;
    check(ext._button._button.reactive, 'did not come back');
});

await test('shortcut opens the overlay', async () => {
    await T.key('Super_L', 'Shift_L', 'c');
    await until(() => ext._overlay, 2000);
    await T.key('Escape');
    await closed();
    settings.set_strv('circle-to-search-shortcut', ['<Shift><Alt>c']);
    await sleep(500); // the shell takes a moment to pick up a new shortcut
    await T.key('Shift_L', 'Alt_L', 'c');
    await until(() => ext._overlay, 2000);
    settings.reset('circle-to-search-shortcut');
});

await test('holding the shortcut down types nothing', async () => {
    const keys = ['Super_L', 'Shift_L', 'c'];
    keys.forEach(keyboardDown);
    const o = await until(() => ext._overlay, 2000);
    await sleep(900);
    keys.reverse().forEach(keyboardUp);
    check(o._entry.text === '', o._entry.text);
    for (const k of ['h', 'i']) { keyboardDown(k); keyboardUp(k); }
    await until(() => o._entry.text === 'hi', 1000);
});

await test('the bar stays put from the first frame to the last', async () => {
    const seen = new Set();
    const id = global.stage.connect('after-paint', () => {
        const o = ext._overlay;
        if (o?._panel?.opacity)
            seen.add([o._panel, o._closeButton].map(a => [...a.get_transformed_position(), a.width].map(Math.round)).join(' ') + o._entry.hint_text);
    });
    try {
        ext.start();
        const o = await until(() => ext._overlay);
        await until(() => o._screens.size && [...o._screens.values()].every(s => !s.busy), 15000);
        o._spinner.play();
        await until(() => o._spinner.opacity > 0, 4000);
        o._spinner.stop();
        await sleep(400);
        await T.key('Escape');
        await closed();
    } finally {
        global.stage.disconnect(id);
    }
    check(seen.size === 1, `it was in ${seen.size} places: ${[...seen].join(' | ')}`);
});

await test('a rough circle snaps to the photo', async () => {
    const o = await start();
    await stroke(loop(405, 288, 380, 155));
    check(near(o._selection.region, {x: 48, y: 153, width: 714, height: 270}), JSON.stringify(o._selection));
});

await test('a circle around nothing keeps its own bounds', async () => {
    const o = await start();
    await stroke(loop(1000, 950, 120, 60));
    const r = o._selection.region;
    check(Math.abs(r.x + r.width / 2 - 1000) < 12 && r.width > 200 && r.width < 260, JSON.stringify(r));
});

await test('a tap picks the object under it', async () => {
    const o = await start();
    await T.click(1050, 300);
    await sleep(100);
    check(near(o._selection.region, {x: 788, y: 153, width: 529, height: 270}), JSON.stringify(o._selection));
});

await test('instant search sends a colour image and closes', async () => {
    const o = await start();
    settings.set_boolean('instant-search', true);
    await stroke(loop(405, 288, 380, 155));
    check(o._timer, 'no countdown');
    await closed();
    await until(() => opened().length === 1 && read(`${LOG}.html`));
    const html = read(`${LOG}.html`);
    check(/lens\.google\.com\/v3\/upload/.test(html) && !/[?;]q=/.test(html), 'wrong target');
    const loader = GdkPixbuf.PixbufLoader.new();
    loader.write_bytes(new GLib.Bytes(GLib.base64_decode(html.match(/atob\("([^"]+)/)[1])));
    loader.close();
    const p = loader.get_pixbuf();
    check(p.width === 714 && p.height === 270, `size ${p.width}x${p.height}`);
    const px = p.get_pixels();
    let colour = 0;
    for (let i = 0; i < px.length - 2; i += p.n_channels * 97)
        colour += Math.abs(px[i] - px[i + 2]) > 12;
    check(colour > 100, 'the image has lost its colours');
});

await test('moving to the bar stops the countdown', async () => {
    const o = await start();
    settings.set_boolean('instant-search', true);
    await stroke(loop(405, 288, 380, 155));
    await T.move(o._bar.x + 30, o._bar.y + 20, 60);
    await until(() => !o._timer, 500);
    await sleep(1300);
    check(ext._overlay && !opened().length, 'searched anyway');
});

await test('a question goes along with the image', async () => {
    const o = await start();
    await stroke(loop(405, 288, 380, 155));
    await T.type('who built this?');
    await until(() => o._entry.text === 'who built this?', 1500);
    await T.key('Return');
    await closed();
    await until(() => /[?;]q=who%20built%20this%3F/.test(read(`${LOG}.html`)), 3000);
});

await test('a question alone is about the whole screen', async () => {
    await start();
    await T.type('explain');
    await T.key('Return');
    await closed();
    await until(() => /[?;]q=explain/.test(read(`${LOG}.html`)), 3000);
});

await test('dragging over text selects it, Ctrl+C copies it', async () => {
    const o = await start();
    await T.move(150, 650, 30); T.down(); await T.move(140, 672, 150); T.up(); await sleep(60);
    check(o._selectedText() === 'the evening the streets are empty and the lamps', JSON.stringify(o._selectedText()));
    await until(() => o._bar.visible, 1500);
    await T.key('Control_L', 'c');
    await closed();
    check(await clip() === 'the evening the streets are empty and the lamps', await clip());
});

await test('a drag over text counts even before the text was found', async () => {
    let o = await openOverlay();
    o._text = new o._text.constructor();
    await T.move(80, 649, 30); T.down(); await T.move(120, 649, 80);
    check(o._drag.mode === 'draw', 'should be drawing');
    recognise(o);
    check(o._drag.mode === 'text' && o._selection.a, 'did not become a text selection');
    await T.move(200, 652, 120); T.up();
    check(o._selectedText() === 'Late in the evening', o._selectedText());
    o.close(true);
    await sleep(60);
    o = await openOverlay();
    o._text = new o._text.constructor();
    await T.move(80, 649, 30); T.down(); await T.move(200, 652, 120); T.up();
    await sleep(30);
    check(o._selection.region, 'should be an area');
    recognise(o);
    check(o._selectedText() === 'Late in the evening' && o._bar.visible, o._selectedText());
    await sleep(300);
    check(!o._frame.visible && !o._stroke.visible, 'the area is still there');
});

await test('a circle snaps even before the objects were found', async () => {
    const o = await openOverlay();
    o._objects.length = 0;
    await stroke(loop(405, 288, 380, 155));
    check(!near(o._selection.region, {x: 48, y: 153, width: 714, height: 270}, 1), 'snapped too early');
    recognise(o);
    o._snapLate();
    check(near(o._selection.region, {x: 48, y: 153, width: 714, height: 270}), JSON.stringify(o._selection.region));
});

await test('double click takes the sentence, triple the paragraph', async () => {
    const o = await start();
    const words = o._text.lines.find(l => l.block === 'a').words;
    words[3].text = 'evening.';
    words[4].text = 'The';
    await T.click(200, 649, 2);
    check(o._selectedText() === 'Late in the evening.', o._selectedText());
    await sleep(450);
    await T.click(200, 649, 3);
    check(o._selectedText() === 'Late in the evening. The streets are empty and the lamps shine in the wet stone', o._selectedText());
});

await test('selection handles can be dragged', async () => {
    const o = await start();
    await T.click(82, 649);
    check(o._selectedText() === 'Late', o._selectedText());
    const end = o._highlight._ends[1];
    await T.move(end.x + 9, end.y + 9, 40); T.down(); await T.move(200, 652, 120); T.up();
    await until(() => !o._drag, 1000);
    check(o._selectedText() === 'Late in the evening', o._selectedText());
});

await test('a loop that starts on text becomes a circle', async () => {
    const o = await start();
    const pts = loop(230, 700, 130, 62, 70);
    pts.unshift([180, 650]);
    await stroke(pts, 350);
    check(o._selection?.region, JSON.stringify(o._selection));
});

await test('Ctrl draws over text', async () => {
    const o = await start();
    keyboardDown('Control_L');
    await T.move(150, 645, 30); T.down(); await T.move(380, 680, 120); T.up();
    keyboardUp('Control_L');
    await sleep(100);
    check(o._selection?.region, JSON.stringify(o._selection));
});

await test('Open Link and Write Email appear when they apply', async () => {
    const o = await start();
    const labels = () => o._bar.get_children().map(b => b.label || b.accessible_name);
    await T.click(1400, 649);
    check(labels().includes('Write Email'), labels().join());
    await sleep(420);
    await T.click(1400, 672);
    check(labels().includes('Open Link'), labels().join());
    const b = o._bar.get_children()[1];
    const [x, y] = b.get_transformed_position();
    await T.click(x + 20, y + 15);
    await closed();
    await until(() => opened()[0] === 'https://www.gnome.org/get-involved', 3000);
});

await test('text search and Select All', async () => {
    const o = await start();
    await T.key('Control_L', 'a');
    check(o._selectedText().startsWith('Late in') && o._selectedText().endsWith('get-involved'), o._selectedText());
    await T.click(82, 649);
    await T.key('Return');
    await closed();
    await until(() => opened()[0] === 'https://www.google.com/search?q=Late', 3000);
});

await test('Esc during a drag only cancels the drag', async () => {
    const o = await start();
    await T.move(1000, 900, 30); T.down(); await T.move(1200, 1000, 100);
    await T.key('Escape');
    check(ext._overlay === o && !o._drag && !o._selection, 'closed or still dragging');
    T.up();
    await sleep(60);
    check(!o._selection, 'the release made a selection');
    await T.key('Escape');
    await closed();
});

await test('the area can be resized, moved and nudged', async () => {
    const o = await start();
    await stroke(loop(1000, 950, 120, 60));
    const a = {...o._selection.region};
    await T.move(a.x + a.width, a.y + a.height, 40); T.down(); await T.move(a.x + a.width + 50, a.y + a.height + 30, 80); T.up(); await sleep(50);
    check(near(o._selection.region, {...a, width: a.width + 50, height: a.height + 30}), 'resize');
    await T.move(1000, 950, 40); T.down(); await T.move(900, 900, 80); T.up(); await sleep(50);
    check(near(o._selection.region, {x: a.x - 100, y: a.y - 50, width: a.width + 50, height: a.height + 30}), 'move');
    const before = o._selection.region.width;
    await T.key('Right');
    check(o._selection.region.width === before + 5, 'nudge');
});

await test('touch can circle too', async () => {
    const o = await start();
    const now = () => GLib.get_monotonic_time();
    const pts = loop(1050, 285, 250, 130);
    T.touch.notify_touch_down(now(), 0, ...pts[0]);
    for (const p of pts) {
        T.touch.notify_touch_motion(now(), 0, ...p);
        await sleep(6);
    }
    T.touch.notify_touch_up(now(), 0);
    await sleep(300);
    check(o._selection?.region && near(o._selection.region, {x: 788, y: 153, width: 529, height: 270}), JSON.stringify(o._selection));
});

await test('copying an image puts a PNG on the clipboard', async () => {
    const o = await start();
    await T.click(1050, 300);
    await sleep(80);
    await T.key('Control_L', 'c');
    await closed();
    await until(() => St.Clipboard.get_default().get_mimetypes(St.ClipboardType.CLIPBOARD).includes('image/png'), 2000);
});

await test('turning the extension off and on leaves nothing behind', async () => {
    const panel = async () => { Main.screenshotUI.open(); await sleep(350); const w = Main.screenshotUI._panel.width; Main.screenshotUI.close(true); await sleep(100); return w; };
    const count = () => [Main.screenshotUI._bottomRowContainer.get_n_children(), Main.screenshotUI.get_n_children(), Main.layoutManager.screenshotUIGroup.get_n_children(), Main.modalCount].join();
    const id = 'circle-to-search@saint.local';
    const before = count(), width = await panel();
    check(width < 700, `the panel is ${width} wide`);
    for (let i = 0; i < 3; i++) {
        ext.start();
        await until(() => ext._overlay);
        T.move(500 + i, 500);
        T.down();
        Main.extensionManager.disableExtension(id);
        T.up();
        await until(() => Main.extensionManager.lookup(id).state === 2, 6000);
        check(Main.modalCount === 0 && Main.screenshotUI._bottomRowContainer.get_n_children() === 3, `after disable: ${count()}`);
        check(await panel() === width, `the panel changed width after turning it off: ${Main.screenshotUI._panel.width}`);
        Main.extensionManager.enableExtension(id);
        await until(() => Main.extensionManager.lookup(id).state === 1, 6000);
    }
    check(count() === before, `${before} became ${count()}`);
    check(await panel() === width, `the panel changed width after turning it on: ${Main.screenshotUI._panel.width}`);
});

return results;
