"""Pure geometry: text-line boxes -> merged lines, paragraph blocks, reading order."""
import cv2
import numpy as np


def merge_row_fragments(boxes, gap_em=0.9, blocked=None):
    """Join detector fragments that sit on one row with only a word gap between them.

    boxes: list of [x0, y0, x1, y1]; returns the same shape."""
    boxes = sorted((list(b) for b in boxes), key=lambda b: b[0])
    out = []
    for b in boxes:
        h = b[3] - b[1]
        best = None
        for o in out:
            oh = o[3] - o[1]
            if min(h, oh) < 0.62 * max(h, oh):
                continue
            ov = min(b[3], o[3]) - max(b[1], o[1])
            gap = b[0] - o[2]
            if ov > 0.7 * min(h, oh) and -0.8 * h < gap < gap_em * min(h, oh) * 0.8:
                if (best is None or gap < b[0] - best[2]) and not (blocked and gap > 2 and blocked(o[2], b[0], max(b[1], o[1]), min(b[3], o[3]))):
                    best = o
        if best is None:
            out.append(b)
        else:
            best[1], best[3] = min(best[1], b[1]), max(best[3], b[3])
            best[2] = max(best[2], b[2])
    return out


def assign_panes(img, boxes):
    """Which background each line sits on: a sidebar, a card and a page get different numbers.

    Backgrounds are areas without edges, so panes end where the colour steps or a border runs;
    gradients and wallpapers seen through a panel stay whole.  0 means unknown."""
    if not boxes:
        return []
    H, W = img.shape[:2]
    flat = np.ones((H, W), np.uint8)
    calm = lambda a, b: cv2.inRange(cv2.absdiff(a, b), (0, 0, 0), (2, 2, 2))
    flat[:, 1:] &= calm(img[:, 1:], img[:, :-1])
    flat[1:] &= calm(img[1:], img[:-1])
    _, lab, st, _ = cv2.connectedComponentsWithStats(flat, connectivity=4)
    out = []
    for x0, y0, x1, y1 in boxes:
        h = y1 - y0
        m = max(3, int(0.3 * h))
        a, b, t, u = max(0, int(x0) - m), min(W, int(x1) + m), max(0, int(y0) - m), min(H, int(y1) + m)
        rim = np.concatenate([lab[t, a:b], lab[u - 1, a:b], lab[t:u, a], lab[t:u, b - 1]])
        rim = rim[rim > 0]
        k = np.bincount(rim).argmax() if len(rim) else 0
        # a pane is bigger than the line it holds; anything else is a hole in a letter or a picture
        out.append(int(k) if k and st[k, cv2.CC_STAT_AREA] > 2 * h * h else 0)
    return out


