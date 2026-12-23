import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.support import temporary
from tools import programs

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FFMPEG = programs.find("ffmpeg", *programs.X265)
PICTURE = "testsrc2=s=1280x128:r=24"


class TimesTests(unittest.TestCase):
    def test_whole_ms_go_back_to_the_frame_grid_and_a_jump_stays(self):
        sys.path.insert(0, str(TOOLS))
        self.addCleanup(sys.path.remove, str(TOOLS))
        from common import exact_times
        frame = 1001 / 24
        real = [i * frame for i in range(100)] + [100 * frame + 517.3 + i * frame for i in range(100)]   # a jump that is no whole number of frames
        got = exact_times([round(t) for t in real], frame)
        self.assertLess(max(abs(a - b) for a, b in zip(got, real)), 1.7)
        steps = [b - a for a, b in zip(got, got[1:])]
        self.assertGreater(sum(abs(s - frame) < 1e-6 for s in steps), 190)
        self.assertAlmostEqual(steps[99], frame + 517.3, delta=2)


@unittest.skipUnless(FFMPEG and programs.find("mkvmerge"), "FFmpeg with x265 and VMAF, and MKVToolNix")
class ToolsTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job, self.src, self.out = self.root / "job 100%d", self.root / "source.mkv", self.root / "sortida" / "out.mkv"
        self.job.mkdir()

    def source(self, seconds=6, *args, path=None):
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", PICTURE, "-t", str(seconds), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-qp", "4",
                        "-preset", "ultrafast", "-g", "24", *args, str(path or self.src)], check=True)

    def settings(self, **more):
        (self.job / "job.json").write_text(json.dumps(dict(dict(source=str(self.src), output=str(self.out), profile="film", crf=12, preset="ultrafast",
                                                                chunk_minutes=2 / 60), **more)), "utf-8")

    def tool(self, name, *args, code=0):
        done = subprocess.run([sys.executable, "-B", str(TOOLS / (name + ".py")), *map(str, args or [self.job])], capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stdout[-3000:] + done.stderr[-3000:])
        return done.stdout + done.stderr

    def planes(self, path, frame=30):
        return subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{frame})", "-frames:v", "1", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
                              capture_output=True, check=True).stdout

    def packets(self, path):
        return int(subprocess.run([programs.find("ffprobe"), "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                                   "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout.strip(", \n"))

    def test_an_untagged_source_keeps_its_colours(self):
        self.source()
        self.settings()
        self.tool("encode")
        a, b = self.planes(self.src), self.planes(self.out)
        chroma = 1280 * 128
        self.assertLess(sum(abs(x - y) for x, y in zip(a[chroma::97], b[chroma::97])) / len(a[chroma::97]), 1.5)
        self.assertIn("ALIGNMENT OK", self.tool("verify"))
        self.tool("crops", self.job, "--n", 2, "--w", 128, "--h", 64)
        self.assertEqual(len(list((self.job / "crops").glob("*.png"))), 2)  # with a % in the folder

    def test_what_is_there_is_not_replaced(self):
        self.source(2)
        self.settings()
        self.out.parent.mkdir()
        self.out.write_text("another film")
        self.assertIn(str(self.out), self.tool("encode", code=1))
        self.assertEqual(self.out.read_text(), "another film")
        self.assertFalse(list((self.job / "chunks").glob("chunk_*")))  # known before any work
        with patch.object(sys, "path", [str(TOOLS), *sys.path]):
            import common
        made = self.root / "made.mkv"
        made.write_text("mine")
        with self.assertRaises(FileExistsError):
            common.place(str(made), str(self.out))
        self.assertEqual((made.read_text(), self.out.read_text()), ("mine", "another film"))
        common.place(str(made), str(self.root / "new.mkv"))
        self.assertFalse(made.exists())
        made.write_text("mine")
        with patch.object(common.os, "link", side_effect=OSError):  # a disk without links
            with self.assertRaises(FileExistsError):
                common.place(str(made), str(self.out))
            if os.name != "nt":
                common.place(str(made), str(self.root / "other.mkv"))
                self.assertEqual((self.root / "other.mkv").read_text(), "mine")

    def test_a_chunk_cut_by_a_power_loss_is_made_again(self):
        self.source()
        self.settings()
        self.tool("encode")
        whole, last = self.packets(self.out), self.job / "chunks" / "chunk_002.mkv"
        self.out.unlink()
        half = last.stat().st_size // 2
        last.write_bytes(last.read_bytes()[:half] + bytes(half))
        os.utime(last)
        (self.job / "chunks" / "frames.json").unlink()  # as the jobs begun before the counts were kept
        self.assertIn("set aside and encoded again", self.tool("encode"))
        self.assertEqual(self.packets(self.out), whole)
        self.assertEqual(len(list((self.job / "chunks").glob("aside_*"))), 1)

    def test_an_encode_without_its_end_is_not_good(self):
        self.source()
        self.settings()
        self.out.parent.mkdir()
        self.source(4, path=self.out)
        self.assertIn("48 are missing", self.tool("verify", code=1))
        self.assertGreater(json.loads((self.job / "verify_result.json").read_text())["alignment_bad"], 0)

    def test_a_gap_in_the_source(self):
        self.source(6, "-vf", "select='not(between(n,20,21))'", "-fps_mode", "passthrough")
        self.settings()
        self.assertIn("the source skips 2 frames", self.tool("encode"))
        self.assertEqual(self.packets(self.out), 142)
        self.assertIn("ALIGNMENT OK", self.tool("verify"))

    def test_other_timestamps_are_not_another_frame(self):
        self.source()
        self.settings()
        self.tool("encode")
        fine = self.root / "fine.mkv"
        subprocess.run([programs.find("mkvmerge"), "-q", "--timestamp-scale", "10000", "-o", str(fine), str(self.src)], check=True)
        self.src = fine
        self.settings()
        self.assertIn("ALIGNMENT OK", self.tool("verify"))

    def test_a_half_made_sample_is_not_reused(self):
        self.source()
        args = [self.src, self.job, "--points", "0", "--seconds", "4", "--crf", "20", "--preset", "ultrafast", "--reuse"]
        first = self.tool("calibrate", *args)
        self.assertNotIn("reused", first)
        self.assertIn("reused encode", self.tool("calibrate", *args))
        sample = next((self.job / "samples").glob("enc_*"))
        subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(sample), "-t", "1", "-c", "copy", str(sample) + ".cut.mkv"], check=True)
        os.replace(str(sample) + ".cut.mkv", sample)
        again = self.tool("calibrate", *args)
        self.assertNotIn("reused", again)
        self.assertEqual(first.split("VMAF")[1][:8], again.split("VMAF")[1][:8])

