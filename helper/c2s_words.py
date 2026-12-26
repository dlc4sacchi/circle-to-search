"""Turn CTC character positions into word boxes that hug the real pixels."""
import cv2
import numpy as np

_DESC = set("gjpqyQąęçşţųįĄĘ()[]{}|/\\@$ß§ţµ")
_COMMA = set(",;„‚")
_LOW = set("acemnorsuvwxząęıа" "+=~<>:-–—·•*«»")
_ACC_LOW = set("áàâäãåćčéèêëěńñňóòôöõőśšşúùûüůűýźżžíìîïğ")
_ACC_CAP = set("ÁÀÂÄÃÅĆČÉÈÊËĚŃÑŇÓÒÔÖÕŐŚŠÚÙÛÜŮŰÝŹŻŽÍÌÎÏİĞЙЇ")
_CYR_LOW = set("авгеёжзийклмнопстхчшъыьэюя")
_CYR_DESC = set("рудфцщ")


def is_cjk(c):
    o = ord(c)
    return 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x20000 <= o <= 0x3FFFF


def is_unspaced(c):
    """Written without spaces, so every character counts as a word.  Korean has spaces."""
    return is_cjk(c) and not 0xAC00 <= ord(c) <= 0xD7AF


def _extent(text):
    """(ink height above baseline, ink depth below) in em for this string in a typical UI font."""
    top = bot = 0.0
    for c in text:
        if c == " ":
            continue
        if is_cjk(c):
            t, d = 0.84, 0.08
        elif c in "-–—=·•~+<>*":
            t, d = 0.5 if c not in "+<>*" else 0.62, -0.1
        elif c in "\"'`’‘“”^°":
            t, d = 0.74, -0.4
        elif c in "._…":
            t, d = 0.1, 0.0 if c != "_" else 0.12
        elif c in _COMMA:
            t, d = 0.12, 0.14
        elif c in _ACC_CAP:
            t, d = 0.93, 0.0
        elif c in _ACC_LOW:
            t, d = 0.76, 0.0
        elif c in "()[]{}|/\\":
            t, d = 0.78, 0.14
        elif c in _CYR_LOW or c in _LOW:
            t, d = 0.55, 0.0
        elif c in _CYR_DESC:
            t, d = 0.55, 0.2
        elif c == "t":
            t, d = 0.68, 0.0
        elif c in "gpqy":
            t, d = 0.55, 0.205
        else:
            t, d = 0.735, 0.0
        if c in _DESC:
            d = max(d, 0.2 if c not in "()[]{}|/\\Q$" else 0.14)
        top, bot = max(top, t), max(bot, d)
    return max(top, 0.1), bot


def ink_map(crop):
    """Per-pixel contrast against the line's background (uint8, H x W)."""
    c = crop.reshape(-1, 3)
    # dominant colour = background: coarse histogram, then the median of the winning bin
    q = (c >> 4).astype(np.int32)
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    top = np.bincount(key, minlength=4096).argmax()
    bg = np.median(c[key == top], axis=0)
    share = np.count_nonzero(np.abs(c.astype(np.int16) - bg.astype(np.int16)).max(1) < 14) / len(c)
    d = np.abs(crop.astype(np.int16) - bg.astype(np.int16)).max(2).astype(np.uint8)
    return d, share


def _flat_text_mask(crop, cx, spaces):
    """Text on a photo: glyphs are the flat colour that is present at characters, absent at spaces."""
    h, w = crop.shape[:2]
    mid = crop[int(h * 0.3):max(int(h * 0.72), int(h * 0.3) + 1)].reshape(-1, 3)
    q = (mid >> 4).astype(np.int32)
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    cnt = np.bincount(key, minlength=4096)
    best, out = 0.35, None
    r = max(1, int(0.14 * h))
    for k in cnt.argsort()[::-1][:6]:
        if cnt[k] < 0.03 * len(key):
            break
        col = np.median(mid[key == k], axis=0)
        m = np.abs(crop.astype(np.int16) - col.astype(np.int16)).max(2) < 48
        cov = m[int(h * 0.25):int(h * 0.75)].mean()
        if not 0.05 < cov < 0.6:
            continue
        c = m[int(h * 0.25):int(h * 0.75)].any(0)
        at = lambda xs: np.mean([c[max(0, int(x) - r):int(x) + r + 1].any() for x in xs]) if len(xs) else 0.0
        blank = 1 - np.mean([c[max(0, int(x) - 1):int(x) + 2].mean() for x in spaces]) if len(spaces) else 0.7
        s = at(cx) * blank * (1 - 0.5 * cov)
        if s > best:
            best, out = s, m
    return out


