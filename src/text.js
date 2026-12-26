// Model of the text on screen: where lines are, what they say once they have
// been read, and what a selection between two points means. Pure code.
//
// A line is {id, box, block, pane, words}. `block` is a paragraph, `pane` the
// background it sits on (a sidebar, a card, a page). `words` is null until the
// line has been read. A point is {line, x}: it stays valid while words arrive.

import {contains, union} from './geometry.js';

const URL_RE = /\b(?:https?:\/\/|www\.)[^\s<>"'“”‘’]+|\b(?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|app|eu|pl|de|uk|fr|es|it|nl|co|me|ai|gg|tv|edu|gov|info|shop|store|xyz|page|sh)\b(?:\/[^\s<>"'“”‘’]*)?/i;
const EMAIL_RE = /\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b/i;
const PHONE_RE = /(?<![\w.,/-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{1,4}\)[ .-]?)?\d{2,4}(?:[ .-]\d{2,4}){2,4}(?![\w/-])/;

/** The first thing in `text` that can be opened directly, or null. */
export function findEntity(text) {
    const email = text.match(EMAIL_RE)?.[0];
    if (email)
        return {kind: 'email', text: email, uri: `mailto:${email}`};
    const url = text.match(URL_RE)?.[0]?.replace(/[.,;:!?)\]}…]+$/, '');
    if (url)
        return {kind: 'link', text: url, uri: /^https?:/i.test(url) ? url : `https://${url}`};
    const phone = text.match(PHONE_RE)?.[0];
    if (phone && phone.replace(/\D/g, '').length >= 9 && !/^\d{4}[ .-]\d{2}[ .-]\d{2}/.test(phone))
        return {kind: 'phone', text: phone, uri: `tel:${phone.replace(/[^\d+]/g, '')}`};
    return null;
}

const right = b => b.x + b.width;
const bottom = b => b.y + b.height;
const beyond = (v, start, size) => Math.max(start - v, 0, v - start - size);
const overlapX = (a, b) => Math.min(right(a), right(b)) - Math.max(a.x, b.x);
const overlapY = (a, b) => Math.min(bottom(a), bottom(b)) - Math.max(a.y, b.y);
/** Hebrew, Arabic and the like: the first word is the rightmost. */
const isRtl = ({words}) => words?.length > 1 && words[0].box.x > words.at(-1).box.x;
const sameRow = (a, b) => overlapY(a, b) > 0.5 * Math.min(a.height, b.height);

