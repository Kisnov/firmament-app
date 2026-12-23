import errno
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

from server import system
from tests.support import temporary

TREE = """import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(child.pid, flush=True)
time.sleep(60)"""


def alive(pid):
    if system.WINDOWS:
        return bool(system.process(dict(id="x", pid=pid, start=time.time())))
    from server.posix import created
    return created(pid) is not None


class SystemTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())

    def test_a_run_is_known_and_stops_with_all_it_started(self):
        log = self.root / "abc.log"
        child = system.launch([sys.executable, "-B", "-c", TREE], self.root, log)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        for _ in range(100):
            if log.read_text().strip():
                break
            time.sleep(.05)
        inner = int(log.read_text())
        record = dict(id="abc", pid=child.pid, start=time.time(), filetime=child.filetime)
        self.assertTrue(system.process(record))
        self.assertFalse(system.process(dict(record, filetime=child.filetime + 1), stop=True))
        self.assertTrue(alive(inner))
        if not system.WINDOWS:
            self.assertEqual((os.getpriority(os.PRIO_PROCESS, child.pid), os.getsid(child.pid)), (max(10, os.getpriority(os.PRIO_PROCESS, 0)), child.pid))
        self.assertTrue(system.process(record, stop=True))
        child.wait(5)
        for _ in range(100):
            if not alive(inner):
                break
            time.sleep(.05)
        self.assertFalse(alive(inner))
        self.assertFalse(system.process(record))

    def test_gentle_gives_way(self):
        code = "import ctypes as C; k = C.WinDLL('kernel32'); k.GetCurrentProcess.restype = C.c_void_p; print(k.GetPriorityClass(C.c_void_p(k.GetCurrentProcess())))" if system.WINDOWS else "import os; print(os.nice(0))"
        level = int(system.gentle([sys.executable, "-c", code], capture_output=True, check=True).stdout)
        self.assertEqual(level, 0x4000) if system.WINDOWS else self.assertGreaterEqual(level, 5)

    def test_lock_has_one_owner(self):
        with (self.root / "x.lock").open("a+b") as one, (self.root / "x.lock").open("a+b") as two:
            system.lock(one)
            with self.assertRaises(OSError):
                system.lock(two)
            system.unlock(one)
            system.lock(two)

    def test_fresh_reads_it_whole(self):
        (self.root / "a").write_bytes(b"x" * 5000)
        with system.fresh(self.root / "a") as file:
            import mmap
            with mmap.mmap(-1, 8192) as block:
                self.assertEqual(file.readinto(block), 5000)

    def test_place_never_writes_over(self):
        for name in "abc":
            (self.root / name).write_text(name)
        with self.assertRaises(FileExistsError):
            system.move_new(self.root / "a", self.root / "b")
        self.assertEqual([(self.root / n).read_text() for n in "ab"], ["a", "b"])
        system.move_new(self.root / "a", self.root / "d")
        self.assertEqual(((self.root / "d").read_text(), (self.root / "a").exists()), ("a", False))

    @unittest.skipIf(system.WINDOWS, "MoveFile does it everywhere")
    def test_place_on_a_share_that_knows_less(self):
        old = Mock(renameat2=Mock(return_value=-1), renamex_np=Mock(return_value=-1))
        for links in (True, False):
            with self.subTest(links=links), patch("server.posix.ctypes.CDLL", return_value=old), \
                    patch("server.posix.ctypes.get_errno", return_value=errno.EINVAL), \
                    patch("server.posix.os.link", os.link if links else Mock(side_effect=PermissionError(1, "no links"))):
                for name in "ab":
                    (self.root / name).write_text(name)
                with self.assertRaises(FileExistsError):
                    system.move_new(self.root / "a", self.root / "b")
                system.move_new(self.root / "a", self.root / f"to {links}")
                self.assertEqual(((self.root / f"to {links}").read_text(), (self.root / "b").read_text(), (self.root / "a").exists()), ("a", "b", False))
        with patch("server.posix.ctypes.CDLL", return_value=old), patch("server.posix.ctypes.get_errno", return_value=errno.EOPNOTSUPP):  # and a folder
            for name in "xy":
                (self.root / name).mkdir()
                (self.root / name / "inside").write_text(name)
            with self.assertRaises(FileExistsError):
                system.move_new(self.root / "x", self.root / "y")
            system.move_new(self.root / "x", self.root / "z")
        self.assertEqual(((self.root / "z/inside").read_text(), (self.root / "y/inside").read_text(), (self.root / "x").exists()), ("x", "y", False))

    @unittest.skipUnless(sys.platform == "linux", "the folders of the Linux trash")
    def test_trash(self):
        trash = self.root / "data/Trash"
        with patch.dict(os.environ, XDG_DATA_HOME=str(self.root / "data")), patch.object(Path, "home", lambda: self.root):
            for text in ("one", "two"):
                (self.root / "una pista.txt").write_text(text)
                self.assertTrue(system.recycle(self.root / "una pista.txt"))
        self.assertEqual((trash / "files/una pista.txt").read_text(), "one")
        self.assertEqual((trash / "files/una pista 2.txt").read_text(), "two")
        self.assertIn("una%20pista.txt", (trash / "info/una pista 2.txt.trashinfo").read_text())


if __name__ == "__main__":
    unittest.main()
