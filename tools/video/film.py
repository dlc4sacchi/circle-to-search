# The film itself: which parts of the takes, where the camera looks and what it says. Read by cut.py.
HOME = (.74, (960, 413), 0) if not TALL else (.56, (960, 540), 0)
PULL = .30 if not TALL else .72     # how long before the end of a scene the camera pulls back
tilt = lambda y: (7, y)
FLAT = (0, 0)
LEAD = 1.2          # how long a headline stays before anything happens


def freeze(at, seconds):
    return at, at + 1e-4, 1e-4 / seconds


def scenes():
    t = Take("1-circle")
    key, down, up, browser, normal = t.when("keys"), t.when("down"), t.when("up"), t.when("browser"), t.when("slow", 1)
    page = normal + 1.28
    yield Scene(t, "1", [(key - 4 * 1.45, browser - .26, 4), (page, normal + 4.75, 1)], lambda s: [
        (0, *HOME, tilt(0)),
        (s.out(key) - .5, 1.04, (960, 560), .10, FLAT),
        (s.out(down) - .5, 1.95, (826, 640), .30, FLAT),
        (s.out(up) + .12, 2.15, (836, 672), .08, FLAT),
        (s.out(browser) - .22, 1.10, (960, 540), .10, FLAT),
        (s.out(page) + .22, 1.62, (760, 470), .03, FLAT, 5.6),
        (s.out(page) + 1.35, 2.05, (770, 830), .03, FLAT, 4.6),
        (s.length - PULL, *HOME, tilt(5)),
    ])

    t = Take("2-ask")
    key, down, up, browser, normal, typing = t.when("keys"), t.when("down"), t.when("up"), t.when("browser"), t.when("slow", 1), t.when("type")
    page = normal + 3.18
    yield Scene(t, "2", [freeze(t.when("start"), LEAD), (t.when("start"), browser - .26, 4), (page, normal + 5.5, 1), freeze(normal + 5.5, .75)], lambda s: [
        (0, *HOME, tilt(-5)),
        (s.out(key) - .34, 1.04, (960, 560), .10, FLAT),
        (s.out(down) - .5, 1.62, (640, 730), .25, FLAT),
        (s.out(typing) - .25, 1.72, (850, 800), 0, FLAT),
        (s.out(typing) + .5, 1.95, (890, 830), 0, FLAT, 3.0),
        (s.out(browser) - .15, 1.10, (960, 540), .10, FLAT),
        (s.out(page) + .25, 2.05, (770, 830), .03, FLAT, 5.2),
        (s.length - PULL, *HOME, tilt(5)),
    ])

    t = Take("3-translate")
    key, down, up, browser, normal = t.when("keys"), t.when("down"), t.when("up"), t.when("browser"), t.when("slow", 1)
    page = normal + .58
    yield Scene(t, "3", [freeze(t.when("start"), LEAD), (t.when("start"), browser - .26, 4), (page, page + 3.15, 1)], lambda s: [
        (0, *HOME, tilt(-5)),
        (s.out(key) - .34, 1.04, (960, 560), .10, FLAT),
        (s.out(down) - .75, 1.80, (960, 600), .30, FLAT),
        (s.out(up) + .1, 1.80, (960, 720), .22, FLAT),
        (s.out(t.when("down", 1)) - .45, 2.05, (990, 800), .25, FLAT),
        (s.out(browser) - .15, 1.10, (960, 540), .10, FLAT),
        (s.out(page) + .15, 1.44, (960, 440), .03, FLAT),
        (s.out(page) + 1.0, 2.05, (1240, 440), .03, FLAT, 5.2),
        (s.length - PULL, *HOME, tilt(5)),
    ], taps=[t.when("down", 1)], kinds=[(a, k[0]) for a, e, k in t.events if e == "cursor"] + [(t.when("down", 1) - 1.0, 0)])

    t = Take("4-screenshot")
    key, down, up, normal, click = t.when("keys"), t.when("down"), t.when("up"), t.when("slow", 1), t.when("down", 1)
    page = normal + 1.84
    yield Scene(t, "4", [freeze(t.when("start"), LEAD), (t.when("start"), normal - .55, 4), (page, normal + 4.5, 1)], lambda s: [
        (0, *HOME, tilt(-5)),
        (s.out(key) - .34, 1.04, (960, 560), .10, FLAT),
        (s.out(down) - .5, 1.62, (1240, 760), .22, FLAT),
        (s.out(up) + .22, 2.05, (1060 if not TALL else 1110, 900), .15 if not TALL else 0, FLAT),
        (s.out(normal) - .25, 1.10, (960, 540), .10, FLAT),
        (s.out(page) + .22, 2.0, (770, 830), .03, FLAT, 5.2),
        (s.length - PULL - .12, *HOME, tilt(5)),
        (s.length - .05, .05, (960, 540), 0, FLAT, 9.5),
    ], taps=[click], kinds=[(t.when("tool"), 9), (up + 2.2, 0)])


KEYS = {"Super Shift C": ("Super", "Shift", "C"), "Print": ("Print",), "Enter": ("Enter",)}
OVERLAP, SLIDE, OUTRO = .30, .74, 3.7