class Ink:
    """Ink analysis of one text line crop; x/y are crop pixels."""

    def __init__(self, crop, cx=(), spaces=()):
        d, share = ink_map(crop)
        self.h, self.w = d.shape
        peak = float(np.percentile(d, 98.5)) if d.size else 0.0
        self.clean = share > 0.42 and peak > 20      # flat background, text stands out
        self.thr = max(12.0, 0.24 * peak)
        self.d = d
        self.mask = d > self.thr
        # "ink" along the crop's rim (but not a full border line) means scenery, not paper
        rim = max((v for v in (self.mask[:2].mean(), self.mask[-2:].mean()) if v < 0.9), default=0)
        if not self.clean or rim > 0.1:
            m = _flat_text_mask(crop, cx, spaces)
            if m is not None:
                # drop blobs of the same colour that reach the crop's top or bottom: scenery, not glyphs
                n, lab, st, _ = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
                bad = (st[:, 1] <= 0) | (st[:, 1] + st[:, 3] >= self.h) | (st[:, 4] < 4)
                bad[0] = True
                self.mask, self.clean = ~bad[lab], True
        # rules, borders and underlines touching the crop are not glyphs
        long_rows = self.mask.mean(1) > 0.92
        edge = np.zeros(self.h, bool)
        m = max(2, int(self.h * 0.28))
        edge[:m] = edge[-m:] = True
        self.mask[long_rows & edge] = False

    def rows(self, x0, x1):
        """Ink rows (y0, y1) of the densest vertical run inside columns x0..x1."""
        m = self.mask[:, max(0, int(x0)):max(1, int(np.ceil(x1)))]
        if not m.size:
            return None
        r = m.any(1)
        ys = np.flatnonzero(r)
        if not len(ys):
            return None
        # runs of rows, merged over gaps of <=2 rows (accents, dots); keep the run holding most ink
        cnt = m.sum(1)
        lim = max(2, int(round(self.h * 0.14)))
        runs, s, p = [], ys[0], ys[0]
        for y in ys[1:]:
            if y - p > lim:
                runs.append((s, p + 1))
                s = y
            p = y
        runs.append((s, p + 1))
        return max(runs, key=lambda a: cnt[a[0]:a[1]].sum())


def _gap_edges(cols, lo, hi, want):
    """Longest blank run inside [lo, hi); returns (start, end) or None."""
    lo, hi = max(0, int(lo)), min(len(cols), int(np.ceil(hi)))
    if hi - lo < 1:
        return None
    seg = cols[lo:hi]
    blank = np.flatnonzero(~seg)
    if not len(blank):
        return None
    runs = np.split(blank, np.flatnonzero(np.diff(blank) > 1) + 1)
    mid = want - lo
    best = max(runs, key=lambda r: (len(r) - 0.15 * abs((r[0] + r[-1]) / 2 - mid)))
    return lo + int(best[0]), lo + int(best[-1]) + 1


