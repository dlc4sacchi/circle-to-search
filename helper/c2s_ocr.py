"""PP-OCRv6 text detection + recognition on the CPU, tuned for screenshots."""
import hashlib
import json
import logging
import os
import re
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed

import cv2
import numpy as np

from c2s_layout import assign_blocks, assign_panes, border_between, merge_row_fragments
from c2s_words import is_cjk, snap_to_gaps, split_words

log = logging.getLogger("c2s.ocr")
REC_H = 48
# fixed input widths: the runtime builds kernels per shape (30-50 ms each), so reuse a few
WIDTHS = (64, 96, 128, 160, 192, 224, 256, 320, 384, 448, 512, 640, 768, 896, 1024, 1280, 1536, 1792, 2048, 2560, 3200)
_ZL = re.compile(r"(?<=\d )zt\b")


class Cancelled(Exception):
    pass


class OvModel:
    """Thread-safe OpenVINO model; every calling thread gets its own request."""

    def __init__(self, path, threads, streams, cache_dir=None):
        import openvino as ov
        core = _ov_core(cache_dir)
        cfg = {"INFERENCE_NUM_THREADS": threads, "NUM_STREAMS": streams,
               "INFERENCE_PRECISION_HINT": "f32", "ENABLE_CPU_PINNING": False}
        model = core.read_model(path)
        self.compiled = core.compile_model(model, "CPU", cfg)
        self.local = threading.local()

    def __call__(self, x):
        req = getattr(self.local, "req", None)
        if req is None:
            req = self.local.req = self.compiled.create_infer_request()
        req.infer({0: x}, share_inputs=True)
        return req.get_output_tensor(0).data


_core = None


def _ov_core(cache_dir):
    global _core
    if _core is None:
        import openvino as ov
        _core = ov.Core()
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
            _core.set_property({"CACHE_DIR": cache_dir})
    return _core


