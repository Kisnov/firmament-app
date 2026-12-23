from contextlib import contextmanager, suppress
import hashlib
import json
import math
import os
import stat
from pathlib import Path
import tempfile
import threading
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


class Locked(Busy):
    """A file that another program holds for a moment: nothing is wrong with it."""


looked = threading.local()


@contextmanager
def glance():
    """For one reading of the whole workspace: meanwhile safe() looks at each folder and file only once."""
    looked.at = set()
    try:
        yield
    finally:
        del looked.at


def safe(base, path):
    base, path = Path(base), Path(path)
    if not path.is_relative_to(base):
        raise Error(403, "Camí fora de l’espai de treball.")
    seen = getattr(looked, "at", ())
    todo, current = [], path
    while current not in seen:
        todo.append(current)
        if current == base:
            break
        current = current.parent
    for current in reversed(todo):
        part = "" if current == base else current.name
        if part == ".." or os.name == "nt" and part and (":" in part or part.endswith((" ", ".")) or os.path.isreserved(part)):
            raise Error(403, "Nom de fitxer no permès.")
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISLNK(info.st_mode):
            raise Error(403, "No es permeten enllaços ni unions.")
        if seen != ():
            seen.add(current)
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
        except (ValueError, RecursionError, OSError) as exc:
            if delay is None:
                message = f"No s’ha pogut llegir {path.name}."
                raise Locked(message) if isinstance(exc, PermissionError) else Error(409, message)
            time.sleep(delay)


def restore(path, default, what, lost):
    """A state file of ours. A damaged one (a power cut) must not stop everything: it is set aside, never deleted, and said in `lost`."""
    try:
        data = read(path, default)
        if isinstance(data, type(default)):
            return data
    except Locked:
        raise
    except Error:
        pass
    aside = path.with_name(f"{path.name}.malmes-{time.time_ns()}")
    try:
        path.rename(aside)
    except FileNotFoundError:  # somebody else has just done it
        return default
    except OSError:
        raise Locked(f"El fitxer {path.name} està bloquejat.") from None
    lost.append(dict(titleId=None, level="bad", text=f"S’ha malmès {what}, potser per un tall de llum, i no es té en compte. El fitxer s’ha guardat com a {aside.name}."))
    return default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, allow_nan=False, indent=1).encode()
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())  # else a power cut can leave the new name on an empty file
        for delay in (0.02, 0.06, None):
            try:
                os.replace(tmp.name, path)
                return
            except PermissionError:
                if delay is None:
                    raise Locked(f"El fitxer {path.name} està bloquejat.") from None
                time.sleep(delay)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp.name)
        raise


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
