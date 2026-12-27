import random
import subprocess
import unittest

from server import fit
from server.app import App
from server.base import Error
from tests.support import temporary
from tests.test_pgs import bar, shown, sup
from tools import programs

FFMPEG, MKVMERGE = programs.find("ffmpeg"), programs.find("mkvmerge")


def spoken(seed, n=300):
    """When people speak: lines that begin from one to eight seconds apart."""
    chance, t, out = random.Random(seed), 5, []
    for _ in range(n):
        t += chance.uniform(1, 8)
        out.append(round(t, 3))
    return out


def other(starts, seed, share=.7):
    """The same dialogue in another language: some lines are missing, some are new and none is exact."""
    chance = random.Random(seed)
    return sorted([t + chance.uniform(-.12, .12) for t in starts if chance.random() < share] + [chance.uniform(5, starts[-1]) for _ in range(len(starts) // 5)])


def srt(rows):
    def clock(t):
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "".join(f"{n}\n{clock(t)} --> {clock(t + .8)}\n{text}\n\n" for n, (t, text) in enumerate(rows, 1))


class ShiftTests(unittest.TestCase):
    def test_the_shift_is_found(self):
        for seed, off in enumerate((0, 2.35, -47.1, 312.4)):
            right = spoken(seed)
            ms, same = fit.propose([t - off for t in other(right, seed + 50)], right)
            self.assertAlmostEqual(ms / 1000, off, delta=.1)
            self.assertGreater(same, 150)

    def test_another_video_or_speed_is_not(self):
        for seed in range(6):
            self.assertIsNone(fit.propose(spoken(seed), spoken(seed + 100)))
            self.assertIsNone(fit.propose([t * 24 / 25 for t in spoken(seed)], spoken(seed)))
        for loose, right in (([], [1]), ([1], []), ([1, 2, 3], [1, 2, 3])):
            self.assertIsNone(fit.propose(loose, right))

    def test_a_hundred_signs_at_a_time_count_as_one(self):
        right = spoken(3)
        signs = [t for t in (50, 400, 700) for _ in range(300)]
        ms, _ = fit.propose(sorted([t - 9 for t in right] + signs), sorted(right + signs))
        self.assertAlmostEqual(ms / 1000, 9, delta=.1)


@unittest.skipUnless(FFMPEG and MKVMERGE, "FFmpeg or MKVToolNix is not installed")
class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        entry = self.root / "entrada"
        entry.mkdir()
        (self.root / "sortida").mkdir()
        self.right = spoken(1, 40)
        said, drawn, clip = self.root / "a.srt", self.root / "a.sup", self.root / "clip.mkv"
        said.write_text(srt([(t, f"Line {n}") for n, t in enumerate(self.right)]), "utf-8")
        drawn.write_bytes(sup([(t + part, shown([(300, 900, bar(120 + n))] if not part else [])) for n, t in enumerate(self.right) for part in (0, .9)]))
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=5:d=2", "-c:v", "mpeg4", clip], check=True)
        subprocess.run([MKVMERGE, "-q", "-o", entry / "film.mkv", clip, said, drawn], check=True)
        # As many of those that are found loose: not in UTF-8
        (entry / "solt.srt").write_text(srt([(t + 4, f"Línia {n}") for n, t in enumerate(self.right)]), "cp1252")
        self.app = App(self.root, self.root / "state")
        self.addCleanup(self.app.sky.pool.shutdown)
        ids = {s["name"]: s["id"] for s in self.app.get(["tracks", "sources"], {})}
        self.work = self.app.post(["tracks"], dict(sourceId=ids["film.mkv"]))["id"]
        self.loose = ids["solt.srt"]
        d = self.app.get(["tracks", self.work], {})
        self.rev = self.app.post(["tracks", self.work, "files"], dict(rev=d["rev"], add=self.loose))["rev"]

    def ask(self, ref, tid=0, file=None):
        return self.app.get(["tracks", self.work, "fit"], dict(file=[file or self.loose], tid=[str(tid)], ref=[str(ref)]))

    def test_beside_text(self):
        found = self.ask(1)
        self.assertEqual((found["ms"], found["same"], found["count"]), (-4000, 40, 40))
        self.assertEqual([[r["mine"]["text"] for r in part] for part in found["parts"]],
                         [["Línia 0", "Línia 1", "Línia 2"], ["Línia 19", "Línia 20", "Línia 21"], ["Línia 37", "Línia 38", "Línia 39"]])
        self.assertTrue(all(r["beside"]["text"][4:] == r["mine"]["text"][5:] and r["gap"] == 0 for part in found["parts"] for r in part))
        self.assertEqual(self.app.get(["tracks", self.work], {})["rev"], self.rev)  # it only proposes
        self.assertEqual(self.app.post(["tracks", self.work, "files"], dict(rev=self.rev, file=self.loose, ms=found["ms"]))["files"][0]["sync"]["ms"], -4000)

    def test_beside_pictures(self):
        found = self.ask(2)
        self.assertEqual(found["ms"], -4000)
        self.assertEqual([r["beside"]["w"] for r in found["parts"][2]], [157, 158, 159])

    def test_what_does_not_fit(self):
        (self.root / "entrada/altre.srt").write_text(srt([(t, "Res") for t in spoken(9, 40)]), "utf-8")
        key = next(s["id"] for s in self.app.get(["tracks", "sources"], {}) if s["name"] == "altre.srt")
        self.app.post(["tracks", self.work, "files"], dict(rev=self.rev, add=key))
        self.assertEqual(self.ask(1, file=key), dict(ms=None))
        for bad in (dict(ref=0), dict(ref=9), dict(ref=1, tid=4), dict(ref=1, file="no")):
            with self.assertRaises(Error):
                self.ask(**bad)