def split_words(chars, centres, crop):
    """chars: decoded characters incl. spaces; centres: x centre of each in crop pixels.

    Returns (text, words, clean, em, baseline) with words = [(text, x0, x1, glue)] in crop pixels."""
    n = len(chars)
    cx = np.asarray(centres, dtype=float)
    sp = np.array([c == " " for c in chars])
    ink = Ink(crop, cx[~sp], cx[sp])
    text0 = "".join(chars)
    band = ink.rows(0, ink.w)
    if ink.clean and band:
        y0, y1 = band
    else:
        y0, y1 = int(ink.h * 0.17), int(np.ceil(ink.h * 0.83))
    top, bot = _extent(text0)
    em = (y1 - y0) / (top + max(bot, 0.0)) if ink.clean and band else ink.h * 0.62 / 0.95
    em = float(np.clip(em, ink.h * 0.45, ink.h * 1.6))
    base = y1 - max(bot, 0.0) * em if ink.clean and band else ink.h * 0.74

    cols = ink.mask[max(0, y0):max(1, y1)].any(0) if ink.clean else None
    if cols is None:
        # busy background: treat low-contrast columns as blank
        prof = cv2.GaussianBlur(ink.d[y0:y1].max(0).astype(np.float32).reshape(1, -1), (3, 1), 0).ravel()
        lo_, hi_ = np.percentile(prof, 10), np.percentile(prof, 90)
        cols = prof > lo_ + 0.42 * (hi_ - lo_)

    # words as index ranges
    ranges, s = [], None
    for i, c in enumerate(chars):
        if c == " ":
            if s is not None:
                ranges.append([s, i])
                s = None
        elif s is None:
            s = i
    if s is not None:
        ranges.append([s, n])
    if not ranges:
        return "", [], ink.clean, em, base

    ranges = _restore_spaces(chars, cx, cols, ranges, em, ink.clean)

    edges = []
    pitch = np.median(np.diff(cx)) if n > 2 else em * 0.5
    for k in range(len(ranges) - 1):
        a, b = ranges[k][1] - 1, ranges[k + 1][0]
        pa = _half(chars[a], pitch, em)
        pb = _half(chars[b], pitch, em)
        g = _gap_edges(cols, cx[a] + 0.2 * pa, cx[b] - 0.2 * pb + 1, (cx[a] + cx[b]) / 2)
        if g is None:
            m = (cx[a] + pa + cx[b] - pb) / 2
            g = (m - 0.1 * em, m + 0.1 * em)
        edges.append(g)
    ink_x = np.flatnonzero(cols)
    first, last = ranges[0][0], ranges[-1][1] - 1
    L = cx[first] - _half(chars[first], pitch, em)
    R = cx[last] + _half(chars[last], pitch, em)
    if len(ink_x):
        L = _outer(cols, cx[first], -1, em, L)
        R = _outer(cols, cx[last], 1, em, R)
    words = []
    for k, (a, b) in enumerate(ranges):
        x0 = L if k == 0 else edges[k - 1][1]
        x1 = R if k == len(ranges) - 1 else edges[k][0]
        # ink edges plus a hair of side bearing, like a native selection highlight
        x0, x1 = x0 - 0.045 * em, x1 + 0.045 * em
        need = (cx[b - 1] - cx[a]) + 0.2 * em
        if x1 - x0 < need:
            x0, x1 = min(x0, cx[a] - 0.1 * em), max(x1, cx[b - 1] + 0.1 * em)
        words.extend(_cjk_split("".join(chars[a:b]), cx[a:b], x0, x1, cols, k > 0))
    text = ""
    for w in words:
        text += w[0] if (w[3] or not text) else " " + w[0]
    return text, words, ink.clean, em, base


def snap_to_gaps(words, crop):
    """Move word edges that are only roughly right to the gaps between the words.

    words: [(text, x0, x1, glue)] in reading order, which may be right to left."""
    d = crop.astype(np.int16)
    d = np.abs(d - np.median(d.reshape(-1, 3), axis=0)).max(2)
    cols = (d > max(24.0, 0.35 * np.percentile(d, 99))).any(0)
    ink = np.flatnonzero(cols)
    if not len(ink) or cols.mean() > 0.97:             # a busy background has no gaps to go by
        return words
    blank = np.flatnonzero(~cols)
    runs = [(int(r[0]), int(r[-1]) + 1) for r in np.split(blank, np.flatnonzero(np.diff(blank) > 1) + 1) if len(r) and ink[0] < r[0] < ink[-1]]
    order = sorted(range(len(words)), key=lambda i: words[i][1] + words[i][2])
    box = [[words[i][1], words[i][2]] for i in order]
    mid = [(a + b) / 2 for a, b in box]
    box[0][0], box[-1][1] = float(ink[0]), float(ink[-1] + 1)
    n = len(box) - 1
    widest = sorted(runs, key=lambda r: r[0] - r[1])
    width = [b - a for a, b in widest] + [0]
    sure = 0 < n <= len(runs) and width[n - 1] >= 1.3 * width[n] + 1      # exactly as many word gaps as expected
    for k, gap in enumerate(sorted(widest[:n]) if sure else ()):
        box[k][1], box[k + 1][0] = map(float, gap)
    for k in range(0 if sure else n):
        want = (box[k][1] + box[k + 1][0]) / 2
        near = [r for r in runs if mid[k] < (r[0] + r[1]) / 2 < mid[k + 1] and abs((r[0] + r[1]) / 2 - want) < 0.7 * len(crop)]
        if near:                                       # letters have gaps too, but narrower ones
            box[k][1], box[k + 1][0] = map(float, max(near, key=lambda r: r[1] - r[0] - 0.15 * abs((r[0] + r[1]) / 2 - want)))
        elif box[k][1] > box[k + 1][0]:
            box[k][1] = box[k + 1][0] = want
    out = list(words)
    for i, (a, b) in zip(order, box):
        if b > a:
            out[i] = (words[i][0], max(0.0, a - 1), min(float(crop.shape[1]), b + 1), words[i][3])
    return out


