#!/usr/bin/env python3
"""Latency of the real helper process, as the extension sees it.  python latency.py SCREENS [NAME,NAME...]"""
import glob, json, os, select, subprocess, sys, time
H = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "c2s_helper.py")
names = sys.argv[2].split(",") if len(sys.argv) > 2 else sorted(os.path.basename(f)[:-5] for f in glob.glob(sys.argv[1] + "/*.json"))
t = time.perf_counter()
p = subprocess.Popen([sys.executable, H], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
json.loads(p.stdout.readline()); print("cold start to ready %.2f s" % (time.perf_counter() - t))
mem = lambda k: next(int(l.split()[1]) // 1024 for l in open(f"/proc/{p.pid}/status") if l.startswith(k))
print("RSS at ready %d MB" % mem("VmRSS")); time.sleep(9)          # let the background warm-up finish
def run(n, note):
    img = os.path.abspath(f"{sys.argv[1]}/{n}.png"); w = json.load(open(img[:-4] + ".json")); f = [w["w"] * w["dpr"] / 2, w["h"] * w["dpr"] / 2]
    t, first = time.perf_counter(), {}
    p.stdin.write(json.dumps({"id": n, "op": "analyze", "paths": [img], "read": True}).encode() + b"\n"); p.stdin.flush()
    while True:
        e = json.loads(p.stdout.readline()); first.setdefault(e["event"], (time.perf_counter() - t) * 1000)
        if e["event"] in ("done", "error"): break
    print("%-20s %-7s first lines %4.0f  regions %4.0f  codes %4.0f  done %4.0f ms   RSS %d MB  load %s" % (n, note, *(first.get(k, 0) for k in ("lines", "regions", "codes", "done")), mem("VmRSS"), open("/proc/loadavg").read()[:4]), flush=True)
    return first["lines"], first["done"]
run(names[0], "(prime)")
R = [(n, run(n, "new")) for n in names]
run(names[-1], "repeat")
for tag, sel in (("1920x1200", [r for n, r in R if not n.startswith("uw")]), ("3440x1440", [r for n, r in R if n.startswith("uw")])):
    if sel: s = sorted(sel, key=lambda r: r[1]); print("%s  median first %.0f ms, median total %.0f ms, worst %.0f ms" % (tag, sorted(r[0] for r in sel)[len(sel) // 2], s[len(s) // 2][1], s[-1][1]))
print("peak RSS %d MB, idle RSS %d MB" % (mem("VmHWM"), mem("VmRSS")))
