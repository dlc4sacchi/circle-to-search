#!/usr/bin/env python3
"""Make the sound for a film from its list of events: sound.py FILM.mp4.json OUT.wav
Everything is synthesised here, so there is nothing to license."""
import json, sys
import numpy as np

SR = 48000
events = json.load(open(sys.argv[1]))
END = next(e[0] for e in events if e[1] == "end")
N = int((END + .02) * SR)
rng = np.random.default_rng(7)
dry, wet = np.zeros((N, 2)), np.zeros((N, 2))


def add(t, x, gain=1., pan=0., room=.25):
    i = int(t * SR)
    if i < 0:
        x, i = x[-i:], 0
    x = x[:max(0, N - i)]
    s = np.stack([x * np.sqrt(.5 * (1 - pan)), x * np.sqrt(.5 * (1 + pan))], 1) * gain * 1.414 if x.ndim == 1 else x * gain
    dry[i:i + len(x)] += s
    wet[i:i + len(x)] += s * room


def tt(d):
    return np.arange(int(d * SR)) / SR


def band(x, lo, hi):
    """Keep what is between two pitches, with soft edges."""
    f = np.fft.rfftfreq(len(x), 1 / SR)
    g = 1 / (1 + (lo / np.maximum(f, 1)) ** 4) / (1 + (f / hi) ** 4)
    return np.fft.irfft(np.fft.rfft(x) * g, len(x))


def noise(d, lo, hi):
    x = band(rng.standard_normal(int(d * SR)), lo, hi)
    return x / np.abs(x).max()


def fade(x, a=.004, r=.02):
    n, m = int(a * SR), int(r * SR)
    x[:n] *= np.linspace(0, 1, n); x[-m:] *= np.linspace(1, 0, m)
    return x


def tick(pitch=1900, d=.045, body=190):
    t = tt(d)
    return fade(noise(d, 900, 6500) * np.exp(-t * 190) * .7 + np.sin(2 * np.pi * pitch * t) * np.exp(-t * 260) * .25
                + np.sin(2 * np.pi * body * t) * np.exp(-t * 95) * .55, .0006, .01)


def whoosh(d=.72, lo=260, hi=2600, peak=.42):
    """Air moving past: noise whose pitch rises and falls again."""
    t = tt(d) / d
    env = np.where(t < peak, (t / peak) ** 2.2, ((1 - t) / (1 - peak)) ** 1.8)
    layers = [noise(d, f * .7, f * 1.5) * np.exp(-((t - peak) * 3.2 - np.log(f / 800) * .55) ** 2) for f in np.geomspace(lo, hi, 6)]
    x = sum(layers) * env
    return x / np.abs(x).max()


def bell(f, d=1.4, bright=.35):
    t = tt(d)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t * 3.4) + bright * np.sin(2 * np.pi * f * 2.001 * t) * np.exp(-t * 6) \
        + bright * .35 * np.sin(2 * np.pi * f * 3.01 * t) * np.exp(-t * 10)
    return fade(x, .003, .2)


def note(n):
    return 440 * 2 ** ((n - 69) / 12)


def pad(notes, d):
    """A soft chord, slightly out of tune with itself so that it moves."""
    t, out = tt(d), np.zeros((int(d * SR), 2))
    for k, n in enumerate(notes):
        for c, cents in ((0, -4), (1, 4), (0, 2), (1, -2)):
            f = note(n) * 2 ** (cents / 1200)
            ph = rng.uniform(0, 6.28)
            out[:, c] += sum(np.sin(2 * np.pi * f * h * t + ph * h) * a for h, a in ((1, 1), (2, .28), (3, .10), (4, .03))) / len(notes)
    a = np.minimum(1, t / 1.3) * np.minimum(1, (d - t) / 1.3)
    return out * (np.sin(a * np.pi / 2) ** 2)[:, None] * (.86 + .14 * np.sin(2 * np.pi * .11 * t))[:, None]


slides = [e[0] for e in events if e[1] == "slide"]
outro = next(e[0] for e in events if e[1] == "outro")
CHORDS = [(50, 57, 62, 66, 69, 73), (47, 54, 62, 66, 69, 74), (43, 55, 59, 62, 66, 74), (45, 57, 61, 64, 69, 71), (50, 57, 62, 66, 69, 76)]

