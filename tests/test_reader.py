import os
import time
import unittest
from unittest.mock import Mock, patch

from server.base import digest, write
from server.episodes import main as episodes
from server.reader import Reader, explain, external, group, progress, tried, verdict, work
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

    def test_group_of_a_title(self):
        name = "La marea (2024) [Bluray-1080p][x265 10bit]"
        self.assertEqual(group(dict(output=f"/feina/sortida/{name}-GRUP.mkv")), "GRUP")
        self.assertEqual(group(dict(output_dir="La marea S01", rename=[[], ["[Remux-1080p][AVC]-ABC", "[Bluray-1080p][x265 10bit]-GRUP"]])), "GRUP")
        for config in ({}, dict(output=name + ".mkv"), dict(output="Mig-dia.mkv"), dict(output=None, rename=None)):
            self.assertIsNone(group(config))
        write(self.job / "job.json", dict(profile="film", output=str(self.root / "sortida" / (name + "-GRUP.mkv"))))
        self.assertEqual(self.reader.snapshot()["titles"][0]["group"], "GRUP")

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

    def finished(self, folder, output, **check):
        """An encode verified with nothing to object, with its crops made and seen."""
        write(folder / "job.json", dict(crf=20, output=str(output), hdr4k=False))
        write(folder / "encode_state.json", {})
        write(folder / "verify_result.json", dict(dict(packets_src=1002, packets_enc=1000, first_pts_src=.042, first_pts_enc=.042, alignment_bad=0), **check))
        write(folder / "vmaf_full.json", dict(hmean=97))
        write(folder / "crops/crops.txt", b"Header\n1.0 dark 01_1.0min_x1_y1.png\n")
        (folder / "crops/01_1.0min_x1_y1.png").touch()
        write(output, b"x")

    def test_the_finished_file_must_be_there(self):
        output = self.root / "sortida/Foscor.mkv"
        self.finished(self.job, output)
        self.runs.reviewed.return_value = True
        title = lambda: self.reader.snapshot()["titles"][0]
        self.assertEqual(title()["verdict"]["state"], "publish")
        output.unlink()  # moved by the person: nothing to be alarmed about
        snap = self.reader.snapshot()
        self.assertEqual((snap["titles"][0]["verdict"]["state"], snap["titles"][0]["step"], snap["alerts"]), ("pending", "done", []))
        write(self.job / "encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n")
        os.utime(self.job / "encode.log", (10, 10))  # encoded again and cut: what it was before says nothing
        self.assertEqual((title()["step"], title()["cut"]["chunk"], title()["verdict"]["state"]), ("encode", 2, "pending"))

    def test_a_shorter_or_shifted_encode_is_not_fit(self):
        self.runs.reviewed.return_value = True
        for check, text in ((dict(packets_enc=700), "hi falta un tros"), (dict(packets_enc=1003), "de més"), (dict(first_pts_enc=1.542), "1500 ms després")):
            with self.subTest(check=check):
                self.finished(self.job, self.root / "sortida/Foscor.mkv", **check)
                verdict = self.reader.snapshot()["titles"][0]["verdict"]
                self.assertEqual(verdict["state"], "review")
                self.assertIn(text, verdict["reasons"][0])
        self.finished(self.job, self.root / "sortida/Foscor.mkv")
        write(self.job / "verify_result.json", dict(alignment_bad=0))  # an old one, that did not count them
        os.utime(self.job / "vmaf_full.json")
        self.assertEqual(self.reader.snapshot()["titles"][0]["verdict"]["state"], "publish")

    def test_a_series_is_whole_when_all_its_episodes_are(self):
        write(self.job / "series.json", dict(expected=2))
        write(self.job / "series_summary.json", [dict(ep=e, hmean=97) for e in ("E01", "E02")])
        for ep in ("E01", "E02"):
            self.finished(self.job / "episodes" / ep, self.root / "sortida" / f"{ep}.mkv")
        self.runs.seen_episodes.return_value = {e: digest(self.job / "episodes" / e / "crops/crops.txt") for e in ("E01", "E02")}
        title = lambda: self.reader.snapshot()["titles"][0]
        self.assertEqual((title()["step"], title()["verdict"]["state"]), ("done", "publish"))
        write(self.job / "episodes/E03/encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] ERROR: ffmpeg failed\n")
        self.assertEqual((title()["step"], title()["verdict"]["state"]), ("encode", "pending"))
        self.assertIn("E03", title()["verdict"]["reasons"][0])
        (self.job / "episodes/E03/encode.log").unlink()
        (self.job / "episodes/E03").rmdir()
        (self.job / "episodes/E02/verify_result.json").unlink()  # its row of the summary is no proof
        self.assertEqual((title()["episodes"][1]["state"], title()["verdict"]["state"]), ("pending", "pending"))
        self.finished(self.job / "episodes/E02", self.root / "sortida/E02.mkv")
        (self.root / "sortida/E02.mkv").unlink()
        self.assertEqual(title()["verdict"]["state"], "pending")
        self.assertIn("E02", title()["verdict"]["reasons"][0])

    def test_old_crops_of_an_episode_are_made_again(self):
        folder = self.job / "episodes/E01"
        self.finished(folder, self.root / "sortida/E01.mkv")
        with patch("server.episodes.subprocess.call", return_value=0) as call, patch("builtins.print"):
            episodes(self.job)
            call.assert_not_called()
            os.utime(folder / "crops/crops.txt", (10, 10))
            episodes(self.job)
            call.assert_called_once()

    def test_a_name_is_not_an_error(self):
        write(self.job / "encode.log", b"[10:00:00] Source TERROR.mkv: 24.000 fps, 3 chunks x 100 frames\n[10:01:00] Chunk 2/3: frames 100-199\n")
        self.assertTrue(external(self.job))
        write(self.job / "encode.log", b"[10:00:00] Source x.mkv: 24.000 fps, 3 chunks x 100 frames\n[10:01:00] ERROR mkvmerge: no space\n")
        self.assertTrue(progress(self.job)["error"])

    def test_what_changes_on_disk_is_seen(self):
        write(self.job / "job.json", dict(crf=20))
        os.utime(self.job / "job.json", (10, 10))
        crf = lambda: self.reader.snapshot()["titles"][0]["crf"]
        self.assertEqual(crf(), 20)
        with patch("server.reader.read", side_effect=AssertionError):
            self.assertEqual(self.reader.load(self.job, self.job / "job.json", {})["crf"], 20)  # not read again
        write(self.job / "job.json", dict(crf=21))
        self.assertEqual(crf(), 21)
        (self.job / "job.json").write_text('{"crf": 22}')  # same place, same length, written just now
        self.assertEqual(crf(), 22)
        (self.job / "job.json").write_text('{"crf": 23}')
        self.assertEqual(crf(), 23)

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

    def test_a_failure_says_its_step_and_what_to_do(self):
        write(self.job / "job.json", dict(crf=20, profile="film"))
        write(self.job / "encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n[10:02] ERROR: ffmpeg failed on chunk 1\n")
        log = self.job / "lab_runs/a.log"
        run = dict(id="a", tool="chain", log="lab_runs/a.log", start=time.time() + 5, code=1, running=False, unknown=False)
        self.runs.records.return_value = [run]

        def alert():
            alerts = [a for a in self.reader.snapshot()["alerts"] if a["level"] == "bad"]
            self.assertEqual(len(alerts), 1, alerts)  # told once, though two logs say it
            return alerts[0]

        self.assertEqual((alert()["step"], alert()["text"]), ("encode", "Ha fallat l’encode."))
        for free, said in ((5e9, "només queden 5 GB"), (5e11, "Al disc hi ha espai")):
            with patch("server.reader.shutil.disk_usage", return_value=Mock(free=free)):
                self.assertIn("chunk 2.", alert()["help"])
                self.assertIn(said, alert()["help"])
        write(log, b"Error writing trailer: No space left on device\n")
        self.assertIn("El disc s’ha omplert", alert()["help"])
        self.assertFalse(alert()["kept"])
        self.assertNotIn("es conserven", alert()["help"])
        write(self.job / "chunks/chunk_000.mkv", b"")
        self.assertTrue(alert()["kept"])
        self.assertIn("es conserven", alert()["help"])
        write(self.job / "encode_state.json", {})
        write(self.job / "encode.log", b"[10:00] Source x\n[10:09] DONE: x\n")
        self.assertEqual(alert()["step"], "verify")
        write(self.job / "verify_result.json", dict(packets_src=9, packets_enc=9, alignment_bad=1))
        wrong = [a for a in self.reader.snapshot()["alerts"] if a.get("step")]
        self.assertEqual([a["step"] for a in wrong], ["verify"])  # it wrote its result and stopped the chain
        self.assertIn("no quadra", wrong[0]["help"])
        write(self.job / "verify_result.json", dict(packets_src=9, packets_enc=9, alignment_bad=0))
        self.assertEqual(alert()["step"], "crops")
        (self.job / "encode_state.json").unlink()
        (self.job / "verify_result.json").unlink()
        run["tool"] = "crops"
        self.assertEqual(alert()["step"], "crf")
        run["tool"] = "calibrate"
        self.assertEqual(alert()["step"], "calibrate")
        run.update(code=None, running=True, owned=True)
        self.assertFalse([a for a in self.reader.snapshot()["alerts"] if a["level"] == "bad"])

    def test_a_cut_source_and_an_encode_stopped_from_outside(self):
        """The logs that real encodes of a short clip left."""
        write(self.job / "job.json", dict(crf=20, profile="film"))
        write(self.job / "encode.log", "[19:32:53] Source ñ.mkv: 24.000 fps, first frame 0.000s, 5 chunks x 360 frames\n[19:32:53] Chunk 1/5: frames 0-359\n"
              "[19:34:37] Chunk 1 OK: 360 frames in 1.7 min (3.5 fps)\n[19:37:55] Chunk 4/5: frames 1080-1439\n".encode())
        write(self.job / "chunks/chunk_000.mkv", b"")
        write(self.job / "auto.log", b"[19:32:53] encode x\n[19:37:55] ERROR: encode failed, stopping\n")
        log = self.job / "lab_runs/a.log"
        write(log, b"Terminated\n[19:37:55] ERROR: encode failed, stopping\n")
        self.runs.records.return_value = [dict(id="a", tool="auto", log="lab_runs/a.log", start=time.time() - 60, code=1, running=False, unknown=False)]

        def told():
            snap = self.reader.snapshot()
            self.assertEqual(len(snap["alerts"]), 1, snap["alerts"])
            self.assertIsNone(snap["titles"][0]["cut"])  # not told twice
            return snap["alerts"][0]

        self.assertIn("chunk 4. Els chunks acabats es conserven", told()["help"])
        self.assertTrue(told()["kept"])
        write(log, b"  File \"common.py\", line 376, in count_packets\nRuntimeError: ffprobe.exe failed (1): x/chunks/chunk_003.mkv.tmp.mkv: End of file\n")
        self.assertIn("La font sembla tallada o malmesa: a partir de 0:45", told()["help"])
        self.assertFalse(told()["kept"])  # its last chunk may be short: nothing to go on from

    def test_a_series_says_what_failed_in_which_episode(self):
        write(self.job / "series.json", dict(expected=2, job=dict(crf=20)))
        write(self.job / "series.log", b"[10:00] E01: encode\n[10:09] E01: STOP, encode failed (see x)\n")
        write(self.job / "episodes/E01/encode.log", b"[10:01] ERROR: there is already a file at x and it is not touched.\n")
        self.runs.records.return_value = [dict(id="a", tool="series", log="lab_runs/a.log", start=time.time() + 5, code=1, running=False, unknown=False)]
        alerts = [a for a in self.reader.snapshot()["alerts"] if a["level"] == "bad"]
        self.assertEqual([a["text"] for a in alerts], ["E01: ha fallat l’encode, i la sèrie s’ha aturat."])
        self.assertIn("A sortida ja hi ha", alerts[0]["help"])

    def test_the_audio_goes_to_flac_first(self):
        write(self.job / "job.json", dict(crf=20))
        write(self.job / "auto.log", b"[10:00] crops x --samples 20\n")
        log, run = self.job / "lab_runs/a.log", dict(id="a", tool="auto", log="lab_runs/a.log", start=time.time() + 5, code=None, running=True, owned=True)
        self.runs.records.return_value = [run]
        write(log, b"FLAC: tracks 1\n[10:01] Track 1: dts DTS-HD MA\n")
        self.assertEqual(self.reader.snapshot()["active"][0]["stage"], "FLAC")
        write(log, b"FLAC: tracks 1\nFLAC: done\n[10:02] encode x\n")
        self.assertNotEqual(self.reader.snapshot()["active"][0]["stage"], "FLAC")
        write(log, b"FLAC: tracks 1\nFLAC: FAILED\n")
        self.runs.records.return_value = [dict(run, running=False, code=1)]
        alert, = self.reader.snapshot()["alerts"]
        self.assertEqual((alert["level"], alert["step"]), ("bad", "encode"))
        self.assertIn("FLAC", alert["text"])

    def test_the_crops_that_come_after_a_series(self):
        write(self.job / "series.json", dict(expected=2, job=dict(crf=20)))
        write(self.job / "series.log", b"[10:00] E02: verify\n[10:09] SERIES DONE: 2 episodes. Summary: x\n")
        for ep in ("E01", "E02"):
            write(self.job / "episodes" / ep / "encode_state.json", {})
            write(self.job / "episodes" / ep / "verify_result.json", dict(alignment_bad=0))
        log, run = self.job / "lab_runs/a.log", dict(id="a", tool="series", log="lab_runs/a.log", start=time.time(), code=None, running=True, owned=True)
        write(log, b"[10:09] SERIES DONE: 2 episodes.\nCrops 1/2 E01\nCrops 2/2 E02\n")
        self.runs.records.return_value = [run]
        snap = self.reader.snapshot()
        active = snap["active"][0]
        self.assertEqual([active[k] for k in ("tool", "stage", "ep", "done", "expected", "pct", "etaAll")], ["series", "crops", "E02", 1, 2, .5, None])
        self.assertEqual({e["state"] for e in snap["titles"][0]["episodes"]}, {"done"})
        self.assertNotIn("Falten els crops", str(snap["alerts"]))
        self.runs.records.return_value = [dict(run, running=False, code=0)]
        self.assertIn("Falten els crops: E01, E02.", str(self.reader.snapshot()["alerts"]))  # none was made: it says so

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

    def test_the_rehearsal_of_dolby_vision(self):
        write(self.job / "job.json", dict(crf=20))
        write(self.job / "encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n")  # cut before
        log = self.job / "lab_runs/a.log"
        write(log, b"[11:00:00] Dolby Vision rehearsal: reading the metadata of the whole source\n")
        run = dict(id="a", tool="chain", log="lab_runs/a.log", start=time.time(), code=None, running=True, owned=True)
        self.runs.records.return_value = [run]
        active = self.reader.snapshot()["active"][0]
        self.assertEqual((active["stage"], active["chunk"], active["pct"]), ("rehearse", None, None))
        write(self.job / "dv_rehearsal/read.json", dict(pct=.25, start=time.time() - 60))
        active = self.reader.snapshot()["active"][0]
        self.assertEqual((active["pct"], round(active["eta"])), (.25, 180))
        write(log, b"[11:03:00] Dolby Vision rehearsal FAILED, nothing was encoded: x\n")
        self.runs.records.return_value = [dict(run, running=False, code=1)]
        self.assertIn("l’encode no ha començat", self.reader.snapshot()["alerts"][0]["text"])

    def test_a_stopped_encode_is_not_somebody_elses(self):
        write(self.job / "job.json", dict(crf=20))
        write(self.job / "encode.log", b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n")
        self.assertTrue(external(self.job))
        record = self.job / "lab_runs/a.json"
        write(record, dict(id="a", tool="chain", code=None))
        self.assertTrue(external(self.job))
        write(record, dict(id="a", tool="chain", code=None, stopped=True))
        self.assertFalse(external(self.job))
        run = dict(id="a", tool="chain", log="lab_runs/a.log", start=1, code=None, stopped=True, running=False, unknown=False)
        self.runs.records.return_value = [run]
        snap = self.reader.snapshot()
        self.assertFalse(snap["active"])
        cut = snap["titles"][0]["cut"]
        self.assertEqual((cut["chunk"], cut["chunks"], cut["left"], cut["secs"], cut["hand"]), (2, 3, 1 - 1 / 3, None, True))
        self.assertFalse(tried(self.job, 19))
        write(self.job / "calib_E01/crops/crops_samples_crf19.txt", b"")
        self.assertEqual((tried(self.job, 19.0), tried(self.job, 20), tried(self.job, None)), (True, False, False))
        self.assertEqual(cut["at"], (self.job / "encode.log").stat().st_mtime)
        run["stopped"] = False
        self.assertFalse(self.reader.snapshot()["titles"][0]["cut"]["hand"])  # the machine went off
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
        self.assertEqual({k: snap["titles"][0]["cut"][k] for k in ("at", "hand", "ep", "missing", "secs")},
                         dict(at=10, hand=False, ep="E03", missing=10, secs=18000))
        pf = ep / "chunks/progress.txt"
        pf.parent.mkdir()
        pf.write_text("frame=5\nfps=10\nframe=20\nfps=N/A\n")
        self.assertTrue(external(self.job))
        live = self.reader.snapshot()["active"][0]
        self.assertIsNone(live["fps"])
        self.assertIsNone(live["eta"])
        self.assertEqual(live["pct"], .6)
        self.assertEqual(live["etaAll"], 18000)

    def test_how_much_is_left_of_an_encode(self):
        log = b"[10:00] Source x: 24 fps, first frame 0s, 3 chunks x 100 frames\n[10:01] Chunk %d/3: frames 0-1\n"
        write(self.job / "job.json", dict(crf=20))
        progress = self.job / "chunks/progress.txt"

        def left(chunk, more=b""):
            write(self.job / "encode.log", log % chunk + more)
            write(progress, b"frame=50\nfps=10\n")
            os.utime(self.job / "encode.log", (10, 10))
            os.utime(progress, (20, 20))
            cut = self.reader.snapshot()["titles"][0]["cut"]
            self.assertEqual(cut["at"], 20)
            return round(cut["left"], 3), cut["secs"] and round(cut["secs"])

        self.assertEqual(left(1), (1, 30))
        self.assertEqual(left(2), (.667, 20))  # the chunk where it was starts again
        self.assertEqual(left(3), (.333, 10))
        self.assertEqual(left(3, b"[10:09] Joined video\n"), (0, None))
        write(self.job / "encode_state.json", {})
        self.assertIsNone(self.reader.snapshot()["titles"][0]["cut"])

    def test_a_series_that_was_cut_between_episodes(self):
        write(self.job / "series.json", dict(expected=3))
        write(self.job / "series_summary.json", [dict(ep="E01", hours=1)])
        log = self.job / "series.log"
        cut = lambda: self.reader.snapshot()["titles"][0]["cut"]
        write(log, b"[01:00] E02: verify --full")
        os.utime(log, (10, 10))
        self.assertEqual((cut()["ep"], cut()["at"], cut()["missing"], cut()["secs"]), ("E02", 10, 2, 7200))
        write(log, b"[01:00] E01: verify --full\n[01:09] STOP file found: stopping cleanly")
        self.assertEqual((cut()["ep"], cut()["hand"]), (None, True))
        write(log, b"[01:00] E02: STOP, encode failed (see folder)")
        self.assertIsNone(cut())
        write(self.job / "series.json", dict(expected=1))
        write(log, b"[01:00] SERIES DONE")
        self.assertIsNone(cut())

    def test_two_crfs_on_the_same_pictures(self):
        write(self.job / "job.json", {"crf": 20})
        ranking = self.job / "crops/crops_pair_crf20_crf21.5.txt"
        write(ranking, b"Header\n  2.45  dark        1.10  2.45  pair_crf20_crf21.5_3927_1a_x4_y5.png\n")
        write(ranking.parent / "pair_crf20_crf21.5_3927_1a_x4_y5.png", b"")
        item, = self.reader.detail(self.job)["crops"][0]["items"]
        self.assertEqual((item["m"], item["each"], item["minute"]), (2.45, [1.1, 2.45], 65))
        self.assertTrue(tried(self.job, 21.5))
        self.assertFalse(tried(self.job, 21))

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
