import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import traceback
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import urlopen
import webbrowser

from .base import Error, decode, ident, require, restore, safe

HOME = Path(__file__).resolve().parents[1]
DEFAULT = HOME.parent / "encodes"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
        ".png": "image/png", ".woff2": "font/woff2", ".ico": "image/x-icon"}


VERSION = HOME.parent.name if os.getenv("FIRMAMENT_DATA") else "code"  # the installed app is unpacked in a folder named by its digest


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "Firmament/" + VERSION, ""

    def send(self, value, status=200, mime=None, etag=None, immutable=False):
        if mime is None:
            mime = "application/json; charset=utf-8"
            value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode(errors="replace")  # a file name that is not text (Linux)
        unchanged = etag and self.headers.get("If-None-Match") == etag
        self.send_response(304 if unchanged else status)
        self.send_header("Content-Type", mime)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")  # inside another page, a click could be stolen
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if immutable else "no-cache")
        if status == 200 and self.path.split("?")[0].endswith("/worst"):
            self.send_header("X-Excluded-Seconds", "first=1, last=1")
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(value)))
        self.end_headers()
        if not unchanged:
            self.wfile.write(value)

    def pour(self, process):
        """What a program writes, as it comes. The page reads only what it needs soon, so the program waits; when the page leaves, it ends."""
        with process:
            try:
                first = process.stdout.read1(65536)
                if not first:
                    raise Error(422, "No s’ha pogut llegir el vídeo.")
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(first)
                shutil.copyfileobj(process.stdout, self.wfile)
            finally:
                process.kill()

    def body(self):
        if (self.headers.get_all("Content-Type", []) != [self.headers.get("Content-Type")]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding") is not None
                or len(self.headers.get_all("Content-Length", [])) != 1):
            raise Error(400, "Cal enviar un objecte JSON.")
        length = self.headers["Content-Length"]
        if not re.fullmatch(r"\d{1,7}", length) or int(length) > 262144:
            raise Error(400, "Mida de petició incorrecta.")
        try:
            body = decode(self.rfile.read(int(length)).decode())
            if not isinstance(body, dict):
                raise ValueError
            json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
            return body
        except (ValueError, RecursionError):
            raise Error(400, "El JSON no és vàlid.")

    def dispatch(self):
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get_all("Host") != [host]:
            raise Error(403, "Amfitrió no permès.")
        url = urlsplit(self.path)
        path = unquote(url.path)
        route = path[1:].split("/")
        if url.netloc or url.scheme or not path.startswith("/") or "\\" in path or "\0" in path or any(
                p in (".", "..") or ":" in p for p in route):
            raise Error(403, "Camí no permès.")
        api = route[:2] == ["api", "v1"]
        app = self.server.setup if self.server.setup and (not self.server.app or route[2:3] == ["setup"]) else self.server.app
        if api and (self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none")
                    or "Upgrade" in self.headers or self.headers.get("Origin", "http://" + host) != "http://" + host):  # a WebSocket says no Sec-Fetch-Site
            raise Error(403, "Origen no vàlid.")  # another site must not start a probe or a decode
        if self.command == "POST":
            if (self.headers.get_all("Origin") != ["http://" + host]
                    or self.headers.get_all("X-Lab") != ["1"]):
                raise Error(403, "Origen o capçalera no vàlids.")
            if not api:
                raise Error(404, "Acció desconeguda.")
            return self.send(app.post(route[2:], self.body()))
        if not api:
            page = "index.html" if self.server.app else "setup.html"
            file = safe(self.server.web, self.server.web / (page if path == "/" else path[1:]))
            if file.suffix not in MIME or not file.is_file():
                raise Error(404, "Fitxer no trobat.")
            return self.send(file.read_bytes(), mime=MIME[file.suffix])
        if self.server.app and re.fullmatch(r"/api/v1/sky/[0-9a-f]{64}\.bin", path):
            file = safe(app.state, app.state / route[-1])
            return self.send(file.read_bytes(), mime="application/octet-stream",
                             etag=f'"{file.stem}"', immutable=True)
        data = app.get(route[2:], parse_qs(url.query, keep_blank_values=True))
        if isinstance(data, subprocess.Popen):
            return self.pour(data)
        if route[2:3] == ["audio"] and isinstance(data, bytes):
            return self.send(data, mime="application/octet-stream", immutable=route[4] == "wave" and "v" in parse_qs(url.query))
        if route[4:] == ["sound"]:
            return self.send(data, mime="audio/wav")
        etag = None
        if route[2:] == ["snapshot"]:
            from .app import revision
            etag = '"' + revision({k: v // 10**8 if k == "free" else v for k, v in {**data, **data["disk"]}.items() if k not in ("now", "disk")}) + '"'
        self.send(data, mime=("image/jpeg" if data[:2] == b"\xff\xd8" else "image/png") if isinstance(data, bytes) else None, etag=etag,
                  immutable=route[4:5] in (["poster"], ["look"]) and "v" in parse_qs(url.query))

    def do_GET(self):
        try:
            self.dispatch()
            return
        except ConnectionError:
            return
        except Error as exc:
            status, message = exc.status, str(exc)
        except FileNotFoundError:
            status, message = 404, "Fitxer no trobat."
        except PermissionError:
            status, message = 409, "No es pot accedir al fitxer."
        except (TypeError, KeyError, ValueError, IndexError):
            status, message = 422, "Revisa les dades de la petició."
        except Exception:
            traceback.print_exc()
            status, message = 500, "Firmament ha fallat en aquest pas. Torna-ho a provar; el detall és a la finestra del programa."
        self.send(dict(error=dict(code=status, message=message)), status)

    do_POST = do_GET


class Server(ThreadingHTTPServer):
    request_queue_size = 64  # the page asks for all its modules at once: with the usual 5, some wait or never arrive
    allow_reuse_address = os.name != "nt"  # there it would share the port with whoever already has it


def serve(app, port=0, web=HOME / "web"):
    server = Server(("127.0.0.1", port), Handler)
    server.app, server.web, server.setup = app, web, None
    return server


def running(url):
    """The version of this app that already answers there, or None."""
    try:
        with urlopen(url, timeout=2) as answer:
            return answer.headers.get("Server", "").removeprefix("Firmament/").strip() if b"<title>Firmament" in answer.read(4096) else None
    except OSError:
        return None


def main():
    data = os.getenv("FIRMAMENT_DATA")  # set by the installed app: settings and state live there, not beside the code
    lost = []
    saved = restore(Path(data) / "settings.json", {}, "la configuració", lost).get("root") if data else DEFAULT
    for alert in lost:
        print(alert["text"], flush=True)
    parser = argparse.ArgumentParser(prog="Firmament" if data else None)
    parser.add_argument("--root", type=Path, default=os.getenv("ENCODES_ROOT", saved))
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--read-only", action="store_true")
    args = parser.parse_args()
    show = (lambda url: None) if args.no_browser else webbrowser.open
    other = running(url := f"http://127.0.0.1:{args.port}/") if data and args.port else None
    if other is not None and other != VERSION:
        sys.exit("Hi ha obert un Firmament d’una altra versió. Tanca’n la finestra i torna a obrir aquest: els encodes en marxa continuen.")
    if other:
        print("Firmament ja és obert.", flush=True)
        return show(url)

    def start(root):
        """The app over that folder, or None if another one already keeps it."""
        from .app import App  # not before the setup: it looks for the programs when it is imported
        base = Path(data).resolve() if data else HOME
        state = base / "state"
        if data or root != DEFAULT:
            state /= ident(root)
        app = App(root, safe(base, state), readonly=args.read_only)
        return app if args.read_only or app.start() else None

    try:
        http = serve(None, args.port)
    except OSError:
        if running(url := f"http://127.0.0.1:{args.port}/") is not None:
            print("Firmament ja és obert.", flush=True)
            return show(url)
        raise Error(409, f"El port {args.port} no es pot fer servir: potser el té un altre programa. Tanca’l, o obre Firmament amb --port {args.port + 1}.") from None
    with http:
        setup = None
        if data:
            from .setup import Setup, missing

            def done(root):
                app = start(root)
                require(app, "Firmament ja és obert en aquesta carpeta.", 409)
                http.app = app
            setup = Setup(data, args.root, done)
            setup.open = bool(args.root and args.root.is_dir() and not missing())
        if not setup or setup.open:
            require(args.root.is_dir(), f"No s’ha trobat la carpeta de treball: {args.root}", 404)
            http.app = start(args.root.resolve())
            require(http.app, "Firmament ja és obert en aquesta carpeta, en un altre port. Fes servir aquella finestra, o tanca-la.", 409)
        http.setup = setup
        url = f"http://127.0.0.1:{http.server_port}/"
        print(url, flush=True)
        if data:
            print("Tanca aquesta finestra per tancar Firmament. Els encodes en marxa continuen.", flush=True)
        show(url)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if http.app:
                http.app.sky.pool.shutdown(cancel_futures=True)


if __name__ == "__main__":
    try:
        main()
    except Error as error:
        sys.exit(str(error))