def _half(c, pitch, em):
    if is_cjk(c):
        return 0.5 * em
    if c in "il.,:;'|!Ij`’‘·":
        return 0.13 * em
    if c in "mwMW@—%":
        return 0.42 * em
    return 0.27 * em


def _outer(cols, c, sign, em, fallback):
    """Walk outwards from the centre of the outermost glyph to where its ink ends."""
    n = len(cols)
    x = int(np.clip(c, 0, n - 1))
    # find ink near the centre first
    r = int(max(2, 0.3 * em))
    near = np.flatnonzero(cols[max(0, x - r):x + r + 1])
    if not len(near):
        return float(np.clip(fallback, 0, n))
    near = near + max(0, x - r)
    x = int(near[np.abs(near - x).argmin()])
    tol = max(2, int(round(0.22 * em)))        # nothing but this line's own ink is expected out here
    limit = 0.8 * em
    last, blank = x, 0
    while 0 <= x < n and abs(x - c) <= limit:
        if cols[x]:
            last, blank = x, 0
        else:
            blank += 1
            if blank > tol:
                break
        x += sign
    return float(last + 1 if sign > 0 else last)


SPACE_EM = 0.5


def _restore_spaces(chars, cx, cols, ranges, em, clean):
    """The recogniser sometimes swallows a space; a clearly word-sized gap brings it back."""
    if not clean or not SPACE_EM:
        return ranges
    adv = np.diff(cx)
    pitch = np.median(adv) if len(adv) else em * 0.5
    mono = len(cx) > 6 and np.percentile(np.abs(adv - np.round(adv / pitch) * pitch), 75) < 0.16 * pitch
    known = []
    for (_, a), (b, _) in zip(ranges, ranges[1:]):
        g = _gap_edges(cols, cx[a - 1], cx[b] + 1, (cx[a - 1] + cx[b]) / 2)
        if g:
            known.append(g[1] - g[0])
    thr = max(4.0, SPACE_EM * em, 0.8 * min(known) if known else 0, 1.15 * pitch if mono else 0)
    out = []
    for a, b in ranges:
        s = a
        for i in range(a, b - 1):
            c, d = chars[i], chars[i + 1]
            if is_cjk(c) or is_cjk(d) or cx[i + 1] - cx[i] < 0.55 * em:
                continue
            g = _gap_edges(cols, cx[i], cx[i + 1] + 1, (cx[i] + cx[i + 1]) / 2)
            if g is None:
                continue
            tight = c in "([{\"'„“./\\-_=<>:|" or d in ".,:;)]}\"'”%/\\-_=<>|" or c.isdigit() and d.isdigit()
            if g[1] - g[0] >= thr * (1.4 if tight else 1.0):
                out.append([s, i + 1])
                s = i + 1
        out.append([s, b])
    return out


def _cjk_split(t, cx, x0, x1, cols, spaced):
    """One entry per CJK character (no spaces there), one per run of anything else."""
    if not any(is_unspaced(c) for c in t):
        return [(t, float(x0), float(x1), False)]
    parts, s = [], 0
    for i in range(1, len(t) + 1):
        if i == len(t) or is_unspaced(t[i]) or is_unspaced(t[i - 1]):
            parts.append((s, i))
            s = i
    cuts = [x0]
    for (a, b), (c, _) in zip(parts, parts[1:]):
        m = (cx[b - 1] + cx[c]) / 2
        r = 0.25 * (cx[c] - cx[b - 1])
        g = _gap_edges(cols, m - r, m + r + 1, m)
        cuts.append((g[0] + g[1]) / 2 if g else m)
    cuts.append(x1)
    return [(t[a:b], float(cuts[k]), float(cuts[k + 1]), k > 0) for k, (a, b) in enumerate(parts)]
