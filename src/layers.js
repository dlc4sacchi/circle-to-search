// The visual layers of the overlay: shade, stroke, region frame, text highlight.

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {contains, outlineFor, resample, roundRect, bounds} from './geometry.js';

export const FADE_TIME = 200;
const MORPH_POINTS = 96;

/**
 * Darkens the frozen screen, leaving the selected region clear. While opening,
 * the shade spreads out from the pointer behind a soft ring of light: the same
 * idea as the Shell's hot corner ripple.
 */
const ShadeEffect = GObject.registerClass({
    Properties: {
        'strength': GObject.ParamSpec.float('strength', null, null,
            GObject.ParamFlags.READWRITE, 0, 1, 0),
        'hole': GObject.ParamSpec.float('hole', null, null,
            GObject.ParamFlags.READWRITE, 0, 1, 0),
        'spread': GObject.ParamSpec.float('spread', null, null,
            GObject.ParamFlags.READWRITE, 0, 1, 1),
    },
}, class C2SShadeEffect extends Clutter.ShaderEffect {
    _init(params) {
        this._strength = 0;
        this._hole = 0;
        this._spread = 1;
        super._init(params);
        this._size = [1, 1];
        this.setOrigin(0, 0);
        this.setRect({x: 0, y: 0, width: 0, height: 0});
        this._sync();
    }

    vfunc_get_static_snippet() {
        const declarations = `
            uniform vec2 size;
            uniform vec4 rect;
            uniform vec2 origin;
            uniform float strength;
            uniform float hole;
            uniform float radius;
            uniform float ring;`;
        const code = `
            vec2 p = cogl_tex_coord_in[0].xy * size;
            float d = distance (p, origin);
            float a = strength * (1.0 - smoothstep (radius - 160.0, radius + 60.0, d));
            vec2 q = abs (p - rect.xy - rect.zw * 0.5) - rect.zw * 0.5;
            a *= 1.0 - hole * (1.0 - clamp (max (q.x, q.y) + 0.5, 0.0, 1.0));
            float e = (d - radius) / 90.0;
            float light = ring * exp (-e * e);
            cogl_color_out = vec4 (vec3 (light), light + a * (1.0 - light)) * cogl_color_in.a;`;
        const snippet = Cogl.Snippet.new(Cogl.SnippetHook.FRAGMENT, declarations, null);
        snippet.set_replace(code);
        return snippet;
    }

    vfunc_paint_target(node, paintContext) {
        const actor = this.get_actor();
        if (actor && (actor.width !== this._size[0] || actor.height !== this._size[1])) {
            this._size = [actor.width, actor.height];
            this._sync();
        }
        super.vfunc_paint_target(node, paintContext);
    }

    setOrigin(x, y) {
        this._origin = [x, y];
        this.set_uniform_float('origin', 2, [x, y]);
    }

    setRect({x, y, width, height}) {
        this.set_uniform_float('rect', 4, [x, y, width, height]);
        this.queue_repaint();
    }

    _sync() {
        const [w, h] = this._size;
        const [ox, oy] = this._origin;
        const reach = Math.hypot(Math.max(ox, w - ox), Math.max(oy, h - oy)) + 220;
        this.set_uniform_float('size', 2, [w, h]);
        this.set_uniform_float('strength', 1, [this._strength]);
        this.set_uniform_float('hole', 1, [this._hole]);
        this.set_uniform_float('radius', 1, [this._spread * reach]);
        this.set_uniform_float('ring', 1, [this._spread < 1 ? 0.16 * (1 - this._spread) : 0]);
        this.queue_repaint();
    }

    get strength() {
        return this._strength;
    }

    set strength(v) {
        this._strength = v;
        this._sync();
    }

    get hole() {
        return this._hole;
    }

    set hole(v) {
        this._hole = v;
        this._sync();
    }

    get spread() {
        return this._spread;
    }

    set spread(v) {
        this._spread = v;
        this._sync();
    }
});

const IDLE_SHADE = 0.3;
const REGION_SHADE = 0.5;

