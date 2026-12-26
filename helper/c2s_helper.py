#!/usr/bin/env python3
"""Circle to Search vision helper: on-device OCR, barcodes and object rectangles.

JSON Lines on stdin/stdout, logs on stderr, no network.

    {"op": "analyze", "id": 1, "paths": ["top.png", "bottom.png"], "delete": true}
        -> "boxes": where the text lines are, with paragraph ("block") and background ("pane")
        -> "regions": objects, "codes": QR and bar codes, then "done"
    {"op": "read", "id": 1, "lines": [4, 5]}      reads those lines, the newest request first
        -> "lines": text and word boxes; a line that turns out not to be text has no words
    {"op": "cancel", "target": 1}                 forgets the screenshot; also "ping" and "quit"

Finding text is cheap and reading it is not, so nothing is read until someone points at it."""
import argparse
import ctypes
import json
import logging
import os
import queue
import select
import signal
import sys
import threading
import time

# Before anything imports numpy: its maths library otherwise starts one busy-waiting thread
# per core, which costs seconds of CPU time and is never used here.
os.environ["OPENBLAS_NUM_THREADS"] = "1"

VERSION = "1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("c2s")
MAX_PIXELS = 100_000_000
IMAGE_MAGIC = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF", b"BM", b"P6")


def be_polite(nice):
    """Stay out of the compositor's way: low priority, batch scheduling, few malloc arenas."""
    try:
        os.nice(max(0, nice - os.nice(0)))
        os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
    except OSError as e:
        log.debug("scheduling: %s", e)
    try:
        libc = ctypes.CDLL(None)
        libc.mallopt(-8, 2)                        # M_ARENA_MAX
        return lambda: libc.malloc_trim(0)
    except (OSError, AttributeError):
        return lambda: None


class Out:
    """The protocol stream.  Library prints to fd 1 are diverted to stderr."""

    def __init__(self):
        self.f = os.fdopen(os.dup(1), "wb", buffering=0)
        os.dup2(2, 1)
        self.lock = threading.Lock()

    def send(self, obj):
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace") + b"\n"
        try:
            with self.lock:
                view = memoryview(data)
                while view:
                    view = view[self.f.write(view):]
        except (BrokenPipeError, OSError):
            os._exit(0)                            # the shell went away


def r1(box):
    return [round(float(v), 1) for v in box]


class Job:
    def __init__(self, req):
        self.id, self.paths = req.get("id"), req["paths"]
        self.delete = bool(req.get("delete"))
        f = req.get("focus")
        ok = isinstance(f, (list, tuple)) and len(f) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e7 for v in f)
        self.focus = f if ok else None
        self.gone = threading.Event()              # cancelled or superseded
        self.read_all = bool(req.get("read"))      # for tests: read every line before "done"
        self.lock, self.wanted, self.asked = threading.Lock(), [], set()
        self.img, self.boxes, self.blocks, self.ems = None, (), (), {}

    def want(self, ids):
        """Queue lines to read, ahead of what was asked for earlier."""
        with self.lock:
            new = [i for i in dict.fromkeys(ids) if i not in self.asked]
            self.wanted = new + [i for i in self.wanted if i not in new]

    def take(self, n):
        with self.lock:
            batch, self.wanted = self.wanted[:n], self.wanted[n:]
            self.asked.update(batch)
        return [i for i in batch if 0 <= i < len(self.boxes)]

    def load(self, pool):
        """Read (and, if asked, delete) the screenshot, which comes in strips -> BGR array."""
        import cv2
        import numpy as np
        strips, pixels = [], 0
        for path in self.paths:
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError as e:
                raise ValueError(f"cannot read image: {e.strerror or e}") from None
            if len(data) >= 24 and data[:8] == IMAGE_MAGIC[0]:
                w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
                pixels += w * h
                if pixels > MAX_PIXELS:
                    raise ValueError(f"image too large: {w}x{h}")
            strips.append(data)
        self.discard()
        strips = list(pool.map(lambda d: cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR) if d else None, strips))
        if not strips or any(s is None or s.shape[1] != strips[0].shape[1] for s in strips):
            raise ValueError("not a readable image")
        return strips[0] if len(strips) == 1 else np.concatenate(strips)

    def discard(self):
        """Remove the screenshot when asked to - but never a file that is not an image."""
        if not self.delete:
            return
        self.delete = False
        for path in self.paths:
            try:
                with open(path, "rb") as f:
                    head = f.read(16)
                if head.startswith(IMAGE_MAGIC):
                    os.unlink(path)
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning("could not delete the screenshot: %s", e.strerror)