CALIBRATE = """import json, os, sys
folder = os.path.join(sys.argv[2], "samples")
os.makedirs(folder, exist_ok=True)
table = json.load(open(os.path.join(sys.argv[2], "table.json")))
json.dump(dict(picks=[dict(t=60 * int(m), role=role) for m, role in table["roles"].items()]), open(os.path.join(folder, "scenes.json"), "w"))
crfs = [int(c) for c in sys.argv[sys.argv.index("--crf") + 1:]] if "--crf" in sys.argv else table["first"]
file = os.path.join(folder, "calibrate_results.json")
rows = json.load(open(file)) if os.path.exists(file) else []
for m, scores in table["scores"].items():
    for c in crfs:
        rows = [r for r in rows if (r["minute"], r["crf"]) != (int(m), c)] + [dict(minute=int(m), set=table["set"], crf=c, hmean=scores[str(c)], size=1 / c)]
json.dump(rows, open(file, "w"))
"""


class AutoTests(unittest.TestCase):
    """auto.py with a calibration that reads its scores from a table."""
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job, tools = self.root / "job", self.root / "tools"
        self.job.mkdir()
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__"))
        (tools / "calibrate.py").write_text(CALIBRATE, "utf-8")
        (tools / "crops.py").write_text("", "utf-8")
        self.auto = tools / "auto.py"

    def run_(self, scores, first=(20, 22, 24), roles=None, profile="digital", old=()):
        """(exit code, CRF chosen, CRFs of each calibration after the first, CRFs whose crops were made, log)."""
        (self.job / "job.json").write_text(json.dumps(dict(source="x.mkv", output="y.mkv", profile=profile, crop="1920:800:0:140")), "utf-8")
        (self.job / "table.json").write_text(json.dumps(dict(set=profile, first=first, scores=scores, roles=roles or {m: "exigent" for m in scores})), "utf-8")
        if old:
            (self.job / "samples").mkdir()
            (self.job / "samples/calibrate_results.json").write_text(json.dumps([dict(minute=m, set=profile, crf=c, hmean=v, size=1 / c) for m, c, v in old]), "utf-8")
        done = subprocess.run([sys.executable, "-B", str(self.auto), str(self.job)], capture_output=True, text=True)
        log = (self.job / "auto.log").read_text("utf-8")
        return (done.returncode, json.loads((self.job / "job.json").read_text("utf-8")).get("crf"), [int(c) for c in re.findall(r"--auto --reuse --crf (\d+)", log)],
                [int(c) for c in re.findall(r"crops .*--samples (\d+)", log)], log)

    # What a real 4K film gave: its calibration ended in an error, and 19 and 18 were started by hand
    FILM = {"89": {"20": 97.87, "22": 97.34, "24": 96.56, "19": 98.07, "18": 98.24}, "65": {"20": 94.52, "22": 93.88, "24": 93.06, "19": 94.79, "18": 95.03},
            "75": {"20": 94.51, "22": 93.9, "24": 93.06, "19": 94.78, "18": 95.01}}

    def test_it_goes_down_until_one_passes(self):
        code, crf, tried, crops, log = self.run_(self.FILM, roles={"89": "exigent", "65": "fosca", "75": "representativa"})
        self.assertEqual((code, crf, tried, crops), (0, 18, [19, 18], [18]), log)
        self.assertIn("PAUSE: CRF 18", log.splitlines()[-1])

    def test_it_stops_at_the_first_that_passes(self):
        film = {m: dict(s, **{"19": 95.2}) for m, s in self.FILM.items()}
        self.assertEqual(self.run_(film)[:4], (0, 19, [19], [19]))

    def test_never_under_18(self):
        film = {m: {c: 90 for c in s} for m, s in self.FILM.items()}
        code, crf, tried, crops, log = self.run_(film)
        self.assertEqual((code, crf, tried, crops), (1, None, [19, 18], [18]), log)
        self.assertIn("ERROR: no CRF", log.splitlines()[-1])

    def test_one_that_passes_is_not_followed_by_more(self):
        film = {m: {c: 96 for c in s} for m, s in self.FILM.items()}
        self.assertEqual(self.run_(film)[:3], (0, 24, []))

    def test_old_samples_and_the_dark_one_do_not_decide(self):
        film = {"5": {"20": 95.5, "22": 94, "24": 93}, "9": {"20": 91, "22": 90, "24": 89}, "30": {"20": 96, "22": 95.5, "24": 94}}
        old = [(m, 26, 99) for m in (1, 2, 3, 4)]  # of samples chosen another time, and more of them
        self.assertEqual(self.run_(film, roles={"5": "exigent", "9": "fosca", "30": "detall"}, old=old)[2:4], ([], [20]))  # (its grids need real samples)

    def test_the_scale_of_av1_is_another_one(self):
        film = {"5": {"28": 94, "24": 94.5}}
        code, _, tried, crops, _ = self.run_(film, first=(24, 28), profile="av1_film")
        self.assertEqual((code, tried, crops), (1, [], []))


if __name__ == "__main__":
    unittest.main()