def main():
    film = list(scenes())
    starts = [0.]
    for s in film[:-1]:
        starts.append(starts[-1] + s.length - OVERLAP)
    outro = starts[-1] + film[-1].length + .22
    end = outro + OUTRO
    print("scenes", [(s.title, round(a, 2), round(s.length, 2)) for s, a in zip(film, starts)], "outro", round(outro, 2), "end", round(end, 2))
    span = (W * 1.25, 0)
    slide = lambda t, b: ease((t - (b - .24)) / SLIDE)

    def shift(i, t):
        x = y = 0
        if i:
            x += span[0] * (1 - slide(t, starts[i]))
        elif t < 1.2:
            y += 620 * (1 - spring(t + .34, 5.2, .92))
        if i + 1 < len(film):
            x -= span[0] * slide(t, starts[i + 1])
        else:
            y += (H / 2 - 150 - CY) * ease((t - (outro - .35)) / .45)
        return x, y

    def shown(t):
        for i, (s, a) in enumerate(zip(film, starts)):
            if (i == 0 or t > a - .26) and (t < starts[i + 1] + .52 if i + 1 < len(film) else t < outro + .16):
                yield i, s, t - a

    probe = np.array([[0, DW, DW, 0, DW / 2], [0, 0, DH, DH, DH / 2], [1, 1, 1, 1, 1.]])

    def where(i, s, u, t):
        m = s.view(u, shift(i, t))[0]
        # only what can be seen counts
        inv = np.linalg.inv(m) @ np.array([[0, W, W, 0, W / 2], [0, 0, H, H, H / 2], [1, 1, 1, 1, 1.]])
        return m, inv / inv[2]

    def moved(i, s, t):
        """How far the picture moves while the shutter is open, in pixels."""
        a, b = t, t + SHUTTER
        (m0, p), (m1, _) = where(i, s, a - starts[i], a), where(i, s, b - starts[i], b)
        q0, q1 = m0 @ p, m1 @ p
        c0, c1 = (m @ np.array([*s.pointer(x - starts[i]), 1.]) for m, x in ((m0, a), (m1, b)))
        return max(np.abs(q0[:2] / q0[2] - q1[:2] / q1[2]).max(), np.abs(c0[:2] / c0[2] - c1[:2] / c1[2]).max() * 1.7)

    SHUTTER = .55 / FPS
    head = (W / 2, 78) if not TALL else (W / 2, 74)

    def render(t):
        back = backdrop(t)
        layers = list(shown(t))
        n = 1 if DRAFT or not layers else int(clamp(math.ceil(max(moved(i, s, t) for i, s, _ in layers) / 4), 1, 14))
        total = None
        for k in range(n):
            canvas = back.copy()
            for i, s, _ in layers:
                u = t + SHUTTER * k / n
                s.draw(canvas, u - starts[i], shift(i, u), None)
            if n == 1:
                break
            total = canvas.astype(np.uint16) if total is None else cv2.add(total, canvas, dtype=cv2.CV_16U)
        if n > 1:
            canvas = cv2.convertScaleAbs(total, alpha=1 / n)
        for i, (s, a) in enumerate(zip(film, starts)):
            first = s.out(s.take.when("keys"))
            heading(canvas, s.title, t - a + (.55 if i == 0 else -.12), (first - .52 if not TALL else s.length - .42) + (.55 if i == 0 else -.12), *head)
            for at, e, r in s.take.events:
                if e == "keys":
                    keycaps(canvas, KEYS[r[0]], t - a - s.out(at), H * ((.70 if r[0] != "Enter" else .50) if not TALL else (.62 if r[0] != "Enter" else .58)))
        o = t - outro
        if o > -.1:
            k, turn = spring(o + .06, 9.5, .58), 1
            stamp(canvas, SPRITES["logo"], W / 2, H / 2 - 150, max(.01, k) * 300 / 512, (256, 256), ease((o + .08) / .12))
            heading(canvas, "name", o - .24, 99, W / 2, H / 2 + 38)
            heading(canvas, "for", o - .50, 99, W / 2, H / 2 + (158 if not TALL else 205))
            heading(canvas, "small", o - 1.05, 99, W / 2, H - 92, step=.02, rise=14)
        return canvas

    if STILLS:
        for k, t in enumerate(STILLS):
            cv2.imwrite(f"{OUT}-{k:02d}.png", render(t))
        return

    sounds = []
    for s, a in zip(film, starts):
        ev = [(a + s.out(at), e, r) for at, e, r in s.take.events]
        sounds += [[t, e, *r] for t, e, r in ev if e in ("keys", "overlay", "down", "up", "letter", "tool")]
        sounds += [[a + s.out(s.page), "page"]]
    sounds += [[a, "slide"] for a in starts[1:]] + [[outro, "outro"], [end, "end"]]
    json.dump(sorted(sounds, key=lambda e: e[0]), open(OUT + ".json", "w"))

    first, last = 0, int(end * FPS)
    if "--range" in sys.argv:
        first, last = (int(float(x) * FPS) for x in sys.argv[sys.argv.index("--range") + 1].split(","))
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-threads", "6",
                            "-preset", "veryfast" if DRAFT else "medium", "-crf", "20" if DRAFT else "15", "-colorspace", "bt709", "-color_primaries", "bt709",
                            "-color_trc", "bt709", "-movflags", "+faststart", OUT], stdin=subprocess.PIPE)
    import time
    began = time.time()
    for f in range(first, last):
        enc.stdin.write(render(f / FPS).tobytes())
        if f % 300 == 0:
            print(f, "of", last, round(time.time() - began), "s", flush=True)
    enc.stdin.close()
    enc.wait()
