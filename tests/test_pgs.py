from pathlib import Path
import struct
import subprocess
import unittest
from unittest.mock import patch
import zlib

from server import mkv, pgs, subs
from server.base import Error, write
from tests.support import temporary
from tools import programs

FFMPEG, MKVMERGE = programs.find("ffmpeg"), programs.find("mkvmerge")
GREY, CLEAR = (1, 180, 128, 128, 255), (0, 16, 128, 128, 0)
RED = (2, 63, 240, 102, 255)


def rolled(rows):
    """Run lengths, in each of the ways that the format has."""
    out = bytearray()
    for row in rows:
        at = 0
        while at < len(row):
            colour, n = row[at], 1
            while at + n < len(row) and row[at + n] == colour:
                n += 1
            if colour and n < 3:
                out += bytes((colour,)) * n
            else:
                size = bytes((n | (128 if colour else 0),)) if n < 64 else struct.pack(">H", n | 0x4000 | (0x8000 if colour else 0))
                out += b"\0" + size + (bytes((colour,)) if colour else b"")
            at += n
        out += b"\0\0"
    return bytes(out)


def shown(pieces, palette=(CLEAR, GREY, RED), split=False):
    """The segments that show these [(x, y, rows)]; none of them, the ones that clear the screen."""
    out = [(0x16, struct.pack(">HHBHBBBB", 1920, 1080, 16, 0, 128 if pieces else 0, 0, 0, len(pieces))
            + b"".join(struct.pack(">HBBHH", n, 0, 0, x, y) for n, (x, y, _) in enumerate(pieces)))]
    out.append((0x17, struct.pack(">BBHHHH", 1, 0, 0, 0, 1920, 1080)))
    if pieces:
        out.append((0x14, b"\0\0" + b"".join(map(bytes, palette))))
    for n, (_, _, rows) in enumerate(pieces):
        data = rolled(rows)
        size = (len(data) + 4).to_bytes(3, "big") + struct.pack(">HH", len(rows[0]), len(rows))
        if split:
            out += [(0x15, struct.pack(">HBB", n, 0, 0x80) + size + data[:9]), (0x15, struct.pack(">HBB", n, 0, 0x40) + data[9:])]
        else:
            out.append((0x15, struct.pack(">HBB", n, 0, 0xC0) + size + data))
    return [*out, (0x80, b"")]


def packed(parts):
    return b"".join(struct.pack(">BH", kind, len(body)) + body for kind, body in parts)


def sup(events):
    return b"".join(b"PG" + struct.pack(">II", round(t * 90000), 0) + struct.pack(">BH", kind, len(body)) + body for t, parts in events for kind, body in parts)


def bar(width, height=20):
    return [[0] * 4 + [1 + (y > 9)] * (width - 9) + [1, 2, 0, 0, 0] for y in range(height)]


def pixels(png):
    """(width, height, [(r, g, b, a)]) of what png() writes."""
    width, height = struct.unpack_from(">II", png, 16)
    parts, at = {}, 8
    while at < len(png):
        size = struct.unpack_from(">I", png, at)[0]
        parts[png[at + 4:at + 8]] = png[at + 8:at + 8 + size]
        at += size + 12
    raw = zlib.decompress(parts[b"IDAT"])
    return width, height, [(*parts[b"PLTE"][i * 3:i * 3 + 3], parts[b"tRNS"][i]) for y in range(height) for i in raw[y * (width + 1) + 1:(y + 1) * (width + 1)]]


