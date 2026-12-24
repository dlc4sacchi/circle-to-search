#!/usr/bin/env python3
"""Edit the takes into the film: cut.py WORK_DIR OUT.mp4 [--tall] [--draft] [--range FROM,TO] [--at S,S,…]

The camera is a spring that follows the pointer. The pointer, the clicks and the keys are
drawn here from what record.py wrote down, so they stay sharp however close the camera gets."""
import json, math, os, subprocess, sys
import cv2
import numpy as np

cv2.setNumThreads(6)
V, OUT = sys.argv[1:3]
TALL, DRAFT = "--tall" in sys.argv, "--draft" in sys.argv
STILLS = [float(s) for s in sys.argv[sys.argv.index("--at") + 1].split(",")] if "--at" in sys.argv else None
W, H = (1080, 1920) if TALL else (1920, 1080)
FPS = 60
CY = H / 2 if not TALL else 1130          # where the middle of the view is; above it are the words
DW, DH = 1920, 1080                     # the desktop, in its own units; recorded at twice that
ART = json.load(open(f"{V}/art{'-tall' if TALL else ''}/art.json"))
png = lambda n: cv2.imread(f"{V}/art{'-tall' if TALL else ''}/{n}", cv2.IMREAD_UNCHANGED)


def rgba(name):
    """Colours multiplied by their opacity, both 0…1, ready to lay over something."""
    i = png(name).astype(np.float32) / 255
    i[..., :3] *= i[..., 3:]
    return i


clamp = lambda v, a, b: max(a, min(b, v))
lerp = lambda a, b, t: a + (b - a) * t
ease = lambda t: (lambda t: t * t * t * (10 + t * (6 * t - 15)))(clamp(t, 0, 1))


def spring(t, w=11, z=.72):
    """0 to 1 with a little overshoot, starting at t = 0."""
    if t <= 0:
        return 0.
    d = w * math.sqrt(1 - z * z)
    return 1 - math.exp(-z * w * t) * (math.cos(d * t) + z * w / d * math.sin(d * t))


# ---------------------------------------------------------------- the takes

class Take:
    def __init__(self, name):
        self.path = f"{V}/takes/{name}.mkv"
        r = json.load(open(f"{V}/takes/{name}.json"))
        self.pts = np.array([float(l.strip().strip(",")) for l in open(f"{V}/takes/{name}.pts") if l.strip()])
        off = r["flash"] / 1000 - (r["mark"] if "mark" in r else self.flash())
        self.events = [(e[0] / 1000 - off, e[1], e[2:]) for e in r["events"]]
        p = np.array(r["pointer"])
        self.pt, self.px, self.py = p[:, 0] / 1000 - off, p[:, 1], p[:, 2]
        self.cap, self.next, self.held = None, 0, {}

    def flash(self):
        """When the magenta mark that ties the video to the log can be seen."""
        cap = cv2.VideoCapture(self.path)
        for t in self.pts:
            b, g, r = cap.read()[1][1000, 1900]
            if b > 200 and g < 60 and r > 200:
                return t

    def when(self, kind, n=0):
        return [t for t, k, _ in self.events if k == kind][n]

    def pointer(self, t):
        return np.interp(t, self.pt, self.px), np.interp(t, self.pt, self.py)

    def frame(self, t):
        """The picture on screen at that moment, at full and at half size."""
        i = max(0, int(np.searchsorted(self.pts, t + 1e-4)) - 1)
        if i in self.held:
            return self.held[i]
        if self.cap is None or i < self.next - 1:
            self.cap, self.next = cv2.VideoCapture(self.path), 0
        while self.next <= i:
            self.cap.grab()
            self.next += 1
        ok, f = self.cap.retrieve()
        while len(self.held) >= 4:
            self.held.pop(next(iter(self.held)))
        self.held[i] = f, cv2.resize(f, (DW, DH), interpolation=cv2.INTER_AREA)
        return self.held[i]


# ---------------------------------------------------------------- one scene