def border_between(img):
    """-> separators(x0, y0, x1, y1): does a horizontal line or colour step cross this gap?"""
    def test(x0, y0, x1, y1):
        x0, x1 = max(0, int(x0)), min(img.shape[1], int(x1))
        y0, y1 = max(0, int(y0) - 2), min(img.shape[0], int(y1) + 2)
        if x1 - x0 < 8 or y1 - y0 < 2:
            return False
        gap = img[y0:y1, x0:x1:max(1, (x1 - x0) // 64)].astype(np.int16)
        return bool(((np.abs(np.diff(gap, axis=0)).max(2) > 2).mean(1) > 0.9).any())
    return test


def assign_blocks(boxes, separators=None):
    """Group line boxes into paragraphs/columns; returns block ids in reading order.

    separators(x0, y0, x1, y1) -> bool may veto a join (a visible border between lines)."""
    n = len(boxes)
    if not n:
        return []
    b = np.asarray(boxes, dtype=float)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    h = b[:, 3] - b[:, 1]
    order = np.argsort(b[:, 1])
    for ai, i in enumerate(order):
        # nearest line below that overlaps horizontally; only direct neighbours are joined
        cands = []
        for j in order[ai + 1:]:
            if b[j, 1] > b[i, 3] + 1.2 * h[i]:
                break
            ov = min(b[i, 2], b[j, 2]) - max(b[i, 0], b[j, 0])
            if ov <= 0 or b[j, 1] < (b[i, 1] + b[i, 3]) / 2:
                continue
            cands.append((b[j, 1], -ov, j))
        if not cands:
            continue
        cands.sort()
        first = cands[0][0]
        same_row = [c for c in cands if c[0] < first + 0.6 * h[i]]
        if len(same_row) > 1:      # one line above several columns: not a paragraph
            continue
        j = same_row[0][2]
        hi, hj = h[i], h[j]
        if min(hi, hj) < 0.76 * max(hi, hj):
            continue
        gap = b[j, 1] - b[i, 3]
        left = abs(b[i, 0] - b[j, 0]) < 1.0 * hi
        centre = abs(b[i, 0] + b[i, 2] - b[j, 0] - b[j, 2]) < 1.2 * hi
        right = abs(b[i, 2] - b[j, 2]) < 0.6 * hi
        ov = min(b[i, 2], b[j, 2]) - max(b[i, 0], b[j, 0])
        mostly = ov > 0.6 * min(b[i, 2] - b[i, 0], b[j, 2] - b[j, 0])
        limit = 0.55 if left else 0.45 if (centre or right) else 0.3 if mostly else -1
        if gap > limit * max(hi, hj):
            continue
        if separators and gap > 1 and separators(max(b[i, 0], b[j, 0]), b[i, 3], min(b[i, 2], b[j, 2]), b[j, 1]):
            continue
        parent[find(j)] = find(i)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    rects = []
    for g in [part for g in groups.values() for part in _split_at_wide_gaps(b, g)]:
        r = b[g]
        rects.append((r[:, 0].min(), r[:, 1].min(), r[:, 2].max(), r[:, 3].max(), g))
    ids = [0] * n
    for k, idx in enumerate(_xy_order(rects)):
        for i in rects[idx][4]:
            ids[i] = k
    return ids


def _split_at_wide_gaps(b, group):
    """Paragraphs set close together: a step clearly larger than the line spacing starts a new one."""
    if len(group) < 3:
        return [group]
    group = sorted(group, key=lambda i: b[i, 1])
    mid = (b[group, 1] + b[group, 3]) / 2
    step = np.diff(mid)
    usual = step[step > 0.5 * np.median(b[group, 3] - b[group, 1])]
    if not len(usual):
        return [group]
    out = [[group[0]]]
    for i, d in zip(group[1:], step):
        if d > 1.25 * usual.min() + 1:
            out.append([])
        out[-1].append(i)
    return out


def _xy_order(rects):
    """Recursive XY-cut reading order of rectangles."""
    out = []

    def split(items, axis):
        lo, hi = axis, axis + 2
        items = sorted(items, key=lambda i: rects[i][lo])
        parts, end = [[items[0]]], rects[items[0]][hi]
        for i in items[1:]:
            if rects[i][lo] >= end - 1:
                parts.append([i])
            else:
                parts[-1].append(i)
            end = max(end, rects[i][hi])
        return parts

    def widest_gap(parts, axis):
        g, end = 0, None
        for p in parts:
            lo = min(rects[i][axis] for i in p)
            if end is not None:
                g = max(g, lo - end)
            end = max([end or 0] + [rects[i][axis + 2] for i in p])
        return g

    def rec(items, depth=0):
        if len(items) == 1 or depth > 40:
            out.extend(sorted(items, key=lambda i: (rects[i][1], rects[i][0])))
            return
        rows, cols = split(items, 1), split(items, 0)
        if len(rows) == 1 and len(cols) == 1:
            out.extend(sorted(items, key=lambda i: (rects[i][1], rects[i][0])))
            return
        # columns win when their gutter is clearly wider than the row spacing
        use_cols = len(cols) > 1 and (len(rows) == 1 or widest_gap(cols, 0) > 1.3 * widest_gap(rows, 1))
        for p in (cols if use_cols else rows):
            rec(p, depth + 1)

    if rects:
        rec(list(range(len(rects))))
    return out
