import codecs
import errno
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import threading
import time
import traceback

from . import clean, look, pictures, play, release, scenes, serie, sound, sources, subs, weight
from .base import Error, digest, ident, read, require, restore, safe, write
from .describe import Describe
from .nas import Nas
from .pictures import Pictures
from .queue import Queue
from .reader import Reader, length, work
from .runs import Runs
from .sky import Sky
from .system import lock, show


def revision(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:24]


def number(query, key, default):
    if key not in query:
        return default
    value = query[key][0]
    if not value.isascii() or not value.isdecimal() or len(value) > 18:
        raise Error(400, "Valor numèric incorrecte.")
    return int(value)


def log_chunk(path, offset):
    with path.open("rb") as f:
        size = f.seek(0, 2)
        reset = offset is not None and offset > size
        start = max(0, size - 65536) if offset is None or reset else offset
        f.seek(start)
        data = f.read(min(65536, size-start))
        text, used = codecs.utf_8_decode(data, "replace", start + len(data) == size)  # a letter cut in half waits for the next chunk
        return dict(text=text.removeprefix("\ufeff"), next=start + used, size=size, reset=reset)


class App:
    def __init__(self, root, state, launcher=None, readonly=False):
        self.root, self.state, self.readonly = root, state, readonly
        state.mkdir(parents=True, exist_ok=True)
        self.runs = Runs(root, state, launcher)
        self.sky = Sky(state)
        self.reader = Reader(root, self.runs, self.sky)
        self.queue = Queue(root, state, self.runs)
        self.nas = Nas(root, state, lambda: self.fresh()["titles"])
        self.lock = threading.RLock()
        self.writes = threading.Lock()
        self.describe = Describe(root, state, lambda: self.fresh()["titles"], self.writes)
        self.pictures = Pictures(root, state, lambda: self.fresh()["titles"], self.writes, self.reader.crop_items)
        self.until = 0
        self.history = safe(state, state / "history.json")
        self.saved = restore(self.history, {}, "l’historial de títols", self.runs.lost)
        self.left = safe(state, state / "left.json")  # the encodes cut half way that the person leaves as they are
        self.leaves = restore(self.left, {}, "els avisos deixats", self.runs.lost)

    def start(self):
        """What goes on by itself. False if another server already keeps this workspace: two would write over each other's queue."""
        jobs = safe(self.root, self.root / "jobs")
        # In the workspace too: the installed app and the one run from the code keep their state in different folders.
        self.keepers = []
        for folder in (self.state, jobs):
            try:
                folder.mkdir(parents=True, exist_ok=True)
                self.keepers.append(file := (folder / "keeper.lock").open("a+b"))
            except OSError as exc:
                self.release()
                raise Error(409, f"No es pot escriure a {folder}: {exc.strerror}.") from None
            file.seek(0)
            try:
                lock(file)
            except OSError as exc:
                if exc.errno in (errno.ENOLCK, errno.EOPNOTSUPP):  # a share without locks: nobody can tell
                    print(f"No locks in {folder}: keep only one Firmament open there", flush=True)
                    continue
                self.release()
                return False

        def keep(part):
            while True:
                try:
                    part.tick()
                except Exception:
                    traceback.print_exc()
                part.wake.wait(part.every)
                part.wake.clear()

        for part in (self.queue, self.nas, self.describe, self.pictures):
            threading.Thread(target=keep, args=(part,), daemon=True).start()
        return True

    def release(self):
        for file in self.keepers:
            file.close()

    def fresh(self):
        with self.lock:
            self.until = 0
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            if time.monotonic() < self.until:
                return self.cached
            self.sky.begin()
            result = self.reader.snapshot()
            live = {t["id"]: t for t in result["titles"]}
            self.jobs = {}
            configs, used = {}, set()
            for key, title in live.items():
                try:
                    job = safe(self.root, self.root / "jobs" / title["name"])
                    if not job.is_dir() or ident(job) != key:
                        continue
                    path = safe(job, job / ("series.json" if title["kind"] == "series" else "job.json"))
                    if path.is_file():
                        configs[key] = digest(path)
                        config = read(path, {})
                        used.update(os.path.normcase(config[k]) for k in ("source", "source_dir") if isinstance(config.get(k), str))
                    self.jobs[key] = job
                except (Error, OSError, AttributeError):
                    continue
            saved = {**self.saved, **{k: t for k, t in live.items() if t["kind"] != "other"}}
            if saved != self.saved:
                try:
                    write(self.history, saved)
                    self.saved = saved
                except (Error, OSError):  # a full disk: it is now when the page has to work
                    result["alerts"].append(dict(titleId=None, level="warn", text="No s’ha pogut desar l’historial de títols. Mira si queda espai al disc."))
            gone = set()
            for key, title in saved.items():
                if key not in live:
                    old = dict(title, gone=True, cropsDone=False, cropsSeen=False, cut=None)  # nothing to go on with
                    if "episodes" in title:
                        old["episodes"] = [dict(e, cropsDone=False) for e in title["episodes"]]
                    result["titles"].append(old)
                    gone.update(t["sky"] for t in [old, *old.get("episodes", [])] if t.get("sky"))
            self.sky.finish(gone)
            with self.sky.lock:
                result["alerts"].extend(self.sky.errors.values())
                result["alerts"].extend([*self.runs.lost, *self.nas.lost, *self.describe.lost, *self.pictures.lost, *self.sky.lost])
                result["sky"] = dict(ready=len(self.sky.entries), total=len(self.sky.pending)-len(self.sky.errors))
            left = self.leaves
            result["titles"] = [dict(t, nas=self.nas.about(t), cut=t.get("cut") and dict(t["cut"], leave=left.get(t["id"]) == t["cut"]["at"]))
                                for t in result["titles"]]  # not part of the saved history
            for title in result["titles"]:
                if title["nas"] and title["nas"]["state"] == "failed":
                    result["alerts"].append(dict(titleId=title["id"], level="bad", text="No ha sortit cap al NAS. " + title["nas"]["reason"]))
            line = self.queue.view()
            line["items"] = [self.ahead(i) if i["state"] == "waiting" else i for i in line["items"]]
            result.update(queue=line, nas=self.nas.view(used), describe=self.describe.view(), pictures=self.pictures.view())
            usage = shutil.disk_usage(self.root)
            result.update(rev=revision(configs), now=time.time(),
                          health=dict(root=str(self.root), inJob=self.runs.in_job, version="1"),
                          disk=dict(free=usage.free, total=usage.total))
            self.cached = result
            self.until = time.monotonic() + 1
            return result

    def leave(self, key, body):
        """Not to be told again of this cut. Another one, later, is news."""
        require(body.keys() == {"leave"} and type(body["leave"]) is bool)
        cut = next(t["cut"] for t in self.fresh()["titles"] if t["id"] == key)
        require(cut, "Aquest encode ja no està a mitges.", 409)
        left = dict(self.leaves)
        if body["leave"]:
            left[key] = cut["at"]
        else:
            left.pop(key, None)
        write(self.left, left)
        self.leaves = left
        return body

    def ahead(self, item):
        """A waiting run with how long its film is and, when its samples tell, how long the encode will take."""
        job = self.jobs.get(item["titleId"])
        config = read(job / "job.json", {}) if job else {}
        return dict(item, length=length(config), work=work(job, config) if item["action"] == "encode" and config else None)

    def job(self, key):
        self.snapshot()
        if key not in self.jobs:
            raise Error(404, "No s’ha trobat la carpeta del títol.")
        return safe(self.root, self.jobs[key])

    def whole(self, key):
        """The folder of a title, and what is known of it now."""
        job = self.job(key)
        return job, next(t for t in self.fresh()["titles"] if t["id"] == ident(job))

    def get(self, route, query):
        match route:
            case ["audio", *rest]:
                from .audio import get
                return get(self, rest, query)
            case ["tracks", *rest]:
                from .tracks import get
                return get(self, rest, query)
            case ["snapshot"]:
                return self.snapshot()
            case ["sources"]:
                return [dict(s, profile=self.nas.origin(self.root / "entrada" / s["name"])) for s in sources.sources(self.root)]
            case ["sources", key, "probe"]:
                return sources.probe(sources.source_path(self.root, key))
            case ["sources", key, "series"]:
                found = serie.folder(self.root, key)
                return dict(found, coming=self.nas.coming(found["folder"]))
            case ["titles", key]:
                with self.lock:
                    job = self.job(key)
                    info = self.reader.detail(job)
                    config = info["config"]
                    source = Path(config["source_dir"]) / config["sample"] if "sample" in config else config.get("source")
                # Out of the lock: the first look at the files of a long series takes a while.
                return dict(info, description=release.about(job, info["title"], self.describe.data["lang"]), proposed=self.nas.origin(source), length=length(config), weight=weight.of(self.root, job, info), clean=clean.about(self.root, job, info["title"]))
            case ["titles", key, "description"]:
                return release.get(*self.whole(key), self.describe.data["lang"], query.get("lang", [None])[0], "new" in query)
            case ["titles", key, "pictures"]:
                return self.pictures.about(*self.whole(key))
            case ["titles", key, "pictures", name]:
                said = self.pictures.about(*self.whole(key)) or dict(pairs=[], folder="", state="new")
                path = Path(said["folder"])
                return pictures.one(said["pairs"], pictures.partial(path) if said["state"] == "making" else path, name)
            case ["titles", key, "film"]:
                return scenes.film(self.root, self.job(key), query.get("ep", [None])[0])
            case ["titles", key, "look"]:
                return look.look(self.root, self.job(key), number(query, "n", 0))
            case ["titles", key, "elsewhere"]:
                return sound.so_far(self.job(key)) if query.get("now") else sound.about(self.root, self.job(key))
            case ["titles", key, "sound"]:
                return sound.piece(self.root, self.job(key), number(query, "tid", -1), number(query, "ms", 0) / 1000)
            case ["titles", key, "frame"]:
                return scenes.frame(self.root, self.job(key), query.get("ep", [None])[0], number(query, "n", 0))
            case ["titles", key, "play", *rest]:
                return play.get(self.root, self.job(key), rest, {k: v[0] for k, v in query.items()})
            case ["titles", key, "episodes"]:
                return serie.episodes(self.root, self.job(key))
            case ["titles", key, "subs"]:
                return subs.get(self.root, self.job(key), query.get("ep", [None])[0], number(query, "tid", -1))
            case ["titles", key, "poster"]:
                return scenes.poster(self.root, self.state, self.job(key), query.get("ep", [None])[0])
            case ["sky"]:
                self.snapshot()
                with self.sky.lock:
                    return dict(entries=[v["entry"] for v in self.sky.entries.values()])
            case ["sky", key, "worst"]:
                if key not in self.sky.entries:
                    self.snapshot()
                return self.sky.worst(key, number(query, "n", 40), self.reader)
            case ["logs" | "files" as kind, key]:
                registry = self.reader.logs if kind == "logs" else self.reader.files
                if key not in registry:
                    self.snapshot()
                if key in registry:
                    path = safe(self.root / "jobs", registry[key])
                    if kind == "logs" and path.suffix.lower() in (".log", ".txt"):
                        return log_chunk(path, number(query, "offset", None))
                    if kind == "files" and path.suffix.lower() == ".png":
                        return path.read_bytes()
        raise Error(404, "No s’ha trobat el recurs.")

    def post(self, route, body):
        if self.readonly:
            raise Error(403, "Espai de treball de només lectura.")
        with self.writes:
            try:
                match route:
                    case ["audio", *rest]:
                        from .audio import post
                        return post(self, rest, body)
                    case ["tracks", *rest]:
                        from .tracks import post
                        return post(self, rest, body)
                    case ["titles"] | ["series"] | ["titles", _, "decisions"]:
                        with self.runs.guard(), self.lock:
                            if route == ["titles"]:
                                return sources.create(self.root, body)
                            if route == ["series"]:
                                return serie.create(self.root, body, self.nas.coming)
                            self.until = 0
                            job = self.job(route[1])
                            self.runs.busy(job, beside=("elsewhere",))  # it only reads the source
                            kind, file = (serie, "series.json") if (job / "series.json").exists() else (sources, "job.json")
                            if digest(safe(job, job / file)) != body.get("rev"):
                                raise Error(409, "La configuració ha canviat. Actualitza les dades.")
                            return kind.decisions(self.root, job, body)
                    case ["titles", key, action] if action in ("approve", "runs", "stop-after-episode"):
                        if action != "stop-after-episode":
                            result = self.runs.post(self.job(key), action, body)
                            self.nas.wake.set()  # a yes to the last crops may be what it waits for
                            return result
                        with self.queue.lock:  # so that the queue does not start the next one in between
                            result = self.runs.post(self.job(key), action, body)
                            self.queue.stopped()
                            return result
                    case ["titles", key, "patch" | "trim" as action]:
                        require(body.keys() <= {"requestId", "ep"} | ({"crf", "ranges"} if action == "patch" else {"keep"}))
                        made = next((i for i in self.queue.data["items"] if i["id"] == body.get("requestId")), None)
                        require(isinstance(body.get("requestId"), str) and re.fullmatch(r"[A-Za-z0-9-]{1,64}", body["requestId"]))
                        if made:  # the same request twice is one
                            return {"id": made["titleId"]}
                        with self.runs.guard(), self.lock:
                            self.runs.busy(self.job(key))
                            new = (scenes.create if action == "patch" else scenes.create_trim)(self.root, self.job(key), body)
                        self.queue.add(new, dict(requestId=body["requestId"], action=action, options={}))
                        return {"id": ident(new)}
                    case ["titles", key, "queue"]:
                        return self.queue.add(self.job(key), body)
                    case ["titles", key, "leave"]:
                        return self.leave(ident(self.job(key)), body)
                    case ["titles", key, "description"]:
                        return release.post(*self.whole(key), body)
                    case ["titles", key, "pictures", *rest] if rest in ([], ["open"], ["block"]):
                        job, title = self.whole(key)
                        if not rest:
                            return self.pictures.ask(job, title)
                        said = self.pictures.about(job, title)
                        require(said and said["pairs"], "Aquest títol encara no té imatges.", 409)
                        if rest == ["block"]:
                            return {"block": pictures.block(said, body)}
                        try:
                            show(said["folder"])
                        except OSError:
                            raise Error(409, "No s’ha pogut obrir la carpeta. Obre-la tu: el camí és a la pàgina.") from None
                        return {}
                    case ["titles", key, "clean"]:
                        with self.runs.guard():
                            job, title = self.whole(key)
                            self.runs.busy(job)
                            return clean.sweep(self.root, job, title, body)
                    case ["titles", key, "send"]:
                        return self.nas.send(next(t for t in self.fresh()["titles"] if t["id"] == ident(self.job(key))), body)
                    case ["queue", "pause"]:
                        return self.queue.pause(body.get("paused"))
                    case ["queue", "clear"]:
                        return self.queue.clear()
                    case ["queue", key, "remove"]:
                        return self.queue.remove(key)
                    case ["queue", key, "move"]:
                        return self.queue.move(key, body.get("to"))
                    case ["nas"]:
                        return self.nas.settings(body)
                    case ["pictures"]:
                        return self.pictures.settings(body)
                    case ["describe"]:
                        return self.describe.settings(body)
                    case ["runs", key, "stop"]:
                        with self.queue.lock:
                            result = self.runs.post(None, "stop", body, key)
                            if result["tool"] not in ("analyze", "survey", "elsewhere", "crops", "moments", "pair") or any(i["runId"] == key for i in self.queue.data["items"]):
                                self.queue.stopped()  # the light ones run beside the queue
                            return result
                raise Error(404, "Acció desconeguda.")
            finally:
                with self.lock:
                    self.until = 0
