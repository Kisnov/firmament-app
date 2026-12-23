import hashlib
import io
from pathlib import Path
import tarfile
import threading
import unittest
from unittest.mock import Mock, patch

from server import setup
from server.__main__ import VERSION, running, serve
from server.base import Error, read, toolbox
from tests import test_http
from tests.support import temporary
from tools import programs


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.opened = []
        self.setup = setup.Setup(self.root / "data", None, self.opened.append)

    def test_folder(self):
        for bad in (None, "", "encodes", r"C:\a\..\b", 3):
            with self.assertRaises(Error):
                self.setup.post(["setup"], dict(folder=bad))
        work = self.root / "Espai nou"
        with patch.object(setup, "missing", lambda: ["ffmpeg"]), self.assertRaises(Error):
            self.setup.post(["setup"], dict(folder=str(work)))
        self.assertFalse(work.exists())
        with patch.object(setup, "missing", list):
            self.setup.post(["setup"], dict(folder=f' "{work}" '))
        self.assertEqual(self.opened, [work])
        self.assertEqual({p.name for p in work.iterdir()}, {"entrada", "jobs", "sortida"})
        self.assertEqual(read(self.root / "data/settings.json"), dict(root=str(work)))

    def test_folder_not_saved_when_the_app_cannot_open_it(self):
        def refuse(folder):
            raise Error(409, "")
        self.setup.done = refuse
        with patch.object(setup, "missing", list), self.assertRaises(Error):
            self.setup.post(["setup"], dict(folder=str(self.root / "x")))
        self.assertFalse((self.root / "data/settings.json").exists())

    @unittest.skipUnless(setup.os.name == "nt", "winget is of Windows")
    def test_without_winget(self):
        with patch.object(setup.shutil, "which", lambda name: None):
            self.assertEqual(list(setup.recipes()), ["dovi"])

    def test_macos(self):
        with patch.object(setup.os, "name", "posix"), patch.object(setup.sys, "platform", "darwin"):
            with patch.object(programs, "find", lambda name: None):
                self.assertEqual({k: callable(v) for k, v in setup.recipes().items()}, dict(ffmpeg=False, mkvtoolnix=False, dovi=True))
            with patch.object(programs, "find", lambda name: "/b/brew"), patch.object(setup.subprocess, "run") as run:
                for key in setup.NEEDED:
                    setup.recipes()[key]()
                self.assertEqual([c.args[0] for c in run.call_args_list], [["/b/brew", "install", f] for f in ("ffmpeg-full", "mkvtoolnix")])

    def test_install(self):
        with self.assertRaises(Error):
            self.setup.post(["setup", "install"], dict(id="cmd"))
        go = threading.Event()
        with patch.object(setup, "recipes", lambda: dict(ffmpeg=lambda: go.wait(5), mkvtoolnix="sudo x")), patch.object(setup, "present", lambda key: False):
            rows = {p["id"]: (p["install"], p["command"]) for p in self.setup.get(["setup"], {})["programs"]}
            self.assertEqual(rows, dict(ffmpeg=(True, None), mkvtoolnix=(False, "sudo x"), dovi=(False, None)))
            with self.assertRaises(Error):
                self.setup.post(["setup", "install"], dict(id="mkvtoolnix"))  # a command is for the person
            self.setup.post(["setup", "install"], dict(id="ffmpeg"))
            with self.assertRaises(Error):
                self.setup.post(["setup", "install"], dict(id="ffmpeg"))
            go.set()
            for thread in threading.enumerate():
                if thread.name.endswith("(install)"):
                    thread.join(5)
        self.assertIsNone(self.setup.installing)
        self.assertIn("FFmpeg", self.setup.error)

    def test_with_the_app_open_a_program_in_use_stays(self):
        self.setup.open = True
        with patch.object(setup, "recipes", lambda: dict(ffmpeg=self.fail)), patch.object(setup, "present", lambda key: True):
            with self.assertRaisesRegex(Error, "ja hi és"):
                self.setup.post(["setup", "install"], dict(id="ffmpeg"))

    def test_download_is_checked(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:xz") as pack:
            member = tarfile.TarInfo("build/bin/ffmpeg")
            member.size = 7
            pack.addfile(member, io.BytesIO(b"program"))
        data, own = data.getvalue(), self.root / "programs"
        total = hashlib.sha256(data).hexdigest()
        (own / "tmpcut").mkdir(parents=True)  # what a download that was cut leaves
        with patch.object(programs, "OWN", str(own)), \
                patch.object(setup.urllib.request, "urlopen", lambda url, **k: io.BytesIO(data)):
            with self.assertRaises(Error):
                setup.fetch("http://x/b.tar.xz", "0" * 64, "ffmpeg")
            self.assertEqual([p.name for p in own.iterdir()], ["download.lock"])
            setup.fetch("http://x/b.tar.xz", total, "ffmpeg")
            self.assertEqual({p.name for p in own.iterdir()}, {"download.lock", "ffmpeg"})
            self.assertEqual((own / "ffmpeg").read_bytes(), b"program")
            (own / "tmpother").mkdir()
            with (own / "download.lock").open("a+b") as other:
                setup.lock(other)
                with self.assertRaises(Error):
                    setup.fetch("http://x/b.tar.xz", total, "ffmpeg")
            self.assertTrue((own / "tmpother").exists())  # another one is downloading there

    def test_with_the_app_open_only_programs(self):
        self.setup.open = True
        self.assertTrue(self.setup.get(["setup"], {})["open"])
        with patch.object(setup, "missing", list), self.assertRaises(Error):
            self.setup.post(["setup"], dict(folder=str(self.root / "x")))
        self.assertEqual((self.opened, (self.root / "x").exists()), ([], False))

    def test_toolbox(self):
        self.assertEqual(toolbox(self.root), Path(setup.__file__).resolve().parents[1] / "tools")
        (self.root / "tools").mkdir()
        (self.root / "tools/common.py").touch()
        self.assertEqual(toolbox(self.root), self.root / "tools")

    def test_find(self):
        folders = [self.root / "a", self.root / "b"]
        name = "ffmpeg.exe" if programs.NT else "ffmpeg"
        for folder in folders:
            folder.mkdir()
            (folder / name).touch()
        with patch.object(programs, "places", lambda: map(str, folders)), patch.object(programs.shutil, "which", lambda name: None), \
                patch.object(programs, "has", lambda exe, option: Path(exe).parent.name == "b"):
            self.assertEqual(programs.find("ffmpeg"), str(folders[0] / name))
            self.assertEqual(programs.find("ffmpeg", "--enable-libsvtav1"), str(folders[1] / name))
            self.assertIsNone(programs.find("mkvmerge"))

    @unittest.skipUnless(programs.NT, "Windows folders")
    def test_find_in_tools(self):
        for version in ("9.0", "10.0"):
            (self.root / f"Tools/thing-{version}").mkdir(parents=True)
            (self.root / f"Tools/thing-{version}/thing.exe").touch()
        with patch.dict(programs.os.environ, SystemDrive=str(self.root)):
            self.assertEqual(programs.find("thing"), str(self.root / "Tools/thing-10.0/thing.exe"))


class FirstStartTests(unittest.TestCase):
    fetch = test_http.HttpTests.fetch

    def test_page_and_routes(self):
        self.enterContext(patch("server.__main__.Handler.log_request"))
        root = self.enterContext(temporary())
        self.server = serve(None)
        self.server.setup = setup.Setup(root, None, None)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.assertIn(b"setup.js", self.fetch("/"))
        self.assertEqual([p["id"] for p in self.fetch("/api/v1/setup")["programs"]], ["ffmpeg", "mkvtoolnix", "dovi"])
        self.fetch("/api/v1/snapshot", 404)
        self.fetch(f"/api/v1/sky/{'0' * 64}.bin", 404)
        self.fetch("/api/v1/setup", 403, {}, b"{}")
        self.server.app = Mock(get=lambda route, query: {"route": route})  # open: its own routes, and still those of the programs
        self.assertEqual(self.fetch("/api/v1/sources"), {"route": ["sources"]})
        self.assertIn("programs", self.fetch("/api/v1/setup"))

    def test_an_open_app_says_its_version(self):
        self.enterContext(patch("server.__main__.Handler.log_request"))
        self.server = serve(None)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        url = f"http://127.0.0.1:{self.server.server_port}/"
        self.assertEqual(running(url), VERSION)
        with patch("server.__main__.Handler.server_version", "BaseHTTP/0.6"):  # those before it was said
            self.assertNotIn(running(url), (None, VERSION))


if __name__ == "__main__":
    unittest.main()
