import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.support import temporary
from tools import programs

TOOLS = Path(__file__).resolve().parents[1] / "tools"
FFMPEG = programs.find("ffmpeg", *programs.X265)
PICTURE = "testsrc2=s=1280x128:r=24"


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


if __name__ == "__main__":
    unittest.main()
