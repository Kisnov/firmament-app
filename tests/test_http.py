from contextlib import closing
from http.client import HTTPConnection
import json
import os
import threading
import unittest
from unittest.mock import Mock, patch

from server.__main__ import serve
from server.app import App
from server.base import write, ident
from tests.support import temporary


def link(target, place):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(target, place)
    else:
        os.symlink(target, place)


class Http(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("server.__main__.Handler.log_request"))
        self.root = self.enterContext(temporary())
        self.launch = Mock(side_effect=AssertionError)
        self.app = App(self.root, self.root / "state", self.launch)
        self.addCleanup(self.app.sky.pool.shutdown)
        self.web = self.root / "web"
        self.job = self.root / "jobs" / "L'òrbita"
        write(self.job / "job.json", {})
        self.server = serve(self.app, web=self.web)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.headers = {"Origin": "http://"+self.host, "X-Lab": "1", "Content-Type": "application/json"}

    def fetch(self, path, status=200, headers=None, body=None, duplicate=False):
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as conn:
            conn.putrequest("GET" if body is None else "POST", path, skip_host=not duplicate)
            for k, v in {"Host": self.host, **(headers or {})}.items():
                conn.putheader(k, v)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, data[:200])
            self.response = response.headers
            return json.loads(data) if data and response.headers.get_content_type() == "application/json" else data


