// The full-screen overlay: freezes the screen and lets the user circle, tap or
// select text, then hands the selection to the browser.

import Atk from 'gi://Atk';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Animation from 'resource:///org/gnome/shell/ui/animation.js';
import * as Layout from 'resource:///org/gnome/shell/ui/layout.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Tooltip} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import * as Geometry from './geometry.js';
import {FADE_TIME, RegionFrame, Shade, Stroke, TextHighlight} from './layers.js';
import * as Launcher from './launcher.js';
import {TextModel, findEntity} from './text.js';

const DRAG_THRESHOLD = 8;
const MIN_REGION = 40;
const INSTANT_DELAY = 800;
const REGION_GAP = 24;
const TEXT_GAP = 30;
const RESIZE_STEP = 5;
const HOVER_DELAY = 40;

const reducedMotion = () => St.Settings.get().reducedMotion === St.ReducedMotion.REDUCE;

export const Overlay = GObject.registerClass({
    Signals: {'closed': {}},
}, class C2SOverlay extends St.Widget {
    /**
     * @param {object} params
     * @param {object} params.shot - frozen stage: {content, scale}
     * @param {Gio.Settings} params.settings
     * @param {Gio.Icon} params.icon
     * @param {Vision|null} params.vision - null when text recognition is off
     */
    _init({shot, settings, icon, vision}) {
        super._init({
            name: 'circle-to-search',
            reactive: true,
            accessible_role: Atk.Role.DIALOG,
            accessible_name: _('Circle to Search'),
            constraints: new Clutter.BindConstraint({
                source: global.stage,
                coordinate: Clutter.BindCoordinate.ALL,
            }),
        });
        this._shot = shot;
        this._settings = settings;
        this._vision = vision;
        this._readsText = !!vision;
        this._text = new TextModel();
        this._objects = [];
        this._codes = [];
        this._screens = new Map(); // by monitor: {id, paths, busy}
        this._selection = null; // {region, find, drag}, or for text {a, b}, {a, clicks} or {lines}
        this._drag = null;
        this._clicks = {count: 0, time: 0, x: 0, y: 0};

        const fill = () => new Clutter.BindConstraint({
            source: this,
            coordinate: Clutter.BindCoordinate.SIZE,
        });
        this.add_child(new St.Widget({content: shot.content, constraints: fill()}));
        this._shade = new Shade({constraints: fill()});
        this.add_child(this._shade);
        this._highlight = new TextHighlight({constraints: fill()});
        this.add_child(this._highlight);
        this._stroke = new Stroke();
        this.add_child(this._stroke);
        this._frame = new RegionFrame({constraints: fill()});
        this.add_child(this._frame);

        // Input goes to one transparent sheet, so that it can't compete with
        // the buttons, which are siblings above it.
        this._canvas = new St.Widget({
            reactive: true,
            accessible_name: _('Screen'),
            constraints: fill(),
        });
        this.add_child(this._canvas);
        this._pan = new Clutter.PanGesture({begin_threshold: 0, required_button: 0});
        this._pan.connect('recognize', () => this._onPress());
        this._pan.connect('pan-update', () => this._onDrag());
        this._pan.connect('end', () => this._onRelease());
        this._pan.connect('cancel', () => this._cancelDrag());
        this._canvas.add_action(this._pan);
        const motion = new Clutter.MotionController();
        motion.connect('motion', (_c, _s, x, y) => this._onMotion(x, y));
        this._canvas.add_action(motion);

        const [px, py] = global.get_pointer();
        const pointerMonitor = Main.layoutManager.monitors.findIndex(m => Geometry.contains(m, px, py));
        this._monitorIndex = Math.max(0, pointerMonitor);
        this._buildPanel(icon);

        this._bar = new St.BoxLayout({style_class: 'c2s-bar', visible: false, reactive: true});
        this._bar.set_pivot_point(0.5, 0.5);
        this.add_child(this._bar);

        const keys = new Clutter.KeyController();
        keys.connect('key-press', () => this._onKeyPress(keys));
        this.add_action_full('c2s-keys', Clutter.EventPhase.CAPTURE, keys);
        global.focus_manager.add_group(this);

        const stSettings = St.Settings.get();
        const syncContrast = () => {
            this.remove_style_class_name('c2s-high-contrast');
            if (stSettings.high_contrast)
                this.add_style_class_name('c2s-high-contrast');
        };
        stSettings.connectObject('notify::high-contrast', syncContrast, this);
        syncContrast();
        Main.layoutManager.connectObject('monitors-changed', () => this.close(true), this);
        Main.sessionMode.connectObject('updated', () => this.close(true), this);
        this.connect('destroy', () => this._onDestroy());
    }

    _buildPanel(icon) {
        const bin = new St.Widget({
            style_class: 'c2s-dock',
            layout_manager: new Clutter.BinLayout(),
        });
        bin.add_constraint(new Layout.MonitorConstraint({index: this._monitorIndex}));
        this.add_child(bin);

        this._panel = new St.BoxLayout({
            style_class: 'c2s-panel',
            reactive: true,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.END,
            x_expand: true,
            y_expand: true,
        });
        bin.add_child(this._panel);
        this._panel.add_child(new St.Icon({gicon: icon, y_align: Clutter.ActorAlign.CENTER}));

        this._entry = new St.Entry({
            style_class: 'c2s-entry',
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
            accessible_name: _('Question'),
        });
        this._entry.clutter_text.connect('text-changed', () => {
            this._stopCountdown();
            this._syncHint();
        });
        this._panel.add_child(this._entry);
        this._spinner = new Animation.Spinner(16, {animate: true}); // keeps its place when it stops
        this._spinner.y_align = Clutter.ActorAlign.CENTER;
        this._panel.add_child(this._spinner);

        this._closeButton = new St.Button({
            style_class: 'screenshot-ui-close-button c2s-close',
            icon_name: 'preview-close-symbolic',
            can_focus: true,
        });
        const left = Meta.prefs_get_button_layout().left_buttons.includes(Meta.ButtonFunction.CLOSE);
        this._closeButton.connect('clicked', () => this.close());
        this.add_child(this._closeButton);
        this.add_child(new Tooltip(this._closeButton, {
            text: _('Close'),
            style_class: 'screenshot-ui-tooltip',
            visible: false,
        }));
        const placeClose = () => {
            const [x, y] = this._panel.get_transformed_position();
            if (Number.isNaN(x))
                return;
            const size = this._closeButton.width;
            // A pill has no corner to sit on, so it goes beside the panel.
            this._closeButton.set_position(
                Math.round(left ? x - size - 12 : x + this._panel.width + 12),
                Math.round(y + (this._panel.height - size) / 2));
        };
        this._panel.connect('notify::allocation', () => {
            global.compositor.get_laters().add(Meta.LaterType.BEFORE_REDRAW, () => {
                if (this._panel)
                    placeClose();
                return GLib.SOURCE_REMOVE;
            });
        });
        this._syncHint();
    }

    // Opening and closing

    open() {
        // First of all, because it needs the graphics card before animations do.
        this._analyse(this._monitorIndex).catch(logError);

        Main.layoutManager.emit('system-modal-opened');
        const group = Main.layoutManager.screenshotUIGroup;
        group.add_child(this);
        group.get_parent().set_child_above_sibling(group, null);

        this._grab = Main.pushModal(this, {actionMode: Shell.ActionMode.POPUP});
        this._entry.grab_key_focus();

        const [x, y] = global.get_pointer();
        this._shade.appear(x, y, !reducedMotion());
        for (const actor of [this._panel, this._closeButton]) {
            actor.opacity = 0;
            this._fade(actor, 255);
        }
        this._syncCursor(x, y);
    }

    close(instantly = false) {
        if (this._closing) {
            // Ends the fade, which finishes closing.
            if (instantly)
                this.remove_all_transitions();
            return;
        }
        this._closing = true;
        this._drag = null;
        this._stopCountdown();
        this._stopReading();
        if (this._grab) {
            Main.popModal(this._grab);
            this._grab = null;
        }
        const finish = () => {
            this.emit('closed');
            this.destroy();
        };
        if (instantly) {
            finish();
            return;
        }
        this.reactive = false;
        this.ease({
            opacity: 0,
            duration: FADE_TIME,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: finish,
        });
    }

    _onDestroy() {
        this._destroyed = true;
        this._drag = null;
        this._stopCountdown();
        this._stopReading();
        if (this._grab)
            Main.popModal(this._grab);
        this._grab = null;
        this._panel = null;
    }

    _fade(actor, opacity) {
        actor.ease({opacity, duration: FADE_TIME, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    // Recognition. Finding text is quick, reading it is not, so lines are read
    // when the pointer gets to them.

    async _analyse(index) {
        if (!this._vision || this._screens.has(index))
            return;
        const screen = {id: 0, busy: true};
        this._screens.set(index, screen);
        const monitor = Main.layoutManager.monitors[index];
        const {scale} = this._shot;
        this._spinner.play();
        screen.paths = await Launcher.cropToFiles(this._shot, monitor, `screen-${GLib.uuid_string_random()}`);
        if (!this._vision) {
            Launcher.discard(screen.paths);
            return;
        }

        const toStage = ([x, y, w, h]) => ({
            x: monitor.x + x / scale, y: monitor.y + y / scale, width: w / scale, height: h / scale,
        });
        screen.id = this._vision.analyze(screen.paths, message => {
            switch (message.event) {
            case 'boxes':
                this._addLines(message.lines.map(l => ({
                    screen,
                    id: l.i,
                    block: `${index}:${l.block}`,
                    pane: `${index}:${l.pane}`,
                    box: toStage(l.box),
                })));
                break;
            case 'lines':
                this._addWords(screen, message.lines.map(l => ({
                    id: l.i,
                    box: l.box && toStage(l.box),
                    words: l.words.map(w => ({...w, box: toStage(w.box)})),
                })));
                break;
            case 'regions':
                this._objects.push(...message.regions.map(r => toStage(r.box)));
                this._snapLate();
                break;
            case 'codes':
                this._addCodes(message.codes.map(c => ({text: c.text, box: toStage(c.box)})));
                break;
            case 'error':
                screen.id = 0;
                this._onRead();
                // falls through
            case 'done':
                screen.busy = false;
                this._syncSpinner();
                break;
            }
        });
        if (!screen.id) {
            screen.busy = false;
            this._syncSpinner();
        }
    }

    _syncSpinner() {
        if ([...this._screens.values()].some(s => s.busy))
            return;
        this._spinner.stop();
        this._syncHint();
    }

    _stopReading() {
        if (this._hoverTimer)
            GLib.source_remove(this._hoverTimer);
        this._hoverTimer = 0;
        this._vision?.destroy();
        this._vision = null;
        for (const {paths} of this._screens.values())
            Launcher.discard(paths ?? []);
        this._onRead();
    }

    _addLines(lines) {
        this._text.add(lines);
        this._syncHint();
        this._selectLate();
        if (this._selection?.region && !this._copyTextButton)
            this._refreshRegionBar();
    }

    _addWords(screen, lines) {
        for (const {id, words, box} of lines) {
            const line = this._text.lines.find(l => l.screen === screen && l.id === id);
            if (!line)
                continue;
            this._text.setWords(line, words, box);
            if (!words.length)
                this._forget(line);
        }
        if (this._selection?.a || this._selection?.lines)
            this._syncText();
        this._onRead();
    }

    /** Something that looked like text wasn't. */
    _forget(line) {
        const drag = this._drag;
        if (drag?.mode === 'text' && drag.anchor.line === line) {
            this._selection = null;
            if (drag.moved)
                this._drawInstead();
            else
                drag.mode = 'draw';
        } else if (this._selection?.a?.line === line) {
            this._clearSelection();
        } else if (this._selection?.b?.line === line) {
            this._selection.b = this._selection.a;
        } else if (this._selection?.lines) {
            this._selection.lines = this._selection.lines.filter(l => l !== line);
        }
    }

    /** Ask for lines to be read, the most wanted ones first. */
    _want(lines) {
        const wanted = new Map();
        for (const line of lines) {
            if (line.words || line.asked || !line.screen?.id)
                continue;
            line.asked = true;
            wanted.set(line.screen.id, [...wanted.get(line.screen.id) ?? [], line.id]);
        }
        for (const [id, ids] of wanted)
            this._vision?.read(id, ids);
    }

    /** Resolves once `lines` have been read, or can't be. */
    async _whenRead(lines) {
        this._want(lines);
        const waiting = () => this._vision && lines.some(l => !l.words && l.screen?.id);
        while (waiting())
            await new Promise(resolve => (this._readers ??= []).push(resolve));
    }

    _onRead() {
        const readers = this._readers ?? [];
        this._readers = [];
        readers.forEach(resolve => resolve());
    }

    _addCodes(codes) {
        for (const code of codes) {
            const entity = findEntity(code.text) ?? {kind: 'text', text: code.text};
            const button = this._button(entity.uri ? _('Open Link') : _('Copy Text'), () => {
                if (entity.uri)
                    this._finish(() => Launcher.openUri(entity.uri));
                else
                    this._copy(code.text);
            });
            button.accessible_description = code.text;
            const holder = new St.BoxLayout({style_class: 'c2s-bar', reactive: true, opacity: 0});
            holder.add_child(button);
            this.insert_child_below(holder, this._bar);
            const [, width] = holder.get_preferred_width(-1);
            const [, height] = holder.get_preferred_height(-1);
            const {x, y} = Geometry.placeBar(code.box, width, height, this._monitorOf(code.box), 12);
            holder.set_position(x, y);
            this._fade(holder, 255);
            this._codes.push(holder);
        }
    }

    // Pointer and touch

    _monitorOf(rect) {
        const x = rect.x + rect.width / 2;
        const y = rect.y + rect.height / 2;
        return Main.layoutManager.monitors.find(m => Geometry.contains(m, x, y)) ??
            Main.layoutManager.monitors[this._monitorIndex];
    }

    _onMotion(x, y) {
        if (this._drag)
            return;
        const index = Main.layoutManager.monitors.findIndex(m => Geometry.contains(m, x, y, -1));
        if (index >= 0)
            this._analyse(index).catch(logError);
        this._syncCursor(x, y);
    }

    _syncCursor(x, y) {
        const part = this._frame.partAt(x, y);
        const line = part ? null : this._text.lineAt(x, y);
        this._highlight.hover(line);
        this._readSoon(line);
        if (this._highlight.handleAt(x, y) >= 0)
            this._canvas.set_cursor_type(Clutter.CursorType.TEXT);
        else if (part)
            this._canvas.set_cursor_type(this._frame.cursorFor(part));
        else
            this._canvas.set_cursor_type(line ? Clutter.CursorType.TEXT : Clutter.CursorType.CROSSHAIR);
    }

    /** Read a paragraph once the pointer rests on it. */
    _readSoon(line) {
        if (line === this._hoverLine)
            return;
        this._hoverLine = line;
        if (this._hoverTimer)
            GLib.source_remove(this._hoverTimer);
        this._hoverTimer = 0;
        if (!line || line.words)
            return;
        this._hoverTimer = GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, HOVER_DELAY, () => {
            this._hoverTimer = 0;
            this._want([line, ...this._text.paragraph(line)]);
        });
    }

    _onPress() {
        const {x, y} = this._pan.get_centroid_abs();
        const modifiers = this._pan.get_state();
        const force = !!(modifiers & Clutter.ModifierType.CONTROL_MASK) ||
            this._pan.get_button() === Clutter.BUTTON_SECONDARY;
        const wasCounting = this._stopCountdown();
        this._highlight.hover(null);
        this._drag = {mode: 'draw', x, y, points: [[x, y]], moved: false, force};

        const now = GLib.get_monotonic_time() / 1000;
        const c = this._clicks;
        const again = now - c.time < 400 && Math.hypot(x - c.x, y - c.y) < DRAG_THRESHOLD;
        this._clicks = {count: again ? c.count + 1 : 1, time: now, x, y};

        const handle = this._highlight.handleAt(x, y);
        const part = this._frame.partAt(x, y);
        const line = this._text.lineAt(x, y);
        if (!force && handle >= 0) {
            const ends = this._text.ends(this._parts);
            Object.assign(this._drag, {mode: 'text', anchor: ends[1 - handle], resize: true});
        } else if (!force && part) {
            Object.assign(this._drag, {mode: 'region', part, start: this._frame.rect, wasCounting});
            this._canvas.set_cursor_type(this._frame.cursorFor(part));
        } else if (!force && line) {
            const extend = modifiers & Clutter.ModifierType.SHIFT_MASK && this._selection?.a;
            const point = {line, x};
            this._drag.mode = 'text';
            this._drag.anchor = extend ? this._selection.a : point;
            this._clearRegion();
            this._want([line, ...this._text.paragraph(line)]);
            this._selectText(extend ? {a: this._selection.a, b: point} : {a: point, clicks: this._clicks.count});
        }
    }

    _onDrag() {
        const drag = this._drag;
        if (!drag)
            return;
        const {x, y} = this._pan.get_centroid_abs();
        if (!drag.moved) {
            if (Math.hypot(x - drag.x, y - drag.y) < DRAG_THRESHOLD)
                return;
            drag.moved = true;
            this._fade(this._panel, 100);
            this._fade(this._closeButton, 100);
            this._hideBar();
            if (drag.mode === 'draw') {
                this._clearSelection();
                this._stroke.begin(...drag.points[0]);
            }
        }
        drag.points.push([x, y]);

        switch (drag.mode) {
        case 'draw':
            this._stroke.extend(x, y);
            break;
        case 'text': {
            this._selectText({a: drag.anchor, b: this._text.nearest(x, y, drag.anchor)});
            // Starting a circle on top of text is easy to do by accident. When
            // the path closes into a loop, that is what was meant.
            const lineHeight = drag.anchor.line.box.height;
            if (!drag.resize && Geometry.isLoop(drag.points, Math.max(48, lineHeight * 2.5)))
                this._drawInstead();
            break;
        }
        case 'region':
            this._resizeRegion(drag, x - drag.x, y - drag.y);
            break;
        }
    }

    _drawInstead() {
        this._drag.mode = 'draw';
        this._clearSelection();
        this._stroke.load(this._drag.points);
        this._canvas.set_cursor_type(Clutter.CursorType.CROSSHAIR);
    }

    _onRelease() {
        const drag = this._drag;
        this._drag = null;
        if (!drag)
            return;
        this._fade(this._panel, 255);
        this._fade(this._closeButton, 255);

        if (drag.mode === 'region') {
            this._selectRegion(this._frame.rect, {keep: true, instant: false});
        } else if (drag.mode === 'text') {
            this._showTextBar();
        } else if (drag.moved) {
            const stroke = Geometry.bounds(drag.points);
            const find = () => Geometry.snapStroke(stroke, this._objects);
            this._selectRegion(find() ?? stroke, {stroke: true, instant: true, find, drag});
        } else {
            const monitor = this._monitorOf({x: drag.x, y: drag.y, width: 0, height: 0});
            const side = Math.min(400, Math.max(160, Math.min(monitor.width, monitor.height) / 4));
            const find = () => Geometry.objectAt(drag.x, drag.y, this._objects, monitor);
            this._clearSelection();
            this._selectRegion(find() ?? {x: drag.x - side / 2, y: drag.y - side / 2, width: side, height: side},
                {instant: true, find, drag});
        }
        const {x, y} = this._pan.get_centroid_abs();
        this._syncCursor(x, y);
    }

    _cancelDrag() {
        if (!this._drag)
            return false;
        const {mode, start} = this._drag;
        this._drag = null;
        this._fade(this._panel, 255);
        this._fade(this._closeButton, 255);
        this._stroke.vanish();
        if (mode === 'region')
            this._selectRegion(start, {keep: true, instant: false});
        else
            this._clearSelection();
        return true;
    }

    // Selections

    /** Someone dragged over text or clicked it before it was known to be there. */
    _selectLate() {
        const drag = this._drag ?? this._selection?.drag;
        if (drag?.mode !== 'draw' || drag.force)
            return;
        const line = this._text.lineAt(drag.x, drag.y);
        if (!line || Geometry.isLoop(drag.points, Math.max(48, line.box.height * 2.5)))
            return;
        this._stopCountdown();
        this._clearRegion();
        this._stroke.vanish();
        drag.mode = 'text';
        drag.anchor = {line, x: drag.x};
        this._selectText(drag.moved
            ? {a: drag.anchor, b: this._text.nearest(...drag.points.at(-1), drag.anchor)}
            : {a: drag.anchor, clicks: 1});
        if (!this._drag)
            this._showTextBar();
    }

    /** Someone circled something before the objects on screen were known. */
    _snapLate() {
        const target = !this._drag && this._selection?.find?.();
        if (target)
            this._selectRegion(target, {instant: this._stopCountdown()});
    }

    _selectRegion(rect, {stroke = false, keep = false, instant = false, find = null, drag = null}) {
        const monitor = this._monitorOf(rect);
        const region = Geometry.roundRect(Geometry.clampRect(Geometry.atLeast(rect, MIN_REGION), monitor));
        this._highlight.setRects([]);
        this._selection = {region, find, drag};
        if (keep) {
            this._frame.setRect(region);
            this._shade.moveRegion(region);
        } else {
            this._shade.showRegion(region);
            this._frame.appear(region, stroke && !reducedMotion() ? 180 : 0, reducedMotion());
            if (stroke)
                this._stroke.morphTo(region, reducedMotion());
        }
        this._refreshRegionBar();
        this._syncHint();
        if (instant && this._settings.get_boolean('instant-search') && !this._entry.text)
            this._startCountdown();
        else if (instant && this._entry.text)
            this._search();
    }

    _resizeRegion({part, start}, dx, dy) {
        const monitor = this._monitorOf(start);
        let {x, y, width, height} = start;
        if (part === 'move') {
            ({x, y} = Geometry.clampRect({x: x + dx, y: y + dy, width, height}, monitor));
        } else {
            let [x2, y2] = [x + width, y + height];
            if (part.includes('w'))
                x = Math.max(monitor.x, Math.min(x + dx, x2 - MIN_REGION));
            if (part.includes('e'))
                x2 = Math.min(monitor.x + monitor.width, Math.max(x2 + dx, x + MIN_REGION));
            if (part.includes('n'))
                y = Math.max(monitor.y, Math.min(y + dy, y2 - MIN_REGION));
            if (part.includes('s'))
                y2 = Math.min(monitor.y + monitor.height, Math.max(y2 + dy, y + MIN_REGION));
            [width, height] = [x2 - x, y2 - y];
        }
        this._frame.setRect({x, y, width, height});
        this._shade.moveRegion(this._frame.rect);
    }

    _selectText(selection) {
        this._selection = selection;
        this._syncText();
    }

    /** Show the text selection, which sharpens while lines are being read. */
    _syncText() {
        const {a, b, clicks, lines} = this._selection;
        this._parts = lines ? this._text.all(lines) : clicks ? this._text.expand(a, clicks) : this._text.between(a, b);
        this._highlight.setRects(this._text.rects(this._parts));
        this._want(this._parts.map(part => part.line));
        if (!this._drag && this._bar.visible && this._entityKind !== findEntity(this._selectedText())?.kind)
            this._showTextBar();
    }

    _clearRegion() {
        if (!this._selection?.region)
            return;
        this._selection = null;
        this._frame.vanish();
        this._shade.clearRegion();
        this._hideBar();
    }

    _clearSelection() {
        this._clearRegion();
        this._highlight.setRects([]);
        this._selection = null;
        this._hideBar();
        this._syncHint();
    }

    get _hasText() {
        return !!(this._selection?.a || this._selection?.lines);
    }

    _selectedText() {
        return this._hasText ? this._text.text(this._parts) : '';
    }

    /** Use the selected text once all of it has been read. */
    async _withText(action) {
        const parts = () => this._parts.map(part => part.line);
        if (this._parts.some(part => !part.line.words)) {
            this._bar.reactive = false;
            await this._whenRead(parts());
            if (this._closing || this._destroyed)
                return;
            this._bar.reactive = true;
        }
        const text = this._selectedText();
        if (text)
            action(text);
    }

    // Action bar

    _button(label, onClicked) {
        const button = new St.Button({
            style_class: 'c2s-button',
            label,
            can_focus: true,
            reactive: true,
        });
        button.connect('clicked', onClicked);
        return button;
    }

    _primaryButton() {
        const button = new St.Button({
            style_class: 'c2s-button primary',
            can_focus: true,
            accessible_name: _('Search'),
        });
        const box = new St.Widget({layout_manager: new Clutter.BinLayout()});
        this._countdown = new St.Widget({
            style_class: 'c2s-countdown',
            visible: false,
            x_align: Clutter.ActorAlign.START,
            x_expand: true,
            y_expand: true,
        });
        box.add_child(this._countdown);
        // Translators: a verb, the button that starts the search.
        box.add_child(new St.Label({text: _('Search'), style_class: 'c2s-button-label'}));
        button.set_child(box);
        button.connect('clicked', () => this._search());
        this._searchButton = button;
        return button;
    }

    _showBar(target, gap, buttons) {
        this._bar.destroy_all_children();
        for (const button of buttons)
            this._bar.add_child(button);
        const appearing = !this._bar.visible || this._bar.opacity < 255;
        this._bar.show();
        const [, width] = this._bar.get_preferred_width(-1);
        const [, height] = this._bar.get_preferred_height(-1);
        const monitor = this._monitorOf(target);
        const {x, y} = Geometry.placeBar(target, width, height, monitor, gap);
        this._bar.set_position(x, y);
        // The question panel would be covered by a bar in the same place.
        this._avoidPanel(x, y, width, height, target, monitor, gap);
        if (!appearing)
            return;
        this._bar.remove_all_transitions();
        const still = reducedMotion();
        this._bar.set({
            opacity: 0,
            scale_x: still ? 1 : 0.96, scale_y: still ? 1 : 0.96,
            translation_y: still ? 0 : 6,
        });
        this._bar.ease({
            opacity: 255, scale_x: 1, scale_y: 1, translation_y: 0,
            duration: 150,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    _avoidPanel(x, y, width, height, target, monitor, gap) {
        const [px, py] = this._panel.get_transformed_position();
        const panel = {x: px, y: py, width: this._panel.width, height: this._panel.height};
        if (!Geometry.intersection({x, y, width, height}, panel))
            return;
        const above = target.y - gap - height;
        this._bar.y = Math.round(above >= monitor.y + 12 ? above : py - height - 12);
    }

    _hideBar() {
        this._stopCountdown();
        this._copyTextButton = null;
        this._searchButton = null;
        this._countdown = null;
        if (!this._bar.visible)
            return;
        this._bar.ease({
            opacity: 0,
            duration: 100,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this._bar.hide(),
        });
    }

    _refreshRegionBar() {
        const {region} = this._selection;
        const counting = this._timer ? this._countdown?.width : 0;
        const buttons = [this._primaryButton()];
        this._copyTextButton = null;
        if (this._text.linesIn(region).length) {
            this._copyTextButton = this._button(_('Copy Text'), async () => {
                this._stopCountdown();
                await this._whenRead(this._text.linesIn(region));
                if (!this._closing && !this._destroyed)
                    this._copy(this._text.textIn(region));
            });
            buttons.push(this._copyTextButton);
        }
        buttons.push(this._button(_('Copy Image'), () => this._copyImage(region)));
        this._showBar(region, REGION_GAP, buttons);
        // Text can be found while the countdown is running; keep it going.
        if (this._timer)
            this._animateCountdown(counting);
    }

    _showTextBar() {
        if (!this._hasText || !this._parts.length)
            return;
        const entity = findEntity(this._selectedText());
        this._entityKind = entity?.kind;
        const buttons = [this._primaryButton()];
        if (entity) {
            const label = {link: _('Open Link'), email: _('Write Email'), phone: _('Call')}[entity.kind];
            buttons.push(this._button(label, () => this._finish(() => Launcher.openUri(entity.uri))));
        }
        buttons.push(
            this._button(_('Copy'), () => this._withText(text => this._copy(text))),
            this._button(_('Translate'), () => this._withText(text =>
                this._finish(() => Launcher.translateText(text)))));
        this._showBar(Geometry.union(this._highlight.rects), TEXT_GAP, buttons);
        this._syncHint();
    }

    // Instant search: the Search button fills up, then presses itself. Doing
    // anything else first (moving to the bar, typing, adjusting) stops it.

    _startCountdown() {
        this._timer = GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, INSTANT_DELAY, () => {
            this._timer = 0;
            this._search();
        });
        this._deadline = GLib.get_monotonic_time() / 1000 + INSTANT_DELAY;
        this._animateCountdown(0);
        this._bar.track_hover = true;
        this._bar.connectObject('notify::hover', () => {
            if (this._bar.hover)
                this._stopCountdown();
        }, this);
    }

    _animateCountdown(from) {
        const [, width] = this._searchButton.get_preferred_width(-1);
        const [, height] = this._searchButton.get_preferred_height(-1);
        this._searchButton.add_style_class_name('counting');
        this._countdown.show();
        this._countdown.width = Math.max(from, height);
        this._countdown.ease({
            width,
            duration: Math.max(0, this._deadline - GLib.get_monotonic_time() / 1000),
            mode: Clutter.AnimationMode.LINEAR,
        });
    }

    _stopCountdown() {
        if (!this._timer)
            return false;
        GLib.source_remove(this._timer);
        this._timer = 0;
        this._bar.disconnectObject(this);
        this._countdown?.remove_all_transitions();
        this._countdown?.hide();
        this._searchButton?.remove_style_class_name('counting');
        return true;
    }

    // Keyboard

    _onKeyPress(controller) {
        // The shortcut's keys can still be held down. What they repeat isn't typing.
        this._keysReleased ||= !(Clutter.get_current_event()?.get_flags() & Clutter.EventFlags.FLAG_REPEATED);
        if (!this._keysReleased)
            return Clutter.EVENT_STOP;

        const [, symbol] = controller.get_key();
        const [pressed] = controller.get_state().slice(-3);
        const ctrl = !!(pressed & Clutter.ModifierType.CONTROL_MASK);
        const alt = !!(pressed & Clutter.ModifierType.MOD1_MASK);
        const shift = !!(pressed & Clutter.ModifierType.SHIFT_MASK);
        const inEntry = this._entry.contains(global.stage.key_focus);

        switch (symbol) {
        case Clutter.KEY_Escape:
            if (!this._cancelDrag())
                this.close();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Return:
        case Clutter.KEY_KP_Enter:
        case Clutter.KEY_ISO_Enter:
            if (!inEntry)
                return Clutter.EVENT_PROPAGATE;
            this._search();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_a:
            if (!ctrl || this._entry.text)
                return Clutter.EVENT_PROPAGATE;
            this._selectAll();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_c:
            if (!ctrl || this._entry.clutter_text.get_selection())
                return Clutter.EVENT_PROPAGATE;
            if (this._hasText)
                this._withText(text => this._copy(text));
            else if (this._selection?.region)
                this._copyImage(this._selection.region);
            return Clutter.EVENT_STOP;
        }

        const direction = {
            [Clutter.KEY_Left]: [-1, 0], [Clutter.KEY_Right]: [1, 0],
            [Clutter.KEY_Up]: [0, -1], [Clutter.KEY_Down]: [0, 1],
        }[symbol];
        if (direction && inEntry && !this._entry.text) {
            this._stopCountdown();
            this._nudge(direction, {ctrl, alt, shift});
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    /** Arrow keys resize and Alt+arrows move, as in the screenshot tool. */
    _nudge([dx, dy], {ctrl, alt, shift}) {
        if (this._hasText) {
            const [first, last] = this._text.ends(this._parts);
            const {a = first, b = last} = this._selection;
            const point = this._text.step(b, dx, dy);
            this._selectText({a: shift ? a : point, b: point});
            this._showTextBar();
            return;
        }
        if (!this._selection?.region) {
            const m = Main.layoutManager.monitors[this._monitorIndex];
            this._selectRegion({
                x: m.x + m.width * 3 / 8, y: m.y + m.height * 3 / 8,
                width: m.width / 4, height: m.height / 4,
            }, {});
            return;
        }
        const step = ctrl ? 1 : shift ? 100 : RESIZE_STEP;
        this._resizeRegion({part: alt ? 'move' : 'se', start: this._frame.rect}, dx * step, dy * step);
        this._selectRegion(this._frame.rect, {keep: true});
    }

    /** All text in the panel, card or page that is selected or pointed at. */
    _selectAll() {
        if (this._text.empty)
            return;
        const [x, y] = global.get_pointer();
        const line = this._selection?.a?.line ?? this._text.lineAt(x, y);
        this._clearRegion();
        this._selectText({lines: line ? this._text.pane(line) : this._text.lines});
        this._showTextBar();
    }

    // Doing something with the selection

    _syncHint() {
        let hint;
        if (this._selection?.region)
            hint = _('Ask about this area');
        else if (this._hasText)
            hint = _('Add to your search');
        else if (this._readsText)
            hint = _('Circle anything, select text, or ask');
        else
            hint = _('Circle anything, or ask about your screen');
        this._entry.hint_text = hint;
    }

    _search() {
        const question = this._entry.text.trim();
        if (this._hasText) {
            this._withText(text => this._finish(() => Launcher.searchText(`${text} ${question}`)));
            return;
        }
        if (!this._selection?.region && !question)
            return;
        const rect = this._selection?.region ?? Main.layoutManager.monitors[this._monitorIndex];
        const cropped = Launcher.crop(this._shot, rect);
        this._finish(async () => Launcher.searchImage((await cropped).pixbuf, question));
    }

    _finish(action) {
        Launcher.attempt(action);
        this.close();
    }

    _copy(text) {
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
        this._confirm(_('Text Copied'));
    }

    _copyImage(region) {
        const cropped = Launcher.crop(this._shot, region);
        this._finish(async () => {
            const {bytes} = await cropped;
            St.Clipboard.get_default().set_content(St.ClipboardType.CLIPBOARD, 'image/png', bytes);
        });
        this._confirm(_('Image Copied'));
    }

    _confirm(label) {
        Main.osdWindowManager.showAll(new Gio.ThemedIcon({name: 'edit-copy-symbolic'}), label);
        this.close();
    }
});