class Worker(threading.Thread):
    """Does one thing at a time, for any number of open screenshots (one per monitor)."""

    def __init__(self, ocr, out, trim):
        super().__init__(name="analyze", daemon=True)
        self.ocr, self.out, self.trim = ocr, out, trim
        self.q, self.lock, self.jobs = queue.Queue(), threading.Lock(), {}
        self.last_active = time.monotonic()

    def submit(self, job):
        with self.lock:
            old = self.jobs.get(job.id)
            self.jobs[job.id] = job
        if old:
            old.gone.set()
            self.q.put(old)
        self.q.put(job)

    def read(self, target, ids):
        with self.lock:
            job = self.jobs.get(target)
        if job:
            job.want(ids)
            self.q.put(job)

    def cancel(self, target):
        with self.lock:
            job = self.jobs.pop(target, None)
        if job:
            job.gone.set()
            self.q.put(job)

    def busy(self):
        return bool(self.jobs)

    def run(self):
        bloated = True
        while True:
            try:
                job = self.q.get(timeout=2 if bloated else None)
            except queue.Empty:                    # quiet for a moment: shrink
                self.ocr.release()
                self.trim()
                bloated = False
                continue
            if job.gone.is_set():
                job.discard()
                job.img = None
            else:
                bloated = True
                self.work(job)
            self.last_active = time.monotonic()
            del job

    def work(self, job):
        from c2s_ocr import Cancelled
        t0 = time.monotonic()
        try:
            if job.img is None:
                self.look(job)
                if job.read_all:
                    job.want(self.nearest_first(job))
                    self.read_wanted(job)
                self.emit(job, "done", ms=round((time.monotonic() - t0) * 1000))
                if not job.gone.is_set():
                    self.ocr.load()                # so the first line someone points at is quick
            self.read_wanted(job)
        except Cancelled:
            log.info("job %s cancelled", job.id)
        except ValueError as e:
            self.emit(job, "error", message=str(e))
        except MemoryError:
            self.emit(job, "error", message="out of memory")
        except Exception as e:
            log.exception("job %s failed", job.id)
            self.emit(job, "error", message=f"{type(e).__name__}: {e}")

    def emit(self, job, event, **kw):
        if not job.gone.is_set():
            self.out.send({"id": job.id, "event": event, **kw})

    def look(self, job):
        """Find text lines, objects and codes."""
        from c2s_codes import find_codes
        from c2s_regions import find_regions
        job.img = img = job.load(self.ocr.pool)
        job.boxes, blocks, panes = self.ocr.locate(img, job.gone.is_set)
        self.emit(job, "boxes", lines=[{"i": i, "box": r1([b[0], b[1], b[2] - b[0], b[3] - b[1]]), "block": k, "pane": p}
                                       for i, (b, k, p) in enumerate(zip(job.boxes, blocks, panes)) if self.ocr.can_read])
        job.blocks = blocks

        def report(event, find):
            try:
                found = [] if job.gone.is_set() else find()
            except Exception:
                log.exception("%s failed", event)
                found = []
            self.emit(job, event, **{event: found})

        for f in [self.ocr.pool.submit(report, "regions", lambda: find_regions(img, job.boxes, stop=job.gone.is_set)),
                  self.ocr.pool.submit(report, "codes", lambda: find_codes(img))]:
            f.result()

    @staticmethod
    def nearest_first(job):
        ids = range(len(job.boxes))
        if not job.focus:
            return sorted(ids, key=lambda i: (job.blocks[i], job.boxes[i][1], job.boxes[i][0]))
        fx, fy = job.focus
        return sorted(ids, key=lambda i: max(job.boxes[i][0] - fx, fx - job.boxes[i][2], 0) ** 2 + (3 * max(job.boxes[i][1] - fy, fy - job.boxes[i][3], 0)) ** 2)

    def read_wanted(self, job):
        while not job.gone.is_set() and (batch := job.take(self.ocr.threads)):
            self.ocr.load()
            found = self.ocr.pool.map(lambda i: self.ocr.line(job.img, job.boxes[i], job.blocks[i], job.ems), batch)
            self.emit(job, "lines", lines=[{**l, "i": i, "box": r1(l["box"]), "words": [{**w, "box": r1(w["box"])} for w in l["words"]]} if l
                                           else {"i": i, "words": []} for i, l in zip(batch, found)])


