#!/usr/bin/env python3
"""Score OCR/regions against make_screens.py output.  python score.py SCREENS [opts]"""
import argparse, glob, json, os, sys, time, statistics as st
import cv2, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

def iou(a, b):
    x = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]); y = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if x <= 0 or y <= 0: return 0.0
    return x * y / (a[2] * a[3] + b[2] * b[3] - x * y)

def norm(t):
    return t.replace("…", "...").replace("”", '"').replace("„", '"').replace("“", '"').replace("’", "'").replace("—", "-").replace("–", "-").replace("•", "·")

def join_spans(ws):
    """Colour spans cut one token into several DOM words: glue the ones that touch."""
    out = []
    for w in ws:
        o = out[-1] if out else None
        if o and o["n"] == w["n"] == 1 and abs(o["b"][1] - w["b"][1]) < 1 and abs(o["b"][0] + o["b"][2] - w["b"][0]) < 0.6:
            o["t"] += w["t"]; o["b"][2] = w["b"][0] + w["b"][2] - o["b"][0]; o["vis"] = min(o["vis"], w["vis"])
        else:
            out.append(json.loads(json.dumps(w)))
    return [w for w in out if w["t"] not in "▾▸▶≡•·"]

def score_words(gt, words):
    """-> dict of per-word results; words = [(text, box)]"""
    P = np.array([w[1] for w in words], float).reshape(-1, 4)
    res = []
    cj = [0, 0]
    for g in join_spans(gt["words"]):
        if g["vis"] < 0.95 or g["n"] > 1: continue
        b = g["b"]
        ox = np.minimum(P[:, 0] + P[:, 2], b[0] + b[2]) - np.maximum(P[:, 0], b[0])
        oy = np.minimum(P[:, 1] + P[:, 3], b[1] + b[3]) - np.maximum(P[:, 1], b[1])
        ov = np.clip(ox, 0, None) * np.clip(oy, 0, None)
        if g["cjk"]:
            hit = [i for i in np.flatnonzero(ov > 0.4 * P[:, 2] * P[:, 3])]
            t = "".join(words[i][0] for i in sorted(hit, key=lambda i: P[i, 0]))
            import difflib
            cj[0] += sum(m.size for m in difflib.SequenceMatcher(None, g["t"], t, False).get_matching_blocks()); cj[1] += len(g["t"])
            continue
        i = int(ov.argmax()) if len(ov) else -1
        if i < 0 or ov[i] <= 0.1 * b[2] * b[3]:
            res.append((g, None, 0.0, None)); continue
        res.append((g, words[i][0], iou(b, words[i][1]), (P[i, 0] - b[0], P[i, 0] + P[i, 2] - b[0] - b[2], P[i, 1] - b[1], P[i, 1] + P[i, 3] - b[1] - b[3])))
    return res, cj

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("screens"); ap.add_argument("--models", default=os.path.expanduser("~/.cache/c2s-bench/models"))
    ap.add_argument("--backend", default="openvino"); ap.add_argument("--det", default="PP-OCRv6_det_tiny"); ap.add_argument("--rec", default="PP-OCRv6_rec_small"); ap.add_argument("--mp", type=float, default=2.6)
    ap.add_argument("--threads", type=int, default=4); ap.add_argument("--errors", type=int, default=0); ap.add_argument("--only"); ap.add_argument("--reps", type=int, default=2); ap.add_argument("--cache")
    a = ap.parse_args()
    t = time.perf_counter()
    from c2s_ocr import OCR
    ocr = OCR(a.models, a.threads, a.backend, a.det, a.rec, cache_dir=a.cache); ocr.det.max_pixels = a.mp * 1e6; ocr.cache_size = 0
    t1 = time.perf_counter(); ocr.warm(); ocr.det(np.zeros((1200, 1920, 3), np.uint8)); print('warm-up %.2fs' % (time.perf_counter() - t1))
    load = time.perf_counter() - t
    rows, allres, errs, C = [], [], [], [0, 0]
    for f in sorted(glob.glob(a.screens + "/*.json")):
        n = os.path.basename(f)[:-5]
        if a.only and a.only not in n: continue
        img = cv2.imread(f[:-5] + ".png"); gt = json.load(open(f))
        best = None
        for r in range(a.reps):
            first = []
            t0 = time.perf_counter(); lines = ocr(img, on_lines=lambda l, first=first, t0=t0: first or first.append(time.perf_counter() - t0)); dt = time.perf_counter() - t0
            if best is None or dt < best[0]: best = (dt, first[0])
        words = [(w["text"], w["box"]) for l in lines for w in l["words"]]
        res, cj = score_words(gt, words); C[0] += cj[0]; C[1] += cj[1]
        ok = sum((x[1] is not None and norm(x[1]) == norm(x[0]["t"])) for x in res)
        rows.append((n, ok / max(1, len(res)), st.median(x[2] for x in res), best[1] * 1000, best[0] * 1000)); allres += res
        errs += [(n, x[0]["t"], x[1], round(x[0]["fs"], 1)) for x in res if (x[1] is None or norm(x[1]) != norm(x[0]["t"]))]
        print("%-20s acc %.3f iou %.3f first %4.0f total %4.0f  words %d" % (*rows[-1], len(res)))
    d = np.array([x[3] for x in allres if x[3]])
    print("ALL acc %.4f medIoU %.3f p10IoU %.3f  cjk-chars %.3f load %.2fs  mean total 1920: %.0f  3440: %.0f" % (sum((x[1] is not None and norm(x[1]) == norm(x[0]["t"])) for x in allres) / len(allres), st.median(x[2] for x in allres), np.percentile([x[2] for x in allres], 10), C[0] / max(1, C[1]), load, np.mean([r[4] for r in rows if not r[0].startswith("uw")] or [0]), np.mean([r[4] for r in rows if r[0].startswith("uw")] or [0])))
    print("edge err px (L,R,T,B) median", np.median(d, 0).round(1), "p5", np.percentile(d, 5, 0).round(1), "p95", np.percentile(d, 95, 0).round(1))
    import resource; print('cpu s', round(time.process_time(), 1), "peak RSS MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024)
    step = max(1, len(errs) // a.errors) if a.errors else 1
    for e in errs[::step][:a.errors]: print("  ", *e)
