import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import traceback
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import urlopen
import webbrowser

from .base import Error, decode, ident, read, require, safe

HOME = Path(__file__).resolve().parents[1]
DEFAULT = HOME.parent / "encodes"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
        ".png": "image/png", ".woff2": "font/woff2", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    def send(self, value, status=200, mime=None, etag=None, immutable=False):
        if mime is None:
            mime = "application/json; charset=utf-8"
            value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        unchanged = etag and self.headers.get("If-None-Match") == etag
        self.send_response(304 if unchanged else status)
        self.send_header("Content-Type", mime)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if immutable else "no-cache")
        if status == 200 and self.path.split("?")[0].endswith("/worst"):
            self.send_header("X-Excluded-Seconds", "first=1, last=1")
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(value)))
        self.end_headers()
        if not unchanged:
            self.wfile.write(value)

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
        app = self.server.app or self.server.setup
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
        if api and self.headers.get("Sec-Fetch-Site", "none") not in ("same-origin", "none"):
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
        if route[2:3] == ["audio"] and isinstance(data, bytes):
            return self.send(data, mime="application/octet-stream", immutable=route[4] == "wave" and "v" in parse_qs(url.query))
        etag = None
        if route[2:] == ["snapshot"]:
            from .app import revision
            etag = '"' + revision({k: v for k, v in data.items() if k != "now"}) + '"'
        self.send(data, mime=("image/jpeg" if data[:2] == b"\xff\xd8" else "image/png") if isinstance(data, bytes) else None, etag=etag)

    def do_GET(self):
        try:
            self.dispatch()
            return
        except (BrokenPipeError, ConnectionResetError):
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
            status, message = 500, "Error intern del servidor."
        self.send(dict(error=dict(code=status, message=message)), status)

    do_POST = do_GET


class Server(ThreadingHTTPServer):
    request_queue_size = 64  # the page asks for all its modules at once: with the usual 5, some wait or never arrive


def serve(app, port=0, web=HOME / "web"):
    server = Server(("127.0.0.1", port), Handler)
    server.app, server.web, server.setup = app, web, None
    return server


def running(url):
    """Whether this app already answers there."""
    try:
        with urlopen(url, timeout=2) as answer:
            return b"<title>Firmament" in answer.read(4096)
    except OSError:
        return False


def main():
    data = os.getenv("FIRMAMENT_DATA")  # set by the installed app: settings and state live there, not beside the code
    saved = read(Path(data) / "settings.json", {}).get("root") if data else DEFAULT
    parser = argparse.ArgumentParser(prog="Firmament" if data else None)
    parser.add_argument("--root", type=Path, default=os.getenv("ENCODES_ROOT", saved))
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--read-only", action="store_true")
    args = parser.parse_args()
    show = (lambda url: None) if args.no_browser else webbrowser.open
    if data and args.port and running(url := f"http://127.0.0.1:{args.port}/"):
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

    app = setup = None
    if data:
        from .setup import Setup, missing
        if not args.root or not args.root.is_dir() or missing():
            def done(root):
                app = start(root)
                require(app, "Firmament ja és obert en aquesta carpeta.", 409)
                http.app = app
            setup = Setup(data, args.root, done)
    if not setup:
        app = start(args.root.resolve(strict=True))
        if not app:
            print("Firmament ja és obert.", flush=True)
            return show(f"http://127.0.0.1:{args.port}/")
    with serve(app, args.port) as http:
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
    main()
