// Hands a selection over to the default browser.

import GdkPixbuf from 'gi://GdkPixbuf';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

const MAX_IMAGE_SIDE = 1600;
const CLEANUP_SECONDS = 90;
const RAISE_SECONDS = 10;
const STRIP_PIXELS = 400_000;

const language = () => (GLib.get_language_names()[0] ?? 'en').split(/[_.@]/)[0].replace(/^C$|^POSIX$/, 'en');

function runtimeDir() {
    const dir = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'circle-to-search']);
    GLib.mkdir_with_parents(dir, 0o700);
    return dir;
}

/** Do something that opens the browser, and say so if it doesn't work. */
export async function attempt(action) {
    try {
        await action();
    } catch (e) {
        logError(e, 'Circle to Search');
        Main.notifyError(_('Search Failed to Open'), _('Check the default web browser in Settings'));
    }
}

const cleanups = new Set();

/** Remove images and pages left behind, e.g. when the extension is disabled. */
export function cleanUp() {
    stopRaising();
    for (const id of cleanups)
        GLib.source_remove(id);
    cleanups.clear();
    const dir = Gio.File.new_for_path(runtimeDir());
    const files = dir.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null);
    let info;
    while ((info = files.next_file(null)))
        dir.get_child(info.get_name()).delete(null);
}

/** Part of a texture, in its own pixels, as a pixbuf and as PNG. */
export async function capture(texture, [x, y, width, height], scale) {
    const stream = Gio.MemoryOutputStream.new_resizable();
    const pixbuf = await Shell.Screenshot.composite_to_stream(
        texture, Math.round(x), Math.round(y), Math.round(width), Math.round(height),
        scale, null, 0, 0, 1, stream);
    stream.close(null);
    return {pixbuf, bytes: stream.steal_as_bytes()};
}

/** Part of the frozen screen. `rect` is in stage coordinates. */
export function crop({content, scale}, {x, y, width, height}) {
    return capture(content.get_texture(), [x, y, width, height].map(v => v * scale), scale);
}

function writePrivately(name, bytes) {
    const path = GLib.build_filenamev([runtimeDir(), name]);
    return new Promise((resolve, reject) => {
        Gio.File.new_for_path(path).replace_contents_bytes_async(bytes, null, false,
            Gio.FileCreateFlags.PRIVATE | Gio.FileCreateFlags.REPLACE_DESTINATION, null, (f, res) => {
                try {
                    f.replace_contents_finish(res);
                    resolve(path);
                } catch (e) {
                    reject(e);
                }
            });
    });
}

/**
 * Save part of the frozen screen where only this user can read it, cut into
 * strips from top to bottom: encoding a large screen as one PNG takes over a
 * second, but strips are encoded side by side.
 *
 * This holds up drawing for some 40 ms while the pixels are copied from the
 * graphics card, and for much longer when it is busy, so call it when nothing
 * is moving.
 */
export async function cropToFiles({content, scale}, rect, name) {
    const [x, y, width, height] = [rect.x, rect.y, rect.width, rect.height].map(v => Math.round(v * scale));
    const rows = Math.ceil(height / Math.ceil(width * height / STRIP_PIXELS));
    const strips = [];
    for (let top = 0; top < height; top += rows) {
        strips.push(capture(content.get_texture(), [x, y + top, width, Math.min(rows, height - top)], scale)
            .then(({bytes}) => writePrivately(`${name}-${top}.png`, bytes)));
    }
    const saved = await Promise.allSettled(strips);
    const failed = saved.find(s => s.status === 'rejected');
    if (failed) {
        discard(saved.flatMap(s => s.value ?? []));
        throw failed.reason;
    }
    return saved.map(s => s.value);
}

export function discard(paths) {
    for (const path of paths) {
        try {
            Gio.File.new_for_path(path).delete(null);
        } catch {
            // The helper removes them once they have been read.
        }
    }
}

const isBrowser = window => Shell.WindowTracker.get_default().get_window_app(window)
    ?.app_info?.get_supported_types()?.includes('x-scheme-handler/https');

const watcher = {};
let raising = 0;

/**
 * Browsers that are already running often don't pass on that a click opened
 * the page. GNOME then leaves them in the background with a notification saying
 * that they are ready, so bring the first one that asks for attention forward.
 */
