// gjs -m tests/unit.js
import * as G from '../src/geometry.js';
import {TextModel, findEntity} from '../src/text.js';
import system from 'system';

let failed = 0, passed = 0;
const eq = (name, a, b) => {
    const [x, y] = [JSON.stringify(a), JSON.stringify(b)];
    if (x === y) { passed++; } else { failed++; print(`FAIL ${name}\n  got      ${x}\n  expected ${y}`); }
};
const R = (x, y, width, height) => ({x, y, width, height});
const loop = (cx, cy, rx, ry, turn = 1, dir = 1, n = 40) => Array.from({length: n},
    (_, i) => [cx + rx * Math.cos(dir * 2 * Math.PI * turn * i / (n - 1)), cy + ry * Math.sin(dir * 2 * Math.PI * turn * i / (n - 1))]);

// Loops versus text drags
eq('circle is a loop', G.isLoop(loop(200, 200, 100, 70), 40), true);
eq('anticlockwise too', G.isLoop(loop(200, 200, 100, 70, 0.95, -1), 40), true);
eq('half circle is not', G.isLoop(loop(200, 200, 100, 70, 0.5), 40), false);
eq('straight drag is not', G.isLoop(Array.from({length: 40}, (_, i) => [i * 5, 100 + i]), 40), false);
eq('multi-line drag is not', G.isLoop([...Array(20).keys()].map(i => [100 + i * 20, 100 + i * 5]), 40), false);
eq('there and back is not', G.isLoop([...Array(40).keys()].map(i => [i < 20 ? i * 10 : 400 - i * 10, 100 + i]), 40), false);

// Snapping
const photo = R(100, 100, 300, 200), card = R(80, 80, 340, 420), avatar = R(120, 110, 40, 40);
const objs = [photo, card, avatar];
eq('sloppy circle snaps to photo', G.snapStroke(R(85, 90, 330, 235), objs), photo);
eq('big circle snaps to card', G.snapStroke(R(70, 75, 360, 440), objs), card);
eq('partial circle does not snap', G.snapStroke(R(200, 150, 60, 60), objs), null);
eq('circle elsewhere does not snap', G.snapStroke(R(900, 900, 60, 60), objs), null);
eq('tap picks the smallest', G.objectAt(130, 120, objs, R(0, 0, 1920, 1200)), avatar);
eq('tap on photo', G.objectAt(300, 200, objs, R(0, 0, 1920, 1200)), photo);
eq('tap ignores fullscreen', G.objectAt(5, 5, [R(0, 0, 1900, 1190)], R(0, 0, 1920, 1200)), null);

// Rect helpers
eq('atLeast grows around centre', G.atLeast(R(100, 100, 10, 60), 40), R(85, 100, 40, 60));
eq('clamp keeps on screen', G.clampRect(R(-20, 1190, 100, 50), R(0, 0, 1920, 1200)), R(0, 1150, 100, 50));
eq('bar below', G.placeBar(R(500, 300, 200, 100), 300, 48, R(0, 0, 1920, 1200), 24), {x: 450, y: 424});
eq('bar flips above', G.placeBar(R(500, 1080, 200, 100), 300, 48, R(0, 0, 1920, 1200), 24), {x: 450, y: 1008});
eq('bar goes inside', G.placeBar(R(0, 0, 1920, 1200), 300, 48, R(0, 0, 1920, 1200), 24), {x: 810, y: 1128});
eq('bar stays on second monitor', G.placeBar(R(1925, 300, 40, 40), 300, 48, R(1920, 0, 1920, 1200), 24).x, 1932);

// Morph: same count, on the outline, no big jumps between neighbours
for (const dir of [1, -1]) {
    const s = G.resample(loop(300, 300, 120, 80, 0.97, dir), 96);
    const o = G.outlineFor(s, R(180, 220, 240, 160));
    eq('outline length', o.length, 96);
    eq('outline on edge', o.every(([x, y]) => [180, 420].some(v => Math.abs(x - v) < 1e-6) || [220, 380].some(v => Math.abs(y - v) < 1e-6)), true);
    eq('morph does not fold', Math.max(...s.map((p, i) => Math.hypot(p[0] - o[i][0], p[1] - o[i][1]))) < 90, true);
}
eq('resample one point', G.resample([[5, 6]], 3), [[5, 6], [5, 6], [5, 6]]);

