import os
import time
import unittest
from unittest.mock import Mock, patch

from server.base import digest, write
from server.reader import Reader, explain, external, progress, verdict, work
from tests.support import temporary


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "Foscor"
        self.job.mkdir(parents=True)
        self.runs = Mock()
        self.runs.records.return_value = []
        self.runs.approved.return_value = self.runs.reviewed.return_value = False
        self.runs.rejected.return_value = set()
        self.reader = Reader(self.root, self.runs, Mock())

    def test_how_long_an_encode_takes(self):
        config = dict(source="Foscor.mkv", profile="film", crf=20)
        self.assertIsNone(work(self.job, config))
        write(self.job / "samples/calibrate_results.json", [dict(set="film", crf=20, seconds=120), dict(set="film", crf=20, seconds=240),
                                                            dict(set="film", crf=18, seconds=900), dict(set="anim2d", crf=20, seconds=900)])
        self.assertIsNone(work(self.job, config))  # no source to measure
        with patch("server.reader.length", return_value=6000):
            self.assertEqual(work(self.job, config), 18000)
            self.assertIsNone(work(self.job, dict(config, crf=19)))

    def test_partial_json_and_repair(self):
        (self.job.parent / "Subtítols").mkdir()
        write(self.job / "job.json", {"crf": 18})
        write(self.job / "verify_result.json", b'{"alignment_bad":')
        write(self.job / "vmaf_full.json", {"hmean": 99})
        result = self.reader.snapshot()
        self.assertEqual([t["kind"] for t in result["titles"]], ["film", "other"])
        self.assertIsNone(result["titles"][0]["vmaf"])
        self.reader.sky.register.assert_not_called()
        self.assertIn("verify_result.json", result["alerts"][0]["text"])
        write(self.job / "verify_result.json", {"alignment_bad": 0, "dolby_vision_bad": None})
        os.utime(self.job / "vmaf_full.json", (10, 10))
        self.assertIsNone(self.reader.snapshot()["titles"][0]["vmaf"])
        write(self.job / "vmaf_full.json", {"hmean": 99})
        t = self.reader.snapshot()["titles"][0]
        self.assertEqual(t["align"], "ok")
        self.assertIsNone(t["dv"])
        self.assertEqual(t["vmaf"]["hmean"], 99)

    def test_verdict(self):
        title = dict(align="ok", dv=None, vmaf=dict(hmean=95, per30=[96, 95, 98, 70]),
                     cropsDone=True, cropsSeen=True, target=95)
        self.assertEqual(verdict(title)["state"], "publish")
        title["vmaf"]["per30"] = [90, 97, 98, 99]
        self.assertIn("desalineament", verdict(title)["reasons"][0])
        title["vmaf"] = dict(hmean=94.7)
        self.assertIn("94,70", verdict(title)["reasons"][0])
        self.assertEqual(verdict(dict(title, dv="bad"))["state"], "reject")
        self.assertEqual(verdict(dict(title, align="bad"))["state"], "reject")
        self.assertIn("4K HDR", verdict(dict(title, vmaf=None, hdr4k=True))["reasons"][0])

    def test_loss_seen_by_a_person_wins(self):
        title = dict(align="ok", dv=None, vmaf=dict(hmean=99), cropsDone=True, cropsSeen=False, cropsBad=True, target=95)
        self.assertEqual(verdict(title)["state"], "reject")

    def test_failures_in_plain_words(self):
        self.assertIn("la verificació", explain("verify failed, stopping"))
        self.assertIn("«strange»", explain("strange"))

    def test_old_error_does_not_hide_a_new_one(self):
        write(self.job / "job.json", dict(crf=20))
        write(self.job / "auto.log", b"[10:00] ERROR: interlaced source")
        run = dict(id="a", tool="verify", log="lab_runs/a.log", start=1, code=1, running=False, unknown=False)
        self.runs.records.return_value = [run]
        texts = lambda: " ".join(a["text"] for a in self.reader.snapshot()["alerts"])
        self.assertIn("entrellaçada", texts())
        run["start"] = time.time() + 5
        self.assertIn("Ha fallat la verificaci", texts())
        self.assertNotIn("entrellaçada", texts())

    def test_cut_short(self):
        write(self.job / "job.json", dict(crf=20))
        run = dict(id="a", tool="auto", log="lab_runs/a.log", start=1, code=None, running=False, unknown=False)
        self.runs.records.return_value = [run]
        texts = lambda: " ".join(a["text"] for a in self.reader.snapshot()["alerts"])
        write(self.job / "auto.log", b"[10:00] verify X --full")
        self.assertIn("tallat a mitges", texts())
        run["running"] = True
        self.assertNotIn("tallat", texts())
        run["running"] = False
        write(self.job / "auto.log", b"[10:00] DONE: alignment OK")
        self.assertNotIn("tallat", texts())

    def test_silence_worries_only_when_it_is_long_for_the_tool(self):
        write(self.job / "job.json", {})
        run = dict(id="a", tool="calibrate", log="lab_runs/a.log", start=time.time() - 600, code=None, running=True, owned=True)
        self.runs.records.return_value = [run]
        stale = lambda: self.reader.snapshot()["active"][0]["stale"]
        self.assertFalse(stale())
        run["tool"] = "encode"
        self.assertTrue(stale())
        run.update(tool="calibrate", start=time.time() - 3600)
        self.assertTrue(stale())

    def test_crops_of_the_samples_are_not_the_last_step(self):
        write(self.job / "job.json", dict(profile="film", output=str(self.root / "out.mkv")))
        write(self.job / "samples/calibrate_results.json", [dict(set="film", crf=20, minute=0, hmean=96, p1=90, size=.1)])
        self.runs.records.return_value = [dict(id="a", tool="crops", log="lab_runs/a.log", start=time.time(), code=None, running=True, owned=True)]
        self.assertEqual(self.reader.snapshot()["titles"][0]["step"], "crf")
        write(self.job / "encode_state.json", {})
        write(self.root / "out.mkv", b"x")
        self.assertEqual(self.reader.snapshot()["titles"][0]["step"], "crops")

    def test_a_stopped_encode_is_not_somebody_elses(self):
        write(self.job / "job.json", dict(crf=20))
        write(self.job / "encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n")
        self.assertTrue(external(self.job))
        record = self.job / "lab_runs/a.json"
        write(record, dict(id="a", tool="chain", code=None))
        self.assertTrue(external(self.job))
        write(record, dict(id="a", tool="chain", code=None, stopped=True))
        self.assertFalse(external(self.job))
        snap = self.reader.snapshot()
        self.assertFalse(snap["active"])
        self.assertIn("interromput al chunk 2 de 3", snap["alerts"][0]["text"])
        self.assertEqual(snap["titles"][0]["cut"], dict(chunk=2, chunks=3))
        os.utime(record, (10, 10))  # somebody launched it again by hand
        self.assertTrue(external(self.job))

    def test_short_last_chunk(self):
        source = self.root / "film.mkv"
        write(source, b"")
        write(self.job / "job.json", dict(source=str(source)))
        write(self.job / "encode.log", b"[10:00] Source film: 24.000 fps, first frame 2.000s, 2 chunks x 100 frames\n"
                                       b"[10:00] Chunk 2/2: frames 100-end\n")
        write(self.job / "chunks/progress.txt", b"frame=20\nfps=10\n")
        with patch("server.reader.seconds", return_value=2 + 150 / 24):
            p = progress(self.job)
        self.assertEqual((p["total"], p["frames"], p["pct"], p["eta"]), (150, 50, .8, 3))
        with patch("server.reader.seconds", return_value=None):
            self.assertEqual(progress(self.job)["total"], 200)

    def test_stop_and_failure_are_distinct(self):
        write(self.job / "series.json", dict(expected=100))
        (self.job / "series.lock").touch()
        write(self.job / "series_summary.json", [dict(ep="S01E100"), dict(ep="S01E10")])
        log = self.job / "series.log"
        log.write_text("[12:20] S01E11: STOP, encode failed (see folder)")
        snap = self.reader.snapshot()
        self.assertFalse(snap["active"])
        title = snap["titles"][0]
        self.assertFalse(title["stopPending"])
        self.assertEqual([e["ep"] for e in title["episodes"]], ["S01E10", "S01E11", "S01E100"])
        self.assertEqual(title["episodes"][1]["state"], "failed")
        self.assertEqual(snap["alerts"][0]["level"], "bad")
        (self.job / "STOP").touch()
        log.write_text("[12:20] STOP file found: stopping cleanly")
        snap = self.reader.snapshot()
        self.assertTrue(snap["titles"][0]["stopPending"])
        self.assertFalse(any(a["level"] == "bad" for a in snap["alerts"]))

    def test_series_eta_and_interruption(self):
        write(self.job / "series.json", dict(expected=12))
        write(self.job / "series_summary.json", [dict(ep="E01", hours=.00001), dict(ep="E02", hours=.5)])
        ep = self.job / "episodes/E03"
        ep.mkdir(parents=True)
        log = ep / "encode.log"
        log.write_text("[01:00] Source old\n[01:01] ERROR: failed\n"
                       "[04:00] Source new: 2 chunks x 100 frames\n[04:30] Chunk 2/2: frames 100-end")
        os.utime(log, (10, 10))
        self.assertFalse(external(self.job))
        snap = self.reader.snapshot()
        self.assertFalse(snap["active"])
        self.assertIn("encode interromput al chunk 2 de 2", snap["alerts"][0]["text"])
        pf = ep / "chunks/progress.txt"
        pf.parent.mkdir()
        pf.write_text("frame=5\nfps=10\nframe=20\nfps=N/A\n")
        self.assertTrue(external(self.job))
        live = self.reader.snapshot()["active"][0]
        self.assertIsNone(live["fps"])
        self.assertIsNone(live["eta"])
        self.assertEqual(live["pct"], .6)
        self.assertEqual(live["etaAll"], 18000)

    def test_details(self):
        write(self.job / "job.json", {"crf": 20})
        write(self.job / "samples/calibrate_results.json", [{"minute": 17, "crf": 20}])
        ranking = self.job / "crops/crops_samples_crf20.txt"
        write(ranking, b"Header\n  1.24 dark 04_123.4min_x4_y5.png\n"
                       b"1.0 dark ../bad.png\n0.5 dark fail.png FFMPEG FAILED\n")
        (ranking.parent / "04_123.4min_x4_y5.png").touch()
        (self.job / "bad.png").touch()
        (self.job / "auto.log").write_text("ERROR: encode failed, stopping")
        write(self.job / "comparacio_fosca/min17_50pct_aclarida.png", b"")
        snapshot = self.reader.snapshot()
        self.assertEqual(snapshot["alerts"][0]["level"], "bad")
        data = self.reader.detail(self.job)
        self.assertEqual(len(snapshot["alerts"]), 1)
        self.assertEqual(data["darkGrids"][0]["minute"], 17)
        self.assertEqual(data["darkGrids"][0]["q"], 50)
        self.assertEqual(data["calibrations"][0]["results"][0]["crf"], 20)
        self.assertEqual(data["logs"][0]["name"], "auto.log")
        self.assertEqual(data["crops"][0]["rankingHash"], digest(ranking))
        self.assertEqual(len(data["crops"][0]["items"]), 1)
        self.assertEqual(data["crops"][0]["items"][0]["minute"], 123.4)
