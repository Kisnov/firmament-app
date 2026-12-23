"""The two NAS folders: what is dropped in per-fer comes to entrada, what can be published goes out to fets.

One copy at a time, in one thread of its own, so nothing else waits for a sleeping NAS. Copies are made under a temporary
name and resumed after a cut. On the NAS nothing is ever written over, moved or deleted.
"""
import errno
import hashlib
import mmap
import os
from pathlib import Path, PurePath
import shutil
import threading
import time
import uuid

from . import check, pictures, release
from .base import Error, ident, read, restore, safe, write
from .runs import require
from .sources import PROFILES
from .system import fresh, move_new, writing

IN, OUT = "per-fer", "fets"
SETTLE = 180       # a file is whole when nothing has changed for this long
PART = ".firmament.part"  # a temporary name nobody else uses, so it can always be written again
TRIES = 5          # an error nobody can name (a network, a virus scanner) gets this many ticks
BLOCK = 8 << 20
BACK = 64 << 20    # what a cut copy writes again: its last blocks may be missing
QUIET = 120        # seconds between looks when there is nothing in per-fer: it lets the disks of the NAS sleep a little more
ROOM = 20 * 10**9  # left free on the local disk, besides the room the encode needs
VIDEO = (".mkv", ".mp4", ".m2ts", ".ts", ".iso", ".avi", ".m4v")


class Paused(Exception):
    """Leave it here: it goes on at a later tick."""


def sha(path, tell):
    total, block = hashlib.sha256(), mmap.mmap(-1, BLOCK)  # page aligned, as NO_BUFFERING asks
    with fresh(path) as file, block:
        done, count = 0, BLOCK
        while count == BLOCK:  # past a short read the position is no longer aligned
            count = file.readinto(block)
            total.update(block[:count])
            done += count
            tell(done)
    require(done == path.stat().st_size, f"No s’ha pogut llegir sencer {path.name}.")
    return total.hexdigest()


def temporary(target, mine=""):
    """The temporary name beside it. mine: another computer may be sending the same title to the same NAS."""
    end = (mine and "." + mine) + PART
    name = target.name + end
    if len(name.encode()) > 255:
        name = hashlib.sha256(target.name.encode()).hexdigest() + end
    return target.with_name(name)


def copy(source, part, resume, tell):
    """Returns the hash of the source, or None when it went on from what was there."""
    start = max(0, part.stat().st_size - BACK) if resume and part.exists() else 0
    with source.open("rb") as a, part.open("r+b" if start else "wb") as b:
        a.seek(start)
        b.seek(start)
        b.truncate()
        total, saved = None if start else hashlib.sha256(), start
        while data := a.read(BLOCK):
            b.write(data)
            start += len(data)
            if total:
                total.update(data)
            if start - saved >= BACK:  # what is before BACK is trusted after a power cut
                b.flush()
                os.fsync(b.fileno())
                saved = start
            tell(start)
        b.flush()
        os.fsync(b.fileno())
    return total and total.hexdigest()


def stamp(path):
    info = path.stat()
    return [info.st_size, int(info.st_mtime)]


def full(exc):
    return exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112)


def explain(exc):
    if full(exc):
        return "No queda espai al disc."
    if isinstance(exc, FileExistsError):
        return "Ja hi ha un altre fitxer amb aquest nom."
    if isinstance(exc, PermissionError):
        return "No hi ha permís per llegir o escriure aquest fitxer."
    return "La còpia ha fallat."


def hidden(name):
    return name.startswith((".", "@", "#", "$"))


