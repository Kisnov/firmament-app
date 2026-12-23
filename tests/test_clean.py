import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from server import clean
from server.base import Error, ident, write
from server.system import WINDOWS, fits
from tests.support import temporary
from tests.test_http import Http
from tests.test_release import title


def finished(root, folder, name, dv=False):
    """A job whose encode is over, as the tools leave it: pieces, final file, state and check, in this order."""
    for piece in ("chunks/chunk_000.mkv", "chunks/chunk_001.mkv", "chunks/params.json"):
        write(folder / piece, b"x" * 400)
    write(folder / "video_joined.mkv", b"x" * 1000)
    if dv:
        write(folder / "video_dv.mkv", b"x" * 1000)
    write(root / "entrada" / name, b"source")
    write(root / "sortida" / name, b"x" * 1100)
    write(folder / "audio.flac", b"flac")
    write(folder / "job.json", dict(source=str(root / "entrada" / name), output=str(root / "sortida" / name)))
    write(folder / "encode_state.json", dict(total_frames=9))
    write(folder / "verify_result.json", dict(packets_enc=9, alignment_bad=0))
    old = time.time() - 1000
    for path in folder.rglob("*"):
        os.utime(path, (old, old))
    for i, path in enumerate(("encode_state.json", "verify_result.json"), 1):
        os.utime(folder / path, (old + i, old + i))


class Clean(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "La neu"
        finished(self.root, self.job, "La neu.mkv")
        self.title = title(id=ident(self.job), name="La neu", step="crops")
        self.bin = []
        self.enterContext(patch("server.clean.recycle", self.recycle))
        self.enterContext(patch("server.clean.fits", lambda path, size: size < 10**6))

    def recycle(self, path):
        self.bin.append(path.name)
        path.rename(self.root / f"bin-{len(self.bin)}")
        return True

    def about(self):
        return clean.about(self.root, self.job, self.title)

    def test_only_the_pieces_go(self):
        before = {p.relative_to(self.root) for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(self.about(), dict(bytes=2200))
        clean.sweep(self.root, self.job, self.title, dict(bytes=2200))
        self.assertEqual(self.bin, ["chunks", "video_joined.mkv"])
        gone = before - {p.relative_to(self.root) for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual({p.parts[2] for p in gone}, {"chunks", "video_joined.mkv"})
        self.assertIsNone(self.about())
        with self.assertRaises(Error):
            clean.sweep(self.root, self.job, self.title, dict(bytes=0))

    def test_any_doubt_and_nothing_goes(self):
        output, check = self.root / "sortida/La neu.mkv", self.job / "verify_result.json"
        state, config = self.job / "encode_state.json", self.job / "job.json"
        def text(path, **more):
            data, times = json.loads(path.read_text("utf-8")), path.stat()
            path.write_text(json.dumps(dict(data, **more)), "utf-8")
            os.utime(path, (times.st_atime, times.st_mtime))
        for what, break_it in dict(
                missing=output.unlink, short=lambda: output.write_bytes(b"x" * 900), frames=lambda: text(check, packets_enc=8),
                alignment=lambda: text(check, alignment_bad=1), dolby=lambda: text(check, dolby_vision_bad=2), unverified=check.unlink,
                old_check=lambda: os.utime(check, (1, 1)), unfinished=state.unlink, broken=lambda: state.write_text("{", "utf-8"),
                redone=lambda: os.utime(self.job / "chunks/chunk_001.mkv"), outside=lambda: text(config, output=str(self.root / "entrada/La neu.mkv")),
                source=lambda: text(config, source=str(self.job / "chunks/chunk_000.mkv"))).items():
            with self.subTest(what):
                kept = {p: (p.read_bytes(), p.stat()) for p in (output, check, state, config, self.job / "chunks/chunk_001.mkv")}
                break_it()
                self.assertIsNone(self.about())
                for path, (data, stat) in kept.items():
                    path.write_bytes(data)
                    os.utime(path, (stat.st_atime, stat.st_mtime))
        self.assertTrue(self.about())
        for more in (dict(step="encode"), dict(gone=True), dict(verdict=dict(state="reject"))):
            self.assertIsNone(clean.about(self.root, self.job, dict(self.title, **more)))

    def test_asked_again_when_it_is_not_what_was_said(self):
        for body in ({}, dict(bytes="2200"), dict(bytes=2200, path="x"), dict(bytes=True)):
            with self.assertRaises(Error):
                clean.sweep(self.root, self.job, self.title, body)
        with self.assertRaisesRegex(Error, "han canviat"):
            clean.sweep(self.root, self.job, self.title, dict(bytes=2199))
        self.assertEqual(self.bin, [])

    def test_what_does_not_fit_in_the_bin_stays(self):
        with patch("server.clean.fits", return_value=False), self.assertRaisesRegex(Error, "No hi cap"):
            clean.sweep(self.root, self.job, self.title, dict(bytes=2200))
        self.assertEqual(self.bin, [])
        with patch("server.clean.recycle", return_value=False), self.assertRaisesRegex(Error, "chunks encara hi és"):
            clean.sweep(self.root, self.job, self.title, dict(bytes=2200))
        self.assertTrue((self.job / "video_joined.mkv").exists())

    def test_dolby_vision_and_series(self):
        job, episodes = self.root / "jobs" / "Sèrie", []
        for ep, dv in (("E01", True), ("E02", False)):
            finished(self.root, job / "episodes" / ep, f"{ep}.mkv", dv)
            episodes.append(dict(ep=ep))
        whole = title(id=ident(job), kind="series", step="done", episodes=episodes)
        self.assertEqual(clean.about(self.root, job, whole), dict(bytes=5400))
        self.assertIsNone(clean.about(self.root, job, dict(whole, step="encode")))
        clean.sweep(self.root, job, whole, dict(bytes=5400))
        self.assertEqual(self.bin.count("chunks"), 2)
        self.assertEqual(self.bin.count("video_dv.mkv"), 1)

    @unittest.skipUnless(WINDOWS, "The Bin of Windows has a limit")
    def test_the_limit_of_the_bin(self):
        self.assertFalse(fits(self.root, 10**15))
        self.assertFalse(fits(Path("//127.0.0.1/none"), 1))


class Asked(Http):
    def test_only_when_nothing_runs(self):
        finished(self.root, self.job, "film.mkv")
        write(self.job / "vmaf_full.json", dict(hmean=97, p1=95, min=90, target=95))
        url = "/api/v1/titles/" + ident(self.job)
        bytes_ = self.fetch(url)["clean"]["bytes"]
        body = json.dumps(dict(bytes=bytes_)).encode()
        with patch("server.clean.recycle", side_effect=lambda p: p.rename(self.root / p.name)) as gone, patch("server.clean.fits", return_value=True):
            self.fetch(url + "/clean", 403, None, body)
            with patch("server.reader.external", return_value=True):
                self.assertIn("feina en curs", self.fetch(url + "/clean", 409, self.headers, body)["error"]["message"])
            gone.assert_not_called()
        with patch("server.clean.recycle", side_effect=lambda p: p.rename(self.root / p.name)), patch("server.clean.fits", return_value=True):
            self.assertEqual(self.fetch(url + "/clean", 200, self.headers, body), dict(bytes=bytes_))
        self.assertIsNone(self.fetch(url)["clean"])


if __name__ == "__main__":
    unittest.main()
