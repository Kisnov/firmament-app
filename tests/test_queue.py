import time
import unittest
from unittest.mock import Mock, patch

from server.base import Error, digest, read, write
from server.queue import KEEP, Queue
from server.runs import Runs
from tests.support import temporary


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.launch = Mock(side_effect=lambda *a: self.child())
        self.children = []
        self.runs = Runs(self.root, self.root / "state", self.launch)
        self.queue = Queue(self.root, self.root / "state", self.runs)
        self.enterContext(patch("server.runs.probe", return_value=dict(width=1920, height=1080, hdr=False)))
        self.a, self.b, self.c = (self.job(n) for n in ("Alba", "Boira", "Cel"))

    def child(self):
        child = Mock(pid=1000 + len(self.children), filetime=1 + len(self.children), in_job=False)
        child.poll.return_value = None
        self.children.append(child)
        return child

    def job(self, name, crf=21):
        job, src = self.root / "jobs" / name, self.root / "entrada" / (name + ".mkv")
        write(src, b"")
        write(job / "job.json", dict(source=str(src), output=str(self.root / "sortida" / (name + ".mkv")), crf=crf, profile="film",
                                     width=1920, height=1080, hdr=False))
        write(job / "crops/crops_samples_crf21.txt", b"Ranking\n 2.45 bright a.png\n")
        write(job / "crops/a.png", b"")
        write(job / "samples/calibrate_results.json", [dict(minute=m, set="film", crf=21) for m in (1, 5, 9)])
        return job

    def approve(self, job):
        self.runs.post(job, "approve", dict(crf=21, rankingHash=digest(job / "crops/crops_samples_crf21.txt")))

    def add(self, job, key, action="calibrate", **options):
        return self.queue.add(job, dict(requestId=key, action=action, options=options))

    def states(self):
        return {i["id"]: i["state"] for i in self.queue.view()["items"]}

    def test_one_after_another(self):
        self.approve(self.a)
        self.add(self.a, "a", "encode")
        self.add(self.b, "b", crfs=[20])
        self.queue.tick()
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="running", b="waiting"))
        self.assertIn("Alba", self.queue.view()["why"])
        self.assertEqual(self.launch.call_count, 1)
        self.children[0].poll.return_value = 0
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="done", b="running"))
        self.children[1].poll.return_value = 1
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="done", b="failed"))
        self.assertIsNone(self.queue.view()["why"])
        self.queue.clear()
        self.assertEqual(self.states(), {})

    def test_refuses_at_once_what_can_never_run(self):
        for call in (lambda: self.add(self.a, "x", "encode"),               # nobody approved the crops
                     lambda: self.add(self.a, "x", "analyze"),              # light: runs beside the others
                     lambda: self.add(self.a, "x", "crops", crf=21),
                     lambda: self.add(self.a, "x", "calibrate", args="-y"),
                     lambda: self.queue.add(self.a, dict(requestId="", action="calibrate"))):
            with self.assertRaises(Error):
                call()
        self.add(self.a, "a", crfs=[20])
        self.add(self.a, "a", crfs=[20])  # the same request twice is one
        for call in (lambda: self.add(self.a, "again", crfs=[22]), lambda: self.add(self.b, "a", crfs=[20]), lambda: self.add(self.b, "b/c", crfs=[20])):
            with self.assertRaises(Error):
                call()
        self.assertEqual(self.states(), dict(a="waiting"))

    def test_an_approval_lost_while_waiting_stops_only_that_one(self):
        self.approve(self.a)
        self.add(self.a, "a", "encode")
        self.add(self.b, "b", crfs=[20])
        write(self.a / "crops/crops_samples_crf21.txt", b"Other crops\n")
        self.queue.tick()
        self.assertEqual(self.states(), dict(a="failed", b="running"))
        self.assertIn("aprovar", self.queue.view()["items"][0]["reason"])

    def test_order_pause_and_remove(self):
        for key, job in (("a", self.a), ("b", self.b), ("c", self.c)):
            self.add(job, key, crfs=[20])
        self.queue.move("c", 0)
        self.queue.pause(True)
        self.queue.tick()
        self.assertEqual(list(self.states().items()), [("c", "waiting"), ("a", "waiting"), ("b", "waiting")])
        self.queue.remove("a")
        self.queue.pause(False)
        self.queue.tick()
        self.assertEqual(self.states(), dict(c="running", b="waiting"))
        for call in (lambda: self.queue.remove("c"), lambda: self.queue.remove("z"), lambda: self.queue.move("b", 1), lambda: self.queue.move("c", 0)):
            with self.assertRaises(Error):
                call()
        self.queue.stopped()
        self.assertTrue(self.queue.view()["paused"])

    def test_survives_a_restart(self):
        self.add(self.a, "a", crfs=[20])
        self.queue.tick()
        # The server died between the launch and the note: the same request finds the run already going.
        write(self.queue.file, dict(paused=False, items=[dict(self.queue.view()["items"][0], state="waiting", runId=None)]))
        again = Queue(self.root, self.root / "state", self.runs)
        again.tick()
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(again.view()["items"][0]["state"], "running")
        # And one that ended while nobody was looking has no exit code.
        path = next((self.a / "lab_runs").glob("*.json"))
        write(path, dict(read(path), pid=None, start=time.time() - 999))
        self.runs.children.clear()
        again.tick()
        self.assertEqual(again.view()["items"][0]["state"], "over")

    def test_keeps_a_short_history(self):
        row = dict(titleId="t", name="Alba", action="encode", options={}, state="done", added=0, ended=1, runId="r", reason=None)
        self.queue.save([dict(row, id=str(i)) for i in range(KEEP + 5)])
        self.assertEqual([i["id"] for i in self.queue.view()["items"]], [str(i) for i in range(5, KEEP + 5)])
