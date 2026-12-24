#!/usr/bin/env python3
"""Region hit rate on make_screens.py output: tight = every edge within 2 px."""
import collections, glob, json, os, pickle, sys, time
import cv2
H = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."); sys.path.insert(0, H)
find_regions = __import__(os.environ.get('REGIONS', 'c2s_regions')).find_regions      # REGIONS=other_module to compare
screens, only = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
false, cpu = 0, []
tight, loose, tot = collections.Counter(), collections.Counter(), collections.Counter()
cache = screens + "/textboxes.pkl"          # detector boxes, so this script needs no OCR run
names = {os.path.basename(f)[:-5] for f in glob.glob(screens + "/*.json")}
if not os.path.exists(cache) or names - pickle.load(open(cache, "rb")).keys():
    from c2s_ocr import OCR
    e = OCR(os.path.expanduser("~/.cache/c2s-bench/models"))
    pickle.dump({os.path.basename(f)[:-4]: e.detect(cv2.imread(f)) for f in glob.glob(screens + "/*.png") if "qr" not in f}, open(cache, "wb"))
TB = pickle.load(open(cache, "rb"))
cv2.setNumThreads(1)
for f in sorted(glob.glob(screens + "/*.json")):
    n = os.path.basename(f)[:-5]
    if only not in n: continue
    img, gt = cv2.imread(f[:-5] + ".png"), json.load(open(f))
    t = time.process_time(); R = find_regions(img, TB[n]); dt = (time.process_time() - t) * 1000
    miss = []
    if n.startswith("plain_"): false = false + len(R)
    cpu.append(dt)
    for g in gt["regions"]:
        b, k = g["b"], g["k"]
        if k == "icon":          # icon files have transparent padding: compare with the visible artwork
            x, y, w, h = (int(round(q)) for q in b); c = img[y:y + h, x:x + w].astype(int); m = abs(c - c[0, 0]).max(2) > 12
            ys, xs = m.any(1).nonzero()[0], m.any(0).nonzero()[0]; b = [x + xs[0], y + ys[0], xs[-1] - xs[0] + 1, ys[-1] - ys[0] + 1]
        err = [max(abs(r["box"][0] - b[0]), abs(r["box"][1] - b[1]), abs(r["box"][0] + r["box"][2] - b[0] - b[2]), abs(r["box"][1] + r["box"][3] - b[1] - b[3])) for r in R] or [999]
        tot[k] += 1; tight[k] += min(err) <= 2.01; loose[k] += min(err) <= max(4, 0.05 * min(b[2:]))
        if min(err) > 2.01: miss.append((k, [round(v) for v in b], round(min(err), 1)))
    print("%-20s %3d regions %4.0f cpu-ms  misses %s" % (n, len(R), dt, miss[:7]))
    v = img.copy()
    for r in R:
        x, y, w, h = r["box"]; cv2.rectangle(v, (x, y), (x + w - 1, y + h - 1), (0, 0, 255) if r["score"] < .6 else (0, 200, 0), 2)
    cv2.imwrite(os.path.join(os.path.dirname(os.path.abspath(screens)), f"reg_{n}.png"), v)
for k in tot: print("%-7s tight %3d/%3d  within 5%% %3d" % (k, tight[k], tot[k], loose[k]))
print("false regions on plain backdrops: %d   mean %.0f cpu-ms per screen" % (false, sum(cpu) / len(cpu)))
T = [k for k in tot if k != "window"]
print("ALL (no windows) tight %.3f loose %.3f" % (sum(tight[k] for k in T) / sum(tot[k] for k in T), sum(loose[k] for k in T) / sum(tot[k] for k in T)))