class PgsTests(unittest.TestCase):
    def test_two_pieces_are_one_picture(self):
        for split in (False, True):
            width, height, png = pgs.drawn(packed(shown([(100, 900, bar(200)), (150, 940, bar(80))], split=split)))
            self.assertEqual((width, height), (200, 60))
            _, _, got = pixels(png)
            self.assertEqual([got[y * 200 + x][3] for x, y in ((10, 5), (10, 30), (60, 45), (0, 0), (190, 45))], [255, 0, 255, 0, 0])
            grey, red = got[5 * 200 + 10], got[15 * 200 + 10]
            self.assertTrue(max(grey[:3]) - min(grey[:3]) <= 2 and red[0] > 200 and red[1] < 40, (grey, red))

    def test_what_cannot_be_drawn_alone(self):
        self.assertIsNone(pgs.drawn(packed(shown([]))))
        whole = shown([(0, 0, bar(100))])
        self.assertIsNone(pgs.drawn(packed([p for p in whole if p[0] != 0x15])))
        self.assertIsNone(pgs.drawn(packed(whole)[:80]))

    def test_a_part_of_an_object(self):
        parts = shown([(100, 900, bar(200))])
        head = parts[0][1]
        parts[0] = (0x16, head[:14] + b"\x80" + head[15:19] + struct.pack(">HHHH", 10, 5, 40, 8))
        width, height, png = pgs.drawn(packed(parts))
        self.assertEqual((width, height), (40, 8))
        self.assertGreater(pixels(png)[2][7 * 40][0], 200)  # red begins at the tenth line of the whole one

    def test_what_shows_something(self):
        whole = shown([(0, 0, bar(100))])
        colours = [(0x16, whole[0][1][:8] + b"\x80" + whole[0][1][9:]), *whole[1:]]
        self.assertEqual([pgs.shows(packed(p)) for p in (whole, whole[:1], shown([]), colours, [])], [True, True, False, False, False])

    def test_the_nearest_takes_the_place(self):
        good, bad = packed(shown([(0, 0, bar(100))])), packed(shown([]))
        rows = [pgs.Shown(t, lambda t=t: bad if t in (0, 10, 19) else good) for t in range(20)]
        self.assertEqual([r[0] for r in pgs.some(rows, 3)], [1, 9, 18])
        self.assertEqual([r[0] for r in pgs.some(rows[:4], 8)], [1, 2, 3])
        self.assertEqual(pgs.some([pgs.Shown(t, lambda t=t: good if t > 30 else bad) for t in range(40)], 1), [(31, 100, 20, pgs.drawn(good)[2])])
        self.assertEqual(pgs.some([], 8), [])


@unittest.skipUnless(FFMPEG and MKVMERGE, "FFmpeg or MKVToolNix is not installed")
class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.sup = self.root / "a.sup"
        events = [(2 + n * 3 + part, shown([(300, 900, bar(120 + n))] if not part else [])) for n in range(20) for part in (0, 1)]
        self.sup.write_bytes(sup(events))
        self.srt = self.root / "a.srt"
        self.srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nHola\n", "utf-8")
        self.film = self.root / "entrada/film.mkv"
        self.film.parent.mkdir()

    def mux(self, *options):
        subprocess.run([MKVMERGE, "-q", "-o", str(self.film), *options, str(self.srt), "--compression", "0:zlib", str(self.sup),
                        "--compression", "0:none", str(self.sup)], check=True)

    def right(self, tid):
        count, some = pgs.pictures(str(self.film), tid, 8)
        self.assertEqual(count, 20)
        self.assertEqual([(round(t, 2), w) for t, w, *_ in some], [(2 + n * 3, 120 + n) for n in (0, 3, 5, 8, 11, 14, 16, 19)])

    def test_by_the_index(self):
        self.mux()
        with patch.object(pgs, "gentle", side_effect=AssertionError("read whole")):
            self.right(1)
            self.right(2)

    def test_a_block_that_says_a_wrong_size(self):
        self.mux()
        with open(self.film, "rb") as f:
            film = mkv.Matroska(f)
            for size in (-1, mkv.LARGE + 1):
                with self.assertRaises(mkv.Unknown):
                    film.unpacked(film.tracks[2], 0, size)

    def test_without_an_index(self):
        self.mux("--no-cues")
        self.right(1)

    def test_ffmpeg_draws_the_same(self):
        raw = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=black:s=1920x1080:r=10:d=4", "-i", str(self.sup), "-filter_complex",
                              "[0][1:s]overlay=format=rgb,crop=120:20:300:900", "-ss", "0.5", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, check=True).stdout
        _, _, got = pixels(pgs.some(pgs.loose(self.sup.read_bytes()), 1)[0][3])
        self.assertEqual(len(raw), 120 * 20 * 3)
        for i, (r, g, b, a) in enumerate(got):
            for mine, theirs in zip((r, g, b), raw[i * 3:i * 3 + 3]):
                self.assertLess(abs((mine if a else 0) - theirs), 6)

    def test_what_the_page_gets(self):
        self.mux()
        job = self.root / "jobs/Film"
        write(job / "job.json", dict(source=str(self.film)))
        said = subs.get(self.root, job, None, 1)
        self.assertEqual((said["count"], len(said["rows"]), said["rows"][0]["w"]), (20, 8, 120))
        self.assertTrue(said["rows"][0]["image"].startswith("data:image/png;base64,"))
        self.assertEqual(subs.get(self.root, job, None, 0)["rows"], [dict(t=1.0, text="Hola")])
        with self.assertRaises(Error):
            subs.get(self.root, job, None, 9)
