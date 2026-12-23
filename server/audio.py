"""Audio workshop routes and the on-disk plan shared with audiojob."""
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from . import sources
from .app import number
from .base import Error, digest, finite, ident, read, safe, toolbox, write
from .runs import require

RATE = 24000
SIDES = ("ref", "dub")
EXT = tuple("." + x for x in "mkv mp4 m4v webm ts m2ts mka m4a flac ac3 eac3 dts wav".split())


def numpy():
    try:
        import numpy as np
        return np
    except ImportError:
        raise Error(409, "Cal instal·lar NumPy per fer servir el taller d’àudio.")


def media(root, extensions=EXT):
    for place in ("entrada", "sortida"):
        for path in sources._media(root, place, extensions):
            yield place, path


def find(root, key, extensions=EXT):
    for place, path in media(root, extensions):
        if ident(path) == key:
            return place, path
    raise Error(404, "No s’ha trobat la font.")


def listing(root, extensions=EXT):
    rows = []
    for place, path in media(root, extensions):
        st = path.stat()
        rows.append(dict(id=ident(path), name=path.relative_to(root/place).as_posix(), place=place,
                         size=st.st_size, mtime=st.st_mtime, copying=time.time()-st.st_mtime < 30))
    return sorted(rows, key=lambda row: row["name"].casefold())


def stamp(path):
    st = path.stat()
    return [st.st_ino, st.st_size, st.st_mtime_ns]


def side(root, spec):
    require(isinstance(spec, dict) and spec.keys() == {"sourceId", "tid"} and type(spec["tid"]) is int)
    place, path = find(root, spec.get("sourceId"))
    tid = spec["tid"]
    meta = sources.probe(path)
    track = next((t for t in meta["tracks"] if t["tid"] == tid and t["type"] == "audio"), None)
    require(track, "Tria una pista d’àudio.")
    return dict(info=start(root, path, tid), place=place, file=path.relative_to(root / place).as_posix(),
                name=track["name"], language=track["language"], stamp=stamp(path), samples=None)


def start(root, path, tid):
    """A track as audio_sync.py sees it: codec, length and where its first sample is."""
    # common changes process priority, and audio_sync parses argv at module scope.
    code = """import sys, pathlib
p = pathlib.Path('audio_sync.py')
exec(compile(p.read_text('utf8').split('ap = argparse.ArgumentParser(')[0], str(p), 'exec'))
print(json.dumps(track(sys.argv[1], int(sys.argv[2]))))"""
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, path, str(tid)],
                            cwd=toolbox(root), capture_output=True, timeout=60)
    require(not result.returncode, "No s’ha pogut llegir l’inici de la pista.")
    return json.loads(result.stdout)


def method(plan):
    a = plan["a"]
    if plan["k"] == 1 and len(plan["pieces"]) == 1:
        return "sync"
    if a["lossless"]:
        return "pcm" if a["codec"].startswith("pcm_") else "flac"
    if plan["k"] == 1 and a["channels"] <= 6 and a["codec"] in ("ac3", "eac3"):
        return "frames"
    return "reencode"


def offsets(plan):
    return dict(offs=[p["off"] for p in plan["pieces"]], cuts=[p["a1"] for p in plan["pieces"][:-1]])


def public(plan):
    m = method(plan)
    measured = plan["baseline"] if plan["measured"] else None
    return dict(**offsets(plan), k=plan["k"], speed=plan["speed"], edited=plan.get("edited", False),
                measured=dict(offsets(measured), k=measured["k"]) if measured else None, inverted=plan.get("inverted", False),
                windows=[dict(w, off=w["off"]/1000) for w in plan["windows"]],
                notes=[dict(t=c["a1"], uncertainty=c["uncertainty"], sure=c["sure"]) for c in plan["cuts"]],
                method=m, formatChange=m == "flac" and plan["a"]["codec"] != "flac" or m == "reencode" and plan["a"]["codec"] == "dts")


def numeric(x):
    return type(x) in (float, int) and abs(x) < 1e100


