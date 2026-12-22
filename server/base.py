import hashlib
import json
import math
import os
import stat
from pathlib import Path
import tempfile
import time


class Error(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def require(ok, message="Paràmetres no vàlids.", status=422):
    if not ok:
        raise Error(status, message)


class Busy(Error):
    """Not now: the same request may work in a while."""
    def __init__(self, message):
        super().__init__(409, message)


def safe(base, path):
    base, path = Path(base), Path(path)
    if not path.is_relative_to(base):
        raise Error(403, "Camí fora de l’espai de treball.")
    current = base
    for part in ("", *path.relative_to(base).parts):
        if part == ".." or os.name == "nt" and part and (":" in part or part.endswith((" ", ".")) or os.path.isreserved(part)):
            raise Error(403, "Nom de fitxer no permès.")
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISLNK(info.st_mode):
            raise Error(403, "No es permeten enllaços ni unions.")
    return path


def toolbox(root):
    """The encode scripts: the workspace's own if it has them, else the ones that come with the app."""
    own = safe(root, Path(root) / "tools")
    return own if (own / "common.py").is_file() else Path(__file__).resolve().parents[1] / "tools"


def ident(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()[:24]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finite(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError
    return result


def decode(data):
    return json.loads(data, parse_float=finite, parse_constant=finite)


def read(path, default=None):
    for delay in (0.02, 0.06, None):
        try:
            return decode(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return default
        except (ValueError, RecursionError, OSError):
            if delay is None:
                raise Error(409, f"No s’ha pogut llegir {path.name}.")
            time.sleep(delay)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, allow_nan=False, indent=1).encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    for delay in (0.02, 0.06, None):
        try:
            os.replace(tmp.name, path)
            return
        except PermissionError:
            if delay is None:
                raise Error(409, f"El fitxer {path.name} està bloquejat.")
            time.sleep(delay)


def hdr4k(job):
    config = read(safe(job, job / "job.json"), {})
    if "hdr4k" in config:
        return config["hdr4k"]
    hdr = config.get("dovi") or config.get("hdr")
    if hdr is False:
        return False
    if config.get("width") or config.get("height"):
        if (config.get("width") or 0) < 3840 and (config.get("height") or 0) < 2160:
            return False
        return bool(hdr) if hdr is not None else None
