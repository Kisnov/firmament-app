"""One file out of several: the picture of one, and the audio and subtitles of it and of others. Routes and the recipe on disk."""
import hashlib
from itertools import count
import json
from pathlib import Path
import re
import shutil

from . import audio, fit, fonts, sources
from .app import number
from .base import Error, digest, ident, read, require, safe, write

EXT = (*audio.EXT, ".srt", ".ass", ".sup", ".mks")
KINDS = ("audio", "subtitles")
FACTS = ("tid", "type", "codec", "channels", "kbps", "events")  # of the track, never edited
MARKS = tuple(sources.FLAGS)
FAR = 24 * 3600 * 1000  # ms


class Work:
    def __init__(self, job):
        self.job, self.root = job, job.parents[1]
        self.folder = safe(self.root, job / "tracks")
        self.config = self.path("tracks.json")
        self.data = read(self.config)
        require(self.data and self.data.get("firmament") == 1, "No s’ha trobat aquesta feina de pistes.", 404)

    def path(self, name):
        return safe(self.folder, self.folder / name)

    def files(self):
        return [self.data["base"], *self.data["files"]]

    def file(self, key):
        found = next((f for f in self.data["files"] if f["id"] == key), None)
        require(found, "Aquest fitxer ja no hi és.", 404)
        return found

    def source(self, file):
        require(file["place"] in ("entrada", "sortida"))
        path = safe(self.root / file["place"], self.root / file["place"] / file["file"])
        require(path.is_file() and audio.stamp(path) == file["stamp"],
                f"{path.name} ha canviat o ja no hi és. Torna a començar amb el fitxer d’ara.", 409)
        return path

    def sync(self, file):
        """The audio work that measured this file, or None."""
        name = (file.get("sync") or {}).get("audio")
        try:
            return audio.Work(safe(self.root, self.root / "jobs" / name)) if name else None
        except Error:
            return None

    def plan(self, file):
        """How the clock of a file becomes that of the picture: {k, pieces, baseline, measured, windows}, or None when nobody has said it."""
        sync = file.get("sync") or {}
        if "ms" in sync:
            pieces = [dict(a0=0, a1=file["duration"] or 0, off=sync["ms"] / 1000)]
            return dict(k=1, speed="1", pieces=pieces, baseline=dict(k=1), measured=False, windows=[])
        work = self.sync(file)
        plan = read(work.owned(work.filename)) if work else None
        return plan if plan and plan["versions"] == [work.data[key].get("v") for key in audio.SIDES] else None

    def rev(self):
        """Changes with the recipe and with every sync it leans on."""
        parts = [digest(self.config)]
        for file in self.data["files"]:
            work = self.sync(file)
            path = work.path(work.filename) if work else None
            parts.append(digest(path) if path and path.is_file() else "")
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def kept(self, kind, key):
        return [t for t in self.data["tracks"] if t["keep"] and t["type"] == kind and t["file"] == key]


def reference(work):
    """The audio of the picture's file that new audio is compared with: the original if the file says which, or the default one."""
    base = work.data["base"]
    tids = sorted(t["tid"] for t in work.data["tracks"] if t["type"] == "audio" and t["file"] == base["id"])
    return next((tid for mark in ("original", "default") for tid in tids if base["marks"][str(tid)][mark]), tids[0] if tids else None)


def track_plan(plan, info):
    """The plan of a file, for one of its audio tracks: all of them share the clock, but each begins and ends at its own moment."""
    end = info["origin"] + info["duration"]
    pieces = [dict(p) for p in plan["pieces"]]
    pieces[0]["a0"], pieces[-1]["a1"] = min(pieces[0]["a0"], info["origin"]), max(pieces[-1]["a1"], end)
    pieces = [dict(p, a0=max(p["a0"], info["origin"]), a1=min(p["a1"], end)) for p in pieces]
    return dict(plan, a=info, pieces=[p for p in pieces if p["a1"] > p["a0"]])


def describe(root, key):
    """A file and its audio and subtitle tracks, as they are now."""
    place, path = audio.find(root, key, EXT)
    meta = sources.probe(path)
    tracks = [t for t in meta["tracks"] if t["type"] in KINDS]
    file = dict(id=key, place=place, file=path.relative_to(root / place).as_posix(), size=path.stat().st_size, stamp=audio.stamp(path),
                duration=meta["duration"], fps=meta["fps"], marks={str(t["tid"]): {m: bool(t[m]) for m in MARKS} for t in tracks})
    rows = [dict({k: t[k] for k in FACTS}, file=key, was=t["name"], keep=False, name=t["name"] or "", language=t["language"] or "und",
                 reencode=False, **file["marks"][str(t["tid"])]) for t in tracks]
    return path, meta, file, rows


def fresh(root, name):
    """A folder of jobs/ that nobody has."""
    name = name[:100].rstrip(" .")
    for n in count(1):
        job = safe(root, root / "jobs" / sources._filename(f"{name} ({n})" if n > 1 else name))
        if not job.exists():
            return job