def lines_from(fd, timeout):
    """Yield complete stdin lines; None on every timeout tick; ends at EOF."""
    buf, skipping = b"", False
    while True:
        if not select.select([fd], [], [], timeout)[0]:
            yield None
            continue
        data = os.read(fd, 65536)
        if not data:
            if buf.strip() and not skipping:
                yield buf
            return
        buf += data
        *full, buf = buf.split(b"\n")
        for line in full:
            if not skipping:
                yield line
            skipping = False
        if len(buf) > 1 << 20:                     # runaway garbage without a newline
            buf, skipping = b"", True


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--idle-timeout", type=float, default=30, metavar="SECONDS", help="exit after this long without a screenshot (0 = never); the extension normally ends the helper itself")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--nice", type=int, default=10)
    ap.add_argument("--models", default=os.environ.get("C2S_MODELS") or os.path.join(os.path.dirname(sys.prefix), "models"))
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.INFO if a.verbose else logging.WARNING, format="c2s-helper: %(message)s")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    out = Out()
    trim = be_polite(a.nice)
    signal.alarm(60)                               # a start-up that hangs dies, whatever holds the GIL
    try:
        import cv2
        cv2.setNumThreads(1)
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")         # Tesseract: one line per thread is faster
        from c2s_ocr import OCR
        cores = os.cpu_count() or 4
        # finding text is short and everybody waits for it, so it may use more threads
        ocr = OCR(a.models, max(1, min(a.threads, cores)), det_threads=max(1, min(3 * a.threads, cores // 2)))
        import c2s_codes  # noqa: F401
    except Exception as e:
        log.exception("start-up failed")
        out.send({"event": "error", "message": f"start-up failed: {e}"})
        return 1
    signal.alarm(0)
    worker = Worker(ocr, out, trim)
    out.send({"event": "ready", "engine": ocr.name, "version": VERSION})
    worker.start()

    for line in lines_from(0, 1.0):
        if line is None:
            if a.idle_timeout and not worker.busy() and time.monotonic() - worker.last_active > a.idle_timeout:
                log.info("idle, exiting")
                break
            continue
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except (ValueError, RecursionError):
            req = None
        if not isinstance(req, dict):
            out.send({"event": "error", "message": "bad request: not a JSON object"})
            continue
        op, tag = req.get("op"), {"id": req["id"]} if "id" in req else {}
        worker.last_active = time.monotonic()
        if op == "analyze":
            paths = req.get("paths")
            if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p and "\0" not in p for p in paths):
                out.send({**tag, "event": "error", "message": "bad request: analyze needs paths"})
                continue
            worker.submit(Job(req))
        elif op == "read":
            ids = req.get("lines")
            if not isinstance(ids, list) or not all(type(i) is int for i in ids):
                out.send({**tag, "event": "error", "message": "bad request: read needs line numbers"})
                continue
            worker.read(req.get("id"), ids)
        elif op == "cancel":
            worker.cancel(req.get("target"))
        elif op == "ping":
            out.send({**tag, "event": "pong"})
        elif op == "quit":
            break
        else:
            out.send({**tag, "event": "error", "message": "bad request: unknown op"})
    # stdin closed or quit: stop at once, but do not leave a screenshot behind
    for job in list(worker.jobs.values()):
        job.gone.set()
        job.discard()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
