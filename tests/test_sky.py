import hashlib
import json
import os
import struct
import unittest
from unittest.mock import Mock, patch

from server.app import App
from server.base import write, ident
from server.sky import convert, metrics, windows
from tests.support import temporary


class SkyTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.job = self.root / "jobs" / "L'estiu"
        self.path = self.job / "vmaf_full_frames.json"
        write(self.job / "job.json", dict(fps=2))
        write(self.job / "verify_result.json", dict(alignment_bad=0))
        self.frames = [dict(frameNum=i, metrics=dict(vmaf=v, integer_motion2=1, integer_vif_scale0=.7))
                       for i, v in enumerate([99, 99, 79, 99, 99, 88, 98, 99, 99, 99])]
        write(self.path, dict(frames=self.frames, fps=121))
        write(self.job / "vmaf_full.json", dict(frames=10, hmean=95))
        self.app = App(self.root, self.root / "state", Mock(side_effect=AssertionError))
        self.addCleanup(self.app.sky.pool.shutdown)

    def scan(self):
        self.app.until = 0
        self.app.snapshot()
        self.app.sky.pool.submit(lambda: None).result()
        return self.app.get(["sky"], {})["entries"]

    def test_exact_metrics(self):
        values = [0, 3.14159, *([95.125]*98)]
        result = metrics(values)
        self.assertEqual(result["hmean"], len(values)/sum(1.0/(x+1) for x in values)-1)
        self.assertEqual(result["p1"], 3.14159)
        self.assertEqual(metrics([3])["p1"], 3)
        self.assertEqual(windows([0, 0, 95, 98, 0, 0], 2, 95), [])

    def test_binary_and_history(self):
        entry, = self.scan()
        self.assertEqual(entry["fps"], 2)
        self.assertEqual(entry["below"], {"90": 2, "85": 1, "80": 1})
        binary = self.app.state / entry["url"].split("/")[-1]
        self.assertEqual(len(binary.read_bytes()), 40)
        self.assertEqual(struct.unpack_from("<HBB", binary.read_bytes()), (59400, 35, 127))
        worst = self.app.get(["sky", ident(self.job), "worst"], {})
        self.assertEqual(worst, [dict(frame=2, t=1, len=4, vmaf=79, cropUrl=None, cropMinute=None, low=2, **{"from": 2, "to": 5})])
        self.job.rename(self.root / "gone")
        self.assertEqual(self.scan(), [entry])
        self.assertTrue(self.app.snapshot()["titles"][0]["gone"])

    def test_partial_invalid_and_recovery(self):
        for raw in [b'{"frames":[', dict(frames=self.frames[:-1]), dict(frames=self.frames[::-1])]:
            write(self.path, raw)
            self.assertEqual(self.scan(), [])
        write(self.path, dict(frames=self.frames))
        first, = self.scan()
        self.frames[2]["metrics"]["vmaf"] = 81
        write(self.path, dict(frames=self.frames))
        second, = self.scan()
        self.assertNotEqual(first["url"], second["url"])
        write(self.job / "verify_result.json", dict(alignment_bad=1))
        self.assertEqual(self.scan(), [])

    def test_a_restart_does_not_read_the_frames_again(self):
        entry, = self.scan()
        for change in (None, "touched"):
            if change:
                os.utime(self.path, (10, 10))
                write(self.job / "vmaf_full.json", dict(frames=10, hmean=95))
            self.app = App(self.root, self.root / "state", Mock(side_effect=AssertionError))
            self.addCleanup(self.app.sky.pool.shutdown)
            with patch("server.sky.convert", side_effect=AssertionError), patch("server.sky.hashlib.sha256", wraps=hashlib.sha256) as sha:
                self.assertEqual(self.scan(), [entry])
            self.assertEqual(any(b'"metrics"' in c.args[0] for c in sha.call_args_list), bool(change))

    def test_missing_score(self):
        self.frames[0]["metrics"].pop("vmaf")
        data, _ = convert(json.dumps(dict(frames=self.frames)).encode(), 10)
        self.assertEqual(data[:2], b"\xff\xff")

    def test_corrupt_cache_rebuilt_on_restart(self):
        entry, = self.scan()
        binary = self.app.state / entry["url"].split("/")[-1]
        original = binary.read_bytes()
        binary.write_bytes(bytes(len(original)))
        self.app = App(self.root, self.root / "state", Mock(side_effect=AssertionError))
        self.addCleanup(self.app.sky.pool.shutdown)
        self.assertEqual(self.scan(), [entry])
        self.assertEqual(binary.read_bytes(), original)
