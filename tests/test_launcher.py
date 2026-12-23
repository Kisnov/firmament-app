"""The start of the one file of Linux and macOS, with a tiny payload."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest

from server.system import WINDOWS
from tests.support import temporary

HOME = Path(__file__).resolve().parents[1]
NEW, OLD, BUSY = "a" * 16, "b" * 16, "c" * 16
PYTHON = """#!/bin/sh
case "$*" in *os.rename*) shift 2; mv "$2" "$3" ;; *) echo "open $PWD" ;; esac
"""


@unittest.skipIf(WINDOWS, "Windows has another launcher")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.data = self.root / "dades à"
        self.app = self.data / "app"
        self.app.mkdir(parents=True)
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz") as pack:
            for name, text in (("python/bin/python3", PYTHON), ("firmament.sh", (HOME / "packaging/firmament.sh").read_text("utf8")), ("app/x", "")):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(text.encode()), 0o755
                pack.addfile(info, io.BytesIO(text.encode()))
        head = (HOME / "packaging/launcher.sh").read_text("utf8").replace("@VERSION@", NEW)
        self.file = self.root / "Firmament.run"
        self.file.write_bytes(head.replace("@LINES@", str(head.count("\n") + 1)).encode() + payload.getvalue())

    def start(self, **env):
        return subprocess.run(["sh", self.file], env={**os.environ, "FIRMAMENT_DATA": str(self.data), **env}, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=60)

    def test_clean_only_what_is_ours_and_not_in_use(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        for name in (OLD, BUSY, "photos", f"{OLD}.{gone.pid}.part", f"{OLD}.{os.getpid()}.part"):
            (self.app / name).mkdir()
        os.symlink(sys.executable, self.app / BUSY / "python3")
        with subprocess.Popen([self.app / BUSY / "python3", "-c", "import time; time.sleep(60)"]) as run:
            try:
                done = self.start(LC_ALL="C")  # ps does not print the accent of the path
            finally:
                run.kill()
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertIn(b"open ", done.stdout)
        self.assertEqual({p.name for p in self.app.iterdir()}, {NEW, BUSY, "photos", f"{OLD}.{os.getpid()}.part"})

    def test_without_ps_nothing_is_removed(self):
        (self.app / OLD).mkdir()
        (self.root / "bin").mkdir()
        (self.root / "bin/ps").write_text("#!/bin/sh\nexit 1\n")
        (self.root / "bin/ps").chmod(0o755)
        self.assertEqual(self.start(PATH=f"{self.root / 'bin'}:{os.environ['PATH']}").returncode, 0)
        self.assertTrue((self.app / OLD).exists())

    def test_a_cut_download_leaves_nothing(self):
        self.file.write_bytes(self.file.read_bytes()[:-60])
        done = self.start()
        self.assertEqual((done.returncode, list(self.app.iterdir())), (1, []))
        self.assertIn("incomplet", done.stderr.decode())


if __name__ == "__main__":
    unittest.main()