class OrtModel:
    def __init__(self, path, threads, streams, cache_dir=None):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = max(1, threads // streams)
        o.inter_op_num_threads = 1
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.s = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        self.name = self.s.get_inputs()[0].name

    def __call__(self, x):
        return self.s.run(None, {self.name: x})[0]


def _onnx_characters(path):
    """Read the 'character' metadata of an ONNX file without needing the onnx package."""
    import mmap
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        # ModelProto.metadata_props = field 14, StringStringEntryProto{1: key, 2: value}
        i = m.rfind(b"\x0a\x09character\x12")
        if i < 0:
            raise ValueError(f"{path}: no character list in the model metadata")
        p = i + 12
        size = shift = 0
        while True:
            c = m[p]
            p += 1
            size |= (c & 127) << shift
            shift += 7
            if not c & 128:
                break
        return ["", *m[p:p + size].decode("utf-8").splitlines(), " "]


class Detector:
    def __init__(self, model, thresh=0.3, box_thresh=0.45, unclip=1.6, max_pixels=2.6e6):
        self.model, self.thresh, self.box_thresh, self.unclip, self.max_pixels = model, thresh, box_thresh, unclip, max_pixels

    def __call__(self, img, cancelled=lambda: False):
        """-> list of [x0, y0, x1, y1] text-line boxes in image pixels."""
        H, W = img.shape[:2]
        limit = self.max_pixels / 0.5          # below ~0.7x small UI text gets lost: tile instead
        if H * W <= limit:
            return self._one(img)
        nx, ny = 1, 1
        while (W / nx + 96) * (H / ny + 96) > limit:
            if W / nx >= H / ny:
                nx += 1
            else:
                ny += 1
        out = []
        for j in range(ny):
            for i in range(nx):
                if cancelled():
                    return []
                x0, y0 = max(0, W * i // nx - 48), max(0, H * j // ny - 48)
                x1, y1 = min(W, W * (i + 1) // nx + 48), min(H, H * (j + 1) // ny + 48)
                for b in self._one(img[y0:y1, x0:x1]):
                    b = [b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0]
                    for o in out:              # the same line seen from the neighbouring tile
                        if min(b[2], o[2]) > max(b[0], o[0]) and min(b[3], o[3]) - max(b[1], o[1]) > 0.5 * min(b[3] - b[1], o[3] - o[1]):
                            o[:] = [min(b[0], o[0]), min(b[1], o[1]), max(b[2], o[2]), max(b[3], o[3])]
                            break
                    else:
                        out.append(b)
        return out

    def _one(self, img):
        H, W = img.shape[:2]
        s = min(1.0, (self.max_pixels / (H * W)) ** 0.5)
        if min(H, W) * s < 32:
            s = 32 / min(H, W)
        w, h = max(1, round(W * s)), max(1, round(H * s))
        im = img if (w, h) == (W, H) else cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        im = cv2.copyMakeBorder(im, 0, -h % 32, 0, -w % 32, cv2.BORDER_REPLICATE)
        x = cv2.dnn.blobFromImage(im, 1 / 127.5, mean=(127.5, 127.5, 127.5))
        prob = self.model(x)[0, 0][:h, :w]
        mask = (prob > self.thresh).astype(np.uint8)
        n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        if n < 2:
            return []
        score = np.bincount(lab.ravel(), prob.ravel(), minlength=n) / np.maximum(st[:, cv2.CC_STAT_AREA], 1)
        out = []
        for i in range(1, n):
            x0, y0, bw, bh, area = st[i]
            if min(bw, bh) < 3 or score[i] < self.box_thresh:
                continue
            d = bw * bh * self.unclip / (2 * (bw + bh))
            out.append([max(0, (x0 - d) / s), max(0, (y0 - d) / s), min(W, (x0 + bw + d) / s), min(H, (y0 + bh + d) / s)])
        return out


class Recognizer:
    def __init__(self, model, chars):
        self.model, self.chars = model, np.array(chars, dtype=object)
        self.up = cv2.INTER_LANCZOS4     # visibly better than cubic/linear on 11-13 px diacritics

    def __call__(self, crop):
        """-> (chars, x centres in crop pixels, confidence)"""
        h, w = crop.shape[:2]
        rw = max(8, min(WIDTHS[-1], int(round(w * REC_H / h))))
        im = cv2.resize(crop, (rw, REC_H), interpolation=self.up if h < REC_H else cv2.INTER_AREA)
        W = next(v for v in WIDTHS if v >= rw)
        x = np.zeros((1, 3, REC_H, W), np.float32)
        x[0, :, :, :rw] = cv2.dnn.blobFromImage(im, 1 / 127.5, mean=(127.5, 127.5, 127.5))[0]
        y = self.model(x)[0]
        idx = y.argmax(1)
        T = len(idx)
        keep = idx != 0
        change = np.r_[True, idx[1:] != idx[:-1]]
        starts = np.flatnonzero(keep & change)
        if not len(starts):
            return [], [], 0.0
        ends = np.r_[np.flatnonzero(change), T]
        ends = ends[np.searchsorted(ends, starts, side="right")]
        prob = y[starts, idx[starts]]
        sx = (W / T) * (w / rw)
        return list(self.chars[idx[starts]]), ((starts + ends) / 2 * sx), float(prob.mean())


class Lazy:
    """Load a rarely needed recogniser on first use."""

    def __init__(self, make):
        self.make, self.obj, self.lock = make, None, threading.Lock()

    def __call__(self, crop):
        with self.lock:
            if self.obj is None:
                self.obj = self.make()
        return self.obj(crop)


def grow_to_ink(img, x0, y0, x1, y1):
    """The detector often clips the first or last glyph: follow connected ink outwards."""
    h = y1 - y0
    reach, W = int(1.3 * h), img.shape[1]
    a, b = max(0, x0 - reach), min(W, x1 + reach)
    my = max(1, h // 6)
    strip = img[y0 + my:y1 - my, a:b].astype(np.int16)
    inner = strip[:, x0 - a:x1 - a]
    bg = np.median(inner[:, ::max(1, inner.shape[1] // 200)].reshape(-1, 3), axis=0)
    d = np.abs(strip - bg).max(2)
    thr = max(16.0, 0.3 * np.percentile(d[:, x0 - a:x1 - a], 98))
    ink = d > thr
    cols = ink.any(0) & (ink.mean(0) < 0.93)       # a full-height column is a border, not a glyph
    wall = ink.mean(0) >= 0.93
    tol, pad = max(2, int(0.16 * h)), max(2, int(0.12 * h))

    def walk(i, step):
        last, blank, n = i, 0, len(cols)
        while 0 <= i < n and blank <= tol and not wall[i]:
            if cols[i]:
                last, blank = i, 0
            else:
                blank += 1
            i += step
        return last

    L, R = walk(x0 - a + min(pad, x1 - x0 - 1), -1), walk(x1 - a - 1 - min(pad, x1 - x0 - 1), 1)
    return max(0, min(x0, a + L - pad)), min(W, max(x1, a + R + 1 + pad))


def _rules(img, x0, x1, y0, y1):
    """Columns in x0..x1 holding an unbroken vertical line taller than the text itself."""
    h = y1 - y0
    a, b = max(0, int(x0)), min(img.shape[1], int(x1) + 1)
    t, u = max(0, int(y0 - 0.3 * h)), min(img.shape[0], int(y1 + 0.3 * h))
    if b - a < 3 or u - t < 6:
        return []
    g = img[t:u, a:b].astype(np.int16).sum(2) // 3
    edge = np.abs(np.diff(g, axis=1))
    hit = np.flatnonzero((edge > 9).mean(0) > 0.88)
    return [a + int(i) + 1 for i in hit]


def has_rule(img, x0, x1, y0, y1):
    return bool(_rules(img, x0 - 2, x1 + 2, y0, y1))


def split_at_rules(img, box):
    """Cut a detected line where a table border or panel edge runs through it."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    if x1 - x0 < 1.5 * h:
        return [box]
    cuts = [c for c in _rules(img, x0, x1, y0, y1)]
    if not cuts:
        return [box]
    out, s = [], x0
    for c in cuts + [None]:
        e = x1 if c is None else c - 1
        if e - s > 0.35 * h:
            out.append([s, y0, e, y1])
        s = s if c is None else c + 1
    return out or [box]


_INDIC = re.compile("[\u0900-\u0eff]")
LANGUAGES = json.loads(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "languages.json"), encoding="utf-8").read())
MAIN = "latin"                     # reads most of what is on most screens, so it goes first


class Reading(tuple):
    """(characters, x centres, confidence), and from Tesseract also the words and where the ink is."""
    words = band = None


class Tesseract:
    """Reads one line in one language with the same interface as Recognizer."""
    HEIGHT = 40

    def __init__(self, models, language, raw=False):
        """raw: take the line as it is; for Punjabi the usual layout analysis often finds nothing."""
        self.models, self.language, self.raw, self.local = models, language, raw, threading.local()

    def __call__(self, crop):
        import tesserocr as t
        api = getattr(self.local, "api", None)         # they can't be shared between threads
        if api is None:
            api = self.local.api = t.PyTessBaseAPI(path=self.models, lang=self.language, psm=t.PSM.RAW_LINE if self.raw else t.PSM.SINGLE_LINE, oem=t.OEM.LSTM_ONLY)
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if np.median(g) < 128:
            g = 255 - g
        s = self.HEIGHT / g.shape[0]
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
        pad = 4 if self.raw else 8
        g = cv2.copyMakeBorder(g, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        api.SetImageBytes(g.tobytes(), g.shape[1], g.shape[0], 1, g.shape[1])
        api.Recognize()
        words, conf, top, bottom = [], [], crop.shape[0], 0
        it, level = api.GetIterator(), t.RIL.WORD
        for w in t.iterate_level(it, level) if it else ():
            try:
                box, text = w.BoundingBox(level), w.GetUTF8Text(level).strip().strip("\u200e\u200f")
            except RuntimeError:                       # nothing was found
                continue
            if box and text:
                x0, y0, x1, y1 = ((v - pad) / s for v in box)
                words.append((text, max(0.0, x0), min(float(crop.shape[1]), x1), False))
                conf.append(w.Confidence(level) / 100)
                top, bottom = min(top, y0), max(bottom, y1)
        whole = api.GetUTF8Text().split()
        if len(whole) == len(words):                   # word by word, right-to-left letters come out mirrored
            words = [(t.strip("\u200e\u200f") or w[0], *w[1:]) for t, w in zip(whole, words)]
        api.Clear()
        text = " ".join(w[0] for w in words)
        # it is stricter with itself than the other models: 0.65 is a typical good line in some languages
        r = Reading((list(text), None, 0.5 + 0.5 * float(np.average(conf, weights=[len(w[0]) for w in words])) if words else 0.0))
        r.words, r.band = words, (max(0.0, top), min(float(crop.shape[0]), bottom))
        return r


class Script:
    """A model that is only asked about lines the main one can't read, and only believed
    when it finds the letters it is for."""

    def __init__(self, id, model, letters):
        self.id, self.model, self.letters = id, model, re.compile(f"[{letters}]")

    def share(self, chars):
        n = len(self.letters.findall("".join(chars)))
        return n / len(chars) if n > 1 else 0.0                # a single one is more likely an icon

    def suspects(self, main):
        """The main model is sure of itself, but may have skipped letters."""
        return self.share(main) >= 0.3                         # it knows Greek, but without accents

    def accepts(self, r, main):
        if self.share(r[0]) < 0.3:
            return False
        # Tesseract finds a few letters in any speck: the shorter, the surer it has to be (measured)
        n = len(self.letters.findall("".join(r[0])))
        return getattr(r, "words", None) is None or n > 15 or r[2] > min(0.97, 0.75 + 0.6 / n)


class Vietnamese(Script):
    """Latin letters, of which the main model silently drops those with two accents."""
    HINT = re.compile("[àáãèéìíòóõùúýăâđêôơư]", re.I)
    FOREIGN = re.compile("[ąćčęěğłńňőřśšşșťțůűźżžäåæçëîïñöøœßûü]", re.I)

    def suspects(self, main):
        text = "".join(main)
        return bool(self.HINT.search(text)) and not self.FOREIGN.search(text)

    def accepts(self, r, main):
        chars = r[0]
        letters = lambda t: sum(c.isalpha() for c in t)
        return self.share(chars) > 0 and letters(chars) > letters(main) and not self.FOREIGN.search("".join(main))


class OCR:
    def __init__(self, models, threads=4, det_threads=None, backend="openvino", det="PP-OCRv6_det_tiny", rec="PP-OCRv6_rec_small", cache_dir=None, **det_kw):
        M = OvModel if backend == "openvino" else OrtModel
        p = lambda n: os.path.join(models, n + ".onnx")
        self.threads, self.name = threads, f"PP-OCRv6 ({backend})"
        self.det = Detector(M(p(det), det_threads or threads, 1, cache_dir), **det_kw)
        self.rec = None                            # loaded by the first read: often nobody needs it
        self._load_rec = lambda: Recognizer(M(p(rec), threads, threads, cache_dir), _onnx_characters(p(rec)))
        if not os.path.exists(p(det)):
            raise FileNotFoundError(p(det))
        self.has_main = os.path.exists(p(rec))
        self.scripts = []
        for e in LANGUAGES:
            file = next((f for f in (e["file"], e.get("older")) if f and os.path.exists(os.path.join(models, f))), None)
            if e["id"] == MAIN or not file:
                continue
            name, kind = os.path.splitext(file)
            model = Tesseract(models, name, e.get("raw", False)) if kind == ".traineddata" else Lazy(lambda n=name: Recognizer(M(p(n), 1, 1, cache_dir), _onnx_characters(p(n))))
            self.scripts.append((Vietnamese if e["id"] == "vie" else Script)(e["id"], model, e["letters"]))
        self.pool = ThreadPoolExecutor(threads, thread_name_prefix="rec")
        self.cache, self.cache_size, self.cache_lock = OrderedDict(), 4000, threading.Lock()

    def load(self):
        """Load the recogniser.  Call it from one thread, before anything reads in the pool."""
        if self.rec is None and self.has_main:
            rec = self._load_rec()
            # The binding's lazy one-time initialisation deadlocks (about 1 start in 15) when two
            # threads enter it together, so go through it here first.
            rec.model(np.zeros((1, 3, REC_H, WIDTHS[0]), np.float32)).max()
            self.rec = rec

    @property
    def can_read(self):
        return self.has_main or bool(self.scripts)

    def release(self):
        """Give the models' working buffers back; the next run re-allocates them."""
        for m in (self.det, self.rec):
            if m and hasattr(m.model, "compiled"):
                m.model.compiled.release_memory()

    def detect(self, img, cancelled=lambda: False):
        out = []
        for b in self.det(img, cancelled):
            out.extend(split_at_rules(img, b))
        return merge_row_fragments(out, blocked=lambda x0, x1, y0, y1: has_rule(img, x0, x1, y0, y1))

    def line(self, img, box, block=0, ems=None):
        H, W = img.shape[:2]
        x0, y0, x1, y1 = box
        x0, y0, x1, y1 = max(0, int(x0)), max(0, int(y0)), min(W, int(np.ceil(x1))), min(H, int(np.ceil(y1)))
        if x1 - x0 < 3 or y1 - y0 < 5:
            return None
        x0, x1 = grow_to_ink(img, x0, y0, x1, y1)
        crop = img[y0:y1, x0:x1]
        read = self._read(crop)
        if read is None:
            return None
        text, words, em, base, conf = read
        if ems is not None:                        # same line height throughout a paragraph
            seen = ems.setdefault(block, [])
            seen.append(em)
            m = float(np.median(seen))
            if len(seen) > 2 and abs(em / m - 1) < 0.18:
                em = m
        top, bot = max(0, y0 + base - 0.985 * em), min(H, y0 + base + 0.255 * em)
        ws = [{"text": t, "box": [x0 + a, top, b - a, bot - top], **({"glue": True} if g else {})} for t, a, b, g in words]
        L, R = min(w["box"][0] for w in ws), max(w["box"][0] + w["box"][2] for w in ws)      # may run right to left
        return {"text": text, "box": [L, top, R - L, bot - top], "conf": round(conf, 3), "block": block, "words": ws}

    def _read(self, crop):
        """Recognise a crop; identical crops (table cells, an unchanged screen) come from a RAM cache."""
        crop = np.ascontiguousarray(crop)
        key = (crop.shape[:2], hashlib.blake2b(crop, digest_size=16).digest())
        with self.cache_lock:
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
        r = self._recognise(crop)
        if self.cache_size:
            with self.cache_lock:
                self.cache[key] = r
                while len(self.cache) > self.cache_size:
                    self.cache.popitem(last=False)
        return r

    def _recognise(self, crop):
        h, w = crop.shape[:2]
        r = self.rec(crop) if self.rec else ([], [], 0.0)
        # the main model skips letters it doesn't know, so the line comes out too sparse
        sparse = sum(0.8 if is_cjk(c) else 0.33 for c in r[0]) * h < 0.6 * w
        if w > h:
            r = self._other_script(crop, r, sparse)
        chars, cx, conf = r
        if not chars or conf < 0.5:
            return None
        if getattr(r, "words", None):
            top, bottom = r.band
            em = float(np.clip((bottom - top) / 1.1, 0.45 * h, 1.2 * h))
            return "".join(chars), snap_to_gaps(r.words, crop), em, bottom - 0.2 * em, conf
        text, words, clean, em, base = split_words(chars, cx, crop)
        if _INDIC.search(text) and words:              # its letters are stacked, so their positions are vague
            words = snap_to_gaps(words, crop)
        if not words or len(text) == 1 and (conf < 0.75 or not clean):      # specks inside pictures
            return None
        if "ł" not in text and _ZL.search(text):      # "12,50 zł" in small type reads as "zt"
            text = _ZL.sub("zł", text)
            words = [("zł", *q[1:]) if q[0] == "zt" and p[0][-1:].isdigit() else q for p, q in zip([("",)] + words, words)]
        return text, words, em, base, conf

    def _other_script(self, crop, main, sparse):
        """A better reading by one of the other scripts' models, or `main`."""
        unsure = sparse or main[2] < 0.88
        best, need = main, 0.7 if sparse else max(main[2], 0.7)
        todo = list(self.scripts)
        while todo:
            s = todo.pop(0)
            missed = s.suspects(main[0])
            if not unsure and not missed:
                continue
            r = s.model(crop)
            if r[2] > (0.7 if missed and best is main else need) and s.accepts(r, main[0]):
                best, need = r, r[2]
                if need > 0.93:                        # only another language in the same script can do better
                    todo = [o for o in todo if o.share(r[0]) >= 0.3]
                    self.scripts = [s, *(o for o in self.scripts if o is not s)]      # likely the next line's too
        return best

    def locate(self, img, cancelled=lambda: False):
        """Where the text is, without reading it -> (boxes, paragraph ids, pane ids)."""
        boxes = self.detect(img, cancelled)
        if cancelled():
            raise Cancelled
        return boxes, assign_blocks(boxes, border_between(img)), assign_panes(img, boxes)