def create(app, body):
    require(body.keys() == {"sourceId"})
    path, meta, file, rows = describe(app.root, body["sourceId"])
    require(path.suffix.lower() == ".mkv" and any(t["type"] == "video" for t in meta["tracks"]), "Tria un MKV amb imatge.")
    job = fresh(app.root, "Pistes de " + path.stem)
    write(job / "tracks/tracks.json", dict(firmament=1, base=file, files=[], tracks=[dict(r, keep=True) for r in rows],
                                           output=re.sub(r"(?<=\])(-\w+)?$|(?<!\])$", lambda m: ("" if path.stem.endswith("]") or m[1] else " ") + "[pistes]" + (m[1] or ""), path.stem, count=1) + ".mkv"))
    return job


def files(app, work, body):
    data = work.data
    match sorted(body.keys() - {"rev"}):
        case ["add"]:
            require(all(f["id"] != body["add"] for f in work.files()), "Aquest fitxer ja hi és.", 409)
            path, _, file, rows = describe(app.root, body["add"])
            require(rows, "Aquest fitxer no té cap àudio ni subtítol.")
            file["info"] = {str(r["tid"]): audio.start(app.root, path, r["tid"]) for r in rows if r["type"] == "audio"}
            data["files"].append(dict(file, sync=None))
            data["tracks"] += rows
        case ["remove"]:
            data["files"].remove(work.file(body["remove"]))
            data["tracks"] = [t for t in data["tracks"] if t["file"] != body["remove"]]
        case ["file", "ms"]:
            require(type(body["ms"]) is int and abs(body["ms"]) <= FAR, "Escriu els mil·lisegons amb un número.")
            work.file(body["file"])["sync"] = dict(ms=body["ms"])
        case _:
            require(False)


def compare(app, work, body):
    """An audio work that measures how a file fits the picture's one. It is looked at in the audio workshop."""
    require(body.keys() == {"rev", "file", "tid", "ref"})
    file = work.file(body["file"])
    work.source(file)
    work.source(work.data["base"])
    job = fresh(app.root, f"So de {Path(file['file']).stem}")
    audio.create(app, dict(name=job.name, ref=dict(sourceId=work.data["base"]["id"], tid=body["ref"]),
                           dub=dict(sourceId=file["id"], tid=body["tid"])), work.job.name)
    file["sync"] = dict(audio=job.name)
    return job


def text(value):
    return isinstance(value, str) and len(value) <= 300 and not re.search(r"[\x00-\x1f]", value)


def save(work, body):
    """The table as the person left it: every track, in the order wanted."""
    require(body.keys() == {"rev", "tracks", "output"} and isinstance(body["tracks"], list))
    old = {(t["file"], t["tid"]): t for t in work.data["tracks"]}
    rows = []
    for t in body["tracks"]:
        require(isinstance(t, dict))
        mine = old.pop((t.get("file"), t.get("tid")), None)
        require(mine and text(t.get("name")) and isinstance(t.get("language"), str) and re.fullmatch(sources.LANG, t["language"])
                and all(type(t.get(k)) is bool for k in ("keep", "reencode", *MARKS)))
        rows.append(dict(mine, **{k: t[k] for k in ("keep", "reencode", "name", "language", *MARKS)}))
    require(not old, "Falten pistes. Actualitza la pàgina.", 409)
    name = sources._filename(body["output"])
    work.data.update(tracks=rows, output=name if name.lower().endswith(".mkv") else name + ".mkv")


def destination(work):
    dest = safe(work.root, work.root / "sortida" / work.data["output"])
    require(not dest.exists(), "Ja hi ha un fitxer amb aquest nom a sortida. Escriu-ne un altre.", 409)
    return dest


def command(job, body):
    """Everything that can be refused before starting."""
    work = Work(job)
    require(body.keys() <= {"requestId", "action", "rev", "accept"} and body.get("action") == "create"
            and type(body.get("accept", False)) is bool)
    require(body.get("rev") == work.rev(), "Les pistes han canviat. Actualitza la pàgina.", 409)
    kept = [t for t in work.data["tracks"] if t["keep"]]
    require(all(t["language"] != "und" for t in kept), "Falta l’idioma d’alguna pista.")
    for kind in KINDS:
        require(sum(t["default"] for t in kept if t["type"] == kind) < 2, "Només una pista de cada mena pot ser la de per defecte.")
    base = work.source(work.data["base"])
    for file in work.data["files"]:
        mine = [t for t in kept if t["file"] == file["id"]]
        if not mine:
            continue
        work.source(file)
        plan = work.plan(file)
        require(plan, f"Falta dir com quadra {Path(file['file']).name}.", 409)
        for t in mine:
            if t["type"] == "audio":
                audio.numpy()
                p = track_plan(plan, file["info"][str(t["tid"])])
                require(p["pieces"], f"«{t['name']}» queda del tot fora de la pel·lícula.", 409)
                require(audio.method(p) != "reencode" or t["reencode"], f"Cal que acceptis recodificar «{t['name']}».", 409)
    require(not body.get("accept") or (read(work.path("made.json"), {}).get("doubt") or {}).get("rev") == body["rev"],
            "Encara no s’ha comprovat aquesta combinació.", 409)
    destination(work)
    require(shutil.disk_usage(work.folder).free > base.stat().st_size + 2 * 1024**3, "No hi ha prou espai lliure per a la còpia.", 409)
    return work