class Nas:
    every = 30

    def __init__(self, root, state, titles=None):
        self.root, self.titles = root, titles
        self.file, self.lost = safe(state, state / "nas.json"), []
        saved = restore(self.file, {}, "la configuració del NAS", self.lost)
        self.data = dict(dict(share=None, paused=False, taken={}, sent={}, me=uuid.uuid4().hex[:8]), **saved)
        if saved and "me" not in saved and any(isinstance(x, dict) and x.get("state") == "copying" for x in self.data["sent"].values()):
            self.data["me"] = ""  # a copy half way keeps the name it had
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.seen, self.trouble, self.tries = {}, {}, {}
        self.state, self.rows, self.copying = "off" if not self.data["share"] else "checking", [], None
        self.held, self.seen_at = None, None  # the copy the NAS left half way, and when the NAS last answered

    # ---- what the person sees and decides ----
    def view(self, used=frozenset()):
        """used: sources that already have a title, as normalised paths."""
        d, arrived = self.data, {}
        for rel, t in d["taken"].items():
            if t.get("done"):
                path = self.root / "entrada" / t["to"]
                if not {os.path.normcase(path), os.path.normcase(path.parent)} & used and path.is_file():
                    top = PurePath(t["to"]).parts[0]
                    row = arrived.setdefault(top, dict(name=top, profile=t["profile"], count=0, size=0, sourceId=ident(path), at=0))
                    row.update(count=row["count"] + 1, size=row["size"] + t["size"], at=max(row["at"], t["at"]))
        return dict(state=self.state, share=d["share"], paused=d["paused"], rows=self.rows, copy=self.copying, held=self.held, seen=self.seen_at,
                    arrived=sorted(arrived.values(), key=lambda r: -r["at"]))

    def of(self, name):
        return self.data["sent"].get(name)

    def about(self, title):
        """What a title says about its copy. One that will leave by itself, which happens once, is already on its way."""
        sent = self.of(title["name"])
        if sent and sent["state"] == "done" and sent.get("share") != self.data["share"]:
            return None  # it went to another folder
        return sent or (dict(state="waiting", reason=None, at=None) if self.data["share"] and self.goes(title) else None)

    def goes(self, title):
        return title["kind"] in ("film", "series") and self.may(title, False) and self.came(title["name"])

    def origin(self, source):
        """The profile folder a local source came from, or None."""
        path = os.path.normcase(source or "")
        return next((t["profile"] for t in self.data["taken"].values()
                     if t.get("done") and os.path.normcase(self.root / "entrada" / t["to"]) == path), None)

    def coming(self, folder):
        """Whether episodes of this folder of entrada are still on their way."""
        top = PurePath(folder).parts[0]
        copy = self.copying
        return any(r["series"] and r["name"] == top and r["state"] != "problem" for r in self.rows) or bool(copy and copy["what"] == "in" and copy["name"] == top)

    def save(self, **fields):
        with self.lock:
            data = dict(self.data, **fields)
            write(self.file, data)
            self.data = data

    def note(self, kind, key, value):
        with self.lock:
            self.save(**{kind: {**self.data[kind], key: value}})

    def settings(self, body):
        require(body and body.keys() <= {"share", "paused"})
        if "paused" in body:
            require(type(body["paused"]) is bool)
        if "share" in body:
            share = body["share"]
            require(share is None or isinstance(share, str) and len(share) < 260)
            share = (share or "").strip().strip('"').rstrip("\\/") or None
            if share:
                path = Path(share)
                require(path.is_absolute() and ".." not in path.parts and not share.startswith(("\\\\?\\", "\\\\.\\", "//?/", "//./")),
                        "Escriu el camí sencer, com " + ("\\\\NAS\\data\\encodes." if os.name == "nt" else "/mnt/nas/encodes."))
                real, root = path, self.root.resolve()
                try:
                    real = path.resolve(strict=True)
                    if path.is_symlink() or path.is_junction():  # inside, links are not followed
                        share = str(real)
                except OSError:
                    pass  # it is away: it will be said
                require(not any(a.is_relative_to(b) for p in (path, real) for r in (self.root, root) for a, b in ((p, r), (r, p))),
                        "La carpeta del NAS no pot ser dins de l’espai de treball, ni contenir-lo.")
            if share != self.data["share"]:
                self.state, self.rows, self.held, self.seen_at = "checking" if share else "off", [], None, None
                self.seen.clear()
            body = dict(body, share=share)
        with self.lock:
            self.trouble.clear()  # saving again is also "try again"
            self.save(**body)
        self.wake.set()
        return self.view()

    def send(self, title, body):
        require(body.keys() <= {"accept"} and type(body.get("accept", False)) is bool)
        accept = body.get("accept", False)
        with self.lock:
            require(self.data["share"], "Primer digues quina és la carpeta del NAS.", 409)
            require((self.of(title["name"]) or {}).get("state") not in ("waiting", "copying"), "Aquest títol ja està sortint cap al NAS.", 409)
            require(self.may(title, accept), "Només surt cap al NAS el que és publicable.", 409)
            self.note("sent", title["name"], dict(state="waiting", accept=accept, at=time.time(), reason=None))
        self.wake.set()
        return {"state": "waiting"}

    @staticmethod
    def may(title, accept):
        state = (title.get("verdict") or {}).get("state")
        return not title.get("gone") and (state == "publish" or accept and state == "review")

    # ---- the thread ----
    def tick(self):
        self.on = self.data["share"]  # the folder this whole tick works on
        if not self.on:
            self.state, self.rows = "off", []
            return
        share = Path(self.on)
        if not all((share / name).is_dir() for name in (IN, OUT)):
            self.state, self.rows = "folders" if share.is_dir() else "away", []
            return
        try:
            items = self.scan(share)
            self.state, self.held, self.seen_at = "ok", None, time.time()
            if self.data["paused"]:
                return
            if name := self.leaving():
                self.give(share, name)
            elif item := next((i for i in items if i["state"] == "next"), None):
                self.take(share, item)
            elif name := self.unshown():
                shown = self.show(share, name)
                with self.lock:
                    if self.of(name)["state"] == "done":  # if it was sent again meanwhile, they go with it
                        self.note("sent", name, dict(self.of(name), pictures=shown))
            else:
                self.every = 30 if self.rows else QUIET
                return
            self.every = 30
            self.wake.set()  # there may be another one
        except Paused:
            pass
        except OSError:
            self.state, self.held = "away", self.copying  # it went in the middle: go on from here when it is back
        finally:
            self.copying = None

    def still(self):
        """A pause or a new folder takes effect here."""
        if self.data["paused"] or self.data["share"] != self.on:
            raise Paused

    def hopeless(self, key, exc, share):
        """Why this copy will not work, or no answer: the NAS is away, or it deserves another try."""
        if not full(exc) and not isinstance(exc, FileExistsError):
            if not share.is_dir():
                raise exc
            self.tries[key] = self.tries.get(key, 0) + 1
            if self.tries[key] < TRIES:
                raise Paused
        self.tries.pop(key, None)
        return explain(exc)

    def tell(self, what, name, total, before=0, phase="copy"):
        """Progress of one copy."""
        marks = [(time.monotonic(), None)]

        def step(done):
            self.still()
            now, done = time.monotonic(), before + done
            if marks[-1][1] is None:
                marks[:] = [(now, done)]
            if now - marks[-1][0] >= 1:
                marks.append((now, done))
                del marks[:-15]
            (t0, d0), (t1, d1) = marks[0], marks[-1]
            self.copying = dict(what=what, name=name, phase=phase, done=done, total=total, rate=(d1 - d0) / (t1 - t0) if t1 > t0 else None)
        return step

    # ---- in ----
    def scan(self, share):
        """What is in per-fer and has not been taken yet."""
        rows, now, here, free = [], time.monotonic(), {}, shutil.disk_usage(self.root).free
        for folder in sorted((share / IN).iterdir()):
            if folder.name not in PROFILES or not folder.is_dir():
                continue
            for entry in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
                if hidden(entry.name):
                    continue
                try:
                    row = self.look(share, folder, entry, here, now, free)
                except (OSError, Error) as exc:  # one that cannot be read does not stop the others
                    if isinstance(exc, OSError) and not folder.is_dir():
                        raise
                    row = dict(name=entry.name, profile=folder.name, series=False, count=0, size=0, state="problem", files=[],
                               reason=str(exc) if isinstance(exc, Error) else "No es pot llegir. Mira el nom i els permisos d’aquest fitxer al NAS.")
                if row:
                    rows.append(row)
        self.seen = here
        self.rows = [{k: v for k, v in r.items() if k != "files"} for r in rows]
        return rows

    def look(self, share, folder, entry, here, now, free):
        """The row of one film or series of per-fer, or None if nothing of it is new."""
        files = [p for p in sorted(entry.rglob("*")) if not any(map(hidden, p.relative_to(entry).parts)) and p.is_file()
                 ] if entry.is_dir() else [entry]
        videos = [p for p in files if p.suffix.lower() in VIDEO]
        row = dict(name=entry.name, profile=folder.name, series=entry.is_dir(), count=0, size=0, state="next", reason=None, files=[])
        for path in videos:
            if path.suffix.lower() != ".mkv":
                row.update(state="problem", reason="Només es poden encodar fitxers MKV.", count=len(videos))
                break
            rel, mark = path.relative_to(share).as_posix(), stamp(path)
            known = self.data["taken"].get(rel, {})
            if known.get("done") and [known["size"], known["mtime"]] == mark:
                continue
            before, since = self.seen.get(rel, (None, now))
            here[rel] = mark, since if before == mark else now
            row["files"].append((rel, mark))
            row.update(count=row["count"] + 1, size=row["size"] + mark[0])
            if now - here[rel][1] < SETTLE:
                row["state"] = "settling"
        if not row["count"]:
            return None
        key = f"{folder.name}/{entry.name}"
        if row["state"] != "problem" and key in self.trouble:
            row.update(state="problem", reason=self.trouble[key])
        elif row["state"] == "next":
            parts = [self.local(rel, folder.name)[1] for rel, _ in row["files"]]
            need = 2 * row["size"] + ROOM - sum(p.stat().st_size for p in parts if p.exists())  # the copy, and as much again for the encode
            if free < need:
                row.update(state="room", reason=f"Falta espai al disc: calen {need / 1e9:.0f} GB lliures i n’hi ha {free / 1e9:.0f}.")
        return row

    def local(self, rel, profile):
        target = safe(self.root, self.root / "entrada" / PurePath(rel).relative_to(f"{IN}/{profile}"))
        return target, temporary(target)

    def take(self, share, item):
        done, profile, key = 0, item["profile"], f"{item['profile']}/{item['name']}"
        try:
            for rel, mark in item["files"]:
                source = safe(share, share / rel)
                target, part = self.local(rel, profile)
                old = self.data["taken"].get(rel, {})
                record = dict(share=self.on, size=mark[0], mtime=mark[1], profile=profile,
                              to=target.relative_to(self.root / "entrada").as_posix(), at=time.time(), done=False)
                same = all(old.get(k) == record[k] for k in ("share", "size", "mtime", "to"))
                if not (same and old.get("whole") and target.exists() and not part.exists()):  # else the server died just before the last note
                    require(not target.exists(), "A entrada ja hi ha un fitxer amb aquest nom.")
                    if writing(source):
                        self.seen.pop(rel, None)  # settle again, from now
                        return
                    target.parent.mkdir(parents=True, exist_ok=True)
                    self.note("taken", rel, record)
                    for resume in (True, False) if same else (False,):  # as in give()
                        exact = source.stat().st_mtime_ns
                        whole = copy(source, part, resume, self.tell("in", item["name"], item["size"], done))
                        if stamp(source) != mark or source.stat().st_mtime_ns != exact:
                            return  # somebody is still writing it: settle again
                        whole = whole or sha(source, self.tell("in", item["name"], item["size"], done, "check"))
                        if equal := sha(part, self.tell("in", item["name"], item["size"], done, "check")) == whole:
                            break
                    require(equal, "La còpia no és igual que l’original.")
                    os.utime(part, (mark[1], mark[1]))  # its own date: a file of right now would look half copied
                    self.note("taken", rel, dict(record, whole=True))
                    move_new(part, target)
                self.note("taken", rel, dict(record, done=True))
                done += mark[0]
            self.tries.pop(key, None)
        except Error as exc:
            self.trouble[key] = str(exc)
        except OSError as exc:
            self.trouble[key] = self.hopeless(key, exc, share)

    # ---- out ----
    def leaving(self):
        """The next title to send: asked for by hand, or taken from the NAS and fit to publish."""
        for title in self.titles():
            sent = self.of(title["name"])
            if sent["state"] in ("waiting", "copying") if sent else self.goes(title):
                return title["name"]
        return None

    def unshown(self):
        """The next title that is there without its comparison pictures, made after it left."""
        for title in self.titles():
            sent = self.of(title["name"]) or {}
            if sent.get("state") == "done" and sent.get("share") == self.on and "pictures" not in sent and self.shots(title["name"]):
                return title["name"]
        return None

    def shots(self, name):
        """The folder with the comparison pictures of a title, if it has one."""
        try:
            folder = pictures.folder(self.root, safe(self.root, self.root / "jobs" / name))
            return folder if safe(folder, folder / pictures.LIST).is_file() else None
        except (Error, OSError, KeyError, TypeError):
            return None

    def show(self, share, name):
        """Copies them beside what is in fets. The list goes last: with it there, they are all there. Returns "done", or why not: it stops nothing else."""
        folder = self.shots(name)
        series = (self.root / "jobs" / name / "series.json").is_file()
        try:
            files = [folder / n for p in read(folder / pictures.LIST)["pairs"] for n in (p["source"], p["encode"])] + [folder / pictures.LIST]
            total, done = sum(f.stat().st_size for f in files), 0
            for file in files:
                dest, size = safe(share, share / OUT / ("tv" if series else "movies") / folder.name / file.name), file.stat().st_size
                if dest.exists():
                    require(dest.read_bytes() == file.read_bytes(), f"Al NAS ja hi ha una altra carpeta {folder.name}. Mou-la o canvia-li el nom des del NAS.")
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    part, tell = safe(share, temporary(dest, self.data["me"])), self.tell("out", folder.name, total, done)
                    require(copy(file, part, False, tell) == sha(part, tell), "La còpia de les imatges no és igual que l’original.")
                    move_new(part, dest)
                done += size
            return "done"
        except (Error, FileExistsError, LookupError, TypeError) as exc:
            return str(exc) if isinstance(exc, Error) else "La còpia de les imatges ha fallat."
        except OSError as exc:
            if not share.is_dir():
                raise  # the NAS went away: later
            return explain(exc)

    def came(self, name):
        job = self.root / "jobs" / name
        try:
            config = read(job / "job.json", {})  # a series, set up by hand, is sent by hand; so is a patch or a trim, whose whole version may be there
            return not (config.get("patch") or config.get("trim")) and self.origin(config.get("source")) is not None
        except Error:
            return False

    def parcel(self, name):
        """[(config, finished file, place under fets)] of a title."""
        job = safe(self.root, self.root / "jobs" / name)
        series = read(safe(job, job / "series.json"), None)
        if not series:
            cfg = read(safe(job, job / "job.json"), {})
            output = safe(self.root / "sortida", Path(cfg["output"]))
            return [(cfg, output, PurePath("movies", output.name))]
        folder = safe(self.root / "sortida", Path(series["output_dir"]))
        out = []
        for episode in sorted((job / "episodes").iterdir()):
            cfg = read(safe(job, episode / "job.json"), {})
            output = safe(folder, Path(cfg["output"]))
            out.append((cfg, output, PurePath("tv", folder.name, output.name)))
        require(len({place for _, _, place in out}) == len(out) >= (series.get("expected") or 1), "Falten episodis.")
        return out

    def give(self, share, name):
        with self.lock:  # from here on it is being sent: nobody can ask for it again
            sent = dict(self.of(name) or dict(accept=False), state="copying", reason=None, share=self.on)
            self.note("sent", name, sent)

        def mark(state, reason=None):
            self.tries.pop(name, None)
            self.note("sent", name, dict(sent, state=state, at=time.time(), reason=reason))

        def allowed():
            title = next((t for t in self.titles() if t["name"] == name), {})
            require(self.may(title, sent["accept"]), "Ha deixat de ser publicable.")

        try:
            allowed()
            parcel = self.parcel(name)
            if not sent["accept"]:
                found = [f"{output.stem}: {p}" if len(parcel) > 1 else p for cfg, output, _ in parcel for p in check.problems(cfg, output)]
                sent["warned"] = bool(found)  # only this can be sent all the same: a person has read it
                require(not found, " ".join(found[:3]) + (f" I {len(found) - 3} {'avís' if len(found) == 4 else 'avisos'} més." if len(found) > 3 else ""))
            files = []
            for _, output, place in parcel:
                dest = safe(share, share / OUT / place)
                files.append((output, output.stat().st_size, dest, safe(share, temporary(dest, self.data["me"])), dest.exists()))
            told, _, text = release.written(self.root / "jobs" / name)  # the release description goes beside the film, and before it
            note = files[0][2].with_suffix(".descripcion.txt") if len(parcel) == 1 and told == "final" else None
            require(not (note and note.exists()) or note.read_bytes() == text.read_bytes(),
                    f"Al NAS ja hi ha una altra descripció, {note and note.name}. Mou-la o canvia-li el nom des del NAS.")
            total, done, ready = sum(size for _, size, *_ in files), 0, []
            require(shutil.disk_usage(share).free > sum(size - (part.stat().st_size if part.exists() else 0) for _, size, _, part, there in files if not there),
                    "No hi ha prou espai al NAS.")
            for output, size, dest, part, there in files:
                require(not there or dest.stat().st_size == size, f"Al NAS ja hi ha un altre fitxer que es diu {dest.name}. Mou-lo o canvia-li el nom des del NAS.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                original = None
                for resume in (True, False):  # if going on from what was there does not give the same file, once more from the start
                    if not there:
                        copy(output, part, resume, self.tell("out", name, total, done))
                    original = original or sha(output, self.tell("out", name, 2 * total, 2 * done, "check"))
                    if same := sha(dest if there else part, self.tell("out", name, 2 * total, 2 * done + size, "check")) == original:
                        break
                    if there:
                        break
                require(same, f"La còpia al NAS no és igual que l’original: {dest.name}.")
                done += size
                if not there:
                    ready.append((part, dest))
            if note and not note.exists():
                part = safe(share, temporary(note, self.data["me"]))
                part.write_bytes(text.read_bytes())
                ready.insert(0, (part, note))
            if self.shots(name):
                sent["pictures"] = self.show(share, name)
            allowed()
            with self.lock:
                self.still()
                for part, dest in ready:  # all at the end: a series is there when it is whole
                    move_new(part, dest)
                mark("done")
        except (Error, KeyError, TypeError) as exc:
            mark("failed", str(exc) if isinstance(exc, Error) else "La configuració del títol no és completa.")
        except OSError as exc:
            mark("failed", self.hopeless(name, exc, share / OUT))
