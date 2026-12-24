// Two monitors, one of them at a fractional scale: the pixels that are sent
// must be exactly the ones that were circled.
const {crop} = await import(`file://${ext.path}/src/launcher.js`);
const results = [];
const layout = Main.layoutManager.monitors.map(m => `${m.width}x${m.height}+${m.x}+${m.y}@${m.geometryScale ?? 1}/${global.display.get_monitor_scale(m.index)}`);
results.push(`      monitors ${layout.join(' and ')}`);
const report = (ok, name, detail = '') => results.push(`${ok ? 'ok   ' : 'FAIL '} ${name}${ok ? '' : `: ${detail}`}`);

ext._settings.set_boolean('instant-search', false);
Main.overview.hide();
await until(() => !Main.overview.visible && !Main.overview.animationInProgress);
for (const m of Main.layoutManager.monitors) {
    const mark = {x: m.x + Math.round(m.width * 0.6), y: m.y + Math.round(m.height * 0.3), width: 120, height: 90};
    const actor = new St.Widget({style: 'background-color: #ff0000', x: mark.x, y: mark.y, width: mark.width, height: mark.height});
    Main.uiGroup.add_child(actor);
    await T.move(m.x + 40, m.y + 200, 20);
    await sleep(120);
    const o = await openOverlay();
    actor.destroy();
    const panel = o._panel.get_transformed_position();
    report(panel[0] > m.x && panel[0] + o._panel.width < m.x + m.width, `panel is on monitor ${m.index}`, panel.join());

    const {pixbuf} = await crop(o._shot, mark);
    const px = pixbuf.get_pixels();
    let wrong = 0;
    for (let y = 1; y < pixbuf.height - 1; y++) {
        for (let x = 1; x < pixbuf.width - 1; x++) {
            const i = y * pixbuf.rowstride + x * pixbuf.n_channels;
            wrong += px[i] < 250 || px[i + 1] > 5 || px[i + 2] > 5;
        }
    }
    report(wrong === 0, `exact pixels on monitor ${m.index} (${pixbuf.width}x${pixbuf.height}, stage scale ${o._shot.scale})`, `${wrong} wrong pixels`);

    const c = [mark.x + 60, mark.y + 45];
    const pts = loop(...c, 90, 70);
    await T.move(...pts[0], 20); T.down(); await T.path(pts, 200); T.up(); await sleep(320);
    const r = o._selection?.region;
    report(r && Math.abs(r.x + r.width / 2 - c[0]) < 8 && Math.abs(r.y + r.height / 2 - c[1]) < 8, `circle lands where it was drawn on monitor ${m.index}`, JSON.stringify(r));
    const bar = o._bar;
    report(bar.x >= m.x && bar.x + bar.width <= m.x + m.width, `actions stay on monitor ${m.index}`);
    if (GLib.getenv('C2S_SHOTS'))
        await T.shot(`${GLib.getenv('C2S_SHOTS')}/scale-${m.index}.png`);
    await T.key('Escape');
    await until(() => !ext._overlay);
}
return results;