function raiseBrowser() {
    stopRaising();
    const show = (_display, window) => {
        if (!isBrowser(window))
            return;
        stopRaising();
        Main.activateWindow(window);
    };
    // A window that already asks for attention wouldn't be reported again.
    for (const {meta_window: window} of global.get_window_actors()) {
        if (window.demands_attention && isBrowser(window))
            window.unset_demands_attention();
    }
    global.display.connectObject(
        'window-demands-attention', show,
        'window-marked-urgent', show, watcher);
    raising = GLib.timeout_add_seconds_once(GLib.PRIORITY_LOW, RAISE_SECONDS, () => {
        raising = 0;
        stopRaising();
    });
}

function stopRaising() {
    global.display.disconnectObject(watcher);
    if (raising)
        GLib.source_remove(raising);
    raising = 0;
}

export function openUri(uri) {
    raiseBrowser();
    Gio.AppInfo.launch_default_for_uri(uri, global.create_app_launch_context(0, -1));
}

export function searchText(text) {
    openUri(`https://www.google.com/search?q=${encodeURIComponent(text.replace(/\s+/g, ' ').trim())}`);
}

export function translateText(text) {
    openUri(`https://translate.google.com/?sl=auto&tl=${language()}&op=translate&text=${encodeURIComponent(text)}`);
}

/**
 * Open Google Lens in the default browser with an image and optional question.
 *
 * Lens ties an upload to the browser session that made it, so the browser has
 * to send the image itself. It gets a private, short-lived page that does just
 * that, which also means results use the account the user is signed in to.
 */
export function searchImage(pixbuf, question = '') {
    // Flatten to RGB while scaling: the JPEG encoder in current GdkPixbuf turns
    // images that have an alpha channel into greyscale.
    const f = Math.min(1, MAX_IMAGE_SIDE / Math.max(pixbuf.width, pixbuf.height));
    const width = Math.max(1, Math.round(pixbuf.width * f));
    const height = Math.max(1, Math.round(pixbuf.height * f));
    const rgb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, false, 8, width, height);
    pixbuf.composite(rgb, 0, 0, width, height, 0, 0,
        width / pixbuf.width, height / pixbuf.height, GdkPixbuf.InterpType.BILINEAR, 255);
    const [ok, jpeg] = rgb.save_to_bufferv('jpeg', ['quality'], ['92']);
    if (!ok)
        throw new Error('Could not encode the selection');

    const params = [`hl=${language()}`, 'ep=ccm', 're=df', `st=${Date.now()}`];
    if (question)
        params.push(`q=${encodeURIComponent(question)}`);

    const page = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Circle to Search</title>
<meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light dark">
<style>
body{margin:0;height:100vh;display:grid;place-items:center;font:11pt "Adwaita Sans",Cantarell,system-ui,sans-serif;background:light-dark(#fafafb,#222226);color:light-dark(rgb(0 0 6/80%),#fff)}
i{display:block;width:32px;height:32px;margin:0 auto 18px;border-radius:50%;border:3px solid light-dark(rgb(0 0 6/15%),rgb(255 255 255/15%));border-top-color:currentcolor;animation:r 1s linear infinite}
@keyframes r{to{transform:rotate(1turn)}}@media(prefers-reduced-motion){i{animation-duration:4s}}
</style></head><body><main><i></i>Searching…</main>
<form method="post" enctype="multipart/form-data" action="https://lens.google.com/v3/upload?${params.join('&amp;')}"><input type="file" name="encoded_image" hidden></form>
<script>
const raw = Uint8Array.from(atob("${GLib.base64_encode(jpeg)}"), c => c.charCodeAt(0));
const files = new DataTransfer();
files.items.add(new File([raw], "selection.jpg", {type: "image/jpeg"}));
document.querySelector("input").files = files.files;
document.querySelector("form").submit();
</script></body></html>`;

    const path = GLib.build_filenamev([runtimeDir(), `search-${GLib.uuid_string_random()}.html`]);
    const file = Gio.File.new_for_path(path);
    file.replace_contents(new TextEncoder().encode(page), null, false,
        Gio.FileCreateFlags.PRIVATE, null);
    const cleanup = GLib.timeout_add_seconds_once(GLib.PRIORITY_LOW, CLEANUP_SECONDS, () => {
        cleanups.delete(cleanup);
        try {
            file.delete(null);
        } catch {
            // Already gone, which is all we want.
        }
    });
    cleanups.add(cleanup);

    // Not launch_default_for_uri(): HTML files may be set to open in an editor.
    const browser = Gio.AppInfo.get_default_for_uri_scheme('https');
    if (!browser)
        throw new Error('No default web browser');
    raiseBrowser();
    browser.launch_uris([file.get_uri()], global.create_app_launch_context(0, -1));
}