def edit(plan, body):
    plan["version"] += 1
    if body.get("reset") is True:
        require(body.keys() == {"rev", "reset"})
        plan.update(plan["baseline"], edited=False)
        return
    k, offs, cuts = body.get("k", plan["k"]), body.get("offs"), body.get("cuts")
    require(body.keys() <= {"rev", "k", "offs", "cuts"} and numeric(k) and 0 < k <= 10
            and isinstance(offs, list) and isinstance(cuts, list) and len(offs) == len(cuts)+1)
    start, end = plan["a"]["origin"], plan["pieces"][-1]["a1"]
    pieces = []
    for i, (off, stop) in enumerate(zip(offs, [*cuts, end])):
        require(numeric(off) and -k*end < off < plan["ref"]["duration"] and numeric(stop))
        if i:
            start += max(0, offs[i-1]-off)/k
        require(start < stop <= end, "Els talls se superposen o queden fora de la pista.")
        pieces.append(dict(a0=start, a1=stop, off=off))
        start = stop
    plan.update(pieces=pieces, edited=True, speed=str(k) if k != plan["k"] else plan["speed"], k=k)


class Work:
    def __init__(self, job):
        self.root = job.parents[1]
        self.folder = safe(self.root, job / "audio_sync")
        self.config = self.path("audio.json")
        self.data = read(self.config)
        require(self.data and self.data.get("firmament") == 1, "No s’ha trobat el projecte d’àudio.", 404)
        require(type(self.data["dub"]["info"]["tid"]) is int)
        self.filename = f"audio_sync_{self.data['dub']['info']['tid']}.json"

    def path(self, name):
        return safe(self.folder, self.folder / name)

    def owned(self, name):
        path = self.path(name)
        require(not path.exists() or self.data["files"].get(name) == stamp(path),
                "Hi ha un fitxer aliè al taller d’àudio.", 409)
        return path

    def save(self, name, value):
        path = self.owned(name)
        if isinstance(value, Path):
            value.replace(path)
        else:
            write(path, value)
        self.data["files"][name] = stamp(path)
        write(self.config, self.data)

    def source(self, key):
        d = self.data[key]
        require(d["place"] in ("entrada", "sortida"))
        return safe(self.root / d["place"], Path(d["info"]["path"]))

    def plan(self, rev):
        path = self.owned(self.filename)
        require(path.exists() and digest(path) == rev, "El pla ha canviat. Actualitza les dades.", 409)
        plan = read(path)
        require(plan["versions"] == [self.data[key].get("v") for key in SIDES],
                "Les pistes han canviat. Torna a mesurar.", 409)
        return plan

    def pcm(self, key):
        require(key in SIDES and self.data[key]["samples"], "La pista encara no està preparada.", 409)
        return numpy().memmap(self.owned(key+".s16"), dtype="<i2", mode="r")


def destination(work, body):
    name = sources._filename(body.get("output"))
    if not name.lower().endswith(".mkv"):
        name += ".mkv"
    dest = safe(work.root, work.root / "sortida" / name)
    require(not dest.exists(), "La sortida ja existeix.", 409)
    require(shutil.disk_usage(work.folder).free > work.source("ref").stat().st_size + 1024**3,
            "No hi ha prou espai lliure per a la sortida.", 409)
    return dest


def command(job, body):
    work = Work(job)
    if body.get("action") == "measure":
        require(body.keys() == {"action", "requestId"})
        return
    require(body.get("action") == "add" and body.keys() <= {
        "action", "requestId", "rev", "track", "output", "accept", "reencode"})
    plan = work.plan(body.get("rev"))
    for key in SIDES:
        require(stamp(work.source(key)) == work.data[key]["stamp"], "La font ha canviat. Torna a mesurar.", 409)
    track = body.get("track")
    require(isinstance(track, dict) and isinstance(track.get("name"), str)
            and not re.search(r"[\x00-\x1f]", track["name"]) and type(track.get("default")) is bool
            and isinstance(track.get("language"), str) and re.fullmatch(sources.LANG, track["language"])
            and all(type(body.get(k, False)) is bool for k in ("accept", "reencode")))
    require(method(plan) != "reencode" or body.get("reencode"), "Cal autoritzar la recodificació.", 409)
    v = work.data.get("verify")
    require(not body.get("accept") or v and v["rev"] == body["rev"] and v["ok"] is False,
            "Encara no ha fallat la verificació d’aquest pla.", 409)
    destination(work, body)
    return work, plan