const bare = word => word.replace(/^[("'“‘[]+|[)"'”’\].,;:!?…]+$/g, '') || word;

export class TextModel {
    constructor() {
        this.lines = [];
        this._blocks = new Map();
        this._panes = new Map();
    }

    get empty() {
        return this.lines.length === 0;
    }

    add(lines) {
        for (const line of lines) {
            line.words ??= null;
            this.lines.push(line);
        }
        this._group();
    }

    /** What a line says. A line without words turned out not to be text. */
    setWords(line, words, box = line.box) {
        line.words = words;
        line.box = box;
        if (!words.length)
            this.lines = this.lines.filter(l => l !== line);
        this._group();
    }

    _group() {
        this._blocks.clear();
        this._panes.clear();
        for (const line of this.lines) {
            for (const [map, key] of [[this._blocks, line.block], [this._panes, line.pane]]) {
                if (!map.has(key))
                    map.set(key, {lines: []});
                map.get(key).lines.push(line);
            }
        }
        for (const group of [...this._blocks.values(), ...this._panes.values()]) {
            group.lines.sort((a, b) => a.box.y - b.box.y || a.box.x - b.box.x);
            group.box = union(group.lines.map(l => l.box));
        }
    }

    _blockOf(line) {
        return this._blocks.get(line.block);
    }

    paragraph(line) {
        return this._blockOf(line)?.lines ?? [];
    }

    pane(line) {
        return this._panes.get(line.pane)?.lines ?? [];
    }

    // Finding lines and words

    /**
     * The line under the pointer. Forgiving at the ends, because people start
     * a little before the first letter.
     */
    lineAt(x, y) {
        let best = null;
        let bestDistance = Infinity;
        for (const line of this.lines) {
            const {box} = line;
            const dx = beyond(x, box.x, box.width);
            const dy = beyond(y, box.y, box.height);
            if (dx > Math.max(4, 0.6 * box.height) || dy > Math.max(3, 0.2 * box.height))
                continue;
            if (dx + dy < bestDistance) {
                best = line;
                bestDistance = dx + dy;
            }
        }
        return best;
    }

    /**
     * Where a drag that began at `anchor` has got to. It keeps to the pane it
     * began in, unless the text it reaches is stacked with that pane, like the
     * next chat bubble, and it takes a clear move to change columns.
     */
    nearest(x, y, anchor) {
        const home = anchor.line;
        const homeBlock = this._blockOf(home);
        const homePane = this._panes.get(home.pane);
        let best = home;
        let bestCost = Infinity;
        for (const line of this.lines) {
            const block = this._blockOf(line).box;
            let cost = 4 * beyond(y, line.box.y, line.box.height) +
                beyond(x, block.x, block.width) + 0.25 * beyond(x, line.box.x, line.box.width);
            if (line.pane !== home.pane) {
                if (overlapX(block, homePane.box) <= 0)
                    continue;
                cost += 1.5 * home.box.height;
            }
            if (overlapX(block, homeBlock.box) <= 0)
                cost += 3 * home.box.height;
            if (cost < bestCost) {
                best = line;
                bestCost = cost;
            }
        }
        return {line: best, x};
    }

    _word({line, x}) {
        let best = 0;
        let bestDistance = Infinity;
        line.words.forEach(({box}, i) => {
            const d = beyond(x, box.x, box.width);
            if (d < bestDistance) {
                best = i;
                bestDistance = d;
            }
        });
        return best;
    }

    // Selections: lists of {line, from, to} in reading order, where `from` and
    // `to` are word numbers, or null for a line that hasn't been read yet. `text`
    // is there when the words say more than what is meant, like a full stop.

    _whole(line) {
        return line.words ? {line, from: 0, to: line.words.length - 1} : {line, from: null, to: null};
    }

    between(a, b) {
        if (a.line === b.line) {
            const {line} = a;
            if (!line.words)
                return [this._whole(line)];
            const [from, to] = [this._word(a), this._word(b)].sort((i, j) => i - j);
            return [{line, from, to}];
        }
        const first = sameRow(a.line.box, b.line.box)
            ? a.line.box.x < b.line.box.x : a.line.box.y < b.line.box.y;
        const [start, end] = first ? [a, b] : [b, a];
        const S = this._blockOf(start.line);
        const E = this._blockOf(end.line);
        const s = S.lines.indexOf(start.line);
        const e = E.lines.indexOf(end.line);
        const lines = S === E ? S.lines.slice(s, e + 1) : [
            ...S.lines.slice(s),
            ...this._rows(this._blocksBetween(start.line, end.line)).flatMap(block => block.lines),
            ...E.lines.slice(0, e + 1),
        ];
        const parts = lines.map(line => this._whole(line));
        if (start.line.words)
            parts[0].from = this._word(start);
        if (end.line.words)
            parts[parts.length - 1].to = this._word(end);
        return parts;
    }

    /**
     * Paragraphs between two lines. Those beside the column that the lines are
     * in are not meant, so a drag down one column of a table takes that column.
     */
    _blocksBetween(first, last) {
        const S = this._blockOf(first);
        const E = this._blockOf(last);
        const candidates = [...this._blocks.values()].filter(block => {
            if (block === S || block === E)
                return false;
            const {box} = block;
            const middle = box.y + box.height / 2;
            return middle > first.box.y && middle < bottom(last.box) &&
                !(sameRow(box, first.box) && box.x < first.box.x) &&
                !(sameRow(box, last.box) && box.x > last.box.x);
        });
        let column = union([S.box, E.box]);
        for (;;) {
            const chosen = candidates.filter(({box}) =>
                overlapX(box, column) > 0.5 * Math.min(box.width, column.width));
            // A heading is narrower than the text below it: use the widest part.
            const wider = union([column, ...chosen.filter(({lines: [line]}) =>
                line.pane === first.pane || line.pane === last.pane).map(b => b.box)]);
            if (wider.width === column.width)
                return chosen;
            column = wider;
        }
    }

    /** Blocks row by row, left to right within a row. */
    _rows(blocks) {
        const rows = [];
        for (const block of blocks.sort((a, b) => a.box.y - b.box.y)) {
            const row = rows.at(-1);
            if (row && sameRow(row[0].box, block.box))
                row.push(block);
            else
                rows.push([block]);
        }
        return rows.flatMap(row => row.sort((a, b) => a.box.x - b.box.x));
    }

    /** All of `lines`, in reading order. */
    all(lines) {
        const blocks = new Set(lines.map(line => this._blockOf(line)));
        return this._rows([...blocks]).flatMap(block => block.lines).map(line => this._whole(line));
    }

    /** One click means a word or link, two a sentence, three a paragraph. */
    expand(point, clicks) {
        const {line} = point;
        if (!line.words)
            return [this._whole(line)];
        const block = this.paragraph(line);
        if (clicks > 2)
            return block.map(l => this._whole(l));
        if (clicks === 1) {
            const word = this._word(point);
            return [this._entityAround(line, word) ?? {line, from: word, to: word, text: bare(line.words[word].text)}];
        }
        return this._sentence(block.every(l => l.words) ? block : [line], point);
    }

    _entityAround(line, word) {
        const text = this.text([this._whole(line)]);
        const starts = [];
        let at = 0;
        line.words.forEach((w, i) => {
            if (i && !w.glue)
                at++;
            starts.push(at);
            at += w.text.length;
        });
        for (let offset = 0; offset < text.length;) {
            const entity = findEntity(text.slice(offset));
            if (!entity)
                return null;
            const start = text.indexOf(entity.text, offset);
            const end = start + entity.text.length;
            const inside = starts.map((s, i) => s < end && s + line.words[i].text.length > start);
            if (inside[word])
                return {line, from: inside.indexOf(true), to: inside.lastIndexOf(true), text: entity.text};
            offset = end;
        }
        return null;
    }

    _sentence(block, point) {
        const words = block.flatMap(line => line.words.map((w, i) => ({line, i, text: w.text})));
        const at = words.findIndex(w => w.line === point.line) + this._word(point);
        const ends = i => /[.!?…]["'”’)\]]*$/.test(words[i].text) && /^["'“‘(]*[\p{Lu}\d]/u.test(words[i + 1]?.text ?? 'X');
        let from = at;
        while (from > 0 && !ends(from - 1))
            from--;
        let to = at;
        while (to < words.length - 1 && !ends(to))
            to++;
        const parts = [];
        for (const {line, i} of words.slice(from, to + 1)) {
            if (parts.at(-1)?.line === line)
                parts.at(-1).to = i;
            else
                parts.push({line, from: i, to: i});
        }
        return parts;
    }

    /** The first and last word of a selection, as points. */
    ends(parts) {
        const point = ({line, from, to}, last) => {
            const {box} = line.words?.[last ? to : from] ?? line;
            return {line, x: line.words ? box.x + box.width / 2 : last ? right(box) : box.x};
        };
        return [point(parts[0], false), point(parts.at(-1), true)];
    }

    /** The point one word or line further on, for the keyboard. */
    step(point, dx, dy) {
        const {line, x} = point;
        const pane = this.all(this.pane(line)).map(part => part.line);
        if (dy) {
            const next = pane.filter(l => dy * (l.box.y - line.box.y) > 0.5 * line.box.height)
                .map(l => [4 * Math.abs(l.box.y - line.box.y) + beyond(x, l.box.x, l.box.width), l])
                .sort((a, b) => a[0] - b[0])[0]?.[1];
            return next ? {line: next, x} : point;
        }
        if (isRtl(line))
            dx = -dx;
        const word = line.words && line.words[this._word(point) + dx];
        if (word)
            return {line, x: word.box.x + word.box.width / 2};
        const next = pane[pane.indexOf(line) + dx];
        return next ? {line: next, x: dx > 0 !== isRtl(next) ? next.box.x : right(next.box)} : point;
    }

    /** One rectangle per line. */
    rects(parts) {
        return parts.map(({line, from, to}) => {
            if (!line.words)
                return line.box;
            const {x, width} = union(line.words.slice(from, to + 1).map(w => w.box));
            // Use the line's height so neighbouring words don't look ragged.
            return {x, y: line.box.y, width, height: line.box.height};
        });
    }

    /**
     * The text of a selection. Lines that were only wrapped are joined again,
     * and cells next to each other are separated by a tab.
     */
    text(parts) {
        let out = '';
        parts.forEach(({line, from, to, text}, i) => {
            if (!line.words)
                return;
            if (i && out)
                out += this._separator(parts[i - 1].line, line);
            if (text) {
                out += text;
                return;
            }
            line.words.slice(from, to + 1).forEach((word, k) => {
                out += (k && !word.glue ? ' ' : '') + word.text;
            });
        });
        return out;
    }

    _separator(a, b) {
        const block = this._blockOf(a);
        if (block && block === this._blockOf(b)) {
            const next = b.words[0].box.width + 0.3 * a.box.height;
            const room = isRtl(a) ? a.box.x - block.box.x : right(block.box) - right(a.box);
            return room < next ? ' ' : '\n';
        }
        if (sameRow(a.box, b.box))
            return '\t';
        return this.paragraph(a).length > 1 || this.paragraph(b).length > 1 ? '\n\n' : '\n';
    }

    /** Lines that have something inside `rect`, read or not. */
    linesIn(rect) {
        return this.lines.filter(({box}) =>
            contains(rect, Math.max(rect.x, box.x), box.y + box.height / 2) &&
            overlapX(rect, box) > Math.min(box.height, 0.5 * box.width));
    }

    /** Text whose words lie mostly inside `rect`. */
    textIn(rect) {
        const parts = [];
        for (const {line} of this.all(this.linesIn(rect).filter(l => l.words))) {
            const inside = line.words.map(({box}) =>
                contains(rect, box.x + box.width / 2, box.y + box.height / 2));
            if (inside.includes(true))
                parts.push({line, from: inside.indexOf(true), to: inside.lastIndexOf(true)});
        }
        return this.text(parts);
    }
}
