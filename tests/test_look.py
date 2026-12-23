import shutil
import subprocess
import unittest
from unittest.mock import patch

from server import look
from server.base import Error, write
from server.scenes import FFMPEG
from tests.support import temporary


@unittest.skipUnless(shutil.which(FFMPEG), "FFmpeg is not here")
class Look(unittest.TestCase):
    """A real clip of 40 seconds: black for the first ten, then a picture with bars."""
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "La neu"
        self.source = self.root / "entrada" / "La neu.mkv"
        self.source.parent.mkdir()
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x136:r=24:d=40", "-vf",
                        "pad=320:180:0:22,drawbox=c=black:t=fill:enable='lt(t,10)'", str(self.source)], check=True)
        write(self.job / "job.json", dict(source=str(self.source)))

    def pixels(self, data):
        return subprocess.run([FFMPEG, "-v", "error", "-i", "-", "-vf", "scale=64:36,format=gray", "-f", "rawvideo", "-"], input=data, capture_output=True, check=True).stdout

    def test_the_whole_picture_with_its_bars(self):
        data = look.look(self.root, self.job, 3)
        self.assertEqual(data[:2], b"\xff\xd8")
        small = self.pixels(data)
        self.assertLess(max(small[:64 * 3]), 30)              # the bar on top is not cut
        self.assertGreater(max(small[64 * 10:64 * 20]), 100)

    def test_a_black_moment_goes_on_to_a_picture(self):
        self.assertGreater(max(self.pixels(look.look(self.root, self.job, 0))), 100)   # 10 % is second 4

    def test_what_cannot_be_seen(self):
        for n in (-1, 6):
            with self.assertRaises(Error):
                look.look(self.root, self.job, n)
        write(self.job / "series.json", {})
        with self.assertRaisesRegex(Error, "pel·lícula"):
            look.look(self.root, self.job, 0)
        (self.job / "series.json").unlink()
        write(self.job / "job.json", dict(source=str(self.root / "fora.mkv")))
        with self.assertRaises(Error):
            look.look(self.root, self.job, 0)
        write(self.job / "job.json", dict(source=str(self.source)))
        self.source.unlink()
        with self.assertRaisesRegex(Error, "ja no és"):
            look.look(self.root, self.job, 0)


if __name__ == "__main__":
    unittest.main()
