"""Find visually distinct rectangles (photos, thumbnails, cards, avatars, icons) with classic CV.

Screens are painted, not photographed: page and card backgrounds are exact flat colours.
So: take each large flat surface and look at the holes other things punch into it - a hole's
bounding box is the real edge of the photo/card/icon sitting on that surface."""
import cv2
import numpy as np


def _surfaces(img, max_colours):
    """Dominant flat colours, most common first (BGR int arrays)."""
    small = img[::2, ::2]
    flat = np.ones(small.shape[:2], bool)
    d = np.abs(small[:, 1:].astype(np.int16) - small[:, :-1]).max(2) <= 1
    flat[:, 1:] &= d
    d = np.abs(small[1:].astype(np.int16) - small[:-1]).max(2) <= 1
    flat[1:] &= d
    px = small[flat].astype(np.int32)
    if not len(px):
        return []
    key = (px[:, 0] << 16) | (px[:, 1] << 8) | px[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    out = []
    for i in cnt.argsort()[::-1]:
        if cnt[i] < 0.0012 * flat.size or len(out) >= max_colours:
            break
        c = np.array([vals[i] >> 16, (vals[i] >> 8) & 255, vals[i] & 255])
        if all(np.abs(c - o).max() > 4 for o in out):
            out.append(c)
    return out


def _texture(img, x, y, w, h):
    """0..1: how picture-like the content is (many different colours, few flat runs)."""
    c = img[y:y + h, x:x + w]
    step = max(1, int((w * h / 6000) ** 0.5))
    c = c[::step, ::step].reshape(-1, 3).astype(np.int32) >> 4
    n = np.bincount((c[:, 0] << 8) | (c[:, 1] << 4) | c[:, 2], minlength=4096)
    top = np.sort(n)[::-1]
    return float(np.clip(1.15 - top[:2].sum() / max(1, n.sum()), 0, 1))


def _is_text(c):
    """Real text shows mostly its background colour; a busy thumbnail mistaken for text does not."""
    if min(c.shape[:2]) < 4:
        return False
    q = c[::2, ::2].reshape(-1, 3).astype(np.int32) >> 4
    n = np.bincount((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], minlength=4096)
    return np.sort(n)[-2:].sum() > 0.45 * len(q)


def _sides(m):
    """How completely a mask fills each side of its bounding box (corners may be round)."""
    h, w = m.shape
    c = max(2, min(w, h) // 6)
    v = (m[:2, c:w - c].max(0), m[-2:, c:w - c].max(0), m[c:h - c, :2].max(1), m[c:h - c, -2:].max(1))
    return [float(s.mean()) if s.size else 0.0 for s in v]


def _is_object(m):
    """A rectangle (rounded or not) or a disc - not a random patch of scenery."""
    h, w = m.shape
    fill = m.mean()
    return min(_sides(m.astype(np.uint8))) > 0.85 and fill > 0.8 or 0.72 < fill < 0.84 and abs(w - h) <= 0.06 * max(w, h)


def _trim(img, x, y, w, h):
    """Peel off 1-3 px border lines (rows/columns of one constant colour)."""
    flat = lambda v: np.ptp(v[len(v) // 8:len(v) - len(v) // 8].astype(np.int16), axis=0).max() < 4 if len(v) > 8 else False
    for _ in range(3):
        if h > 8 and flat(img[y, x:x + w]):
            y, h = y + 1, h - 1
        if h > 8 and flat(img[y + h - 1, x:x + w]):
            h -= 1
        if w > 8 and flat(img[y:y + h, x]):
            x, w = x + 1, w - 1
        if w > 8 and flat(img[y:y + h, x + w - 1]):
            w -= 1
    return x, y, w, h


def find_regions(img, text_boxes=(), max_colours=18, limit=400, stop=lambda: False):
    """-> [{"box": [x, y, w, h], "score": s}], smallest first."""
    H, W = img.shape[:2]
    if min(H, W) < 24:
        return []
    area = H * W
    tb = np.array([[int(a), int(b), int(np.ceil(c)), int(np.ceil(d))] for a, b, c, d in text_boxes] or np.zeros((0, 4)), int).reshape(-1, 4)
    tb[:, [0, 2]] = tb[:, [0, 2]].clip(0, W)
    tb[:, [1, 3]] = tb[:, [1, 3]].clip(0, H)
    tb = tb[[_is_text(img[y0:y1, x0:x1]) for x0, y0, x1, y1 in tb]] if len(tb) else tb
    text = np.zeros((H, W), np.uint8)
    for x0, y0, x1, y1 in tb:
        text[y0:y1, x0:x1] = 1
    tint = cv2.integral(text)
    tsum = lambda x, y, w, h: tint[y + h, x + w] - tint[y, x + w] - tint[y + h, x] + tint[y, x]
    kernel = np.ones((3, 3), np.uint8)
    found, sheets, holes = [], [], []

    def add(x, y, w, h, fill, bonus=0.0):
        if w < 14 or h < 14 or w * h > 0.92 * area or max(w, h) > 24 * min(w, h):
            return
        cover = tsum(x, y, w, h) / (w * h)
        tex = _texture(img, x, y, w, h)
        if cover > 0.62 and tex < 0.55 or h < 40 and cover > 0.4 and tex < 0.5:       # just words
            return
        size = min(1.0, (w * h) ** 0.5 / 90)
        found.append([x, y, w, h, 0.30 * min(1, fill) + 0.35 * tex + 0.2 * size + 0.15 * (1 - cover) + bonus])

    def surface(x, y, surf, smooth):
        """Use one background area (mask `surf` at x, y): the area itself and the holes in it."""
        h, w = surf.shape
        # words lying directly on this surface are part of it
        for t in tb[(tb[:, 0] < x + w) & (tb[:, 2] > x) & (tb[:, 1] < y + h) & (tb[:, 3] > y)]:
            X0, Y0, X1, Y1 = max(0, t[0] - x), max(0, t[1] - y), min(w, t[2] - x), min(h, t[3] - y)
            rim = np.concatenate([surf[Y0, X0:X1], surf[Y1 - 1, X0:X1], surf[Y0:Y1, X0], surf[Y0:Y1, X1 - 1]])
            if rim.mean() > 0.55:
                surf[Y0:Y1, X0:X1] = 1
        # the surface itself (card, bubble, panel) when its outline is a filled rectangle
        # (holes inside do not matter, and its edge excludes any soft drop shadow)
        if min(_sides(surf)) > (0.9 if smooth else 0.8):
            add(x, y, w, h, 1.0, 0.12)
            sheets.append((x, y, w, h))
        hole = cv2.morphologyEx(cv2.copyMakeBorder(1 - surf, 4, 4, 4, 4, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE, kernel, iterations=2)[4:-4, 4:-4]
        k, hl, hs, _ = cv2.connectedComponentsWithStats(hole, connectivity=8)
        for j in range(1, k):
            hx, hy, hw, hh, ha = (int(v) for v in hs[j])
            if hw < 14 or hh < 14 or ha < 0.35 * hw * hh:
                continue
            touches = (hx == 0 and x > 0) + (hy == 0 and y > 0) + (hx + hw == w and x + w < W) + (hy + hh == h and y + h < H)
            if touches > 1 and ha < 0.9 * hw * hh:       # the world outside this surface
                continue
            if smooth and not _is_object(hl[hy:hy + hh, hx:hx + hw] == j):
                continue
            add(x + hx, y + hy, hw, hh, ha / (hw * hh))
            holes.append((x + hx, y + hy, hw, hh))

    gradient = 0
    for colour in _surfaces(img, max_colours):
        if stop():
            return []
        lo, hi = np.clip(colour - 3, 0, 255).astype(float), np.clip(colour + 3, 0, 255).astype(float)
        m = cv2.inRange(img, tuple(lo), tuple(hi))
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
        for i in np.flatnonzero(st[:, cv2.CC_STAT_AREA] > 0.0016 * area):
            x, y, w, h, a = (int(v) for v in st[i])
            if i == 0 or min(w, h) < 24:
                continue
            surf = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            exact = np.abs(img[y:y + h:3, x:x + w:3].astype(np.int16) - colour).max(2)[surf[::3, ::3] > 0]
            if not len(exact) or np.median(exact) > 1 or (exact <= 1).mean() <= 0.6:
                gradient += a                      # a band of a gradient has no edges of its own
                continue
            surface(x, y, surf, False)
    # Gradients and blurred wallpapers: one smooth area, bounded by real edges instead of by colour
    if gradient > 0.004 * area and not stop():
        calm = np.ones((H, W), np.uint8)
        calm[:, 1:] &= cv2.inRange(cv2.absdiff(img[:, 1:], img[:, :-1]), (0, 0, 0), (3, 3, 3))
        calm[1:] &= cv2.inRange(cv2.absdiff(img[1:], img[:-1]), (0, 0, 0), (3, 3, 3))
        n, lab, st, _ = cv2.connectedComponentsWithStats(calm, connectivity=4)
        for i in np.flatnonzero(st[:, cv2.CC_STAT_AREA] > 0.004 * area):
            x, y, w, h, a = (int(v) for v in st[i])
            if i and min(w, h) >= 24:
                surface(x, y, (lab[y:y + h, x:x + w] == i).astype(np.uint8), True)
    # a card = picture + caption sheet: what the sheet leaves free is the picture
    for hx, hy, hw, hh in holes:
        if hw < 60 or hh < 60:
            continue
        for x, y, w, h in sheets:
            if x < hx - 1 or y < hy - 1 or x + w > hx + hw + 1 or y + h > hy + hh + 1:
                continue
            if w > hw - 8:
                parts = ((hx, hy, hw, y - hy), (hx, y + h, hw, hy + hh - y - h))
            elif h > hh - 8:
                parts = ((hx, hy, x - hx, hh), (x + w, hy, hx + hw - x - w, hh))
            else:
                continue
            for a, b, c, d in parts:
                if min(c, d) >= 28 and tsum(a, b, c, d) < 0.35 * c * d:
                    a, b, c, d = _trim(img, a, b, c, d)
                    if min(c, d) >= 24 and _texture(img, a, b, c, d) > 0.12:
                        add(a, b, c, d, 1.0, 0.05)
    return _rank(found, limit)


def _rank(found, limit):
    if not found:
        return []
    f = np.array(sorted(found, key=lambda r: -r[4]), float)
    keep = []
    for r in f:
        if keep:
            k = np.array(keep)
            ix = np.minimum(k[:, 0] + k[:, 2], r[0] + r[2]) - np.maximum(k[:, 0], r[0])
            iy = np.minimum(k[:, 1] + k[:, 3], r[1] + r[3]) - np.maximum(k[:, 1], r[1])
            inter = np.clip(ix, 0, None) * np.clip(iy, 0, None)
            near = np.maximum(np.abs(k[:, :2] - r[:2]), np.abs(k[:, :2] + k[:, 2:4] - r[:2] - r[2:4])).max(1)
            if (inter / (k[:, 2] * k[:, 3] + r[2] * r[3] - inter)).max() > 0.93 or near.min() <= min(8, 0.1 * min(r[2:4])):
                continue
        keep.append(r)
        if len(keep) >= limit:
            break
    keep.sort(key=lambda r: r[2] * r[3])
    return [{"box": [int(v) for v in r[:4]], "score": round(float(np.clip(r[4], 0, 1)), 2)} for r in keep]
