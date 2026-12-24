import unittest
from unittest.mock import patch

from server import serie, sources, weight
from server.base import Error, write
from tests.support import temporary


def track(tid, type, bytes, rough=False):
    return dict(tid=tid, type=type, bytes=bytes, rough=rough)


class WeightTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "La marea"
        self.film = self.root / "entrada" / "La marea.mkv"
        self.film.parent.mkdir()
        self.film.touch()
        self.config = dict(source=str(self.film), mkvmerge_source_args=["--no-video", "--audio-tracks", "1,3", "--no-subtitles"])
        self.metas = {self.film.name: dict(attached=5, tracks=[
            track(0, "video", 40000), track(1, "audio", 2000), track(2, "audio", 1500), track(3, "audio", 600), track(4, "subtitles", 30)])}
        self.enterContext(patch("server.serie.probe", self.probe))
        serie.known.cache_clear()

    def probe(self, path):
        if path.name not in self.metas:
            raise Error(422, "")
        return self.metas[path.name]

    def weigh(self, **more):
        return weight.weigh(self.root, self.job, dict(self.config, **more))

    def test_only_the_kept_tracks_count(self):
        self.assertEqual(self.weigh(), dict(video=40000, kept=2605, unknown=0, rough=False))
        self.assertEqual(self.weigh(mkvmerge_source_args=["--no-video", "--no-audio", "--subtitle-tracks", "4"])["kept"], 35)
        self.assertEqual(self.weigh(mkvmerge_source_args=["--no-video"])["kept"], 4135)  # nothing decided: all of them

    def test_a_file_that_is_added(self):
        flac = self.job / "audio" / "a.flac.mka"
        extra = ["--track-order", "0:0,1:1,2:0", "{jobdir}/audio/a.flac.mka"]
        self.assertEqual(self.weigh(mkvmerge_extra=extra)["unknown"], 1)
        write(flac, b"x" * 700)
        self.assertEqual(self.weigh(mkvmerge_extra=extra), dict(video=40000, kept=3305, unknown=0, rough=False))
        extra[-1] = "{jobdir}/audio/audio_2.flac.mka"  # made from a track of the source: until it is there, about as heavy
        self.assertEqual(self.weigh(mkvmerge_extra=extra), dict(video=40000, kept=4105, unknown=0, rough=True))

    def test_what_is_not_known_is_said(self):
        tracks = self.metas[self.film.name]["tracks"]
        tracks[1]["bytes"] = None
        serie.known.cache_clear()
        self.assertEqual(self.weigh(), dict(video=40000, kept=605, unknown=1, rough=True))
        tracks[0]["bytes"] = None
        serie.known.cache_clear()
        self.assertIsNone(self.weigh()["video"])
        self.metas.clear()
        serie.known.cache_clear()
        self.assertIsNone(self.weigh())

    def test_a_series_is_the_sum_of_its_episodes(self):
        folder = self.root / "entrada" / "Sèrie"
        folder.mkdir()
        for n in (1, 2):
            path = folder / f"S01E0{n}.mkv"
            path.touch()
            self.metas[path.name] = dict(attached=0, tracks=[track(0, "video", 1000), track(1, "audio", 100), track(2, "audio", 10)])
        only = lambda tid: dict(mkvmerge_source_args=["--no-video", "--audio-tracks", str(tid)])
        config = dict(source_dir=str(folder), pattern="*.mkv", job=only(1), overrides={"S01E02": dict(job=only(2))})
        self.assertEqual(weight.weigh(self.root, self.job, config), dict(video=2000, kept=110, unknown=0, rough=False))

    def test_only_while_the_encode_is_to_come(self):
        info = dict(config=self.config, title=dict(kind="film", step="crf", patch=None, trim=None))
        self.assertEqual(weight.of(self.root, self.job, info)["kept"], 2605)
        for change in (dict(step="done"), dict(kind="other"), dict(patch={"scenes": 1})):
            self.assertIsNone(weight.of(self.root, self.job, dict(info, title={**info["title"], **change})))


class CountTests(unittest.TestCase):
    """What each track of a file weighs, from what the file says."""
    def count(self, *rows, seconds=80, size=10000):
        tracks = [dict(type=t, bytes=b, rough=False, rate=r) for t, b, r in rows]
        sources._weights(tracks, seconds, size)
        return [(t["bytes"], t["rough"]) for t in tracks]

    def test_counted_by_the_muxer(self):
        self.assertEqual(self.count(("video", 9000, None), ("audio", 1100, 5)), [(9000, False), (1100, False)])  # the file is a little smaller: compression

    def test_from_the_bit_rate(self):
        self.assertEqual(self.count(("video", None, None), ("audio", None, 100), ("subtitles", None, None)), [(9000, True), (1000, True), (None, False)])

    def test_not_known(self):
        self.assertEqual(self.count(("video", None, None), ("audio", None, None)), [(None, False), (None, False)])

    def test_the_count_of_another_file(self):
        self.assertEqual(self.count(("video", 50000, None), ("audio", 900, 100)), [(9000, True), (1000, True)])

    @patch("server.sources._inspect")
    def test_the_bit_rate_of_the_tags(self, inspect):
        film = self.enterContext(temporary()) / "a.mkv"
        film.write_bytes(b"0" * 2000)
        rows = [dict(id=0, type="video", codec="AVC", properties={}), dict(id=1, type="audio", codec="DTS", properties=dict(tag_bps="1000"))]
        inspect.side_effect = [dict(tracks=rows), dict(streams=[], format=dict(duration="8"))]
        self.assertEqual([(t["bytes"], t["rough"]) for t in sources.probe(film)["tracks"]], [(1000, True), (1000, True)])
