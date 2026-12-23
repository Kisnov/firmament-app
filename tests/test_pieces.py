"""patch.py and trim.py on a real clip of ten seconds. Every frame carries its number, so what comes out can be read back."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

from server import scenes
from server.base import read, write
from tests.support import temporary
from tools import programs

HOME = Path(__file__).resolve().parents[1]
FFMPEG = programs.find("ffmpeg", *programs.X265)
W, H, TOP, FRAMES = 320, 180, 40, 240


def picture(n):
    """Eight bars, the bits of n, over a slope that moves."""
    bits = [215 if n >> b & 1 else 40 for b in range(8)]
    return bytes(bits[x * 8 // W] for x in range(W)) * TOP + bytes((x + n) % 160 + 40 for x in range(W)) * (H - TOP)


def run(*args, **more):
    return subprocess.run([str(a) for a in args], capture_output=True, check=True, **more).stdout


@unittest.skipUnless(FFMPEG and programs.find("mkvmerge") and programs.find("mkvextract"), "needs FFmpeg with x265 and VMAF, and MKVToolNix")
class PiecesTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.source = self.root / "entrada/Far.mkv"
        self.source.parent.mkdir()
        (self.root / "Far.srt").write_text("".join(f"{i + 1}\n00:00:{i:02},100 --> 00:00:{i:02},900\nline {i}\n\n" for i in range(10)))
        run(FFMPEG, "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "24", "-i", "-",
            "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*(200+80*t)*t)':s=48000:d=10", "-i", self.root / "Far.srt", "-map", "0", "-map", "1", "-map", "2",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-color_range", "tv", "-c:a", "flac", self.source, input=b"".join(map(picture, range(FRAMES))))

    def made(self, profile):
        """The finished encode of the clip."""
        job, out = self.root / "jobs/Far", self.root / "sortida/Far.mkv"
        out.parent.mkdir()
        write(job / "job.json", dict(source=str(self.source), output=str(out), profile=profile, crf=24, fps=24.0,
                                     preset="10" if profile.startswith("av1") else "ultrafast", chunk_minutes=48 / 24 / 60,  # each one begins with a key frame
                                     mkvmerge_source_args=["--no-video"]))
        self.tool("encode.py", job)
        write(job / "verify_result.json", dict(alignment_bad=0))
        return job, out

    def tool(self, script, job):
        return self.python([str(script), str(job)])

    def script(self, code, job, result=0):
        """Some lines with patch.py loaded as when it runs, beside the tools."""
        begin = "import pathlib, sys; folder = pathlib.Path(sys.argv[1]); sys.path[:0] = [sys.argv[2]]; import common, patch\n"
        return self.python(["-c", begin + code, str(job), str(HOME / "server")], result)

    def python(self, args, result=0):
        done = subprocess.run([sys.executable, "-B", *args], cwd=HOME / "tools", capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(HOME / "tools")})
        self.assertEqual(done.returncode, result, done.stdout[-3000:] + done.stderr[-3000:])
        return done

    def numbers(self, path):
        """The number that each frame of a file shows, in order."""
        data = run(FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-fps_mode", "passthrough", "-vf", f"crop={W}:{TOP - 8}:0:0,scale=8:1:flags=area,format=gray",
                   "-f", "rawvideo", "-")
        return [sum((value > 128) << b for b, value in enumerate(data[i:i + 8])) for i in range(0, len(data), 8)]

    def times(self, path):
        rows = run(programs.find("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time", "-of", "csv=p=0", path).split()
        return sorted(float(row.strip(b",")) for row in rows)

    def sound(self, path):
        return run(FFMPEG, "-v", "error", "-i", path, "-map", "0:a:0", "-f", "s16le", "-")

    def test_trim(self):
        for profile in ("film", "av1_film") if programs.find("ffmpeg", *programs.AV1) else ("film",):
            with self.subTest(profile=profile):
                job, out = self.made(profile)
                self.assertEqual(self.numbers(out), list(range(FRAMES)))
                before, keep = out.read_bytes(), [(0, 80), (100, 239)]
                new = scenes.create_trim(self.root, job, dict(keep=[{"from": a, "to": b} for a, b in keep]))
                self.tool(HOME / "server/trim.py", new)
                cut = Path(read(new / "job.json")["output"])
                self.assertEqual(self.numbers(cut), [n for a, b in keep for n in range(a, b + 1)])
                self.assertEqual({p["kind"] for p in read(new / "encode_state.json")["pieces"]}, {"new", "copy"})
                whole = self.sound(out)
                self.assertEqual(self.sound(cut), b"".join(whole[a * 4000:(b + 1) * 4000] for a, b in keep))
                self.assertEqual(out.read_bytes(), before)
            for folder in ("jobs", "sortida"):
                (self.root / folder).rename(self.root / f"{folder} {profile}")

    def test_patch(self):
        job, out = self.made("film")
        before = out.read_bytes()
        new = scenes.create(self.root, job, dict(crf=12, ranges=[{"from": 120, "to": 130}]))
        self.script("patch.encode(common, folder)", new)
        made = Path(read(new / "job.json")["output"])
        self.assertEqual(self.numbers(made), list(range(FRAMES)))
        self.assertEqual({p["kind"] for p in read(new / "encode_state.json")["pieces"]}, {"new", "copy"})
        self.assertEqual((self.sound(made) == self.sound(out), out.read_bytes() == before), (True, True))

    def test_patch_where_the_source_lacks_pieces(self):
        """Frames 60-69, 90-105 (where two chunks meet) and 150-169 are not there: what comes after keeps its picture and its time."""
        whole = self.source.rename(self.source.with_name("whole.mkv"))
        run(FFMPEG, "-v", "error", "-i", whole, "-map", "0", "-c", "copy", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8",
            "-vf", "select='not(between(n,60,69)+between(n,90,105)+between(n,150,169))'", "-fps_mode", "passthrough", self.source)
        left = [n for n in range(FRAMES) if not (60 <= n < 70 or 90 <= n < 106 or 150 <= n < 170)]
        job, out = self.made("film")
        self.assertEqual(self.numbers(out), left)
        self.assertLess(max(abs(x - y) for x, y in zip(self.times(out), self.times(self.source))), .0021)
        for a, b in ((50, 65), (76, 82), (100, 105), (120, 130), (180, 193)):   # over the jumps, between them, and at the end
            with self.subTest(a=a):
                new = scenes.create(self.root, job, dict(crf=12, ranges=[{"from": a, "to": b}]))
                self.script("patch.encode(common, folder)", new)
                made = Path(read(new / "job.json")["output"])
                self.assertEqual(self.numbers(made), left)
                self.assertLess(max(abs(x - y) for x, y in zip(self.times(made), self.times(out))), .0021)

    def test_the_name_is_taken_meanwhile(self):
        """A file that gets the name while the pieces are made stays as it is."""
        job, _ = self.made("film")
        new = scenes.create_trim(self.root, job, dict(keep=[{"from": 0, "to": 99}]))
        other = Path(read(new / "job.json")["output"])
        done = self.script("real = patch.move_new\n"
                           "patch.move_new = lambda a, b: (pathlib.Path(b).write_bytes(b'mine'), real(a, b))\n"
                           "import trim; trim.main(folder)", new, 1)
        self.assertEqual((other.read_bytes(), (new / "final.mkv").is_file()), (b"mine", True), done.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