// Selecting text
let nextId = 0;
const L = (block, x, y, text, {pane = 1, unread = false, h = 18} = {}) => {
    let cx = x;
    const words = text.split(' ').map(t => { const w = {text: t, box: R(cx, y, t.length * 8, h)}; cx += t.length * 8 + 5; return w; });
    return {id: nextId++, block, pane, box: R(x, y, cx - 5 - x, h), words: unread ? null : words};
};
const model = lines => { const t = new TextModel(); t.add(lines); return t; };
const at = (t, x, y) => ({line: t.lineAt(x, y), x});
const drag = (t, x1, y1, x2, y2) => { const a = at(t, x1, y1); return t.text(t.between(a, t.nearest(x2, y2, a))); };

{
    const t = model([L(1, 100, 100, 'Hello brave world'), L(1, 100, 122, 'second line here')]);
    eq('word under pointer', t.text(t.expand(at(t, 150, 108), 1)), 'brave');
    eq('starting just before the first letter counts', t.lineAt(92, 108)?.id, t.lines[0].id);
    eq('no line in empty space', t.lineAt(400, 108), null);
    eq('across lines, unwrapped', drag(t, 150, 108, 130, 130), 'brave world second');
    eq('one rect per line', t.rects(t.between(at(t, 150, 108), at(t, 130, 130))).length, 2);
    eq('backwards is the same', drag(t, 130, 130, 150, 108), 'brave world second');
    eq('past the end keeps to the line', drag(t, 110, 130, 900, 131), 'second line here');
    eq('text in region', t.textIn(R(90, 90, 78, 60)), 'Hello brave second');
    const list = model([L(1, 100, 100, 'One'), L(1, 100, 122, 'Three items here')]);
    eq('real line breaks stay', drag(list, 105, 108, 230, 130), 'One\nThree items here');
}
{
    // Right to left: the first word is the rightmost
    const line = (y, words, xs) => ({block: 1, pane: 1, box: R(Math.min(...xs), y, 300 - Math.min(...xs), 18),
        words: words.map((text, i) => ({text, box: R(xs[i], y, (i ? xs[i - 1] - 8 : 300) - xs[i], 18)}))});
    const t = model([line(100, ['פתח', 'את', 'ההגדרות'], [260, 220, 100]), line(122, ['ובחר', 'שפה'], [250, 200])]);
    eq('right to left, within a line', drag(t, 290, 108, 230, 108), 'פתח את');
    eq('right to left, across lines', drag(t, 230, 108, 280, 130), 'את ההגדרות ובחר');
    eq('right to left, the left key goes on', t.step(at(t, 290, 108), -1, 0).x, 236);
}
{
    // A page with a sidebar, a table and a paragraph, like the one that went wrong
    const t = model([
        L('s1', 20, 200, 'Agent friction audit', {pane: 2}), L('s2', 20, 260, 'Working', {pane: 2}), L('s3', 20, 330, 'Mooon Website', {pane: 2}),
        L('a0', 400, 200, 'Cost'), L('a1', 520, 200, 'first screens free'), L('a2', 760, 200, 'free'),
        L('b0', 400, 240, 'Privacy'), L('b1', 520, 240, 'goes to Google'), L('b2', 760, 240, 'stays here'),
        L('c0', 400, 280, 'Speed'), L('c1', 520, 280, 'fast'), L('c2', 760, 280, 'slower'),
        L('p', 400, 340, 'Google returns a position for every word, so selecting works'), L('p', 400, 362, 'the same as now.'),
        L('r1', 1100, 220, 'Context', {pane: 3}), L('r2', 1100, 260, 'Memory', {pane: 3}),
    ]);
    eq('table to paragraph leaves other panels alone', drag(t, 530, 208, 480, 348),
        'first screens free\tfree\nPrivacy\tgoes to Google\tstays here\nSpeed\tfast\tslower\n\nGoogle returns');
    eq('down a column takes the column', drag(t, 530, 208, 540, 288), 'first screens free\ngoes to Google\nfast');
    eq('across a row takes the row', drag(t, 410, 248, 820, 248), 'Privacy\tgoes to Google\tstays here');
    eq('wandering into the sidebar stays in the page', drag(t, 480, 370, 30, 340).includes('Mooon'), false);
    eq('wandering into the side panel stays in the page', drag(t, 410, 348, 1120, 225).includes('Context'), false);
    eq('inside the sidebar', drag(t, 30, 208, 80, 338), 'Agent friction audit\nWorking\nMooon Website');
    eq('select all is per panel', t.text(t.all(t.pane(at(t, 1110, 228).line))), 'Context\nMemory');
}
{
    const t = model([L('h', 100, 100, 'Title'), L('w', 100, 130, 'a much wider paragraph than the title above it'), L('e', 100, 160, 'End')]);
    eq('heading to short last line includes the wide middle', drag(t, 105, 108, 110, 168), 'Title\na much wider paragraph than the title above it\nEnd');
    const bubbles = model([L(1, 100, 100, 'first message here', {pane: 5}), L(2, 120, 150, 'second message', {pane: 6}), L(3, 100, 200, 'third one', {pane: 7})]);
    eq('stacked bubbles can be selected together', drag(bubbles, 105, 108, 170, 208), 'first message here\nsecond message\nthird one');
}
{
    const t = model([L(1, 100, 100, 'It works. You can call'), L(1, 100, 122, '+48 600 123 456 or write.'), L(1, 100, 144, 'Bye now.')]);
    eq('tap on a phone number takes all of it', t.text(t.expand(at(t, 150, 130), 1)), '+48 600 123 456');
    eq('tap beside it takes the word', t.text(t.expand(at(t, 280, 130), 1)), 'write');
    eq('two clicks take the sentence', t.text(t.expand(at(t, 200, 108), 2)), 'You can call +48 600 123 456 or write.');
    eq('three clicks take the paragraph', t.text(t.expand(at(t, 200, 108), 3)).endsWith('Bye now.'), true);
}
{
    const a = L(1, 100, 100, 'Hello brave world', {unread: true});
    const {words} = L(1, 100, 100, 'Hello brave world');
    const t = model([a, L(1, 100, 122, 'and more', {unread: true})]);
    const [p, q] = [{line: a, x: 160}, {line: a, x: 230}];
    eq('unread line is shown whole', t.rects(t.between(p, q)), [a.box]);
    eq('and has no text yet', t.text(t.between(p, q)), '');
    t.setWords(a, words);
    eq('points survive reading', t.text(t.between(p, q)), 'brave world');
    t.setWords(t.lines[1], []);
    eq('not text after all', t.lines.length, 1);
    eq('glued words', t.text([{line: {...a, words: [{text: 'don', box: a.box}, {text: "'t", box: a.box, glue: true}]}, from: 0, to: 1}]), "don't");
    eq('keyboard steps by word', t.text(t.between(p, t.step(p, 1, 0))), 'brave world');
}

// Things that can be opened
eq('url', findEntity('see https://gnome.org/news, ok').uri, 'https://gnome.org/news');
eq('bare domain', findEntity('visit example.com today').uri, 'https://example.com');
eq('email first', findEntity('mail me@example.com').uri, 'mailto:me@example.com');
eq('phone', findEntity('Tel. +48 600 123 456').uri, 'tel:+48600123456');
eq('date is not a phone', findEntity('2026-12-24 19:00'), null);
eq('price is not a phone', findEntity('1 299,00 zł'), null);
eq('file name is not a link', findEntity('open main.js'), null);
eq('plain', findEntity('Hello world'), null);

print(`${passed} passed, ${failed} failed`);
system.exit(failed ? 1 : 0);