# the bed: one chord per scene, changing with the slides
marks = [0.] + [s + .1 for s in slides] + [outro]
for (a, b), chord in zip(zip(marks, marks[1:] + [END + 1.6]), CHORDS):
    p = pad(chord, b - a + 1.4)
    add(a - .3 if a else 0, p if a else p[int(.6 * SR):], .062, room=.5)
    # and a slow pattern of soft notes over it
    beat, seq = .46, [chord[i % len(chord)] + 12 for i in (2, 4, 3, 5, 4, 2, 5, 3)]
    n = int((min(b, END) - a) / beat)
    for i in range(n):
        if a + i * beat > outro + 1.2:
            break
        x = bell(note(seq[i % 8]), .9, .12)
        add(a + .1 + i * beat, x, .030 * (1 + .35 * (i % 4 == 0)), pan=.5 * np.sin(i * 1.9), room=.9)

down = None
taps = 0
for t, kind, *rest in events:
    if kind == "keys":
        for i in range(3 if "Shift" in str(rest) else 1):
            add(t - .02 + .026 * i, tick(1500 - 160 * i, body=165 - 12 * i), .34, room=.2)
        add(t + .27, tick(2300, .03, 260), .10)
    elif kind in ("overlay", "tool"):                       # the light that spreads over the screen
        for i, n in enumerate((74, 78, 81, 86)):
            add(t + .045 * i, bell(note(n), 1.2, .2), .060, pan=-.4 + .27 * i, room=1.)
        add(t - .05, whoosh(.6, 500, 5200, .3), .055, room=.6)
    elif kind == "letter":
        add(t, tick(rng.uniform(1700, 2500), .035, rng.uniform(200, 260)), rng.uniform(.10, .15), pan=rng.uniform(-.15, .15))
    elif kind == "down":
        down = t
        add(t, tick(2100, .035, 230), .17)
    elif kind == "up":
        long = t - down > .3
        if long:                                            # a stroke: pencil on paper, then it snaps into place
            d = t - down
            s, x = tt(d), noise(d, 1600, 6000)
            add(down, fade(x * (.55 + .45 * np.sin(2 * np.pi * 2.1 * s / d) ** 2) * np.minimum(1, s / .06), .02, .08), .030, room=.3)
            add(t + .10, bell(note(81), .7, .25), .085, room=.8)
            add(t + .17, bell(note(86), .9, .25), .085, pan=.2, room=.9)
        add(t, tick(2500, .03, 270), .11)
    elif kind == "page":
        add(t - .16, whoosh(.5, 300, 2200, .45), .085, room=.4)
        add(t + .06, bell(note(74), 1.1, .15), .055, pan=-.25, room=1.)
        add(t + .06, bell(note(69), 1.1, .15), .045, pan=.25, room=1.)
    elif kind == "slide":
        add(t - .26, whoosh(.82, 180, 2000, .47), .21, room=.4)
    elif kind == "outro":
        add(t - .55, whoosh(.62, 240, 3600, .82), .19, room=.4)
        s = tt(.5)
        add(t + .03, fade(np.sin(2 * np.pi * (58 * s + 14 * (1 - np.exp(-s * 22)))) * np.exp(-s * 8.5), .003, .1), .34, room=.1)
        for i, n in enumerate((62, 69, 74, 78, 81, 86)):
            add(t + .05 + .055 * i, bell(note(n), 2.6, .22), .080, pan=-.5 + .2 * i, room=1.)

# a small, soft room
n = int(1.9 * SR)
t = np.arange(n) / SR
room = np.stack([band(rng.standard_normal(n), 180, 5200) * np.exp(-t * 3.6) for _ in range(2)], 1)
room[:int(.012 * SR)] = 0
room /= np.sqrt((room ** 2).sum(0))
size = 1 << int(np.ceil(np.log2(N + n)))
tail = np.fft.irfft(np.fft.rfft(wet, size, axis=0) * np.fft.rfft(room, size, axis=0), size, axis=0)[:N]
mix = dry + tail * .42
f = int(.9 * SR)
mix[-f:] *= (np.cos(np.linspace(0, np.pi, f)) * .5 + .5)[:, None]
mix = np.tanh(mix * 1.15)
mix *= .80 / np.abs(mix).max()
(np.clip(mix, -1, 1) * 32767).astype("<i2").tofile(sys.argv[2] + ".raw")
import subprocess
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", sys.argv[2] + ".raw", sys.argv[2]], check=True)
import os
os.remove(sys.argv[2] + ".raw")