class HttpTests(Http):
    def test_security(self):
        self.fetch("/", 403, {"Host": "localhost"})
        self.fetch("/", 403, duplicate=True)
        self.fetch("/api/v1/snapshot", 403, {"Upgrade": "websocket"})
        self.fetch("/api/v1/snapshot", 403, {"Origin": "http://evil.test"})
        self.fetch("/api/v1/snapshot", 200, {"Origin": "http://" + self.host})
        self.assertEqual(self.response["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors", self.response["Content-Security-Policy"])
        self.fetch("/api/v1/sources", 403, {"Sec-Fetch-Site": "cross-site"})
        self.fetch("/api/v1/sources", 200, {"Sec-Fetch-Site": "same-origin"})
        for key in ("X-Lab", "Origin", "Host"):
            self.fetch("/api/v1/titles", 403, {**self.headers, key: "x"}, b"{}")
        self.fetch("/api/v1/titles", 403, {}, b"{}")
        for payload in (b"[]", b"{", b'{"a":NaN}', b'{"n":1e999}'):
            self.fetch("/api/v1/titles", 400, self.headers, payload)
        self.fetch("/api/v1/titles", 400, {**self.headers, "Content-Type": "text/plain"}, b"{}")
        self.launch.assert_not_called()

    def test_readonly(self):
        self.app.readonly = True
        self.fetch("/api/v1/titles", 403, self.headers, b"{}")
        self.fetch("/api/v1/snapshot")
        self.launch.assert_not_called()

    def test_static_and_junction(self):
        for file, mime in [("index.html", "text/html"), ("a.js", "text/javascript"),
                           ("a.svg", "image/svg+xml"), ("a.css", "text/css")]:
            write(self.web / file, b"example")
            self.assertEqual(self.fetch("/" if file == "index.html" else "/"+file), b"example")
            self.assertEqual(self.response.get_content_type(), mime)
            self.assertEqual(self.response["Cache-Control"], "no-cache")
        for path in ["/%2e%2e/index.html", "/..%5cx.js", "/x:stream.css", "/api/v1/files/.."]:
            self.fetch(path, 403)
        link(str(self.job), str(self.web / "link"))
        self.fetch("/link/a.js", 403)
        link(str(self.web), str(self.job / "lab_runs"))
        self.fetch("/api/v1/snapshot")
        self.fetch("/api/v1/titles/"+ident(self.job)+"/runs", 403, self.headers,
                   b'{"requestId":"x","action":"analyze","options":{}}')
        self.launch.assert_not_called()

    def test_free_space_is_not_news(self):
        with patch("server.app.shutil.disk_usage", side_effect=[Mock(free=10**12 + n, total=10**13) for n in (0, 4096, 10**9)]):
            tags = []
            for _ in range(3):
                self.app.until = 0
                self.fetch("/api/v1/snapshot")
                tags.append(self.response["ETag"])
        self.assertEqual((tags[0] == tags[1], tags[1] == tags[2]), (True, False))

    def test_logs_etag_and_stale_decisions(self):
        log = self.job / "auto.log"
        write(log, b"x"*67000)
        data = self.fetch("/api/v1/snapshot")
        self.fetch("/api/v1/snapshot", 304, {"If-None-Match": self.response["ETag"]})
        title = "/api/v1/titles/" + ident(self.job)
        info = self.fetch(title)
        url = "/api/v1/logs/" + info["logs"][0]["id"]
        self.assertEqual(len(self.fetch(url)["text"]), 65536)
        self.assertEqual(self.fetch(url+"?offset=66998")["text"], "xx")
        write(log, b"x"*65535 + "é".encode() + b"y")
        first = self.fetch(url+"?offset=0")
        self.assertEqual((first["next"], self.fetch(url+f"?offset={first['next']}")["text"]), (65535, "éy"))
        write(log, b"ok")
        self.assertTrue(self.fetch(url+"?offset=67000")["reset"])
        write(self.job / "job.json", dict(profile="film"))
        self.fetch(title+"/decisions", 409, self.headers, json.dumps(dict(rev=data["rev"])).encode())
        self.fetch("/api/v1/files/"+ident(log), 404)

    def test_a_cut_encode_is_left_as_it_is(self):
        log = self.job / "encode.log"
        write(log, b"[10:00] Source x: 3 chunks x 100 frames\n[10:01] Chunk 2/3: frames 100-199\n")
        os.utime(log, (10, 10))
        cut = lambda: self.app.fresh()["titles"][0]["cut"]
        ask = lambda body, status=200: self.fetch(f"/api/v1/titles/{ident(self.job)}/leave", status, self.headers, json.dumps(body).encode())
        self.assertFalse(cut()["leave"])
        ask({"leave": 1}, 422)
        ask({"leave": True})
        self.assertTrue(cut()["leave"])
        os.utime(log, (20, 20))  # cut again: that is news
        self.assertFalse(cut()["leave"])
        ask({"leave": True})
        ask({"leave": False})
        self.assertFalse(cut()["leave"])
        write(self.job / "encode_state.json", {})
        ask({"leave": True}, 409)

    def test_a_title_that_is_gone_is_not_half_way(self):
        write(self.root / "state/history.json", {"0" * 24: dict(id="0" * 24, name="Fora", kind="film", cut=dict(chunk=2, chunks=6))})  # as it was kept before
        self.app.saved = json.loads((self.root / "state/history.json").read_text("utf-8"))
        gone = next(t for t in self.fetch("/api/v1/snapshot")["titles"] if t["gone"])
        self.assertIsNone(gone["cut"])

    def test_queue_and_nas(self):
        def send(path, body, status=200):
            return self.fetch("/api/v1/" + path, status, self.headers, json.dumps(body).encode())

        title = "titles/" + ident(self.job)
        write(self.root / "entrada/film.mkv", b"")
        write(self.job / "job.json", dict(source=str(self.root / "entrada/film.mkv"), output=str(self.root / "sortida/film.mkv"), profile="film"))
        send(title + "/queue", dict(requestId="a", action="calibrate", options={}))
        send(title + "/queue", dict(requestId="b", action="calibrate", options={}), 409)
        send(title + "/queue", dict(requestId="b", action="encode", options={}), 409)
        send("queue/pause", dict(paused=True))
        send("queue/pause", {}, 422)
        send("queue/a/move", dict(to=0))
        snap = self.fetch("/api/v1/snapshot")
        self.assertEqual((snap["queue"]["paused"], snap["queue"]["items"][0]["titleId"]), (True, ident(self.job)))
        self.assertEqual((snap["nas"]["state"], snap["titles"][0]["nas"]), ("off", None))
        send("queue/a/remove", {})
        send("queue/a/remove", {}, 404)
        send("queue/clear", {})
        # Stopping by hand pauses the queue before it can start the next one.
        send(title + "/queue", dict(requestId="c", action="calibrate", options={}))
        send("queue/pause", dict(paused=False))
        with patch.object(self.app.runs, "post", return_value=dict(runId="r", tool="moments")):
            send("runs/r/stop", dict(requestId="s"))
        self.assertFalse(self.fetch("/api/v1/snapshot")["queue"]["paused"])  # a light one, beside the queue
        with patch.object(self.app.runs, "post", side_effect=lambda *a: (self.assertTrue(self.app.queue.lock._is_owned()), dict(runId="r", tool="encode"))[1]):
            send("runs/r/stop", dict(requestId="s"))
        self.assertTrue(self.fetch("/api/v1/snapshot")["queue"]["paused"])
        send("queue/c/remove", {})
        send(title + "/send", {}, 409)
        send("nas", dict(share="encodes"), 422)
        self.assertEqual(send("nas", dict(share="Z:/encodes" if os.name == "nt" else "/no-hi-es"))["state"], "checking")
        send(title + "/send", {}, 409)  # nothing to publish yet
        self.assertIsNone(self.fetch("/api/v1/" + title)["proposed"])
        self.assertIsNone(self.fetch("/api/v1/sources")[0]["profile"])
        self.launch.assert_not_called()

    @patch("server.sources.probe")
    def test_create_and_decide(self, probe):
        write(self.root / "entrada/film.mkv", b"")
        src = self.fetch("/api/v1/sources")[0]
        body = dict(sourceId=src["id"], name="La platja", output="platja.mkv")
        job = self.fetch("/api/v1/titles", 200, self.headers, json.dumps(body).encode())
        probe.return_value = dict(tracks=[dict(tid=0, type="video")], width=1920, height=1080,
                                  hdr=False, dovi=False, fps=25)
        url = "/api/v1/titles/"+job["id"]
        body = dict(rev=self.fetch(url)["rev"], profile="film", tracks=[], order=[])
        self.fetch(url+"/decisions", 200, self.headers, json.dumps(body).encode())
        info = self.fetch(url)
        self.assertEqual(info["config"]["profile"], "film")
        # Tracks added by hand survive: the form refuses to overwrite them.
        file = self.root / "jobs/La platja/job.json"
        write(file, dict(info["config"], mkvmerge_extra=["{jobdir}/audio/cat.mka"]))
        body["rev"] = self.fetch(url)["rev"]
        self.fetch(url+"/decisions", 409, self.headers, json.dumps(body).encode())
        write(file, dict(info["config"], mkvmerge_source_args=["--no-video", "--no-chapters"]))
        body["rev"] = self.fetch(url)["rev"]
        self.fetch(url+"/decisions", 409, self.headers, json.dumps(body).encode())
        # Another profile: what was measured before is set aside and no longer counts.
        write(file, info["config"])
        ranking = file.parent / "crops/crops_samples_crf20.txt"
        write(ranking, b"Ranking\n 2.45 bright a.png\n")
        body.update(rev=self.fetch(url)["rev"], profile="anim2d")
        self.fetch(url+"/decisions", 200, self.headers, json.dumps(body).encode())
        self.assertFalse(ranking.exists())
        self.assertEqual(len(list(file.parent.glob("abans_*/crops/*.txt"))), 1)
        self.assertEqual(self.fetch(url)["crops"], [])

    @patch("server.serie.probe")
    def test_prepare_a_series(self, probe):
        probe.return_value = dict(tracks=[dict(tid=0, type="video", codec="AVC", language="ja")], width=1920, height=1080,
                                  hdr=False, dovi=False, fps=25, duration=1400)
        for ep in (1, 2):
            write(self.root / f"entrada/La marea/La marea S01E0{ep}.mkv", b"")
        src = self.fetch("/api/v1/sources")[0]
        found = self.fetch(f"/api/v1/sources/{src['id']}/series")
        self.assertEqual((found["coming"], [e["ep"] for e in found["seasons"][0]["episodes"]]), (False, ["S01E01", "S01E02"]))
        body = dict(sourceId=src["id"], season="S01", name="La marea", output="La marea S01", rename=[], sample="La marea S01E01.mkv")
        with patch.object(self.app.nas, "rows", [dict(name="La marea", series=True, state="settling")]):
            self.fetch("/api/v1/series", 409, self.headers, json.dumps(body).encode())
        url = "/api/v1/titles/" + self.fetch("/api/v1/series", 200, self.headers, json.dumps(body).encode())["id"]
        self.assertEqual(self.fetch(url)["title"]["step"], "decisions")
        kinds = self.fetch(url + "/episodes")["groups"]
        body = dict(profile="film", crop=None, groups=[dict(eps=k["eps"], tracks=[], order=[]) for k in kinds])
        self.fetch(url + "/decisions", 409, self.headers, json.dumps(dict(body, rev="old")).encode())
        self.fetch(url + "/decisions", 200, self.headers, json.dumps(dict(body, rev=self.fetch(url)["rev"])).encode())
        self.assertEqual(self.fetch(url)["title"]["step"], "calibrate")
        self.launch.assert_not_called()
