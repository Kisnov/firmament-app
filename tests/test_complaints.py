import unittest
from unittest.mock import Mock, patch

from server import complaints
from server.base import write
from server.complaints import Log, text
from server.reader import Reader
from tests.support import temporary

SOURCE = "[10:00:00] Source Foscor: x.mkv: 25.000 fps, first frame 0.000s, 3 chunks x 1500 frames\r\n"
CABAC = "[hevc @ 000001b4cedd9180] CABAC_MAX_BIN : 7\r\n"
REF = "[hevc @ 000001b4cedd9180] Could not find ref with POC 12\r\n"


def chunk(k, *said):
    return f"[10:00:00] Chunk {k}/3: frames {(k - 1) * 1500}-{k * 1500 - 1}\r\n" + "".join(said)


def at(frame):
    return f"frame={frame:5d} fps=8.0 q=25.9 size=       4KiB time=00:00:00.16 elapsed=0:00:03.09    \r"


def spots(logs):
    return [(ep, second) for ep, second, _ in complaints.spots(logs)]


class ComplaintsTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.path = self.root / "a.log"

    def hear(self, said, log=None):
        write(self.path, said.encode())
        return spots([(log or Log()).update(self.path)])

    def test_the_moment_comes_from_the_chunk_and_its_frame(self):
        self.assertEqual(self.hear(SOURCE + chunk(1, at(20)) + chunk(2, at(700), at(750), CABAC, at(760), CABAC)), [(None, 90)])
        self.assertEqual(self.hear(SOURCE + chunk(1, at(20)) + chunk(2, CABAC)), [(None, 60)])

    def test_what_a_sound_file_says_is_not_told(self):
        for said in ("[h264 @ 0abc] mmco: unref short failure\n", "[h264 @ 0abc] co located POCs unavailable\n",
                     "[h264 @ 0abc] number of reference frames (0+5) exceeds max (4; probably corrupt input), discarding one\n",
                     "x265 [error]: corrupt input packet\n"):
            self.assertEqual(self.hear(SOURCE + chunk(1, at(100), said)), [], said)
        self.assertEqual(self.hear(SOURCE + chunk(2, at(0), REF)), [])  # after a seek, before the first frame
        self.assertEqual(self.hear(SOURCE + chunk(2, at(100), REF)), [(None, 64)])
        self.assertEqual(self.hear(SOURCE + chunk(1, at(100)) + "[10:00:00] Joined video: 4500 frames\n" + CABAC), [])

    def test_a_chunk_encoded_again_forgets(self):
        first = Log()
        write(self.path, (SOURCE + chunk(1, at(50), CABAC) + chunk(2, at(50), CABAC)).encode())
        one = first.update(self.path)
        write(self.path, (SOURCE + chunk(2, at(900))).encode())
        self.assertEqual(spots([one, Log().update(self.path)]), [(None, 2)])
        write(self.path, (SOURCE.replace("1500", "900") + chunk(2)).encode())  # other chunks: another encode
        self.assertEqual(spots([one, Log().update(self.path)]), [])

    def test_a_growing_log_is_read_once_and_whole(self):
        said, log = (SOURCE + chunk(1, *(at(n) for n in range(0, 700)), CABAC, at(710)) + chunk(2, at(750), CABAC, at(760))).encode(), Log()
        for size in (*range(0, len(said), 977), len(said)):
            write(self.path, said[:size])
            found = log.update(self.path)
        self.assertEqual(spots([found]), [(None, 699 / 25), (None, 90)])
        with patch.object(complaints, "BLOCK", 100):
            self.assertEqual(spots([Log().update(self.path)]), spots([found]))

    def test_episodes(self):
        said = "".join(f"[10:00:00] {ep}: encode\r\n" + SOURCE + chunk(1, at(1000), *more) for ep, more in (("S01E01", ()), ("S01E02", (CABAC,))))
        self.assertEqual(self.hear(said), [("S01E02", 40)])
        self.assertEqual(self.hear(said.replace("S01E", "Episode ")), [("Episode 02", 40)])

    def test_a_source_that_begins_later(self):
        self.assertEqual(self.hear(SOURCE.replace("frame 0.000s", "frame 600.040s") + chunk(2, at(750), CABAC)), [(None, 690.04)])

    def test_words(self):
        self.assertEqual(text([(None, 3125, 0)]), "FFmpeg s’ha queixat en llegir la font, a prop del minut 52. Hi pot haver un tros malmès.")
        self.assertIn("a prop del principi, del minut 2 de S01E02, del minut 3 i de 2 llocs més.",
                      text([(None, 5, 0), ("S01E02", 120, 0), (None, 180, 0), (None, 300, 0), (None, 400, 0)]))

    def test_the_title_tells_it(self):
        job, runs = self.root / "jobs/Foscor", Mock()
        write(job / "job.json", dict(profile="film", crf=18))
        write(job / "lab_runs/a.log", (SOURCE + chunk(2, at(750), CABAC)).encode())
        run = dict(id="a", tool="auto", log="lab_runs/a.log", start=1, code=0, running=False, unknown=False)
        runs.records.return_value, runs.rejected.return_value = [run], set()
        runs.approved.return_value = runs.reviewed.return_value = False
        reader = Reader(self.root, runs, Mock())
        alert, = (a for a in reader.snapshot()["alerts"] if "spots" in a)
        self.assertEqual((alert["level"], alert["spots"]), ("warn", [dict(ep=None, t=90)]))
        self.assertIn(alert["logId"], reader.logs)
        write(job / "lab_runs/b.log", (SOURCE + chunk(1, at(50), CABAC) + chunk(3, at(50), CABAC)).encode())
        write(job / "lab_runs/c.log", (SOURCE + chunk(1, at(50)) + chunk(3, at(50))).encode())
        runs.records.return_value = [dict(run, id=k, log=f"lab_runs/{k}.log") for k in "cba"]  # what the second one said was made again
        alert, = (a for a in reader.snapshot()["alerts"] if "spots" in a)
        self.assertEqual(reader.logs[alert["logId"]].name, "a.log")
        runs.records.return_value = [dict(run, tool="crops")]
        self.assertFalse([a for a in reader.snapshot()["alerts"] if "spots" in a])
