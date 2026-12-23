from pathlib import Path
import socket
import struct
import subprocess
import unittest
from unittest.mock import patch

from server import play
from server.__main__ import Handler
from server.base import ident, write
from server.scenes import FFMPEG
from tests.test_http import Http

VIDEO = dict(index=0, codec_type="video", codec_name="hevc", profile="Main 10", level=150, pix_fmt="yuv420p10le", color_transfer="smpte2084")


def times(data):
    """[(track, time, offset of its first frame)] of every fragment of an MP4."""
    found, scale, track = [], {}, None

    def walk(a, b):
        nonlocal track
        while a + 8 <= b:
            size, kind = struct.unpack(">I4s", data[a:a+8])
            body = a + 8
            if kind in (b"moov", b"trak", b"mdia", b"moof", b"traf"):
                walk(body, a + size)
            elif kind == b"tkhd":
                track = int.from_bytes(data[body+12:body+16])
            elif kind == b"mdhd":
                scale[track] = int.from_bytes(data[body+12:body+16])
            elif kind == b"tfhd":
                track = int.from_bytes(data[body+4:body+8])
            elif kind == b"tfdt":
                found.append([track, int.from_bytes(data[body+4:body+12]) / scale[track], 0])
            elif kind == b"trun":
                flags = int.from_bytes(data[body+1:body+4])
                at = body + 8 + 4 * sum(bool(flags & f) for f in (1, 4, 0x100, 0x200, 0x400))
                if flags & 0x800:
                    found[-1][2] = struct.unpack(">i", data[at:at+4])[0] / scale[track]
            a += size

    walk(0, len(data))
    return found


class CodecTests(unittest.TestCase):
    def test_names_that_browsers_know(self):
        for video, name in [(VIDEO, "hvc1.2.4.L150.B0"), (dict(VIDEO, profile="Main", level=120), "hvc1.1.6.L120.B0"), (dict(VIDEO, profile="Rext"), None),
                            (dict(codec_name="h264", profile="High", level=41), "avc1.640029"),
                            (dict(codec_name="av1", profile="Main", level=8, pix_fmt="yuv420p10le"), "av01.0.08M.10"), (dict(codec_name="vc1"), None)]:
            self.assertEqual(play.codec(video), name)

    def test_only_a_converted_picture_is_encoded(self):
        copy = play.command(Path("a.mkv"), VIDEO, 2, 10, False)
        self.assertEqual(copy[copy.index("-c:v")+1], "copy")
        self.assertNotIn("-vf", copy)
        with patch("server.play.h264", return_value=["-c:v", "libx264"]):
            made = play.command(Path("a.mkv"), VIDEO, None, 0, True)
        self.assertIn("tonemap", made[made.index("-vf")+1])
        self.assertNotIn("flac", made)


class PlayTests(Http):
    def setUp(self):
        super().setUp()
        self.file = self.root / "sortida/film.mkv"
        self.file.parent.mkdir()
        write(self.root / "a.srt", "1\n00:00:01,000 --> 00:00:02,000\nBon dia\n".encode())
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=8", "-f", "lavfi", "-i", "sine=d=8", "-i", str(self.root / "a.srt"),
                        "-map", "0", "-map", "1", "-map", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "50", "-sc_threshold", "0", "-c:a", "ac3", "-c:s", "srt", str(self.file)], check=True)
        write(self.job / "job.json", dict(output=str(self.file)))
        self.url = f"/api/v1/titles/{ident(self.job)}/play"

    def test_play(self):
        self.fetch(self.url, 409)  # still being made
        write(self.job / "encode_state.json", {})
        info = self.fetch(self.url)
        self.assertEqual((info["format"], info["fps"], info["audio"][0]["index"], info["subs"][0]["text"]), ("h264", 25, 1, True))
        self.assertIn("Bon dia", self.fetch(self.url + "/subs?n=2")["vtt"])
        data = self.fetch(self.url + "/stream?t=5&audio=1")
        self.assertEqual(self.response.get_content_type(), "video/mp4")
        seen = times(data)
        track, at, offset = next(row for row in seen if row[0] == 1)
        self.assertAlmostEqual(at + offset, 4, delta=.04)  # the key frame before, at its own time
        self.assertAlmostEqual(next(at for track, at, _ in seen if track == 2), 4.5, delta=.04)
        for bad in ("/stream?t=99", "/stream?t=-1", "/stream?t=1e3", "/stream?audio=0", "/stream?audio=2", "/stream?convert=2", "/subs?n=1", "/subs", "?ep=S01E01"):
            with self.subTest(bad):
                self.fetch(self.url + bad, 422)
        self.fetch(self.url + "/other", 404)

    def test_poster(self):
        url = self.url.replace("/play", "/poster")
        self.fetch(url, 404)  # still being made, and no source
        source = self.root / "entrada/film.mkv"
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(self.file.read_bytes())
        write(self.job / "job.json", dict(source=str(source), output=str(self.file)))
        self.assertEqual(self.fetch(url + "?v=1")[:2], b"\xff\xd8")
        self.assertIn("immutable", self.response["Cache-Control"])
        write(self.job / "encode_state.json", {})
        with patch("server.scenes.FFMPEG", "none"):
            self.fetch(url, 422)  # the encode is whole now: another file, another picture
        self.fetch(url)
        with patch("server.scenes.FFMPEG", "none"):
            self.fetch(url)  # kept
        write(self.job / "job.json", dict(source=str(self.root / "a.srt")))
        self.fetch(url, 404)  # only what is in entrada and sortida

    def test_the_program_ends_when_the_page_leaves(self):
        write(self.job / "encode_state.json", {})
        started, pour = [], Handler.pour
        endless = [FFMPEG, "-v", "quiet", "-f", "lavfi", "-i", "testsrc2=s=640x360", "-f", "rawvideo", "-"]
        with patch("server.play.command", return_value=endless), patch.object(Handler, "pour", lambda handler, process: started.append(process) or pour(handler, process)):
            with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as page:
                page.sendall(f"GET {self.url}/stream HTTP/1.1\r\nHost: {self.host}\r\n\r\n".encode())
                self.assertIn(b" 200 ", page.recv(4096))
                self.assertIsNone(started[0].poll())
            self.assertIsNotNone(started[0].wait(10))
