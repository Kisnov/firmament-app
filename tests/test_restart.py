"""What a power cut, a locked file or a second app leave behind."""
from contextlib import redirect_stdout
import errno
import io
import json
import os
from pathlib import Path
import socket
import sys
import time
import unittest
from unittest.mock import Mock, patch

from server import base, chain
from server import __main__ as main
from server.app import App
from server.base import Error, Locked, read, restore, write
from server.queue import finished
from tests import test_queue
from tests.support import temporary

ZEROS = b"\0" * 64


class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.file = self.root / "x.json"

    def test_a_write_reaches_the_disk_before_it_gets_its_name(self):
        order = []
        with (patch("server.base.os.fsync", side_effect=lambda f: order.append("disk")),
              patch("server.base.os.replace", side_effect=lambda *a: order.append("name"))):
            write(self.file, {})
        self.assertEqual(order, ["disk", "name"])

    def test_a_failed_write_leaves_nothing_behind(self):
        write(self.file, dict(a=1))
        with patch("server.base.os.replace", side_effect=PermissionError), self.assertRaises(Locked):
            write(self.file, dict(a=2))
        with patch("server.base.os.fsync", side_effect=OSError(28, "full")), self.assertRaises(OSError):
            write(self.file, dict(a=2))
        self.assertEqual([p.name for p in self.root.iterdir()], ["x.json"])
        self.assertEqual(read(self.file), dict(a=1))

    def test_a_damaged_file_is_set_aside_and_a_locked_one_is_not(self):
        for bad in (b"", ZEROS, b"[]"):
            lost = []
            self.file.write_bytes(bad)
            self.assertEqual(restore(self.file, {}, "la cua", lost), {})
            self.assertFalse(self.file.exists())
            self.assertIn("la cua", lost[0]["text"])
        self.assertEqual({p.read_bytes() for p in self.root.iterdir()}, {b"", ZEROS, b"[]"})
        write(self.file, dict(a=1))
        with patch.object(Path, "read_text", side_effect=PermissionError), self.assertRaises(Locked):
            restore(self.file, {}, "la cua", [])
        self.assertEqual(restore(self.file, {}, "la cua", []), dict(a=1))


class AppTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "Alba"
        write(self.job / "job.json", dict(profile="film", crf=20, width=1920, height=1080, hdr=False))

    def app(self, state="state"):
        app = App(self.root, self.root / state, Mock(side_effect=AssertionError))
        self.addCleanup(app.sky.pool.shutdown)
        return app

    def test_starts_with_every_state_file_damaged(self):
        names = ("history", "queue", "nas", "approvals")
        for name in names:
            write(self.root / "state" / f"{name}.json", ZEROS)
        snap = self.app().snapshot()
        self.assertEqual([t["kind"] for t in snap["titles"]], ["film"])
        self.assertFalse(snap["titles"][0]["cropsSeen"])
        self.assertEqual(sum("malmès" in a["text"] for a in snap["alerts"]), len(names))
        self.assertEqual(len(list((self.root / "state").glob("*.malmes-*"))), len(names))

    def test_damaged_stars_of_a_title_that_is_gone(self):
        gone = dict(id="b", name="Boira", kind="film", sky="0" * 24, verdict=dict(state="pending", reasons=[]))
        write(self.root / "state/history.json", dict(b=gone))
        write(self.root / "state" / ("0" * 24 + ".json"), ZEROS)
        self.assertEqual(len(self.app().snapshot()["titles"]), 2)

    def test_goes_on_without_room_for_the_history(self):
        app = self.app()
        with patch("server.app.write", side_effect=OSError(28, "full")):
            snap = app.snapshot()
        self.assertEqual(len(snap["titles"]), 1)
        self.assertTrue(any("historial" in a["text"] for a in snap["alerts"]))
        app.fresh()
        self.assertEqual(len(read(app.history)), 1)

    def test_one_app_for_each_workspace_wherever_its_state_is(self):
        with patch("server.app.threading.Thread"):
            one, two = self.app("state"), self.app("other")
            self.assertTrue(one.start())
            self.assertFalse(two.start())
            for file in one.keepers:
                file.close()
            self.assertTrue(two.start())
            for file in two.keepers:
                file.close()

    def test_a_folder_that_cannot_be_kept_is_not_an_open_app(self):
        with patch("server.app.threading.Thread"):
            app = self.app("state")
            with patch("server.app.lock", side_effect=OSError(errno.ENOLCK, "no locks")), redirect_stdout(io.StringIO()):
                self.assertTrue(app.start())
            app.release()
            (self.root / "jobs/keeper.lock").unlink()
            (self.root / "jobs/keeper.lock").mkdir()
            with self.assertRaisesRegex(Error, "No es pot escriure"):
                app.start()
            self.assertTrue(all(file.closed for file in app.keepers))

    @unittest.skipIf(sys.platform in ("win32", "darwin"), "names are always text there")
    def test_a_folder_whose_name_is_not_text(self):
        os.mkdir(os.fsencode(self.root / "jobs") + b"/dolent\xff")
        snap = self.app().snapshot()
        json.dumps(snap, ensure_ascii=False).encode()
        self.assertEqual(len(snap["titles"]), 1)
        self.assertTrue(any("nom" in a["text"] for a in snap["alerts"]))