def detail(app, job, whole=True):
    work = Work(job)
    data = work.data
    run = next((r for r in app.runs.records(job) if r["tool"] == "tracks"), None)
    status, log_id, active = {}, None, False
    if run:
        status = read(work.path(run["id"] + ".json"), {})
        active = run["running"] or run["unknown"]
        log = safe(job, job / run["log"])
        log_id = ident(log)
        app.reader.logs[log_id] = log
    rev, made = work.rev(), read(work.path("made.json"), {})
    now = made if made.get("rev") == rev else {}
    doubt = made.get("doubt") or {}
    out = dict(id=ident(job), name=job.name, rev=rev, output=data["output"], logId=log_id, runId=run["id"] if active else None,
               stage=status.get("stage"), pct=status.get("pct"), error=status.get("error"), made=now.get("output"), checked=now.get("checked"),
               doubt=doubt.get("tracks") if doubt.get("rev") == rev else None, reference=reference(work))
    if run and not active and not out["error"] and status.get("pct") != 1:
        out["error"] = "La feina s’ha interromput. Torna-la a començar."
    rows, ways = [], {}
    letters = fonts.look(work) if whole and not active else {}
    for file in work.files():
        row = {k: file[k] for k in ("id", "place", "file", "size", "duration")} | {"fps": file.get("fps")}
        rows.append(row)
        if file is data["base"]:
            continue
        row["fonts"] = letters.get(file["id"])
        sync, plan = file["sync"] or {}, work.plan(file)
        row["sync"] = None
        if sync:
            row["sync"] = dict(audio=ident(work.root / "jobs" / sync["audio"]) if work.sync(file) else None, ms=sync.get("ms"), ready=bool(plan))
        if plan:
            row["sync"].update(audio.offsets(plan), k=plan["k"], measured=plan["measured"], edited=plan.get("edited", False),
                               points=sum(w["good"] for w in plan["windows"]))
            for tid, info in file["info"].items():
                mine = track_plan(plan, info)
                ways[file["id"], int(tid)] = audio.method(mine) if mine["pieces"] else None
    return dict(out, base=rows[0], files=rows[1:], tracks=[dict(t, method=ways.get((t["file"], t["tid"]))) for t in data["tracks"]])


def get(app, route, query):
    match route:
        case ["sources"]:
            return audio.listing(app.root, EXT)
        case ["sources", key, "probe"]:
            return sources.probe(audio.find(app.root, key, EXT)[1])
        case []:
            app.snapshot()
            rows = []
            for job in app.jobs.values():
                try:
                    path = safe(app.root, job / "tracks/tracks.json")
                    if path.exists():
                        d = detail(app, job, False)
                        rows.append(dict(id=d["id"], name=d["name"], base=d["base"]["file"], files=[f["file"] for f in d["files"]], made=d["made"], doubt=bool(d["doubt"]),
                                         running=bool(d["runId"]), mtime=path.stat().st_mtime))
                except (Error, OSError):
                    continue
            return sorted(rows, key=lambda row: -row["mtime"])
        case [key]:
            return detail(app, app.job(key))
        case [key, "fit"]:
            work = Work(app.job(key))
            tid, ref = (number(query, name, -1) for name in ("tid", "ref"))
            return fit.look(work.source(work.file(query.get("file", [None])[0])), tid, work.source(work.data["base"]), ref)
    raise Error(404, "Recurs de pistes desconegut.")


def post(app, route, body):
    if len(route) == 2 and route[1] == "runs":
        return app.runs.post(app.job(route[0]), "runs", body, workshop="tracks")
    with app.runs.guard():
        if not route:
            return {"id": ident(create(app, body))}
        require(len(route) == 2 and route[1] in ("files", "compare", "save", "fonts"), "Acció de pistes desconeguda.", 404)
        job = app.job(route[0])
        app.runs.busy(job)
        work = Work(job)
        require(body.get("rev") == work.rev(), "Les pistes han canviat. Actualitza la pàgina.", 409)
        made = None
        if route[1] == "compare":
            audio.numpy()
            made = ident(compare(app, work, body))
        elif route[1] == "files":
            files(app, work, body)
        elif route[1] == "fonts":
            fonts.choose(work, body)
        else:
            save(work, body)
        write(work.config, work.data)
        return dict(detail(app, job), compare=made)
