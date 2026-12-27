from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from server import chain, lossless, system
from server.base import Error, digest, read, write
from tests.support import temporary
from server.runs import Runs, series_locked


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "L'última finestra"
        self.src = self.root / "entrada" / "S01E01.mkv"
        self.src.parent.mkdir()
        self.src.touch()
        self.cfg = self.job / "job.json"
        self.settings = dict(source=str(self.src), output=str(self.root / "sortida" / "out.mkv"),
                             crf=21, profile="film", width=1920, height=1080, hdr=False)
        write(self.cfg, self.settings)
        self.rank = self.job / "crops" / "crops_samples_crf21.txt"
        write(self.rank, b"Ranking\n 2.45 bright a.png\n")
        (self.rank.parent / "a.png").touch()
        self.results = self.job / "samples/calibrate_results.json"
        self.rows = [dict(minute=m, set="film", crf=c) for m in (1, 5, 9) for c in (20, 21)]
        write(self.results, self.rows)
        self.child = Mock(pid=1234, filetime=123, in_job=False)
        self.child.poll.return_value = None
        self.launch = Mock(return_value=self.child)
        self.runs = Runs(self.root, self.root / "state", self.launch)
        self.probe = patch("server.runs.probe", return_value=self.settings)
        self.probe.start()
        self.addCleanup(self.probe.stop)

    def start(self, action="encode", key="abc", **options):
        return self.runs.post(self.job, "runs", dict(requestId=key, action=action, options=options))

    def approve(self):
        self.runs.post(self.job, "approve", dict(crf=21, rankingHash=digest(self.rank)))

    def test_requires_matching_approval(self):
        with self.assertRaises(Error) as err:
            self.start()
        self.assertEqual(err.exception.status, 409)
        self.approve()
        write(self.cfg, dict(self.settings, crf=19))
        with self.assertRaises(Error):
            self.start()
        write(self.cfg, self.settings)
        write(self.rank, b"Ranking changed")
        with self.assertRaises(Error):
            self.start()
        self.launch.assert_not_called()

    def pair(self):
        rank = self.rank.with_name("crops_pair_crf20_crf21.txt")
        write(rank, b"Ranking\n  2.45  dark  1.10  2.45  a.png\n")
        return rank

    def test_a_yes_on_two_crfs_is_only_of_one(self):
        rank = self.pair()
        with self.assertRaises(Error):
            self.runs.post(self.job, "approve", dict(crf=19, rankingHash=digest(rank)))
        self.runs.post(self.job, "approve", dict(crf=20, rankingHash=digest(rank)))
        self.assertEqual(read(self.cfg)["crf"], 20)
        self.assertTrue(self.runs.approved(self.job))
        write(self.cfg, self.settings)  # the other one of the two
        self.assertFalse(self.runs.approved(self.job))
        write(self.results, [r for r in self.rows if r["crf"] == 20])
        with self.assertRaises(Error):  # not measured whole
            self.runs.post(self.job, "approve", dict(crf=21, rankingHash=digest(rank)))

    def test_the_last_answer_on_a_crf_wins(self):
        rank = self.pair()
        own, two = (dict(crf=21, rankingHash=digest(path)) for path in (self.rank, rank))
        self.runs.post(self.job, "approve", dict(own, reject=True))
        self.runs.post(self.job, "approve", two)
        self.assertTrue(self.runs.approved(self.job))
        self.assertEqual(self.runs.rejected(self.job), set())
        self.runs.post(self.job, "approve", dict(own, reject=True))
        self.assertFalse(self.runs.approved(self.job))
        self.assertEqual(self.runs.rejected(self.job), {own["rankingHash"]})
        with self.assertRaises(Error):
            self.runs.post(self.job, "approve", dict(two, reject=True))

    def test_two_crfs_need_the_samples_of_both(self):
        samples = self.job / "samples"
        for sid in ("60", "300"):
            write(samples / f"src_{sid}.mkv", b"")
            for crf in (20, 21):
                write(samples / f"enc_{sid}_film_crf{crf}.mkv", b"")
        self.assertEqual(self.runs.command(self.job, "crops", dict(crfs=[21, 20])), ("pair", [str(self.job), "20", "21", "--profile", "film"]))
        for wrong in ([20], [20, 20], [20, 21, 22], [20, 19], "20"):
            with self.assertRaises(Error):
                self.runs.command(self.job, "crops", dict(crfs=wrong))
        (samples / "enc_300_film_crf21.mkv").unlink()
        with self.assertRaises(Error) as err:
            self.runs.command(self.job, "crops", dict(crfs=[20, 21]))
        self.assertEqual(err.exception.status, 409)

    def test_a_file_in_the_way_is_named_and_left(self):
        self.approve()
        output = self.root / "sortida" / "out.mkv"
        output.parent.mkdir()
        output.write_text("half")
        with self.assertRaises(Error) as err:
            self.start()
        self.assertIn("out.mkv", err.exception.message)
        self.assertEqual(output.read_text(), "half")
        self.launch.assert_not_called()

    def test_dolby_vision_needs_its_program_before_the_hours(self):
        self.approve()
        self.settings.update(dovi=True)
        with patch("server.runs.programs.find", return_value=None):
            with self.assertRaises(Error) as err:
                self.start()
            self.assertIn("dovi_tool", err.exception.message)
            write(self.root / "tools" / "common.py", b"")  # tools of its own know where they have it
            self.start()
        self.launch.assert_called_once()

    def test_decisions_do_not_wait_for_another_title(self):
        other = self.root / "jobs" / "Un altre"
        write(other / "encode.log", b"[10:00:00] Source film: 24 fps, first frame 0s, 6 chunks x 100 frames\n"
                                    b"[10:00:01] Chunk 2/6: frames 100-199\n")
        write(other / "chunks/progress.txt", b"frame=10\nfps=8\n")
        self.approve()
        with self.assertRaises(Error) as err:
            self.start()
        self.assertEqual(err.exception.status, 409)
        self.launch.assert_not_called()

    def test_crops_of_one_episode(self):
        series = self.root / "jobs" / "Sèrie"
        write(series / "series.json", dict(job=self.settings))
        write(series / "episodes/S01E01/job.json", self.settings)
        self.assertEqual(self.runs.command(series, "crops", {"ep": "S01E01"}), ("crops", [str(series / "episodes/S01E01")]))
        for ep in ("..", "S01E02", 3):
            with self.assertRaises(Error):
                self.runs.command(series, "crops", {"ep": ep})

    def test_each_episode_is_approved_with_its_own_crops(self):
        series = self.root / "jobs" / "Serie"
        write(series / "series.json", dict(job=self.settings))
        for ep in ("S01E01", "S01E02"):
            write(series / "episodes" / ep / "crops/crops.txt", f"Ranking {ep}\n".encode())
            (series / "episodes" / ep / "crops/a.png").touch()
        value = digest(series / "episodes/S01E01/crops/crops.txt")
        for ep in ("S01E02", "..", "S01E09"):
            with self.assertRaises(Error):
                self.runs.post(series, "approve", dict(ep=ep, rankingHash=value))
        self.assertEqual(self.runs.seen_episodes(series), {})
        self.runs.post(series, "approve", dict(ep="S01E01", rankingHash=value))
        self.assertEqual(self.runs.seen_episodes(series), {"S01E01": value})

    def test_a_no_is_kept_until_a_yes(self):
        no = dict(crf=21, rankingHash=digest(self.rank), reject=True)
        self.approve()
        self.runs.post(self.job, "approve", no)
        self.assertEqual(self.runs.rejected(self.job), {digest(self.rank)})
        with self.assertRaises(Error):
            self.start()
        self.approve()
        self.assertEqual(self.runs.rejected(self.job), set())
        self.assertTrue(self.runs.approved(self.job))

    def test_crops_of_chosen_frames(self):
        with self.assertRaises(Error):
            self.start("crops", frames=[5])
        write(self.job / "encode_state.json", {})
        out = self.root / "sortida" / "out.mkv"
        out.parent.mkdir(exist_ok=True)
        out.touch()
        for bad in ([], ["5"], [-1], [True], list(range(25))):
            with self.assertRaises(Error):
                self.start("crops", frames=bad)
        self.start("crops", frames=[5, 90])
        self.assertEqual(self.launch.call_args[0][0][-3:], [str(self.job), "5", "90"])

    def test_missing_crops_only_for_a_series(self):
        with self.assertRaises(Error):
            self.start("crops", missing=True)
        self.launch.assert_not_called()

    def test_approval_needs_every_sample(self):
        write(self.results.with_name("scenes.json"), dict(source=self.src.name, picks=[dict(t=70), dict(t=301), dict(t=600)]))
        with self.assertRaises(Error):
            self.approve()
        write(self.results, self.rows + [dict(minute=10, set="anim2d", crf=21)])
        with self.assertRaises(Error):
            self.approve()
        write(self.results, self.rows + [dict(minute=10, set="film", crf=21)])
        self.approve()

    def test_approval_without_a_plan_needs_the_three_samples(self):
        for rows in ([r for r in self.rows if r["minute"] == 1], [r for r in self.rows if r != dict(minute=9, set="film", crf=21)]):
            write(self.results, rows)
            with self.assertRaises(Error):
                self.approve()
        write(self.results, self.rows)
        self.approve()

    def test_duplicate_requests_are_idempotent(self):
        self.approve()
        self.assertEqual(self.start(), self.start())
        self.launch.assert_called_once()
        self.assertTrue(self.launch.call_args.args[0][3].endswith("lossless.py"))  # and then auto.py
        self.child.poll.return_value = 1
        self.assertEqual(self.runs.records(self.job)[0]["code"], 1)

    def test_concurrent_claim(self):
        barrier = threading.Barrier(2)
        def request(key):
            barrier.wait()
            try:
                return self.start("analyze", key)
            except Error as exc:
                return exc.status
        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(request, ["first", "second"]))
        self.assertIn(409, result)
        self.launch.assert_called_once()

    def test_interrupted_launch_is_not_imported_by_lab_and_blocks_retry(self):
        self.launch.side_effect = RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):
            self.start("analyze")
        record, = self.runs.records(self.job)
        self.assertNotIn("pid", record)
        self.assertTrue(record["unknown"])
        with self.assertRaises(Error) as err:
            self.start("analyze", "new")
        self.assertEqual(err.exception.status, 409)
        self.launch.assert_called_once()
        file, = (self.job / "lab_runs").glob("*.json")
        write(file, dict(read(file), start=time.time() - 61))  # not for ever
        self.assertFalse(self.runs.records(self.job)[0]["unknown"])

    def test_pid_reuse_and_legacy_stop(self):
        record = dict(id="old", pid=42, start=0, code=None)
        stamp = 11644473600 * 10**7
        if system.WINDOWS:  # only the old lab wrote records without it
            self.assertTrue(system.matches(record, stamp + 9 * 10**7))
        self.assertFalse(system.matches(record, stamp + 11 * 10**7))
        self.assertFalse(system.matches(dict(record, filetime=stamp), stamp + 1))
        write(self.job / "lab_runs" / "old.json", record)
        with patch("server.runs.process", return_value=True) as inspect:
            with self.assertRaises(Error):
                self.runs.post(None, "stop", {}, "old")
            inspect.assert_called_once_with(record)
        with patch("server.runs.process", return_value=None):
            with self.assertRaises(Error):
                self.start("analyze")
        self.launch.assert_not_called()

    def test_hdr_never_full(self):
        self.settings.update(width=3840, height=2160, hdr=True)
        write(self.cfg, self.settings)
        self.approve()
        self.start()
        self.assertTrue(self.launch.call_args.args[0][3].endswith("chain.py"))
        self.assertNotIn("--full", self.runs.command(self.job, "verify", {})[1])
        with patch("server.chain.subprocess.call", return_value=0) as call:
            self.assertEqual(chain.main(self.job), 0)
            commands = [c.args[0] for c in call.call_args_list]
            self.assertEqual([Path(cmd[3]).name for cmd in commands], ["rehearse.py", "encode.py", "verify.py", "crops.py"])
            self.assertFalse(any("--full" in cmd for cmd in commands))

    def test_a_series_makes_its_crops_at_the_end(self):
        tools, season = self.root / "fake", Path(chain.__file__).with_name("season.py")
        for ep in ("E01", "E02"):
            write(self.job / "episodes" / ep / "job.json", {})
        write(self.job / "episodes/E01/encode_state.json", {})
        write(tools / "crops.py", b"import pathlib, sys\npathlib.Path(sys.argv[1], 'made').touch()\nprint('noise')\nsys.exit(1)")
        made = self.job / "episodes/E01/made"

        def ends(line, code):
            made.unlink(missing_ok=True)
            write(tools / "series.py", f"import pathlib, sys\npathlib.Path(sys.argv[1], 'series.log').write_text('[1] x\\n[1] {line}\\n')\nsys.exit({code})".encode())
            done = subprocess.run([sys.executable, "-B", "-u", str(season), str(self.job)], cwd=tools, capture_output=True, text=True)
            self.assertEqual(done.returncode, code)  # crops that fail do not count
            self.assertNotIn("noise", done.stdout)
            self.assertEqual("Crops 1/1 E01" in done.stdout, made.exists())
            return made.exists()

        self.assertTrue(ends("SERIES DONE: 1 episodes.", 0))
        self.assertTrue(ends("E02: STOP, encode failed", 1))
        self.assertFalse(ends("Another series.py is already running on this folder", 0))
        (self.job / "STOP").touch()
        self.assertFalse(ends("STOP file found: stopping cleanly", 0))
        self.assertFalse(ends("SERIES DONE: 1 episodes.", 0))

    def test_flac_before_the_encode(self):
        write(self.cfg, dict(self.settings, flac_tids=[1, 3]))
        table = self.job / "audio/audio_flac.json"

        def run(code=0):
            with patch("server.lossless.subprocess.call", return_value=code) as call:
                return lossless.main(self.job), [Path(c.args[0][3]).name for c in call.call_args_list]

        self.assertEqual(run(), (0, ["audio_flac.py", "auto.py"]))
        self.assertEqual(run(1), (1, ["audio_flac.py"]))  # nothing is encoded without its audio
        write(table, {"1": dict(ok=True)})
        for tid in (1, 3):
            write(self.job / f"audio/audio_{tid}.flac.mka", b"")
        self.assertEqual(run()[1], ["audio_flac.py", "auto.py"])
        write(table, {"1": dict(ok=True), "3": dict(ok=True)})
        self.assertEqual(run()[1], ["auto.py"])
        table.unlink()
        write(self.cfg, dict(self.settings, flac_tids=[1], crf=None))
        self.assertEqual(run()[1], ["auto.py"])  # it only calibrates
        with patch("server.chain.subprocess.call", return_value=0) as call:
            write(self.cfg, dict(self.settings, flac_tids=[1]))
            chain.main(self.job)
        self.assertEqual(Path(call.call_args_list[0].args[0][3]).name, "audio_flac.py")

    def test_no_auto_second_run_on_calibrate(self):
        self.start("calibrate")
        self.assertTrue(self.launch.call_args.args[0][3].endswith("calibrate.py"))

    def test_explicit_stop_only_for_owned_identity(self):
        run = self.start("analyze")["runId"]
        with patch("server.runs.process", return_value=False):
            with self.assertRaises(Error):
                self.runs.post(None, "stop", {}, run)
        with patch("server.runs.process", return_value=True) as inspect:
            self.runs.post(None, "stop", {}, run)
            self.assertTrue(inspect.call_args.kwargs["stop"])
        self.child.poll.return_value = 1
        self.assertTrue(self.runs.records(self.job)[0]["stopped"])

    def test_series_rejects_hdr_unseen_and_unsafe_rename(self):
        config = dict(job=dict(profile="film", crf=21), expected=1, source_dir=str(self.src.parent),
                      output_dir=str(self.root / "sortida" / "serie"))
        for data in (dict(config, expected=2), dict(config, rename=[["S01", "../"]]), config):
            if data is config:
                self.settings.update(width=3840, hdr=True)
            write(self.job / "series.json", data)
            self.approve()
            with self.assertRaises(Error):
                self.start("series")
        self.launch.assert_not_called()

    def test_reject_unsafe_paths_arguments_and_incomplete_json(self):
        for config in [dict(self.settings, source=str(self.root / "other.mkv")),
                       dict(self.settings, mkvmerge_extra=["-o", "other.mkv"]), b'{"a":']:
            write(self.cfg, config)
            with self.assertRaises(Error):
                self.start("calibrate")
        with self.assertRaises(Error):
            self.start("analyze", args="--bad")
        self.launch.assert_not_called()

    def test_series_stop_and_byte_lock(self):
        config = dict(job=dict(profile="film", crf=21), expected=1, source_dir=str(self.src.parent),
                      output_dir=str(self.root / "sortida" / "serie"))
        write(self.job / "series.json", config)
        self.approve()
        lock = self.job / "series.lock"
        with lock.open("a+b") as f:
            system.lock(f)
            self.assertTrue(series_locked(self.job))
            with self.assertRaises(Error):
                self.start("series")
        self.assertFalse(series_locked(self.job))
        self.assertEqual(self.runs.command(self.job, "series", {}), ("series", [str(self.job)]))
        self.runs.post(self.job, "stop-after-episode", {})
        with self.assertRaises(Error):
            self.start("series")
        self.assertTrue((self.job / "STOP").exists())
        self.launch.assert_not_called()
