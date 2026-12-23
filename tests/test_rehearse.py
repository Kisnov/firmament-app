import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from server import rehearse
from tests.support import temporary


class Tools:
    """The part of the workspace's common.py that the rehearsal uses, without any video."""
    DEFAULT_PRESET, DOVI_TOOL, MKVEXTRACT, MKVMERGE = dict(x265="slow"), "dovi", "mkvextract", "mkvmerge"

    def __init__(self, rpus=1000, frames=1000, lead=0, back=48):
        self.rpus, self.frames, self.lead, self.back, self.said, self.calls, self.crops = rpus, frames, lead, back, [], [], []

    encoder_of = staticmethod(lambda job: "svtav1" if job["profile"].startswith("av1") else "x265")
    profile_params = encoder_args = staticmethod(lambda *a, **k: ("ffmpeg", []))
    hdr_info = staticmethod(lambda path: dict(dovi="sdr" not in path))

    def video_info(self, path):
        return dict(first_pts=self.lead / 24, width=3840, height=2160, fps_str="24/1")

    def probe(self, path, *args):
        return dict(packets=[dict(pts_time=str(n / 24)) for n in range(40)])

    def mkv_json(self, path):
        return dict(tracks=[dict(type="video", properties=dict(tag_number_of_frames=str(self.frames)))])

    def count_packets(self, path):
        return self.frames if path.endswith("source.mkv") else 48

    def dovi_extract(self, path, out, crop=False):
        self.crops.append(crop)
        Path(out).write_text(path)

    def dovi_summary(self, path):
        return (self.back if path.endswith("back.bin") else self.rpus), ""

    def run(self, args, check=True):
        if "editor" in args:
            self.cut = json.loads(Path(args[args.index("-j") + 1]).read_text())["remove"]
        self.calls.append(args[0])
        return SimpleNamespace(returncode=0, stdout="")

    def log(self, text):
        self.said.append(text)


class RehearseTests(unittest.TestCase):
    def setUp(self):
        self.job = self.enterContext(temporary())
        self.rpu = self.job / "dv_rpu.bin"
        self.settings()

    def settings(self, name="source.mkv", **more):
        source = self.job / name
        source.touch()
        (self.job / "job.json").write_text(json.dumps(dict(dict(source=str(source), profile="film", crf=19), **more)), "utf-8")

    def test_the_whole_rpu_is_left_for_the_encode(self):
        tools = Tools()
        self.assertEqual(rehearse.main(self.job, tools), 0)
        self.assertTrue(self.rpu.read_text().endswith("source.mkv"))
        self.assertEqual(tools.cut, ["48-999"])
        self.assertFalse((self.job / "dv_rehearsal").exists())
        again = Tools()
        self.assertEqual(rehearse.main(self.job, again), 0)
        self.assertFalse(again.calls)  # done already

    def test_how_much_of_the_source_has_been_read(self):
        tools, seen = Tools(), []
        file = self.job / "read.json"
        tools.mkv_json = lambda path: dict(tracks=[dict(type="video", properties=dict(tag_number_of_bytes="400"))])
        tools._copy_hevc_params_first = own = lambda stream, to: to.write(stream.read(100))
        tools.dovi_extract = lambda src, out, crop: tools._copy_hevc_params_first(io.BytesIO(bytes(400)), io.BytesIO()) and seen.append(json.loads(file.read_text()))
        rehearse.extract(tools, "source.mkv", "out", False, file)
        self.assertEqual(seen[0]["pct"], .25)
        self.assertIs(tools._copy_hevc_params_first, own)

    def test_leading_packets(self):
        tools = Tools(lead=3)
        self.assertEqual(rehearse.main(self.job, tools), 0)
        self.assertEqual(tools.cut, ["0-2", "51-999"])

    def test_another_crop_needs_another_rpu(self):
        rehearse.main(self.job, Tools())
        self.settings(crop="3840:1600:0:280")
        tools = Tools()
        self.assertEqual(rehearse.main(self.job, tools), 0)
        self.assertTrue(tools.crops[0])
        self.assertEqual(len(list(self.job.glob("dv_rpu.abans_*.bin"))), 1)  # set aside, not deleted

    def test_the_whole_picture_as_crop_cuts_nothing(self):
        self.settings(crop="3840:2160:0:0")
        tools = Tools()
        self.assertEqual(rehearse.main(self.job, tools), 0)
        self.assertFalse(tools.crops[0])

    def test_what_would_fail_hours_later(self):
        for tools in (Tools(rpus=900), Tools(rpus=1020), Tools(back=47)):
            self.assertEqual(rehearse.main(self.job, tools), 1)
            self.assertIn("rehearsal FAILED", tools.said[-1])
            self.assertFalse(self.rpu.exists())
            self.assertFalse((self.job / "dv_rehearsal").exists())

    def test_nothing_to_rehearse(self):
        for name, more in (("sdr.mkv", {}), ("source.mkv", dict(profile="av1_film")), ("source.mkv", dict(dolby_vision=False))):
            self.settings(name, **more)
            tools = Tools()
            self.assertEqual(rehearse.main(self.job, tools), 0)
            self.assertFalse(tools.calls or tools.crops)
