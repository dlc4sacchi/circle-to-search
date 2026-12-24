// The whole chain with real recognition, on the page from `tests/page.js text`.
const results = [];
const settings = ext._settings;
settings.set_boolean('instant-search', false);
const w = await page();
await until(async () => { await T.move(960, 700, 60); await sleep(40); return Math.abs(global.get_pointer()[0] - 960) < 3; });
await sleep(400);
const t0 = Date.now();
ext.start();
const o = await until(() => ext._overlay);
await until(() => !o._text.empty, 15000);
results.push(`      text can be selected ${Date.now() - t0} ms after pressing the shortcut`);
const report = (name, got, wanted) => results.push(`${got === wanted ? 'ok   ' : 'FAIL '} ${name}${got === wanted ? '' : `: ${JSON.stringify(got)}, not ${JSON.stringify(wanted)}`}`);
await until(() => !o._screens.get(0).busy, 15000);
report('nothing is read before anyone points at it', o._text.lines.filter(l => l.words).length, 0);

// Read everything once, only to find out where things are
await o._whenRead(o._text.lines);
const find = (text, word = 0) => {
    const line = o._text.lines.find(l => l.words?.map(q => q.text).join(' ').includes(text));
    if (!line)
        throw new Error(`"${text}" was not read: ${o._text.lines.map(l => l.words?.map(q => q.text).join(' ')).join(' | ')}`);
    const b = line.words.at(word).box;
    return [b.x + b.width / 2, b.y + b.height / 2];
};
const places = {
    price: find('nine euros'), speed: find('about a second', -1), label: find('Price'), slow: find('rather slow', -1),
    tide: find('The harbour'), sidebar: find('Shared with me'), mail: find('hello@example.org', 3), phone: find('600 123', 7),
};
await T.key('Escape');
await until(() => !ext._overlay);

// Now as a user would, with nothing read in advance
const open = async () => { ext.start(); const n = await until(() => ext._overlay); await until(() => !n._text.empty, 15000); return n; };
const drag = async (a, b) => { await T.move(...a, 80); T.down(); await T.move(...b, 250); T.up(); };
const settled = async n => { await until(() => !n._drag && n._parts?.length && n._parts.every(p => p.line.words), 5000); return n._selectedText(); };
const go = async (name, wanted, act) => {
    const n = await open();
    try {
        await act(n);
        report(name, await settled(n), wanted);
    } catch (e) {
        results.push(`FAIL  ${name}: ${e.message}`);
    }
    if (typeof SHOTS !== 'undefined') { await sleep(250); await T.shot(`${SHOTS}/read-${name.replace(/\W+/g, '-')}.png`, true); }
    n.close(true);
    await sleep(80);
};
await go('down a table column', 'nine euros\nonly online\nabout a second', () => drag(places.price, places.speed));
await go('across the table', 'Price\tnine euros\tfree\nWorks\tonly online\teverywhere\nSpeed\tabout a second\trather slow', () => drag(places.label, places.slow));
await go('drifting into the sidebar', true, async n => {
    await drag([places.tide[0] + 60, places.tide[1] + 22], places.sidebar);
    const text = await settled(n);
    n._selectedText = () => text.length > 0 && !/Shared|Inbox|Travel/.test(text);
});
await go('a tap takes the whole address', 'hello@example.org', () => T.click(...places.mail));
await go('a tap takes the whole number', '+48 600 123 456', () => T.click(...places.phone));
await go('double click takes the sentence', 'The harbour was quiet that morning.', () => T.click(...places.tide, 2));
await go('triple click takes the unwrapped paragraph',
    'The harbour was quiet that morning. Two boats came in with the tide, and nobody hurried to meet them. By noon the fog had lifted and the whole town was out in the sun.',
    () => T.click(...places.tide, 3));
return results;
