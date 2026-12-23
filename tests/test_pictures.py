import json
import os
import shutil
import subprocess
import threading
import unittest
from unittest.mock import patch

from server import pictures
from server.base import Error, ident, read, write
from server.pictures import LIST, Pictures
from server.scenes import FFMPEG
from tests.support import temporary
from tests.test_http import Http
from tests.test_release import title

NAMES = ["1a_source.png", "1b_encode.png", "2a_source.png", "2b_encode.png"]


def row(minute, m, level="mid/bright", ep=None):
    return dict(minute=minute, m=m, level=level, ep=ep)


def clip(path, *args, size="1280x720"):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:r=24:d=12", *args, str(path)], check=True)


class Choice(unittest.TestCase):
    def test_the_weakest_a_dark_one_and_typical_ones(self):
        rows = [row(i, 2 + i % 3) for i in range(9)] + [row(9, 8), row(10, 5, "dark"), row(11, 3, "dark"), row(None, 99)]
        found = pictures.choose(rows)
        self.assertEqual([r["minute"] for _, r in found], sorted(r["minute"] for _, r in found))
        self.assertEqual({k: r["minute"] for k, r in found if k != "typical"}, dict(weakest=9, dark=10))
        typical = [r for k, r in found if k == "typical"]
        self.assertEqual((len(typical), {r["m"] for r in typical}), (3, {3}))
        self.assertEqual([k for k, _ in pictures.choose([row(1, 2)])], ["weakest"])  # the same one is not taken twice
        self.assertEqual(pictures.choose([]), [])

    def test_links_by_name_or_in_order(self):
        named = ["https://i.example/a/2b-encode.png", "https://i.example/b/1a-source.png", "https://i.example/77_1b_encode.png", "https://i.example/d/2a_source.png"]
        self.assertEqual(pictures.links("\n".join(named), NAMES), [named[1], named[2], named[3], named[0]])
        plain = [f"https://i.example/{c}.jpg" for c in "wxyz"]
        self.assertEqual(pictures.links(" ".join(f"[url=https://e.example/{c}][img]{u}[/img][/url]" for c, u in zip("wxyz", plain)), NAMES), plain)
        for text, said in (("", "Calen 4"), (" ".join(plain[:3]), "n’hi ha 3"), ("\n".join(named[:3]), "2a_source"),
                           ("\n".join([*named, "https://i.example/e/1a_source.png"]), "1a_source"), ("https://t1.example/thumbs/1/x.png https://e.example/show/1/x.png", "miniatures")):
            with self.assertRaisesRegex(Error, said):
                pictures.links(text, NAMES)

    def test_the_block(self):
        listed = dict(pairs=[dict(source=a, encode=b, hdr=True) for a, b in (NAMES[:2], NAMES[2:])])
        text = pictures.block(listed, dict(lang="ca", links=" ".join(f"https://e.example/{i}.png" for i in range(4))))
        self.assertTrue(text.startswith("[b][size=16]Comparació[/size][/b]\nImatges HDR"))
        self.assertTrue(text.endswith("[comparison=Font, Encode]\nhttps://e.example/0.png https://e.example/1.png\nhttps://e.example/2.png https://e.example/3.png\n[/comparison]"))
        for body in ({}, dict(lang="fr", links=""), dict(lang="ca", links=1), dict(lang="ca", links="", more="")):
            with self.assertRaises(Error):
                pictures.block(listed, body)