class CutTests(test_queue.QueueTests):
    """A queue whose app or computer went off."""
    for name in [n for n in dir(test_queue.QueueTests) if n.startswith("test_")]:
        locals()[name] = None  # only its helpers

    def cut(self, job):
        """The run is over and nobody saw its exit code."""
        self.runs.children.clear()
        return self.enterContext(patch("server.runs.process", return_value=False))

    def item(self, key):
        return next(i for i in self.queue.view()["items"] if i["id"] == key)

    def begin(self, action="encode"):
        self.approve(self.a)
        self.add(self.a, "a", action)
        self.add(self.b, "b", crfs=[20])
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="running", b="waiting"))

    def test_a_cut_encode_waits_for_a_person_and_the_queue_goes_on(self):
        self.begin()
        self.cut(self.a)
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="over", b="running"))
        self.assertIn("a mitges", self.item("a")["reason"])
        self.assertEqual(self.launch.call_count, 2)

    def test_one_that_ended_while_the_app_was_closed(self):
        self.begin()
        for name in ("encode_state.json", "crops/crops.txt", "verify_result.json", "vmaf_full.json"):  # crops that were good stay from before
            write(self.a / name, {})
        self.cut(self.a)
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="done", b="running"))

    def test_what_an_earlier_run_left_proves_nothing(self):
        self.begin()
        for name in ("encode_state.json", "verify_result.json", "vmaf_full.json", "crops/crops.txt"):
            write(self.a / name, {})
            os.utime(self.a / name, (10, 10))
        self.cut(self.a)
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="over", b="running"))

    def test_a_verify_cut_while_it_measures_the_whole_film(self):
        run = dict(start=100, args="job --full")
        for name, at in (("verify_result.json", 200), ("vmaf_full.json", 50)):
            write(self.a / name, {})
            os.utime(self.a / name, (at, at))
        self.assertFalse(finished(self.a, "verify", run))
        self.assertTrue(finished(self.a, "verify", dict(run, args="job")))
        os.utime(self.a / "vmaf_full.json", (300, 300))
        self.assertTrue(finished(self.a, "verify", run))

    def test_a_patch_ends_with_the_crops_of_its_scenes(self):
        run = dict(start=100)
        for name, at in (("encode_state.json", 50), ("verify_result.json", 150), ("crops/crops.txt", 200), ("crops/crops_moments.txt", 60)):
            self.assertFalse(finished(self.a, "patch", run))
            write(self.a / name, {})
            os.utime(self.a / name, (at, at))
        self.assertFalse(finished(self.a, "patch", run))
        os.utime(self.a / "crops/crops_moments.txt", (250, 250))
        self.assertTrue(finished(self.a, "patch", run))
        self.assertFalse(finished(self.a, "patch", dict(start=300)))

    def test_a_cut_calibration_is_not_repeated(self):
        self.add(self.a, "a", crfs=[20])
        self.queue.tick()
        self.cut(self.a)
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="over"))

    def test_one_stopped_by_hand_stays_stopped(self):
        self.begin()
        path = next((self.a / "lab_runs").glob("*.json"))
        write(path, dict(read(path), stopped=True))
        self.cut(self.a)
        self.queue.tick()
        self.assertEqual(self.states()["a"], "stopped")

    def test_a_series_told_to_stop_is_not_done(self):
        write(self.a / "series.json", dict(expected=2))
        row = dict(id="s", titleId="t", name="Alba", action="series", options={}, state="running", added=0, ended=None, runId="r", reason=None)
        write(self.a / "lab_runs/r.json", dict(id="r", tool="series", start=1, code=0))
        for done, state in ((1, "stopped"), (2, "done")):
            write(self.a / "series_summary.json", [{}] * done)
            self.queue.save([row])
            self.queue.tick()
            self.assertEqual(self.states(), dict(s=state))
        write(self.a / "series_summary.json", ZEROS)
        self.queue.save([row])
        self.queue.tick()
        self.assertEqual(self.states(), dict(s="stopped"))

    def test_a_file_locked_for_a_moment_loses_nothing(self):
        self.approve(self.a)
        self.add(self.a, "a", "encode")
        with patch("server.runs.read", side_effect=Locked("bloquejat")):
            self.queue.tick()
        self.assertEqual(self.states(), dict(a="waiting"))
        real, calls = base.write, []

        def once(path, value):
            calls.append(path)
            if len(calls) == 1:
                raise Locked("bloquejat")
            real(path, value)
        with patch("server.queue.write", side_effect=once):  # just after the launch
            self.queue.tick()
        self.assertEqual(self.states(), dict(a="waiting"))
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="running"))
        self.assertEqual(self.launch.call_count, 1)

    def test_a_damaged_record_does_not_block_the_others(self):
        write(self.b / "lab_runs/x.json", ZEROS)
        self.add(self.a, "a", crfs=[20])
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="running"))
        self.assertIn("Boira", self.runs.lost[0]["text"])
        self.assertEqual(self.runs.records(self.b), [])

    def test_a_dead_run_is_looked_at_once(self):
        write(self.b / "lab_runs/x.json", dict(id="x", pid=4, filetime=1, start=1, code=None))
        with patch("server.runs.process", return_value=False) as look:
            for _ in range(2):
                self.assertFalse(self.runs.records(self.b)[0]["running"])
        look.assert_called_once()
        with patch("server.runs.process", return_value=None):  # a service has its number now
            self.assertFalse(self.runs.records(self.b)[0]["unknown"])

    def test_a_cut_mux_does_not_look_alive(self):
        write(self.b / "encode.log", "[10:00:00] Source x: 24 fps, 1 chunks x 9 frames\n[10:00:01] Joined video\n".encode())
        write(self.b / "lab_runs/x.json", dict(id="x", tool="encode", pid=4, filetime=1, start=time.time(), code=None))
        with patch("server.runs.process", return_value=False):
            self.runs.busy()

    def test_an_unreadable_approval_is_none(self):
        self.approve(self.a)
        self.assertTrue(self.runs.approved(self.a))
        write(self.runs.approvals, ZEROS)
        self.assertFalse(self.runs.approved(self.a))
        self.approve(self.a)
        self.assertTrue(self.runs.approved(self.a))


