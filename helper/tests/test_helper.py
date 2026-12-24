#!/usr/bin/env python3
"""End-to-end tests of the real helper process.

Run with the installed environment:
    ~/.local/share/circle-to-search/venv/bin/python helper/tests/test_helper.py"""
import json, os, pathlib, queue, shutil, statistics, subprocess, sys, tempfile, threading, time, unittest

import cv2
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
HELPER = HERE.parent / "c2s_helper.py"
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "bench")]
from score import iou, norm, score_words  # noqa: E402


class Helper:
    def __init__(self, *args):
        self.p = subprocess.Popen([sys.executable, str(HELPER), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.q, self.err = queue.Queue(), []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.err.extend(self.p.stderr), daemon=True).start()
        self.ready = self.next(30)

    def _read(self):
        for line in self.p.stdout:
            self.q.put(json.loads(line))           # every stdout line must be valid JSON
        self.q.put(None)

    def next(self, timeout=20):
        return self.q.get(timeout=timeout)

    def raw(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def send(self, **kw):
        if kw.get("op") == "analyze":
            kw.setdefault("read", True)
        if "path" in kw:
            kw["paths"] = [kw.pop("path")]
        self.raw(json.dumps(kw).encode() + b"\n")

    def until_done(self, id, timeout=40):
        out, end = [], time.time() + timeout
        while time.time() < end:
            e = self.next(timeout)
            if e is None:
                raise AssertionError("helper died: " + b"".join(self.err).decode())
            out.append(e)
            if e.get("id") == id and e["event"] in ("done", "error"):
                return out
        raise AssertionError("timeout")

    def pong(self):
        self.send(op="ping", id="p")
        while True:
            e = self.next()
            if e["event"] == "pong":
                return e

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        for f in (self.p.stdin, self.p.stdout, self.p.stderr):
            try:
                f.close()
            except OSError:
                pass


class Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="c2s-test-")
        cls.h = Helper()
        cls.page = str(HERE / "fixtures" / "page.png")
        cls.gt = json.loads((HERE / "fixtures" / "page.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.h.close()
        shutil.rmtree(cls.tmp)

    def image(self, name, img):
        p = os.path.join(self.tmp, name)
        cv2.imwrite(p, img)
        return p

    def busy_image(self):
        """Lots of text, so there is something to interrupt."""
        img = np.full((1400, 2400, 3), 250, np.uint8)
        for y in range(30, 1390, 26):
            for x in range(10, 2300, 400):
                cv2.putText(img, f"row {y} column {x} text", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (20, 20, 20), 1, cv2.LINE_AA)
        return self.image("busy.png", img)

    def test_ready_and_ping(self):
        self.assertEqual(self.h.ready["event"], "ready")
        self.assertTrue(self.h.ready["engine"] and self.h.ready["version"])
        self.assertEqual(self.h.pong(), {"event": "pong", "id": "p"})

    def test_page(self):
        self.h.send(id=1, op="analyze", path=self.page)
        ev = self.h.until_done(1)
        self.assertTrue(all(e["id"] == 1 for e in ev))
        kinds = [e["event"] for e in ev]
        self.assertEqual((kinds.count("regions"), kinds.count("codes"), kinds.count("done"), kinds[-1]), (1, 1, 1, "done"))
        lines = [l for e in ev if e["event"] == "lines" for l in e["lines"]]
        for l in lines:
            self.assertLessEqual({"text", "box", "conf", "block", "words"}, l.keys())
            self.assertEqual(" ".join(w["text"] for w in l["words"]), l["text"])
        res, _ = score_words(self.gt, [(w["text"], w["box"]) for l in lines for w in l["words"]])
        wrong = [(r[0]["t"], r[1]) for r in res if r[1] is None or norm(r[1]) != norm(r[0]["t"])]
        self.assertLessEqual(len(wrong), 2, wrong)
        self.assertGreater(statistics.median(r[2] for r in res), 0.85)
        # the two columns are separate blocks, each paragraph is one block
        left = {l["block"] for l in lines if l["box"][0] < 300 and 60 < l["box"][1] < 150}
        right = {l["block"] for l in lines if l["box"][0] > 300 and 60 < l["box"][1] < 150}
        self.assertEqual((len(left), len(right), left & right), (1, 1, set()))
        regions = [r["box"] for e in ev if e["event"] == "regions" for r in e["regions"]]
        for g in self.gt["regions"]:
            x, y, w, h = g["b"]
            err = min(max(abs(r[0] - x), abs(r[1] - y), abs(r[0] + r[2] - x - w), abs(r[1] + r[3] - y - h)) for r in regions)
            self.assertLessEqual(err, 2.01, g["k"])
        code, = [c for e in ev if e["event"] == "codes" for c in e["codes"]]
        self.assertEqual((code["text"], code["format"].replace(" ", "")), ("https://example.org/zażółć?id=42", "QRCode"))
        self.assertGreater(iou(code["box"], next(g["b"] for g in self.gt["regions"] if g["k"] == "qr")), 0.6)

    def test_reads_only_what_is_asked(self):
        self.h.send(id=60, op="analyze", path=self.page, read=False)
        ev = self.h.until_done(60)
        self.assertNotIn("lines", [e["event"] for e in ev])
        lines, = [e["lines"] for e in ev if e["event"] == "boxes"]
        self.assertGreater(len(lines), 5)
        self.h.send(id=60, op="read", lines=[3, 1, 9999])
        got = {}
        while len(got) < 2:
            got.update({l["i"]: l for l in self.h.next()["lines"]})
        self.assertEqual(set(got), {1, 3})
        for i, l in got.items():
            self.assertGreater(iou(l["box"], lines[i]["box"]), 0.4)
        self.h.send(id=60, op="read", lines=[1, 3])                  # already known
        self.h.send(id=61, op="read", lines=[2])                     # no such screenshot
        self.h.send(op="cancel", target=60)
        self.h.send(id=60, op="read", lines=[4])                     # forgotten
        self.h.pong()
        time.sleep(0.3)
        self.assertTrue(self.h.q.empty())

    def test_panes(self):
        img = np.full((300, 900, 3), 40, np.uint8)
        img[:, :260] = 52                                              # sidebar
        for x, y in ((20, 60), (20, 120), (300, 60), (300, 120), (600, 60)):
            cv2.putText(img, "some words", (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (230, 230, 230), 1, cv2.LINE_AA)
        self.h.send(id=62, op="analyze", path=self.image("panes.png", img), read=False)
        lines, = [e["lines"] for e in self.h.until_done(62) if e["event"] == "boxes"]
        side, main = ({l["pane"] for l in lines if (l["box"][0] < 260) == s} for s in (True, False))
        self.assertEqual((len(side), len(main), side & main), (1, 1, set()))

    def test_focus_first(self):
        for x, y, word in ((60, 25, "Zażółć"), (400, 75, "You")):
            self.h.send(id=2, op="analyze", path=self.page, focus=[x, y])
            ev = self.h.until_done(2)
            lines = [l for e in ev if e["event"] == "lines" for l in e["lines"]]
            self.assertIn(word, " ".join(l["text"] for l in lines[:4]))

    def test_delete(self):
        p = os.path.join(self.tmp, "shot.png")
        shutil.copy(self.page, p)
        self.h.send(id=3, op="analyze", path=p)
        self.h.until_done(3)
        self.assertTrue(os.path.exists(p))
        self.h.send(id=4, op="analyze", path=p, delete=True)
        self.assertEqual(self.h.until_done(4)[-1]["event"], "done")
        self.assertFalse(os.path.exists(p))

    def test_strips(self):
        """A screenshot cut into strips, through the middle of the text, gives the same lines."""
        img, words = cv2.imread(self.page), []
        whole = [self.page]
        strips = [self.image(f"strip{i}.png", img[y:y + 97]) for i, y in enumerate(range(0, len(img), 97))]
        for i, paths in enumerate((whole, strips)):
            self.h.send(id=70 + i, op="analyze", paths=paths, delete=paths is strips)
            words.append(sorted(l["text"] for e in self.h.until_done(70 + i) if e["event"] == "lines" for l in e["lines"] if l["words"]))
        self.assertTrue(words[0])
        self.assertEqual(*words)
        self.assertFalse(any(map(os.path.exists, strips)))
        self.h.send(id=72, op="analyze", paths=[self.page, self.image("narrow.png", img[:50, :60])])
        self.assertEqual(self.h.until_done(72)[-1]["event"], "error")

    def test_not_an_image_is_kept(self):
        p = os.path.join(self.tmp, "notes.txt")
        pathlib.Path(p).write_text("precious")
        self.h.send(id=5, op="analyze", path=p, delete=True)
        self.assertEqual(self.h.until_done(5)[-1]["event"], "error")
        self.assertTrue(os.path.exists(p))

    def test_missing_and_broken_files(self):
        broken = os.path.join(self.tmp, "broken.png")
        pathlib.Path(broken).write_bytes(pathlib.Path(self.page).read_bytes()[:200])
        for i, p in enumerate(("/nonexistent/x.png", self.tmp, broken)):
            self.h.send(id=10 + i, op="analyze", path=p)
            e = self.h.until_done(10 + i)[-1]
            self.assertEqual(e["event"], "error", p)
            self.assertTrue(e["message"])
        self.h.pong()

    def test_odd_sizes(self):
        noise = np.random.default_rng(0).integers(0, 255, (400, 700, 3), np.uint8)
        for i, img in enumerate((np.zeros((1, 1, 3), np.uint8), np.full((5, 3000, 3), 255, np.uint8), np.full((900, 4, 3), 9, np.uint8), noise, np.full((4400, 7000, 3), 240, np.uint8))):
            self.h.send(id=20 + i, op="analyze", path=self.image("odd.png", img), focus=[-5, 1e6])
            self.assertEqual(self.h.until_done(20 + i)[-1]["event"], "done", img.shape)

    def test_cancel(self):
        p = self.busy_image()
        self.h.send(id=30, op="analyze", path=p)
        while self.h.next()["event"] != "lines":
            pass
        self.h.send(op="cancel", target=30)
        self.h.pong()                              # everything after this is after the cancel
        time.sleep(1.5)
        self.assertTrue(self.h.q.empty(), "events after cancel")
        self.h.send(op="cancel", target="no such job")
        self.h.pong()

    def test_several_screenshots(self):
        late = os.path.join(self.tmp, "late.png")
        shutil.copy(self.page, late)
        self.h.send(id=40, op="analyze", path=self.busy_image())
        self.h.send(id=41, op="analyze", path=late, delete=True)
        self.h.send(op="cancel", target=41)                          # before it starts
        self.h.send(id=42, op="analyze", path=self.page, read=False)
        ev = self.h.until_done(42)
        self.assertEqual([e["id"] for e in ev if e["event"] == "done"], [40, 42])
        self.assertFalse(os.path.exists(late), "a cancelled screenshot must still be deleted")
        self.h.send(id=42, op="read", lines=[0])
        self.assertEqual(self.h.next()["id"], 42)

    def test_garbage(self):
        bad = [b"not json\n", b"[1,2]\n", b"null\n", b"\xff\xfe\x00\x80\n", b'{"op":"nope","id":7}\n', b'{"op":"analyze"}\n', b'{"op":"analyze","paths":5}\n', b'{"op":"analyze","paths":[]}\n', b'{"op":"analyze","paths":[7]}\n',
               b'{"op":"analyze","paths":["a\\u0000b"]}\n', b'{"op":"read","id":1}\n', b'{"op":"read","id":1,"lines":["a"]}\n', b"[" * 100000 + b"\n"]
        for b in bad:
            self.h.raw(b)
            self.assertEqual(self.h.next()["event"], "error", b[:40])
        self.h.raw(b"\n   \n")
        self.h.raw(b"x" * (3 << 20) + b"\n")       # runaway line: dropped, not buffered
        self.h.pong()
        for focus in ("x", [1], [None, 2], [True, 1], {"a": 1}):
            self.h.send(id=50, op="analyze", path=self.page, focus=focus)
            self.assertEqual(self.h.until_done(50)[-1]["event"], "done")

    def test_polite_and_offline(self):
        stat = pathlib.Path(f"/proc/{self.h.p.pid}/stat").read_text().rsplit(")", 1)[1].split()
        self.assertGreaterEqual(int(stat[16]), 10)
        fds = pathlib.Path(f"/proc/{self.h.p.pid}/fd")
        self.assertFalse([f for f in fds.iterdir() if f.is_symlink() and os.readlink(f).startswith("socket:")])
        mods = pathlib.Path(sys.prefix).glob("lib/python*/site-packages/openvino_telemetry")
        self.assertFalse(list(mods), "telemetry package present")


class Lifetime(unittest.TestCase):
    def ends(self, h, within):
        try:
            self.assertEqual(h.p.wait(within), 0)
        finally:
            h.close()

    def test_quit(self):
        h = Helper()
        h.send(op="quit")
        self.ends(h, 2)

    def test_stdin_closed_mid_job(self):
        h = Helper()
        h.send(id=1, op="analyze", path=str(HERE / "fixtures" / "page.png"))
        h.p.stdin.close()
        self.ends(h, 2)

    def test_idle_timeout(self):
        h = Helper("--idle-timeout", "2")
        t = time.time()
        self.ends(h, 25)
        self.assertGreater(time.time() - t, 1.5)

    def test_missing_models(self):
        h = Helper("--models", "/nonexistent")
        self.assertEqual(h.ready["event"], "error")
        self.assertEqual(h.p.wait(5), 1)
        h.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