def peaks(x, size):
    np = numpy()
    starts = np.arange(0, len(x), size)
    return np.column_stack((np.minimum.reduceat(x, starts), np.maximum.reduceat(x, starts)))


def wave(work, key, level, tile, query):
    require(key in SIDES and level in "012345678" and len(level) == 1 and tile.isascii()
            and tile.isdecimal() and len(tile) <= 12)
    d = work.data[key]
    require(d["samples"] and query.get("v", [d["v"]]) == [d["v"]], "Actualitza la forma d’ona.", 409)
    level, start = int(level), int(tile)*4096
    size = 4**level
    require(start*size < d["samples"], "Fragment fora de la pista.", 404)
    if level >= 4:
        with work.owned(f"{key}.{level}").open("rb") as f:
            f.seek(start*4)
            return f.read(4096*4)
    return peaks(work.pcm(key)[start*size:(start+4096)*size], size).tobytes()


def match(work, query):
    np = numpy()
    try:
        t, win, off, span = (finite(query[k][0]) for k in ("t", "win", "off", "span"))
    except (ValueError, KeyError, OverflowError):
        raise Error(422, "Revisa la finestra de cerca.")
    require(0 < win <= 30 and 1/RATE <= span <= 10 and 0 <= t < 1e9 and abs(off) < 1e9)
    plan = read(work.owned(work.filename), {})
    k = plan.get("k", 1)
    dub, ref = work.pcm("dub"), work.pcm("ref")
    a, r = (work.data[key]["info"]["origin"] for key in ("dub", "ref"))
    begin = round((t-a)*RATE)
    length = round(win*k*RATE)
    require(0 <= begin and begin+round(win*RATE) <= len(dub) and win*RATE >= 3 and length >= 3)
    x = dub[begin:begin+round(win*RATE)].astype(float)
    if k != 1:
        x = np.interp(np.arange(length)/k, np.arange(len(x)), x)
    x -= x.mean()
    if plan.get("inverted"):
        x = -x
    center = (k*(a+begin/RATE)+off-r)*RATE
    radius = round(span*RATE)
    lo, hi = max(0, round(center)-radius), min(len(ref)-length, round(center)+radius)
    require(lo <= hi and x.any(), "No hi ha prou senyal per comparar.")
    y = ref[lo:hi+length].astype(float)
    n = 1 << (len(y)-1).bit_length()
    dot = np.fft.irfft(np.fft.rfft(y, n)*np.fft.rfft(x, n).conj(), n)[:hi-lo+1]

    def sums(z):
        c = np.r_[0., z.cumsum()]
        return c[length:]-c[:-length]

    energy = sums(y*y)-sums(y)**2/length
    corr = np.clip(dot/np.sqrt(np.maximum(energy, 1)*(x@x)), -1, 1)
    j = int(corr.argmax())
    frac = 0
    if 0 < j < len(corr)-1:
        left, mid, right = corr[j-1:j+2]
        den = left-2*mid+right
        if den < 0:
            frac = .5*(left-right)/den
    # Exclude the slopes of the winning peak, but count nearby distinct maxima.
    maxima = (corr >= np.r_[-2, corr[:-1]]) & (corr >= np.r_[corr[1:], -2])
    maxima[j] = False
    # Keep narrow transients visible even when the curve is heavily downsampled.
    full = np.zeros(2*radius+1)
    start = lo-round(center)+radius
    full[start:start+len(corr)] = corr
    stride = math.ceil(len(full)/400)
    curve = np.maximum.reduceat(full, np.arange(0, len(full), stride))
    return dict(off=float(off+(lo+j+frac-center)/RATE), corr=float(corr[j]),
                clear=bool(corr[j] > 0 and not np.any(corr[maxima] >= .9*corr[j])), curve=curve.tolist(), step=stride/RATE)