class Scene:
    """parts: (from, to, speed) pieces of the take, one after the other. shots: (time, zoom, focus,
    how much to follow the pointer, tilt) with times in the scene's own seconds."""
    FADE = .16

    def __init__(self, take, title, parts, shots, taps=(), kinds=None, tail=.5):
        self.take, self.title, self.parts, self.tail = take, title, parts, tail
        self.length = sum((b - a) / s for a, b, s in parts)
        self.page = next(b[0] for a, b in zip(parts, parts[1:]) if abs(b[0] - a[1]) > .01)
        self.kinds = kinds or [(t, k[0]) for t, e, k in take.events if e == "cursor"]
        self.taps = [self.out(t) for t in taps]
        self.shots = [(t if isinstance(t, (int, float)) else t(self), *rest) for t, *rest in shots(self)]
        self._path()
        self._camera()

    def out(self, src):
        """When something in the take happens in the scene."""
        at = 0
        for a, b, s in self.parts:
            if src <= b:
                return at + max(0, src - a) / s
            at += (b - a) / s
        return at

    def src(self, t):
        for i, (a, b, s) in enumerate(self.parts):
            d = (b - a) / s
            if t < d or i == len(self.parts) - 1:
                return a + max(0, t) * s, i, t
            t -= d

    def _path(self):
        """Where the pointer is, 240 times a second, gliding over the cuts."""
        self.rate = 240
        n = int((self.length + 2) * self.rate)
        self.track = np.zeros((n, 2))
        last, offset, at = None, np.zeros(2), 0
        for k in range(n):
            s, i, _ = self.src(k / self.rate)
            p = np.array(self.take.pointer(s))
            if last is not None and i != last:
                offset, at = self.track[k - 1] - p, k
            last = i
            self.track[k] = p + offset * (1 - ease((k - at) / self.rate / .55))

    def pointer(self, t):
        f = clamp(t * self.rate, 0, len(self.track) - 1.001)
        k = int(f)
        return self.track[k] * (1 - (f - k)) + self.track[k + 1] * (f - k)

    def _camera(self):
        n = int((self.length + 1.5) * self.rate)
        self.cam = np.zeros((n, 5))         # log zoom, x, y, tilt x, tilt y
        state = speed = soft = None
        for k in range(n):
            t = k / self.rate
            _, zoom, focus, follow, tilt, *rest = [s for s in self.shots if s[0] <= t + 1e-6][-1]
            w = rest[0] if rest else 6.6
            x, y = focus
            px, py = self.pointer(t + .22)
            x, y = lerp(x, px, follow), lerp(y, py, follow)
            if TALL and zoom > .1:          # the full height stays in view, and the camera goes left and right
                zoom, y = .56 if zoom < 1.2 else clamp(zoom * .72, 1.16, 1.34), 540
            if zoom * DW >= W:
                x = clamp(x, W / 2 / zoom + 6, DW - W / 2 / zoom - 6)
            if zoom * DH >= H:
                y = clamp(y, H / 2 / zoom + 6, DH - H / 2 / zoom - 6)
            aim = np.array([math.log(zoom), x, y, *tilt])
            if state is None:
                state, speed, soft = aim.copy(), aim * 0, aim.copy()
            soft += (aim - soft) * (1 - math.exp(-16 / self.rate))
            speed += (w * w * (soft - state) - 2 * w * speed) / self.rate
            state = state + speed / self.rate
            self.cam[k] = state
            # lean a little into the movement
            self.cam[k, 4] += clamp(speed[1] * math.exp(state[0]) / 1500, -1, 1) * 1.6

    def view(self, t, shift=(0, 0)):
        """The matrix that takes the desktop to the picture."""
        f = clamp(t * self.rate, 0, len(self.cam) - 1.001)
        k = int(f)
        lz, x, y, rx, ry = self.cam[k] * (1 - (f - k)) + self.cam[k + 1] * (f - k)
        z, rx, ry = math.exp(lz), math.radians(rx), math.radians(ry)
        move = np.array([[z, 0, -x * z], [0, z, -y * z], [0, 0, 1.]])
        r = np.array([[math.cos(ry), math.sin(ry) * math.sin(rx)], [0, math.cos(rx)],
                      [-math.sin(ry), math.cos(ry) * math.sin(rx)]])
        d = 2600.
        turn = np.array([[d * r[0, 0], d * r[0, 1], 0], [d * r[1, 0], d * r[1, 1], 0], [-r[2, 0], -r[2, 1], d]])
        put = np.array([[1, 0, W / 2 + shift[0]], [0, 1, CY + shift[1]], [0, 0, 1.]])
        return put @ turn @ move, z

    def picture(self, t, z):
        """What the desktop shows, with a quick fade over each cut, and its scale."""
        s, i, into = self.src(t)
        full, half = self.take.frame(s)
        level = z < .98
        img = half if level else full
        if i and into < self.FADE and abs(self.parts[i][0] - self.parts[i - 1][1]) > .01:
            if getattr(self, "_before", (None,))[0] != i:
                self._before = i, [f.copy() for f in self._last]
            old = self._before[1][1 if level else 0]
            a = ease(into / self.FADE)
            img = cv2.addWeighted(img, a, old, 1 - a, 0)
        else:
            self._last = full, half
        return img, 1. if level else 2.

    def draw(self, canvas, t, shift, extra):
        m, z = self.view(t, shift)
        img, k = self.picture(t, z)
        corners = m @ np.array([[0, DW, DW, 0], [0, 0, DH, DH], [1, 1, 1, 1.]])
        corners = corners[:2] / corners[2]
        if corners[0].max() < 0 or corners[0].min() > W:
            return
        inside = all(cv2.pointPolygonTest(corners.T.astype(np.float32).reshape(-1, 1, 2), c, True) > 26 * z
                     for c in ((0, 0), (W, 0), (W, H), (0, H)))
        warp = m @ np.diag([1 / k, 1 / k, 1])
        out = cv2.warpPerspective(img, warp, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if inside:
            canvas[:] = out
        else:
            q = SHADOW_Q
            sh = cv2.warpPerspective(SHADOW, np.diag([.25, .25, 1]) @ m @ np.array([[q, 0, -SHADOW_M], [0, q, -SHADOW_M], [0, 0, 1.]]),
                                     (W // 4, H // 4), flags=cv2.INTER_LINEAR)
            sh = cv2.resize(sh, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32) * (.62 / 255)
            a = cv2.warpPerspective(MASK, m, (W, H), flags=cv2.INTER_LINEAR).astype(np.float32) / 255
            under = cv2.blendLinear(canvas, BLACK, 1 - sh, sh)
            canvas[:] = cv2.blendLinear(out, under, a, 1 - a)
        self._marks(canvas, t, m, z)

    def _marks(self, canvas, t, m, z):
        def place(p):
            q = m @ np.array([p[0], p[1], 1.])
            return q[:2] / q[2]
        for tap in self.taps:
            a = (t - tap) / .5
            if 0 <= a < 1:
                x, y = place(self.pointer(tap))
                ring(canvas, x, y, z * (8 + 30 * (1 - (1 - a) ** 3)), z * 2.6 * (1 - a) + .6, .75 * (1 - a) ** 1.5)
        s = self.src(t)[0]
        kind = [k for at, k in [(-9e9, 0), *self.kinds] if at <= s][-1] if s < self.page else 0
        name = f"pointer-{kind}"
        if name not in SPRITES:
            name = "pointer-0"
        press = 0.
        for at, e, _ in self.take.events:
            if e == "down":
                o = self.out(at)
                up = self.out(next(u for u, f, _ in self.take.events if f == "up" and u > at))
                press = max(press, ease((t - o) / .09) * (1 - ease((t - max(up, o + .11)) / .2)))
        x, y = place(self.pointer(t))
        k = 24 * (1.75 if TALL else 1.5) * z ** .85 / ART[name]["size"] * (1 - .17 * press)
        stamp(canvas, SPRITES[name], x, y, k, ART[name]["hot"])


def region(canvas, x0, y0, x1, y1):
    x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(x1) + 1), min(H, int(y1) + 1)
    return (canvas[y0:y1, x0:x1], x0, y0) if x1 > x0 and y1 > y0 else (None, 0, 0)


def stamp(canvas, sprite, x, y, k, hot=(0, 0), alpha=1.):
    """Lay a picture over the canvas, `hot` of it at x, y, at any scale and between pixels."""
    h, w = sprite.shape[:2]
    left, top = x - hot[0] * k, y - hot[1] * k
    part, x0, y0 = region(canvas, left - 1, top - 1, left + w * k + 1, top + h * k + 1)
    if part is None or alpha <= .002:
        return
    if k < .6:                              # don't skip pixels when it gets small
        n = .5
        sprite, k = cv2.resize(sprite, None, fx=n, fy=n, interpolation=cv2.INTER_AREA), k / n
    m = np.array([[k, 0, left - x0 + (k - 1) / 2], [0, k, top - y0 + (k - 1) / 2]])
    s = cv2.warpAffine(sprite, m, (part.shape[1], part.shape[0]), flags=cv2.INTER_LINEAR) * alpha
    part[:] = np.clip(part * (1 - s[..., 3:]) + s[..., :3] * 255 + .5, 0, 255).astype(np.uint8)


def ring(canvas, x, y, r, width, alpha):
    part, x0, y0 = region(canvas, x - r - 6, y - r - 6, x + r + 6, y + r + 6)
    if part is None:
        return
    yy, xx = np.mgrid[0:part.shape[0], 0:part.shape[1]]
    d = np.hypot(xx + x0 - x, yy + y0 - y)
    a = (np.clip(width / 2 + .7 - np.abs(d - r), 0, 1) + .22 * np.clip(r - d, 0, 1)) * alpha
    part[:] = np.clip(part * (1 - a[..., None]) + 255 * np.clip(a, 0, 1)[..., None], 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- what the camera doesn't move

def heading(canvas, name, t, leave, x, y, scale=1., step=.075, rise=46):
    """Words that come up one after the other, and go together."""
    a = ART[name]
    gone = ease((t - leave) / .28)
    for i, w in enumerate(a["words"]):
        s = t - i * step
        k = spring(s, 10, .85)
        alpha = ease(s / .3) * (1 - gone)
        if alpha <= .003:
            continue
        sprite, blur = SPRITES[w["file"]], 9 * (1 - ease(s / .34)) + 7 * gone
        if blur > .4:
            sprite = cv2.GaussianBlur(sprite, (0, 0), blur)
        stamp(canvas, sprite, x + (w["x"] - a["width"] / 2) * scale, y + (w["y"] + rise * (1 - k) - 34 * gone) * scale, scale, alpha=alpha)


def keycaps(canvas, names, t, y, scale=1.2):
    """Key caps that show up just before they are pressed. t = 0 is the press."""
    if not -.62 < t < .8:
        return
    gap, widths = 10 * scale, [ART[f"key-{n}"]["width"] * scale for n in names]
    x = (W - sum(widths) - gap * (len(names) - 1)) / 2
    gone = ease((t - .42) / .26)
    for i, (n, w) in enumerate(zip(names, widths)):
        s = t + .6 - .05 * i
        down = t >= -.05 + .025 * i and t < .3
        alpha = ease(s / .22) * (1 - gone)
        stamp(canvas, KEYSHADOW, x + w / 2, y + 58 * scale, w / 150, (128, 64), alpha * .5)
        stamp(canvas, SPRITES[f"key-{n}-{int(down)}"], x - 8 * scale, y + (60 * (1 - spring(s, 13, .7)) + 20 * gone) * scale, scale, alpha=alpha)
        x += w + gap


def backdrop(t):
    dx, dy = 60 * math.sin(t * .23), 40 * math.cos(t * .19)
    m = np.array([[1, 0, -100 + dx], [0, 1, -80 + dy]], float)
    return cv2.warpAffine(BACK, m, (W, H), flags=cv2.INTER_LINEAR)


def make_backdrop():
    h, w = H + 160, W + 200
    yy, xx = np.mgrid[0:h:8, 0:w:8].astype(np.float32)
    img = np.zeros((*yy.shape, 3), np.float32) + np.array([11, 13, 24], np.float32)
    for cx, cy, r, c in ((.12, .05, .62, (43, 58, 142)), (.95, .98, .60, (96, 40, 104)), (.80, .02, .42, (24, 74, 128)), (.05, 1.05, .45, (36, 30, 96))):
        d = np.hypot(xx - cx * w, yy - cy * h) / (r * max(w, h) * .72)
        img += np.exp(-d * d * 2.6)[..., None] * np.array(c, np.float32) * .78
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)[..., ::-1]


BACK = np.clip(make_backdrop() + np.random.default_rng(4).normal(0, .8, (H + 160, W + 200, 1)), 0, 255).astype(np.uint8)
MASK = np.zeros((DH, DW), np.uint8)
R = 20
for cx in (R, DW - 1 - R):
    for cy in (R, DH - 1 - R):
        cv2.circle(MASK, (cx, cy), R, 255, -1, cv2.LINE_AA)
MASK[R:DH - R, 1:-1] = 255
MASK[1:-1, R:DW - R] = 255
MASK[0] = MASK[-1] = 0
MASK[:, 0] = MASK[:, -1] = 0
SHADOW_Q, SHADOW_M = 1., 260
s_ = np.zeros(((DH + 520) // 4, (DW + 520) // 4), np.uint8)
s_[(260 + 40) // 4:(260 + 40 + DH) // 4, 260 // 4:(260 + DW) // 4] = 255
SHADOW = cv2.resize(cv2.GaussianBlur(s_, (0, 0), 17), (DW + 520, DH + 520), interpolation=cv2.INTER_LINEAR)
BLACK = np.zeros((H, W, 3), np.uint8)
SPRITES = {}
for f in os.listdir(f"{V}/art{'-tall' if TALL else ''}"):
    if f.endswith(".png"):
        SPRITES[f] = SPRITES[f[:-4]] = rgba(f)
k_ = np.zeros((128, 256, 4), np.float32)
cv2.ellipse(k_, (128, 64), (74, 26), 0, 0, 360, (0, 0, 0, 1), -1)
KEYSHADOW = cv2.GaussianBlur(k_, (0, 0), 14)

exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "film.py")).read())

if __name__ == "__main__":
    main()
