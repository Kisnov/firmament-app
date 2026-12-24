import json
import unittest
from unittest.mock import Mock, patch

from server import serie, sources
from server.base import Error, digest, ident, read, write
from server.reader import Reader
from server.runs import Runs
from tests.support import temporary

SHOW = "La marea (2024) - {} - Títol {} [Remux-1080p][x264]-ABC.mkv"


def track(tid, type, language, name=None, **more):
    return dict(dict(tid=tid, type=type, codec={"video": "AVC", "audio": "AC-3", "subtitles": "SubRip/SRT"}[type], language=language, name=name,
                     channels=6 if type == "audio" else None, kbps=None, events=300 if type == "subtitles" else None,
                     default=False, forced=False, hi=None, commentary=None, original=None), **more)


def media(*tracks, **more):
    return dict(dict(tracks=[track(0, "video", "ja"), *tracks], width=1920, height=1080, fps=24, duration=1400, hdr=False, dovi=False, chapters=0), **more)


def answer(kind, order):
    """What the form sends for one group."""
    return dict(eps=kind["eps"], order=order, tracks=[
        dict(tid=t["tid"], keep=t["tid"] in order, name="Nom", language="cat", default=False, forced=False, hi=False, commentary=False, original=False)
        for t in kind["tracks"] if t["type"] != "video"])


class SerieTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.folder = self.root / "entrada" / "La marea"
        self.folder.mkdir(parents=True)
        (self.root / "sortida").mkdir()
        full = media(track(1, "audio", "ca"), track(2, "audio", "ja"), track(3, "subtitles", "ca", "Forçats", events=12))
        self.files = {}
        for ep in ("S01E01", "S01E02", "S01E10"):
            self.add(ep, full)
        self.add("S01E03", media(track(1, "audio", "ja"), track(2, "subtitles", "ca")))
        self.enterContext(patch("server.serie.probe", lambda path: self.files[path.name]))
        self.enterContext(patch("server.runs.probe", lambda path: self.files[path.name]))
        serie.known.cache_clear()
        self.job = self.root / "jobs" / "La marea (2024)"
        self.new = dict(sourceId=ident(self.folder / SHOW.format("S01E01", "S01E01")), season="S01", name=self.job.name, output="La marea S01",
                        sample=SHOW.format("S01E02", "S01E02"), rename=[["[Remux-1080p][x264]-ABC", "[Bluray-1080p][x265 10bit]-GRUP"]])

    def add(self, ep, meta, name=SHOW):
        path = self.folder / name.format(ep, ep)
        path.touch()
        self.files[path.name] = meta
        return path

    def test_the_mark_of_an_encoder(self):
        self.assertIsNone(serie.made([("E1", dict(made=None)), ("E2", {})]))
        old, new = dict(made=dict(encoder="x264", crf=18)), dict(made=dict(encoder="x264", crf=20))
        self.assertEqual(serie.made([("E1", old), ("E2", {}), ("E3", old)]), dict(encoder="x264", crf=18, eps=["E1", "E3"]))
        self.assertEqual(serie.made([("E1", old), ("E2", new)]), dict(encoder="x264", crf=None, eps=["E1", "E2"]))

    def config(self):
        return read(self.job / "series.json")

    def decide(self, **more):
        kinds = serie.episodes(self.root, self.job)["groups"]
        orders = [[1, 2, 3], [1, 2]]
        return serie.decisions(self.root, self.job, dict(dict(profile="anim2d", crop=None, groups=[answer(k, o) for k, o in zip(kinds, orders)]), **more))

    def test_a_folder_season_by_season(self):
        self.add("S02E01", media())
        self.add("Extra", media())
        found = serie.folder(self.root, self.new["sourceId"])
        self.assertEqual(found["folder"], "La marea")
        self.assertEqual(len(found["left"]), 1)
        first, second = found["seasons"]
        self.assertEqual((first["season"], second["season"]), ("S01", "S02"))
        self.assertEqual([e["ep"] for e in first["episodes"]], ["S01E01", "S01E02", "S01E03", "S01E10"])
        self.assertEqual([g["eps"] for g in first["groups"]], [["S01E01", "S01E02", "S01E10"], ["S01E03"]])
        self.assertEqual([len(g["durations"]) for g in first["groups"]], [3, 1])
        shared = {t["key"] for t in first["groups"][0]["tracks"]} & {t["key"] for t in first["groups"][1]["tracks"]}
        self.assertEqual({k.split("|")[0] for k in shared}, {"video", "audio"})  # a forced subtitle is not a whole one

    def test_the_same_track_has_the_same_name_in_every_group(self):
        a, b = (serie.shapes(media(*t)["tracks"]) for t in ([track(1, "audio", "ca"), track(2, "audio", "ja")], [track(1, "audio", "ja"), track(2, "audio", "ja")]))
        self.assertEqual(a[2], b[1])
        self.assertNotEqual(b[1], b[2])

    def test_names_and_lines_that_differ_are_told(self):
        self.files[SHOW.format("S01E02", "S01E02")] = media(track(1, "audio", "ca", "Comtal"), track(2, "audio", "ja"),
                                                             track(3, "subtitles", "ca", "Forçats", events=400))
        _, audio, _, subs = serie.folder(self.root, self.new["sourceId"])["seasons"][0]["groups"][0]["tracks"]
        self.assertEqual(audio["names"], ["", "Comtal"])
        self.assertEqual((subs["lines"], subs["empty"]), ([12, 400], []))

    def test_create_and_what_series_py_will_do(self):
        serie.create(self.root, self.new)
        data = self.config()
        self.assertEqual((data["pattern"], data["expected"], data["job"]), ("*S01E*.mkv", 4, {}))
        rows = serie.plan(self.root, self.job, data)
        self.assertEqual(rows[-1][0], "S01E10")
        self.assertEqual(rows[-1][2], self.root / "sortida/La marea S01/La marea (2024) - S01E10 - Títol S01E10 [Bluray-1080p][x265 10bit]-GRUP.mkv")
        with self.assertRaises(Error):
            serie.create(self.root, self.new)

    def test_another_season_of_the_folder_is_free(self):
        other = self.add("S02E01", media())
        serie.create(self.root, self.new)
        owner = {s["name"].split("/")[1]: s["titleId"] for s in sources.sources(self.root)}
        self.assertIsNone(owner.pop(other.name))
        self.assertEqual(set(owner.values()), {ident(self.job)})

    def test_refuses_what_series_py_could_not_do(self):
        bad = [dict(season="*"), dict(sample="x.mkv"), dict(rename=[["S01E01", "S01E02"], ["Títol", "../x"]]), dict(rename=[["", "x"]]),
               dict(output="../x"), dict(name="CON"), dict(rename="x"), dict(rename=[[" - ", "?"]])]
        for change in bad:
            with self.subTest(change), self.assertRaises(Error):
                serie.create(self.root, dict(self.new, **change))
        with self.assertRaises(Error):
            serie.create(self.root, self.new, lambda folder: True)
        self.files[SHOW.format("S01E10", "S01E10")] = None  # cannot be read
        with patch("server.serie.probe", side_effect=Error(422, "")), self.assertRaises(Error):
            serie.known.cache_clear()
            serie.create(self.root, self.new)
        self.add("S01E10", media(), "La marea v2 {} {}.mkv")
        with self.assertRaises(Error) as err:
            serie.create(self.root, self.new)
        self.assertIn("S01E10", str(err.exception))
        self.assertFalse((self.root / "jobs").exists())

    def test_a_folder_with_brackets_is_like_any_other(self):
        folder = self.folder.with_name("La marea [1080p]")
        self.folder.rename(folder)
        serie.create(self.root, dict(self.new, sourceId=ident(folder / SHOW.format("S01E01", "S01E01"))))
        self.assertEqual(self.config()["source_dir"], folder.as_posix())
        self.assertEqual(len(serie.plan(self.root, self.job, self.config())), self.config()["expected"])

    def test_decisions_of_each_group(self):
        serie.create(self.root, self.new)
        self.decide()
        data = self.config()
        self.assertEqual(data["job"]["mkvmerge_source_args"][:5], ["--no-video", "--audio-tracks", "1,2", "--subtitle-tracks", "3"])
        self.assertEqual(list(data["overrides"]), ["S01E03"])
        self.assertEqual(data["overrides"]["S01E03"]["job"]["mkvmerge_source_args"][1:5], ["--audio-tracks", "1", "--subtitle-tracks", "2"])
        self.assertTrue(data["full_vmaf"])
        self.assertEqual((data["job"]["width"], data["job"]["hdr"]), (1920, False))
        with self.assertRaises(Error):
            self.decide(crop="1920:1000:0:100")
        with self.assertRaises(Error):
            self.decide(groups=[])
        write(self.job / "series.json", dict(data, flac_tids=[1]))
        with self.assertRaises(Error):
            self.decide()

    def test_a_track_that_goes_to_flac(self):
        dts = dict(codec="DTS-HD Master Audio", profile="DTS-HD MA")
        for ep in ("S01E01", "S01E02", "S01E10"):
            self.add(ep, media(track(1, "audio", "ja", **dts), track(2, "audio", "ca")), SHOW.replace("[x264]", "[DTS-HD MA 5.1]"))
            (self.folder / SHOW.format(ep, ep)).unlink()
        tail = "[Remux-1080p][DTS-HD MA 5.1]-ABC"
        first = self.folder / SHOW.replace("[x264]", "[DTS-HD MA 5.1]").format("S01E01", "S01E01")
        serie.create(self.root, dict(self.new, sourceId=ident(first), sample=first.name, rename=[[tail, tail.replace("ABC", "GRUP")]]))
        kinds = serie.episodes(self.root, self.job)["groups"]

        def decide(on):
            groups = [answer(kinds[0], [1, 2]), answer(kinds[1], [1])]
            groups[0]["tracks"][0]["flac"] = on
            serie.decisions(self.root, self.job, dict(profile="film", crop=None, groups=groups))
            return self.config()

        data = decide(True)
        self.assertEqual((data["flac_tids"], data["overrides"]["S01E03"]["flac_tids"]), ([1], []))  # the other group has none
        self.assertIn("{jobdir}/audio/audio_1.flac.mka", data["job"]["mkvmerge_extra"])
        self.assertNotIn("flac_tids", data["job"])
        self.assertEqual(data["rename"], [[tail, "[Remux-1080p][FLAC 5.1]-GRUP"]])
        data = decide(False)
        self.assertNotIn("flac_tids", str(data))
        self.assertEqual(data["rename"], [[tail, tail.replace("ABC", "GRUP")]])
        self.add("S01E03", media(track(1, "audio", "ja", **dts), track(2, "subtitles", "ca")))
        serie.known.cache_clear()
        self.assertEqual(decide(True)["rename"], [[tail, tail.replace("ABC", "GRUP")]])  # the other group keeps its DTS, and one rule names them all
        self.files[first.name] = media(track(1, "audio", "ja", **dict(dts, profile="DTS-HD MA + DTS:X")), track(2, "audio", "ca"))
        serie.known.cache_clear()
        with self.assertRaises(Error):  # one episode of the group has DTS:X
            decide(True)

    def test_two_small_groups_are_not_taken_for_one(self):
        self.add("S01E04", media(track(1, "audio", "ja"), track(2, "subtitles", "ca", codec="SubStationAlpha")))
        serie.create(self.root, self.new)
        kinds = serie.episodes(self.root, self.job)["groups"]
        serie.decisions(self.root, self.job, dict(profile="film", crop=None, groups=[answer(k, [1]) for k in kinds]))
        over = self.config()["overrides"]
        self.assertEqual(over["S01E03"]["job"], over["S01E04"]["job"])
        self.assertNotEqual(json.dumps(over["S01E03"]), json.dumps(over["S01E04"]))  # what series.py compares

    def test_what_series_py_would_stop_at_is_another_group(self):
        self.add("S01E04", media(track(1, "audio", "cat", old="eng"), track(2, "subtitles", "ca")))
        self.add("S01E05", media(track(1, "audio", "cat", old="cat"), track(2, "subtitles", "ca")))
        serie.create(self.root, self.new)
        a, b = [k for k in serie.episodes(self.root, self.job)["groups"] if k["eps"][0] in ("S01E04", "S01E05")]
        self.assertEqual([t["key"] for t in a["tracks"]], [t["key"] for t in b["tracks"]])  # the same tracks for a person
        kinds = serie.episodes(self.root, self.job)["groups"]
        serie.decisions(self.root, self.job, dict(profile="film", crop=None, groups=[answer(k, [1]) for k in kinds]))
        over = self.config()["overrides"]
        self.assertNotEqual(over["S01E04"], over["S01E05"])
        self.assertTrue(serie.agrees(self.config(), serie.files(self.root, self.job, self.config())))

    def test_hdr_4k_is_not_measured_whole(self):
        for meta in self.files.values():
            meta.update(width=3840, height=2160, hdr=True)
        serie.create(self.root, self.new)
        self.decide()
        self.assertFalse(self.config()["full_vmaf"])

    def test_a_new_profile_sets_the_samples_aside(self):
        serie.create(self.root, self.new)
        self.decide()
        write(self.job / "series.json", dict(self.config(), job=dict(self.config()["job"], crf=20)))
        write(self.job / "samples/calibrate_results.json", [])
        self.decide()
        self.assertEqual(self.config()["job"]["crf"], 20)
        self.decide(profile="film")
        self.assertNotIn("crf", self.config()["job"])
        self.assertFalse((self.job / "samples").exists())
        write(self.job / "episodes/S01E01/job.json", {})
        with self.assertRaises(Error):
            self.decide()

    def test_from_the_decisions_to_the_launch(self):
        runs = Runs(self.root, self.root / "state", Mock(return_value=Mock(pid=1, filetime=1, in_job=False, **{"poll.return_value": 0})))
        reader = Reader(self.root, runs, Mock(register=Mock(return_value=None)))
        step = lambda: reader.title(self.job)["step"]
        reader.alerts, reader.active = [], []
        serie.create(self.root, self.new)
        self.assertEqual(step(), "decisions")
        tool, args = runs.command(self.job, "analyze", {})
        self.assertEqual((tool, args[0], args[2]), ("survey", str(self.folder / self.new["sample"]), "*S01E*.mkv"))
        with self.assertRaises(Error):
            runs.command(self.job, "calibrate", {})
        self.decide(crop="1440:1080:240:0")
        self.assertEqual(step(), "calibrate")
        self.assertEqual(runs.command(self.job, "calibrate", {}), ("calibrate", [
            str(self.folder / self.new["sample"]), str(self.job), "--auto", "--reuse", "--profile", "anim2d", "--crop", "1440:1080:240:0"]))
        write(self.job / "samples/calibrate_results.json", [dict(minute=m, set="anim2d", crf=21) for m in (1, 5, 9)])
        self.assertEqual(step(), "crf")
        self.assertEqual(runs.command(self.job, "crops", dict(crf=21))[1], [
            str(self.job), "--samples", "21", "--profile", "anim2d", "--crop", "1440:1080:240:0"])
        rank = self.job / "crops/crops_samples_crf21.txt"
        write(rank, b"Ranking\n 2.45 bright a.png\n")
        write(self.job / "crops/a.png", b"")
        with self.assertRaises(Error):
            runs.command(self.job, "series", {})
        runs.post(self.job, "approve", dict(crf=21, rankingHash=digest(rank)))
        self.assertEqual(self.config()["job"]["crf"], 21)
        self.assertEqual(step(), "encode")
        self.assertEqual(runs.command(self.job, "series", {}), ("series", [str(self.job)]))
        before = dict(self.files)
        for name, meta in self.files.items():  # all of them change alike: still two groups, not the ones that were decided
            self.files[name] = media(*({1: dict(t, language="ja"), 2: dict(t, language="ca")}.get(t["tid"], t) for t in meta["tracks"][1:]))
        serie.known.cache_clear()
        with self.assertRaises(Error):
            runs.command(self.job, "series", {})
        self.files.update(before)
        serie.known.cache_clear()
        self.assertEqual(runs.command(self.job, "series", {})[0], "series")
        self.add("S01E11", self.files[SHOW.format("S01E03", "S01E03")])  # one more, with the tracks of another group
        with self.assertRaises(Error):
            runs.command(self.job, "series", {})
        write(self.job / "episodes/S01E01/job.json", {})
        write(rank, b"Ranking\n 2.40 bright a.png\n")
        write(self.job / "samples/calibrate_results.json", [dict(minute=m, set="anim2d", crf=19) for m in (1, 5, 9)])
        other = rank.with_name("crops_samples_crf19.txt")
        write(other, b"Ranking\n 2.40 bright a.png\n")
        with self.assertRaises(Error):  # an episode has begun: they all follow its CRF
            runs.post(self.job, "approve", dict(crf=19, rankingHash=digest(other)))
        self.assertEqual(self.config()["job"]["crf"], 21)


if __name__ == "__main__":
    unittest.main()