export const Shade = GObject.registerClass(
class C2SShade extends St.Widget {
    _init(params) {
        super._init(params);
        this._effect = new ShadeEffect();
        this.add_effect_with_name('shade', this._effect);
    }

    appear(x, y, animateSpread) {
        this._effect.setOrigin(x, y);
        if (animateSpread) {
            this._effect.strength = IDLE_SHADE;
            this._effect.spread = 0;
            this.ease_property('@effects.shade.spread', 1, {
                duration: 450,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            });
        } else {
            this._ease('strength', IDLE_SHADE);
        }
    }

    _ease(property, value, duration = FADE_TIME) {
        this.ease_property(`@effects.shade.${property}`, value, {
            duration,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    showRegion(rect) {
        this._effect.setRect(rect);
        this._ease('hole', 1);
        this._ease('strength', REGION_SHADE);
    }

    moveRegion(rect) {
        this._effect.setRect(rect);
    }

    clearRegion() {
        this._ease('hole', 0);
        this._ease('strength', IDLE_SHADE);
    }
});

/** The freehand line. On release it unwinds into the outline of the region. */
export const Stroke = GObject.registerClass({
    Properties: {
        'morph': GObject.ParamSpec.float('morph', null, null,
            GObject.ParamFlags.READWRITE, 0, 1, 0),
    },
}, class C2SStroke extends St.DrawingArea {
    _init(params) {
        this._morph = 0;
        super._init({visible: false, ...params});
        this.points = [];
        this._from = null;
        this._to = null;
    }

    get morph() {
        return this._morph;
    }

    set morph(v) {
        this._morph = v;
        this._relayout();
    }

    begin(x, y) {
        this.remove_all_transitions();
        this._from = this._to = null;
        this._morph = 0;
        this.points = [[x, y]];
        this.opacity = 255;
        this.show();
        this._relayout();
    }

    load(points) {
        this.begin(...points[0]);
        this.points = points.map(p => [...p]);
        this._relayout();
    }

    extend(x, y) {
        const [lx, ly] = this.points[this.points.length - 1];
        if (Math.hypot(x - lx, y - ly) < 2)
            return;
        this.points.push([x, y]);
        this._relayout();
    }

    morphTo(rect, reduced, onComplete) {
        const done = () => {
            this.hide();
            onComplete?.();
        };
        if (reduced || this.points.length < 2) {
            this.ease({opacity: 0, duration: 150, mode: Clutter.AnimationMode.EASE_OUT_QUAD, onComplete: done});
            return;
        }
        this._from = resample(this.points, MORPH_POINTS);
        this._to = outlineFor(this._from, rect);
        this.ease_property('morph', 1, {
            duration: 240,
            mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            onComplete: done,
        });
    }

    vanish() {
        this.ease({
            opacity: 0,
            duration: 150,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this.hide(),
        });
    }

    _current() {
        if (!this._from)
            return this.points;
        const t = this._morph;
        return this._from.map(([x, y], i) => [
            x + (this._to[i][0] - x) * t,
            y + (this._to[i][1] - y) * t,
        ]);
    }

    _relayout() {
        if (!this.points.length)
            return;
        // Only as large as the line itself: repainting the stage for every
        // motion event would be far too slow.
        this._drawn = this._current();
        const b = bounds(this._drawn);
        const pad = 10;
        this._offset = [Math.floor(b.x) - pad, Math.floor(b.y) - pad];
        this.set_position(...this._offset);
        this.set_size(Math.ceil(b.width) + 2 * pad + 1, Math.ceil(b.height) + 2 * pad + 1);
        this.queue_repaint();
    }

    vfunc_repaint() {
        const cr = this.get_context();
        const pts = this._drawn;
        if (pts?.length) {
            cr.translate(-this._offset[0], -this._offset[1]);
            cr.setLineCap(Cairo.LineCap.ROUND);
            cr.setLineJoin(Cairo.LineJoin.ROUND);
            cr.moveTo(...pts[0]);
            if (pts.length === 1)
                cr.lineTo(...pts[0]);
            for (let i = 1; i < pts.length; i++) {
                const [x, y] = pts[i];
                if (i === pts.length - 1) {
                    cr.lineTo(x, y);
                } else {
                    // Smooth through the midpoints; quadratic as cubic.
                    const [nx, ny] = [(x + pts[i + 1][0]) / 2, (y + pts[i + 1][1]) / 2];
                    const [px, py] = i === 1 ? pts[0] : [(pts[i - 1][0] + x) / 2, (pts[i - 1][1] + y) / 2];
                    cr.curveTo(px + (x - px) * 2 / 3, py + (y - py) * 2 / 3,
                        nx + (x - nx) * 2 / 3, ny + (y - ny) * 2 / 3, nx, ny);
                }
            }
            const thin = this._morph;
            cr.setSourceRGBA(0, 0, 0, 0.35 * (1 - thin));
            cr.setLineWidth(8);
            cr.strokePreserve();
            cr.setSourceRGBA(1, 1, 1, 1);
            cr.setLineWidth(4 - 2 * thin);
            cr.stroke();
        }
        cr.$dispose();
    }
});

const EDGE = 10;
const CURSORS = {
    nw: Clutter.CursorType.NW_RESIZE, ne: Clutter.CursorType.NE_RESIZE,
    sw: Clutter.CursorType.SW_RESIZE, se: Clutter.CursorType.SE_RESIZE,
    n: Clutter.CursorType.N_RESIZE, s: Clutter.CursorType.S_RESIZE,
    w: Clutter.CursorType.W_RESIZE, e: Clutter.CursorType.E_RESIZE,
    move: Clutter.CursorType.MOVE,
};

/** The selection rectangle, drawn with the screenshot tool's own styles. */
export const RegionFrame = GObject.registerClass(
class C2SRegionFrame extends St.Widget {
    _init(params) {
        super._init({visible: false, opacity: 0, style_class: 'screenshot-ui-area-selector', ...params});
        this._border = new St.Widget({style_class: 'screenshot-ui-area-indicator-selection'});
        this.add_child(this._border);
        this._handles = {};
        for (const corner of ['nw', 'ne', 'sw', 'se']) {
            this._handles[corner] = new St.Widget({style_class: 'screenshot-ui-area-selector-handle'});
            this._handles[corner].set_pivot_point(0.5, 0.5);
            this.add_child(this._handles[corner]);
        }
        this.rect = null;
    }

    setRect(rect) {
        this.rect = roundRect(rect);
        const {x, y, width, height} = this.rect;
        this._border.set_position(x, y);
        this._border.set_size(width, height);
        for (const [corner, handle] of Object.entries(this._handles)) {
            const size = handle.get_theme_node().get_width() || 24;
            handle.set_position(
                Math.round(corner[1] === 'w' ? x - size / 2 : x + width - size / 2),
                Math.round(corner[0] === 'n' ? y - size / 2 : y + height - size / 2));
        }
    }

    appear(rect, delay, reduced) {
        this.setRect(rect);
        this.remove_all_transitions();
        this.show();
        this.ease({opacity: 255, delay, duration: 100, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        for (const handle of Object.values(this._handles)) {
            handle.remove_all_transitions();
            handle.set_scale(reduced ? 1 : 0, reduced ? 1 : 0);
            handle.ease({
                scale_x: 1, scale_y: 1, delay, duration: 150,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            });
        }
    }

    vanish() {
        this.rect = null;
        this.remove_all_transitions();
        this.ease({
            opacity: 0,
            duration: 100,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this.hide(),
        });
    }

    /** Which part of the frame is under the pointer: a corner, edge, 'move' or null. */
    partAt(px, py) {
        if (!this.rect)
            return null;
        const {x, y, width, height} = this.rect;
        const near = (cx, cy) => Math.hypot(px - cx, py - cy) <= 16;
        if (near(x, y))
            return 'nw';
        if (near(x + width, y))
            return 'ne';
        if (near(x, y + height))
            return 'sw';
        if (near(x + width, y + height))
            return 'se';
        if (!contains(this.rect, px, py, EDGE))
            return null;
        if (py <= y)
            return 'n';
        if (py >= y + height)
            return 's';
        if (px <= x)
            return 'w';
        if (px >= x + width)
            return 'e';
        return 'move';
    }

    cursorFor(part) {
        return CURSORS[part];
    }
});

/** Selected text, one rounded rectangle per line, plus round end handles. */
export const TextHighlight = GObject.registerClass(
class C2STextHighlight extends St.Widget {
    _init(params) {
        super._init(params);
        this._pool = [];
        this._hover = new St.Widget({style_class: 'c2s-text-hover', opacity: 0});
        this.add_child(this._hover);
        this._ends = [0, 1].map(i => {
            const end = new St.Widget({
                style_class: `c2s-text-handle ${i ? 'end' : 'start'}`,
                visible: false,
            });
            this.add_child(end);
            return end;
        });
        this.rects = [];
    }

    hover(line) {
        if (this._hoverLine === line)
            return;
        this._hoverLine = line;
        if (line) {
            this._hover.set_position(line.box.x - 3, line.box.y - 2);
            this._hover.set_size(line.box.width + 6, line.box.height + 4);
        }
        this._hover.ease({
            opacity: line ? 255 : 0,
            duration: 100,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    setRects(rects) {
        this.rects = rects;
        // Lines close together share an edge instead of overlapping.
        const spans = rects.map(r => ({x: r.x - 2, y: r.y - 2, right: r.x + r.width + 2, bottom: r.y + r.height + 2}));
        spans.forEach((b, i) => {
            const a = spans[i - 1];
            if (a && a.y < b.y && a.bottom > b.y && a.x < b.right && b.x < a.right)
                a.bottom = b.y = Math.round((a.bottom + b.y) / 2);
        });
        spans.forEach((s, i) => {
            const actor = this._pool[i] ??= (() => {
                const a = new St.Widget({style_class: 'c2s-text-selection'});
                this.insert_child_below(a, this._ends[0]);
                return a;
            })();
            actor.set_position(Math.round(s.x), Math.round(s.y));
            actor.set_size(Math.round(s.right) - Math.round(s.x), Math.round(s.bottom) - Math.round(s.y));
            actor.show();
        });
        for (let i = rects.length; i < this._pool.length; i++)
            this._pool[i].hide();

        this._ends.forEach(e => (e.visible = rects.length > 0));
        if (rects.length) {
            const first = rects[0];
            const last = rects[rects.length - 1];
            const size = this._ends[0].get_theme_node().get_width() || 18;
            this._ends[0].set_position(Math.round(first.x - 2 - size), Math.round(first.y + first.height + 2));
            this._ends[1].set_position(Math.round(last.x + last.width + 2), Math.round(last.y + last.height + 2));
        }
    }

    /** 0 for the start handle, 1 for the end handle, -1 for neither. */
    handleAt(x, y) {
        return this._ends.findIndex(e => e.visible &&
            contains({x: e.x, y: e.y, width: e.width, height: e.height}, x, y, 6));
    }
});