@unittest.skipUnless(shutil.which(FFMPEG), "FFmpeg is not here")
class Made(unittest.TestCase):
    """Real clips of a few seconds."""
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "La neu"
        (self.root / "sortida").mkdir()
        self.setup(self.job, "La neu")
        self.titles = [title(id=ident(self.job), name="La neu", cropsDone=True)]
        self.rows = [row(0, 3), row(.1, 5)]
        self.pictures = Pictures(self.root, self.root / "state", lambda: self.titles, threading.Lock(), lambda path: self.rows)
        self.folder = self.root / "sortida/La neu.comparativa"

    def setup(self, job, name, *vf):
        source, output = self.root / "entrada" / f"{name}.mkv", self.root / "sortida" / f"{name}.mkv"
        clip(source, "-c:v", "libx264", "-qp", "1")
        subprocess.run([FFMPEG, "-v", "error", "-i", str(source), "-vf", ",".join(["crop=1280:640:0:40", *vf]), "-c:v", "libx264", "-qp", "1", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",  # said, not converted
                        str(output)], check=True)
        write(job / "job.json", dict(source=str(source), output=str(output), crop="1280:640:0:40"))
        write(job / "verify_result.json", dict(alignment_bad=0))

    def raw(self, path):
        return subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout

    def test_pairs_are_the_same_frame_with_the_same_colours(self):
        self.pictures.tick()
        at = self.pictures.data["since"] + 5
        os.utime(self.job / "verify_result.json", (at, at))
        self.assertEqual(self.pictures.about(self.job, self.titles[0])["state"], "new")
        self.pictures.tick()
        found = self.pictures.about(self.job, self.titles[0])
        self.assertEqual((found["state"], [p["frame"] for p in found["pairs"]], [p["kind"] for p in found["pairs"]]), ("done", [0, 144], ["typical", "weakest"]))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted([*NAMES, LIST]))
        for a, b in (NAMES[:2], NAMES[2:]):
            one, two = self.raw(self.folder / a), self.raw(self.folder / b)
            self.assertEqual(len(one), 1280 * 640 * 3)
            step = one[::997], two[::997]
            self.assertLess(sum(abs(x - y) for x, y in zip(*step)) / len(step[0]), 2)  # another frame, or BT.601, is far more
        shutil.rmtree(self.folder)
        self.pictures.tick()
        self.assertFalse(self.folder.exists())  # a person took them away
        self.pictures.ask(self.job, self.titles[0])
        self.assertEqual(self.pictures.about(self.job, self.titles[0])["state"], "making")
        write(pictures.partial(self.folder) / LIST, dict(version=1, pairs=[dict(source=NAMES[0])]))
        self.assertEqual(self.pictures.about(self.job, self.titles[0])["pairs"], [dict(source=NAMES[0])])  # the ones made so far
        write(pictures.partial(self.folder) / "3a_source.png", b"of a failed try")
        self.pictures.tick()
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted([*NAMES, LIST]))

    def test_off_old_or_not_ready(self):
        self.pictures.data["since"] = 0
        for more in (dict(cropsDone=False), dict(step="verify"), dict(verdict=dict(state="reject"))):
            self.titles = [title(id=ident(self.job), name="La neu", **{"cropsDone": True, **more})]
            self.pictures.tick()
            self.assertIsNone(self.pictures.about(self.job, self.titles[0]))
            with self.assertRaises(Error):
                self.pictures.ask(self.job, self.titles[0])
        self.titles = [title(id=ident(self.job), name="La neu", cropsDone=True)]
        self.pictures.settings(dict(auto=False))
        self.pictures.tick()
        self.assertFalse(self.folder.exists())
        for body in ({}, dict(auto=1), dict(auto=True, lang="es")):
            with self.assertRaises(Error):
                self.pictures.settings(body)

    def test_a_failure_is_told_once_and_leaves_no_folder(self):
        self.pictures.data["since"] = 0
        (self.root / "entrada/La neu.mkv").unlink()
        with patch("traceback.print_exc"), patch.object(pictures, "make", side_effect=pictures.make) as make:
            self.pictures.tick()
            self.pictures.tick()
        self.assertEqual(make.call_count, 1)
        found = self.pictures.about(self.job, self.titles[0])
        self.assertEqual(found["state"], "failed")
        self.assertIn("La font ja no hi és", found["reason"])
        self.assertFalse(self.folder.exists())

    def test_black_is_not_a_scene(self):
        self.setup_black = self.root / "jobs/Negre"
        clip(self.root / "entrada/Negre.mkv", "-vf", "drawbox=t=fill:c=black")
        shutil.copy(self.root / "entrada/Negre.mkv", self.root / "sortida/Negre.mkv")
        write(self.setup_black / "job.json", dict(source=str(self.root / "entrada/Negre.mkv"), output=str(self.root / "sortida/Negre.mkv")))
        with self.assertRaisesRegex(Error, "cap escena"):
            pictures.make(self.root, self.setup_black, self.titles[0], lambda path: [row(0, 1)])

    def test_a_series_beside_its_folder(self):
        job = self.root / "jobs/Cel"
        write(job / "series.json", dict(output_dir=str(self.root / "sortida/Cel")))
        eps = [dict(ep=f"S01E0{i}", cropsDone=True, vmaf=None) for i in (1, 2)]
        for e in eps:
            self.setup(job / "episodes" / e["ep"], e["ep"])
        pictures.make(self.root, job, title(kind="series", episodes=eps), lambda path: [row(0, 2 if path.name == "S01E01" else 4)])
        found = read(self.root / "sortida/Cel.comparativa" / LIST)
        self.assertEqual([(p["ep"], p["kind"]) for p in found["pairs"]], [("S01E01", "typical"), ("S01E02", "weakest")])


class Routes(Http):
    def test_the_page(self):
        url = f"/api/v1/titles/{ident(self.job)}/pictures"
        write(self.job / "job.json", dict(source="C:/x/a.mkv", output=str(self.root / "sortida/b.mkv")))
        self.assertIsNone(self.fetch(url))
        send = lambda path, status, **body: self.fetch(path, status, self.headers, json.dumps(body).encode())
        for path in (url, url + "/open", url + "/block"):
            send(path, 409)
        write(self.root / "sortida/b.comparativa" / LIST, dict(version=1, pairs=[dict(source=NAMES[0], encode=NAMES[1], hdr=False)]))
        self.assertEqual(self.fetch(url)["state"], "done")
        self.fetch(f"{url}/{NAMES[0]}", 404)  # in the list, but taken away
        write(self.root / "sortida/b.comparativa" / NAMES[0], b"\x89PNG")
        write(self.root / "sortida/b.comparativa/other.png", b"other")
        self.assertEqual(self.fetch(f"{url}/{NAMES[0]}"), b"\x89PNG")
        for name in ("other.png", LIST):
            self.fetch(f"{url}/{name}", 404)
        write(pictures.partial(self.root / "sortida/b.comparativa") / NAMES[0], b"new")
        with patch.object(pictures.Pictures, "about", return_value=dict(state="making", folder=str(self.root / "sortida/b.comparativa"), pairs=[dict(source=NAMES[0], encode=NAMES[1])])):
            self.assertEqual(self.fetch(f"{url}/{NAMES[0]}"), b"new")  # while they are made
        with patch("server.app.show") as show:
            send(url + "/open", 200)
        show.assert_called_once_with(str(self.root / "sortida/b.comparativa"))
        self.assertIn("[comparison=Source, Encode]\nhttps://e.example/1.png https://e.example/2.png\n",
                      send(url + "/block", 200, lang="en", links="https://e.example/1.png\nhttps://e.example/2.png")["block"])
        self.assertEqual(self.fetch("/api/v1/snapshot")["pictures"], dict(auto=True))
        self.assertEqual(send("/api/v1/pictures", 200, auto=False), dict(auto=False))


if __name__ == "__main__":
    unittest.main()
