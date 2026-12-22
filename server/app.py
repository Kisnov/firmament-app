import codecs
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import threading
import time
import traceback

from . import scenes, serie, sources
from .base import Error, digest, ident, read, require, safe, write
from .nas import Nas
from .queue import Queue
from .reader import Reader, length, work
from .runs import Runs
from .sky import Sky
from .system import lock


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
        self.until = 0
        self.history = safe(state, state / "history.json")
        self.saved = read(self.history, {})

    def start(self):
        """What goes on by itself. False if another server already keeps this workspace: two would write over each other's queue."""
        self.state.mkdir(parents=True, exist_ok=True)
        self.keeper = (self.state / "keeper.lock").open("a+b")
        self.keeper.seek(0)
        try:
            lock(self.keeper)
        except OSError:
            self.keeper.close()
            return False

        def keep(part):
            while True:
                try:
                    part.tick()
                except Exception:
                    traceback.print_exc()
                part.wake.wait(part.every)
                part.wake.clear()

        for part in (self.queue, self.nas):
            threading.Thread(target=keep, args=(part,), daemon=True).start()
        return True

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
                write(self.history, saved)
                self.saved = saved
            gone = set()
            for key, title in saved.items():
                if key not in live:
                    old = dict(title, gone=True, cropsDone=False, cropsSeen=False)
                    if "episodes" in title:
                        old["episodes"] = [dict(e, cropsDone=False) for e in title["episodes"]]
                    result["titles"].append(old)
                    gone.update(t["sky"] for t in [old, *old.get("episodes", [])] if t.get("sky"))
            self.sky.finish(gone)
            with self.sky.lock:
                result["alerts"].extend(self.sky.errors.values())
                result["sky"] = dict(ready=len(self.sky.entries), total=len(self.sky.pending)-len(self.sky.errors))
            result["titles"] = [dict(t, nas=self.nas.about(t)) for t in result["titles"]]  # not part of the saved history
            for title in result["titles"]:
                if title["nas"] and title["nas"]["state"] == "failed":
                    result["alerts"].append(dict(titleId=title["id"], level="bad", text="No ha sortit cap al NAS. " + title["nas"]["reason"]))
            line = self.queue.view()
            line["items"] = [self.ahead(i) if i["state"] == "waiting" else i for i in line["items"]]
            result.update(queue=line, nas=self.nas.view(used))
            usage = shutil.disk_usage(self.root)
            result.update(rev=revision(configs), now=time.time(),
                          health=dict(root=str(self.root), inJob=self.runs.in_job, version="1"),
                          disk=dict(free=usage.free, total=usage.total))
            self.cached = result
            self.until = time.monotonic() + 1
            return result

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

    def get(self, route, query):
        match route:
            case ["audio", *rest]:
                from .audio import get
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
                    return dict(info, proposed=self.nas.origin(source), length=length(config))
            case ["titles", key, "film"]:
                return scenes.film(self.root, self.job(key), query.get("ep", [None])[0])
            case ["titles", key, "frame"]:
                return scenes.frame(self.root, self.job(key), query.get("ep", [None])[0], number(query, "n", 0))
            case ["titles", key, "episodes"]:
                return serie.episodes(self.root, self.job(key))
            case ["sky"]:
                self.snapshot()
                with self.sky.lock:
                    return dict(entries=[v["entry"] for v in self.sky.entries.values()])
            case ["sky", key, "worst"]:
                self.snapshot()
                return self.sky.worst(key, number(query, "n", 40), self.reader)
            case ["logs" | "files" as kind, key]:
                self.snapshot()
                registry = self.reader.logs if kind == "logs" else self.reader.files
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
                    case ["titles"] | ["series"] | ["titles", _, "decisions"]:
                        with self.runs.guard(), self.lock:
                            if route == ["titles"]:
                                return sources.create(self.root, body)
                            if route == ["series"]:
                                return serie.create(self.root, body, self.nas.coming)
                            self.until = 0
                            job = self.job(route[1])
                            self.runs.busy(job)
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
                    case ["runs", key, "stop"]:
                        with self.queue.lock:
                            result = self.runs.post(None, "stop", body, key)
                            if result["tool"] not in ("analyze", "survey", "crops", "moments") or any(i["runId"] == key for i in self.queue.data["items"]):
                                self.queue.stopped()  # the light ones run beside the queue
                            return result
                raise Error(404, "Acció desconeguda.")
            finally:
                with self.lock:
                    self.until = 0
