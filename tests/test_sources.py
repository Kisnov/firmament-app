import unittest
from unittest.mock import patch

from server import sources
from server.base import Error, ident, read, write
from server.check import wanted
from tests.support import temporary


class SourcesTest(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.movie = self.root / "entrada" / "Sèrie" / "-Escena E10.mkv"
        self.movie.parent.mkdir(parents=True)
        self.movie.touch()
        (self.root / "sortida").mkdir()
        self.new = dict(sourceId=ident(self.movie), name="Escena", output="-Escena.mkv")
        self.job = self.root / "jobs" / "Escena"
        self.metadata = dict(width=3840, height=2160, hdr=True, dovi=False, fps=24,
                             tracks=[dict(tid=0, type="video"), dict(tid=1, type="audio"),
                                     dict(tid=2, type="subtitles")])
        audio = dict(tid=1, keep=True, language="ca", name='--Català "original" — 5.1',
                     default=True, forced=False, hi=False, commentary=False, original=True)
        self.body = dict(profile="film", tracks=[audio, dict(tid=2, keep=False)], order=[1])

    def test_create(self):
        item, = sources.sources(self.root)
        self.assertEqual(item["name"], "Sèrie/-Escena E10.mkv")
        self.assertTrue(item["copying"])
        self.assertIsNone(item["titleId"])
        sources.create(self.root, self.new)
        self.assertEqual(sources.sources(self.root)[0]["titleId"], ident(self.job))
        with self.assertRaises(Error):
            sources.create(self.root, self.new)
        (self.root / "sortida" / "-Escena.mkv").touch()
        with self.assertRaises(Error):
            sources.create(self.root, dict(self.new, name="Segona"))
        self.assertFalse((self.root / "jobs" / "Segona").exists())

    def test_traversal(self):
        for bad in ("..", "CON", "a:stream", "../altre", r"C:\altre", "aa."):
            with self.subTest(bad=bad), self.assertRaises(Error):
                sources.create(self.root, dict(self.new, name=bad))

    @patch("server.sources.probe")
    def test_args(self, probe):
        probe.return_value = self.metadata
        sources.create(self.root, self.new)
        sources.decisions(self.root, self.job, self.body)
        data = read(self.job / "job.json")
        args = data["mkvmerge_source_args"]
        self.assertEqual(args[:4], ["--no-video", "--audio-tracks", "1", "--no-subtitles"])
        self.assertEqual(args[args.index("--track-name") + 1], '1:--Català "original" — 5.1')
        self.assertEqual(data["mkvmerge_extra"], ["--track-order", "0:0,1:1"])
        self.assertTrue(data["hdr"])
        self.assertEqual(data["width"], 3840)
        self.assertNotIn("crf", data)
        for order in ([1, 1], [True], [], [2], [1, "--output"]):
            with self.assertRaises(Error):
                sources.decisions(self.root, self.job, dict(self.body, order=order))
        self.assertEqual(read(self.job / "job.json"), data)

    @patch("server.sources.probe")
    def test_a_track_that_goes_to_flac(self, probe):
        def made(tid, profile):
            return dict(tid=tid, type="audio", codec="DTS-HD Master Audio", profile=profile)
        probe.return_value = dict(self.metadata, tracks=[dict(tid=0, type="video"), made(1, "DTS-HD MA"), made(2, "DTS-HD MA + DTS:X"), made(3, "DTS-HD MA")])
        movie = self.movie.with_name("Escena [DTS-HD MA 5.1].mkv")
        self.movie.rename(movie)
        sources.create(self.root, dict(self.new, sourceId=ident(movie), output="Escena [DTS-HD MA 5.1][x265].mkv"))
        file, audio = self.job / "job.json", self.body["tracks"][0]
        config = lambda: read(file)

        def decide(order, *flac):
            sources.decisions(self.root, self.job, dict(self.body, order=order, tracks=[dict(audio, tid=i, keep=i in order, flac=i in flac) for i in (1, 2, 3)]))

        decide([3, 2, 1], 1, 3)
        data, folder = config(), self.job.as_posix()
        self.assertEqual(data["flac_tids"], [3, 1])
        self.assertEqual(data["mkvmerge_source_args"][:4], ["--no-video", "--audio-tracks", "2", "--no-subtitles"])
        self.assertEqual([a for a in data["mkvmerge_extra"] if a.endswith(".mka")], [f"{folder}/audio/audio_3.flac.mka", f"{folder}/audio/audio_1.flac.mka"])
        self.assertEqual(data["mkvmerge_extra"][-2:], ["--track-order", "0:0,2:0,1:2,3:0"])
        self.assertIn("[DTS-HD MA 5.1]", data["output"])  # there is one left
        sources.validate_mux(data, self.job)
        self.assertEqual([(w["source"], w["options"]["--language"]) for w in wanted(data, [dict(id=i, type="audio" if i else "video") for i in range(4)])[0][1:]],
                         [(3, "ca"), (2, "ca"), (1, "ca")])
        decide([1], 1)
        self.assertEqual(config()["mkvmerge_source_args"][:3], ["--no-video", "--no-audio", "--no-subtitles"])
        self.assertTrue(config()["output"].endswith("/Escena [FLAC 5.1][x265].mkv"))
        decide([1])  # the form can still be used, and takes it back
        self.assertNotIn("flac_tids", config())
        self.assertTrue(config()["output"].endswith("/Escena [DTS-HD MA 5.1][x265].mkv"))
        self.assertNotIn("output_dts", config())
        write(file, dict(config(), output=config()["output"].replace("DTS-HD MA 5.1", "DTS-HD.MA 5.1][FLAC 2.0")))
        decide([1], 1)
        decide([1])  # as it was, also what said FLAC by itself
        self.assertTrue(config()["output"].endswith("/Escena [DTS-HD.MA 5.1][FLAC 2.0][x265].mkv"))
        write(file, dict(config(), output=config()["output"].replace("DTS-HD.MA 5.1][FLAC 2.0", "DTS-HD MA 5.1")))
        with self.assertRaises(Error):
            decide([2], 2)  # DTS:X would lose its objects
        (self.root / "sortida" / "Escena [FLAC 5.1][x265].mkv").touch()
        with self.assertRaises(Error):
            decide([1], 1)
        decide([1, 3], 1)
        for change in (dict(flac_tids=[1, 3]), dict(flac_tids=[]), dict(mkvmerge_extra=["--sync", "0:20", *config()["mkvmerge_extra"]])):
            with self.subTest(change):
                self.assertTrue(sources.by_hand({**config(), **change}, change.get("flac_tids", [1]), self.job))

    @patch("server.sources.probe")
    def test_crf_survives_a_track_change_only(self, probe):
        probe.return_value = self.metadata
        sources.create(self.root, self.new)
        sources.decisions(self.root, self.job, self.body)
        file = self.job / "job.json"
        write(file, dict(read(file), crf=20))
        sources.decisions(self.root, self.job, self.body)
        self.assertEqual(read(file)["crf"], 20)
        sources.decisions(self.root, self.job, dict(self.body, profile="anim3d" if self.body["profile"] != "anim3d" else "film"))
        self.assertNotIn("crf", read(file))
        write(self.job / "encode_state.json", {})
        with self.assertRaises(Error):
            sources.decisions(self.root, self.job, self.body)

    def test_untrusted_disk_args(self):
        for args in (["--output", "file"], ["@file"], ["--track-name", "--output"],
                     ["{jobdir}/audio/../file.mka"], ["--language", "0:ca\n"]):
            with self.subTest(args=args), self.assertRaises(Error):
                sources.validate_mux(dict(mkvmerge_extra=args))
        sources.validate_mux(dict(mkvmerge_extra=["{jobdir}/audio/audio_2.flac.mka"]))

    @patch("server.sources._inspect")
    def test_probe(self, inspect):
        inspect.side_effect = [
            {"tracks": [{"id": 0, "codec": "HEVC", "type": "video", "properties": {}},
                        {"id": 1, "codec": "SRT", "type": "subtitles",
                         "properties": {"flag_hearing_impaired": True, "language_ietf": "es-419"}}]},
            {"streams": [{"index": 0, "codec_type": "video", "color_transfer": "smpte2084",
                          "avg_frame_rate": "0/0", "r_frame_rate": "24000/1001"},
                         {"index": 1, "codec_type": "subtitle", "tags": {"NUMBER_OF_FRAMES": "750"}}],
             "chapters": []},
            {"frames": [{"side_data_list": [{"side_data_type": "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"}]}]},
        ]
        result = sources.probe(self.movie)
        self.assertEqual(result["fps"], 24000 / 1001)
        self.assertTrue(result["hdr"])
        self.assertTrue(result["plus"])
        self.assertEqual(result["tracks"][1]["events"], 750)
        self.assertEqual(result["tracks"][1]["language"], "es-419")
        self.assertTrue(result["tracks"][1]["hi"])
        self.assertIsNone(result["duration"])

    @patch("server.sources.subprocess.run")
    def test_the_mark_of_an_encoder(self, run):
        for head, expected in (
                (b"\0\x05x264 - core 160 r3000 33f9e14 - H.264/MPEG-4 AVC codec - options: cabac=1 rc=crf mbtree=1 crf=18.0 qcomp=0.60\x80", dict(encoder="x264", crf=18)),
                (b"x265 (build 188) - 3.2:[Windows] 10bit - H.265/HEVC codec - options: cpuid=1 rc=crf crf=17.3 qcomp=0.60", dict(encoder="x265", crf=17.3)),
                (b"x264 - core 142 - options: rc=2pass mbtree=1 bitrate=8000", dict(encoder="x264", crf=None)),
                (b"\0the title says x264 and crf=18", None), (b"", None)):
            run.return_value.stdout = head
            self.assertEqual(sources.mark(self.movie), expected)
        run.side_effect = FileNotFoundError
        self.assertIsNone(sources.mark(self.movie))

    @patch("server.sources._inspect")
    def test_a_language_is_the_same_however_it_was_written(self, inspect):
        said = [dict(language="cat"), dict(language="cat", language_ietf="ca"), dict(language="eng", language_ietf="ca"), dict(language="fre", language_ietf="fr"), dict(language="fre"),
                dict(language="spa", language_ietf="es-419"), dict(language="und", language_ietf="und"), {}]
        inspect.side_effect = [{"tracks": [dict(id=i, codec="AC-3", type="audio", properties=p) for i, p in enumerate(said)]}, {"streams": []}]
        self.assertEqual([t["language"] for t in sources.probe(self.movie)["tracks"]], ["cat", "cat", "cat", "fra", "fra", "es-419", "und", None])