class ChainTests(unittest.TestCase):
    def test_stops_at_the_first_failure(self):
        with patch("server.chain.subprocess.call", side_effect=[0, 3, AssertionError]) as call, temporary() as job:
            write(job / "job.json", {})
            self.assertEqual(chain.main(job), 3)
            self.assertEqual(call.call_count, 2)


class MainTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())

    def main(self, *args):
        with patch("sys.argv", ["firmament", "--no-browser", *map(str, args)]), redirect_stdout(io.StringIO()):
            return main.main()

    def test_a_port_that_another_program_has(self):
        with socket.create_server(("127.0.0.1", 0)) as other, patch("server.__main__.running", return_value=None):
            with self.assertRaises(Error) as err:
                self.main("--root", self.root, "--port", other.getsockname()[1])
        self.assertIn("port", str(err.exception))
        self.assertFalse((self.root / "jobs").exists())  # nothing had started

    def test_settings_that_cannot_be_read(self):
        write(self.root / "settings.json", ZEROS)
        with (patch.dict(os.environ, FIRMAMENT_DATA=str(self.root)), patch("server.__main__.Server.serve_forever", side_effect=KeyboardInterrupt),
              patch("server.setup.Setup") as setup):
            self.main("--port", 0)
        self.assertIsNone(setup.call_args.args[1])
        self.assertTrue(list(self.root.glob("settings.json.malmes-*")))