def detail(app, job):
    work = Work(job)
    data = work.data
    run = next((r for r in app.runs.records(job) if r["tool"] == "audio"), None)
    status, log_id, active = {}, None, False
    if run:
        status = read(work.path(run["id"]+".json"), {})
        active = run["running"] or run["unknown"]
        log = safe(job, job / run["log"])
        log_id = ident(log)
        app.reader.logs[log_id] = log
    path = work.owned(work.filename)
    plan = read(path)
    if plan and plan["versions"] != [data[key].get("v") for key in SIDES]:
        plan = None
    rev = digest(path) if plan else None
    output = data.get("output") if rev and data.get("done") == rev else None
    step = run["request"]["action"] if active else "done" if output else "align" if plan else "measure"
    result = dict(id=ident(job), name=job.name, step=step, rev=rev, output=output, logId=log_id,
                  plan=public(plan) if plan else None, verify=data.get("verify"),
                  stage=status.get("stage"), pct=status.get("pct"), runId=run["id"] if active else None,
                  error=status.get("error"), mount=mount(app.root, data.get("mount")))
    if run and not active and not result["error"] and status.get("pct") != 1:
        result["error"] = "La feina s’ha interromput. Torna-la a començar."
    for key in SIDES:
        d = data[key]
        result[key] = {k: d["info"][k] for k in ("tid", "codec", "channels", "lossless", "origin", "duration")}
        result[key].update({k: d.get(k) for k in ("file", "place", "name", "language", "samples", "v")})
    return result


def mount(root, name):
    """The work with the tracks of several files that this one was made for (tracks.py), if it is still there."""
    if name is None:
        return None
    job = safe(root, root / "jobs" / name)
    return ident(job) if (job / "tracks/tracks.json").is_file() else None


def create(app, body, mount=None):
    require(body.keys() == {"name", "ref", "dub"})
    job = safe(app.root, app.root / "jobs" / sources._filename(body.get("name")))
    app.runs.busy(job)
    folder = safe(job, job / "audio_sync")
    require(not folder.exists(), "Ja existeix la carpeta d’àudio.", 409)
    data = {key: side(app.root, body.get(key)) for key in SIDES}
    folder.mkdir(parents=True)
    write(folder / "audio.json", dict(data, firmament=1, files={}, mount=mount))
    return job


def get(app, route, query):
    numpy()
    match route:
        case ["sources"]:
            return listing(app.root)
        case ["sources", key, "probe"]:
            return sources.probe(find(app.root, key)[1])
        case []:
            app.snapshot()
            rows = []
            for job in app.jobs.values():
                try:
                    path = safe(app.root, job / "audio_sync/audio.json")
                    if path.exists():
                        d = detail(app, job)
                        if not d["mount"]:  # those are found where they were asked for
                            rows.append(dict(id=d["id"], name=d["name"], step=d["step"], mtime=path.stat().st_mtime))
                except (Error, OSError):
                    continue
            return sorted(rows, key=lambda row: -row["mtime"])
        case [key]:
            return detail(app, app.job(key))
        case [key, "wave", side_key, level, tile]:
            return wave(Work(app.job(key)), side_key, level, tile, query)
        case [key, "pcm", side_key]:
            x = Work(app.job(key)).pcm(side_key)
            start, n = number(query, "from", 0), number(query, "n", RATE*60)
            require(start <= len(x) and n <= RATE*60)
            return x[start:start+n].tobytes()
        case [key, "match"]:
            return match(Work(app.job(key)), query)
    raise Error(404, "Recurs d’àudio desconegut.")


def post(app, route, body):
    numpy()
    if len(route) == 2 and route[1] == "runs":
        return app.runs.post(app.job(route[0]), "runs", body, workshop="audio")
    with app.runs.guard():
        if not route:
            return {"id": ident(create(app, body))}
        if len(route) == 2 and route[1] == "plan":
            job = app.job(route[0])
            app.runs.busy(job)
            work = Work(job)
            plan = work.plan(body.get("rev"))
            edit(plan, body)
            work.data.update(verify=None, output=None)
            work.save(work.filename, plan)
            return detail(app, job)
    raise Error(404, "Acció d’àudio desconeguda.")
