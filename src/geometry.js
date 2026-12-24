// Pure helpers: no Shell imports, so they can be tested with plain gjs.
// Rectangles are {x, y, width, height}; points are [x, y].

export function bounds(points) {
    let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    for (const [x, y] of points) {
        x1 = Math.min(x1, x);
        y1 = Math.min(y1, y);
        x2 = Math.max(x2, x);
        y2 = Math.max(y2, y);
    }
    return {x: x1, y: y1, width: x2 - x1, height: y2 - y1};
}

export function contains(r, x, y, margin = 0) {
    return x >= r.x - margin && x <= r.x + r.width + margin &&
        y >= r.y - margin && y <= r.y + r.height + margin;
}

export function intersection(a, b) {
    const x = Math.max(a.x, b.x);
    const y = Math.max(a.y, b.y);
    const width = Math.min(a.x + a.width, b.x + b.width) - x;
    const height = Math.min(a.y + a.height, b.y + b.height) - y;
    return width > 0 && height > 0 ? {x, y, width, height} : null;
}

export function area(r) {
    return r ? r.width * r.height : 0;
}

export function union(rects) {
    return bounds(rects.flatMap(r => [[r.x, r.y], [r.x + r.width, r.y + r.height]]));
}

/** Move and, if needed, shrink `r` so that it lies inside `limits`. */
export function clampRect(r, limits) {
    const width = Math.min(r.width, limits.width);
    const height = Math.min(r.height, limits.height);
    return {
        x: Math.clamp?.(r.x, limits.x, limits.x + limits.width - width) ??
            Math.min(Math.max(r.x, limits.x), limits.x + limits.width - width),
        y: Math.clamp?.(r.y, limits.y, limits.y + limits.height - height) ??
            Math.min(Math.max(r.y, limits.y), limits.y + limits.height - height),
        width, height,
    };
}

/** Grow `r` around its centre to at least `min` on both sides. */
export function atLeast(r, min) {
    const width = Math.max(r.width, min);
    const height = Math.max(r.height, min);
    return {
        x: r.x - (width - r.width) / 2,
        y: r.y - (height - r.height) / 2,
        width, height,
    };
}

export function roundRect(r) {
    const x = Math.round(r.x);
    const y = Math.round(r.y);
    return {
        x, y,
        width: Math.round(r.x + r.width) - x,
        height: Math.round(r.y + r.height) - y,
    };
}

/**
 * Whether a freehand path is a deliberate loop around something, as opposed to
 * a text selection drag. Used to turn a drag that started on text into a
 * circle: it has to be tall, turn most of the way round, and come back.
 */
export function isLoop(points, minHeight) {
    if (points.length < 12)
        return false;
    const b = bounds(points);
    if (b.height < minHeight || b.width < minHeight)
        return false;

    const [sx, sy] = points[0];
    const [ex, ey] = points[points.length - 1];
    if (Math.hypot(ex - sx, ey - sy) > 0.35 * Math.hypot(b.width, b.height))
        return false;

    const cx = b.x + b.width / 2;
    const cy = b.y + b.height / 2;
    let turned = 0;
    let last = Math.atan2(sy - cy, sx - cx);
    for (const [x, y] of points) {
        const a = Math.atan2(y - cy, x - cx);
        let d = a - last;
        if (d > Math.PI)
            d -= 2 * Math.PI;
        else if (d < -Math.PI)
            d += 2 * Math.PI;
        turned += d;
        last = a;
    }
    return Math.abs(turned) > 1.5 * Math.PI;
}

/**
 * The object a rough stroke was meant for, or null. An object matches when the
 * stroke mostly covers it and isn't much larger than it.
 */
export function snapStroke(stroke, objects) {
    let best = null;
    let bestScore = 0.5;
    for (const o of objects) {
        const inter = area(intersection(stroke, o));
        if (!inter)
            continue;
        const covered = inter / area(o);
        const iou = inter / (area(stroke) + area(o) - inter);
        if (covered < 0.72)
            continue;
        // Hand-drawn loops overshoot, so reward full coverage over tightness.
        const score = 0.65 * iou + 0.35 * covered;
        if (iou > 0.3 && score > bestScore) {
            best = o;
            bestScore = score;
        }
    }
    return best;
}

/** The smallest object under a point, ignoring near-fullscreen ones. */
export function objectAt(x, y, objects, limits) {
    let best = null;
    for (const o of objects) {
        if (!contains(o, x, y) || Math.min(o.width, o.height) < 24)
            continue;
        if (area(o) > 0.7 * area(limits))
            continue;
        if (!best || area(o) < area(best))
            best = o;
    }
    return best;
}

/** `n` points spaced evenly along a polyline. */
export function resample(points, n) {
    if (points.length === 1)
        return Array.from({length: n}, () => [...points[0]]);
    const cumulative = [0];
    for (let i = 1; i < points.length; i++) {
        cumulative.push(cumulative[i - 1] + Math.hypot(
            points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    }
    const total = cumulative[cumulative.length - 1] || 1;
    const out = [];
    let j = 1;
    for (let i = 0; i < n; i++) {
        const target = total * i / (n - 1);
        while (j < points.length - 1 && cumulative[j] < target)
            j++;
        const span = cumulative[j] - cumulative[j - 1] || 1;
        const t = Math.min(1, Math.max(0, (target - cumulative[j - 1]) / span));
        out.push([
            points[j - 1][0] + (points[j][0] - points[j - 1][0]) * t,
            points[j - 1][1] + (points[j][1] - points[j - 1][1]) * t,
        ]);
    }
    return out;
}

/**
 * Points on the outline of `rect` for each point of a resampled stroke, going
 * round in the same direction and starting closest to where the stroke began,
 * so a loop unwinds into the rectangle instead of folding through itself.
 */
export function outlineFor(stroke, rect) {
    const n = stroke.length;
    let signed = 0;
    for (let i = 0; i < n; i++) {
        const [x1, y1] = stroke[i];
        const [x2, y2] = stroke[(i + 1) % n];
        signed += x1 * y2 - x2 * y1;
    }
    const {x, y, width, height} = rect;
    const corners = [[x, y], [x + width, y], [x + width, y + height], [x, y + height], [x, y]];
    if (signed < 0)
        corners.reverse();
    const ring = resample(corners, n);
    let start = 0;
    let best = Infinity;
    for (let i = 0; i < n; i++) {
        const d = Math.hypot(ring[i][0] - stroke[0][0], ring[i][1] - stroke[0][1]);
        if (d < best) {
            best = d;
            start = i;
        }
    }
    return Array.from({length: n}, (_, i) => ring[(start + i) % n]);
}

/** Where to put a `width`×`height` bar next to `target` without leaving `limits`. */
export function placeBar(target, width, height, limits, gap, margin = 12) {
    const minX = limits.x + margin;
    const maxX = limits.x + limits.width - margin - width;
    const x = Math.max(minX, Math.min(maxX, target.x + target.width / 2 - width / 2));
    const below = target.y + target.height + gap;
    const above = target.y - gap - height;
    let y;
    if (below + height <= limits.y + limits.height - margin)
        y = below;
    else if (above >= limits.y + margin)
        y = above;
    else
        y = Math.min(target.y + target.height, limits.y + limits.height) - height - gap;
    return {x: Math.round(x), y: Math.round(y)};
}
