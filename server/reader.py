"""Read the small workspace artifacts. No tools run here."""
import re
import statistics
import time
from pathlib import Path

from .base import Error, digest, hdr4k, ident, read, safe
from .runs import series_locked
from .scenes import about
from .sky import video_fps
from .serie import files
from .sources import seconds

SAMPLE = 60  # seconds that calibrate.py encodes at each point

NAMES = dict(analyze="l’anàlisi", survey="l’anàlisi", calibrate="el calibratge", auto="el flux automàtic", chain="el flux d’encode", encode="l’encode",
             verify="la verificació", crops="els crops", episodes="els crops dels episodis", moments="els crops dels moments", series="la sèrie",
             patch="el retoc", trim="el tall")


def has_failed(tool):
    name = NAMES.get(tool, tool)
    return f"{'Han' if name.startswith('els ') else 'Ha'} fallat {name}"


def explain(text):
    """What auto.py says when it stops, for a person."""
    if match := re.fullmatch(r"(\w+) failed, stopping", text):
        return f"{has_failed(match[1])} i el flux automàtic s’ha aturat."
    if text.startswith("interlaced source"):
        return "La font és entrellaçada i aquest flux no desentrellaça."
    if text.startswith("crop not consistent"):
        return "El retall no és igual a tota la pel·lícula: escriu-lo a les decisions."
    if text.startswith("no CRF"):
        return "Cap CRF mesurat de 18 o més arriba a l’objectiu."
    return f"Ha fallat el flux automàtic: «{text}»"


def verdict(title):
    def result(state, *why):
        return dict(state=state, reasons=list(why))

    if title["dv"] == "bad":
        return result("reject", "Ha fallat la comprovació de Dolby Vision.")
    if title["align"] == "bad":
        return result("reject", "Hi ha finestres desalineades.")
    if title.get("cropsBad"):
        return result("reject", "Hi has vist pèrdua als crops finals.")
    if title.get("trim"):  # nothing to measure or compare: it is a copy, but for the few frames beside each cut
        return result("publish", "Les unions són correctes. La resta és una còpia de l’encode.") if title["align"] else result(
            "pending", "Encara no s’ha tallat.")
    if not title["align"]:
        return result("pending", "Falta verificar l’alineament.")
    scores = title["vmaf"] or {}
    blocks = (scores.get("per30") or [])[:-1]  # Omit short credits block.
    mean, target = scores.get("hmean"), title["target"]
    why = []
    if len(blocks) > 2 and min(blocks) < statistics.median(blocks) - 3:
        why.append(f"Bloc de 30 min núm. {blocks.index(min(blocks))+1} a {min(blocks):.1f}. Possible desalineament.")
    if mean is None:
        if not title["hdr4k"]:  # 4K HDR is judged on its crops.
            why.append("Falta el VMAF complet.")
    elif mean < target:
        why.append(f"VMAF mitjà {mean:.2f} per sota de {target:g}.".replace(".", ",", 1))
    if not title["cropsDone"]:
        why.append("Falten els crops finals.")
    elif not title["cropsSeen"]:
        why.append("Cal mirar els crops finals.")
    if why:
        return result("review", *why)
    return result("publish", "Alineament correcte i crops mirats. " + (
        "És 4K HDR: no es mesura el VMAF sencer." if mean is None else f"VMAF mitjà {mean:.1f}.".replace(".", ",", 1)))


def length(config):
    """Seconds of the source of a film, or None."""
    try:
        source = Path(config["source"])
        return seconds(str(source), source.stat().st_mtime_ns)
    except (OSError, KeyError, TypeError):
        return None


def work(job, config):
    """Seconds its encode will take, at the speed its own samples had with that CRF. None without them."""
    rows = read(job / "samples" / "calibrate_results.json", [])
    paces = [r["seconds"] / SAMPLE for r in rows if r.get("seconds") and r.get("crf") == config.get("crf") and r.get("set") == config.get("profile")]
    film = length(config) if paces else None
    return film and film * sum(paces) / len(paces)


def mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def tail(path):
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 65536))
            return stream.read(65536).decode("utf-8-sig", "replace").strip()
    except OSError:
        return ""


def children(folder, pattern="*"):
    for path in sorted(folder.glob(pattern)):
        try:
            yield safe(folder, path)
        except Error:
            continue


def whole(job, rate, chunks, frames, first=0):
    """Frames of the source. The last chunk is shorter, so chunks x frames is only the ceiling."""
    try:
        source = Path(read(safe(job, job / "job.json"), {})["source"])
        length = seconds(str(source), source.stat().st_mtime_ns)
    except (Error, OSError, KeyError, TypeError):
        length = None
    top = chunks * frames
    return min(top, max(top - frames + 1, round((length - first) * rate))) if length and rate else top


def progress(job):
    log = safe(job, job / "encode.log")
    text = tail(log)
    if not text:
        return {}
    # Chunk numbers are absolute even when a resume skips completed chunks.
    current = text.rsplit("] Source ", 1)[-1]
    if "] DONE:" in current:
        return {}
    if "ERROR" in current:
        return dict(error=True)
    total = re.search(r"(\d+) chunks x (\d+) frames", current)
    rate = re.findall(r": (\d+(?:\.\d+)?) fps,", current[:300])
    rate = float(rate[-1]) if rate else None
    chunks, frames = map(int, total.groups()) if total else (None, None)
    matches = re.findall(r"Chunk (\d+)/(\d+):", current)
    chunk = int(matches[-1][0]) if matches else None
    joining = bool(re.search(rf"Joined video|is empty|Chunk {chunks} OK", current))
    pf = safe(job, job / "chunks/progress.txt")
    values = dict(re.findall(r"^(frame|fps)=([^\s]+)", tail(pf), re.M))
    news = max(mtime(log) or 0, mtime(pf) or 0)
    age = time.time() - news
    frame = fps = pct = eta = full = None
    if not joining and chunk and (mtime(pf) or 0) >= (mtime(log) or 0):
        if values.get("frame", "").isdigit():
            frame = int(values["frame"])
        if re.fullmatch(r"\d+(?:\.\d+)?", values.get("fps", "")):
            fps = float(values["fps"])
        if chunks and frames and frame is not None:
            first = re.search(r"first frame (-?[\d.]+)s", current[:300])
            full = whole(job, rate, chunks, frames, float(first[1]) if first else 0)
            done = min(full, (chunk - 1) * frames + frame)
            left, pct = full - done, done / full
            if chunk == chunks:
                frames = full - (chunks - 1) * frames
            if fps and age < 90:
                eta = left / fps
        elif patch := re.search(r"Patch: (\d+) of", current):  # pieces of any length: only the frames that are encoded count
            spans = [int(b) - int(a) + 1 for a, b in re.findall(r"frames (\d+)-(\d+), encoded", current)]
            if frame is not None and re.search(r"encoded again.*$", current.splitlines()[-1]):
                frames, full, done = spans[-1], int(patch[1]), sum(spans[:-1]) + frame
                pct = done / full
                if fps and age < 90:
                    eta = (full - done) / fps
    return dict(rate=rate, total=full, chunk=chunk, chunks=chunks, frame=frame, frames=frames, fps=fps, pct=pct, eta=eta,
                joining=joining, lastNews=news, lastLine=text.splitlines()[-1][-200:],
                live=age < (1800 if joining else 90))


def news(job, path):
    """The progress of `path`, a title or an episode of it. What an encode of ours wrote before it ended is not somebody else at work."""
    p = progress(path)
    if p.get("live"):
        runs = ((record, read(record, {})) for record in children(job / "lab_runs", "*.json"))
        if any(r.get("tool") in ("encode", "auto", "chain", "series", "patch", "trim") and (r.get("stopped") or r.get("code") is not None)
               and (mtime(record) or 0) >= p["lastNews"] for record, r in runs):
            p.update(live=False, eta=None)
    return p


def external(job):
    if news(job, job).get("live"):
        return True
    folder = safe(job, job / "episodes")
    return any(news(job, path).get("live") for path in children(folder) if path.is_dir())


def flag(value):
    return None if value is None else "bad" if value else "ok"


def scores(data):
    if data.get("hmean") is not None:
        return dict(hmean=data["hmean"], p1=data.get("p1"), min=data.get("min"), per30=data.get("per_30min"))


def natural(name):
    return [int(s) if s.isdigit() else s for s in re.split(r"(\d+)", name)]


class Reader:
    def __init__(self, root, runs, sky):
        self.root, self.runs, self.sky = root, runs, sky
        self.logs, self.files = {}, {}

    def snapshot(self):
        self.alerts, self.active = [], []
        titles = []
        for job in children(safe(self.root, self.root / "jobs")):
            if not job.is_dir():
                continue
            try:
                titles.append(self.title(job))
            except (Error, OSError, TypeError, KeyError, ValueError, AttributeError):
                self.alert(job, "No s’han pogut llegir totes les dades.")
                titles.append(self.empty(job, "other"))
        return dict(titles=titles, alerts=self.alerts, active=self.active)

    def alert(self, job, text, log=None, level="warn"):
        row = dict(titleId=ident(job), level=level, text=text)
        if log and log.is_file():
            row["logId"] = ident(log)
            self.logs[ident(log)] = log
        self.alerts.append(row)

    def load(self, job, path, default):
        try:
            data = read(safe(job, path), default)
            if isinstance(data, type(default)):
                return data
        except (Error, OSError):
            pass
        self.alert(job, f"No s’ha pogut llegir {path.relative_to(job)}.")
        return default

    def size(self, folder, name):
        if name:
            try:
                path = safe(self.root / folder, Path(name))
                if path.is_file():
                    return path.stat().st_size
            except (Error, OSError):
                pass

    def quality(self, job, path, title, ep=None):
        def current(name, since):
            file = safe(path, path / name)
            if (mtime(file) or 0) >= since:
                return self.load(job, file, {})
            return {}

        encoded = mtime(safe(path, path / "encode_state.json")) or 0
        check = current("verify_result.json", encoded)
        align, dv = flag(check.get("alignment_bad")), flag(check.get("dolby_vision_bad"))
        vmaf = sky = None
        if align == "ok" and dv != "bad":
            # verify writes alignment first, then full scores, then optional SSIMU2.
            verified = mtime(path / "verify_result.json") or 0
            vmaf = scores(current("vmaf_full.json", encoded if check.get("ssimu2") else verified))
            if vmaf:
                sky = self.sky.register(path, title["id"], job.name, ep, title["target"])
        ranking = safe(path, path / "crops/crops.txt")
        crops = bool((mtime(ranking) or 0) >= encoded and ranking.is_file() and self.crop_items(path))
        ss = check.get("ssimu2")
        return dict(align=align, dv=dv, sky=sky, vmaf=vmaf, cropsDone=crops,
                    cropsBad=crops and digest(ranking) in self.runs.rejected(job),
                    ssimu2=dict(mean=ss.get("mean"), p5=ss.get("p5")) if ss else None)

    @staticmethod
    def empty(job, kind):
        return dict(id=ident(job), name=job.name, kind=kind, gone=False, mtime=mtime(job), profile=None,
                    crf=None, target=95, step=None, size=None, srcSize=None, vmaf=None, ssimu2=None,
                    align=None, dv=None, hdr4k=None, cropsDone=False, cropsSeen=False, cropsBad=False,
                    verdict=dict(state="pending", reasons=[]), sky=None, cut=None, patch=None, trim=None)

    def title(self, job):
        series = safe(job, job / "series.json").exists()
        film = any(safe(job, job / name).exists() for name in ("job.json", "encode.log", "encode_state.json"))
        samples = safe(job, job / "samples").is_dir() or any(children(job, "calib*"))
        kind = "series" if series else "film" if film else "calibration" if samples else "other"
        t = self.empty(job, kind)
        records = self.runs.records(job)
        for r in records:
            if r["tool"] == "audio" and r["running"]:
                path = safe(job, job / "audio_sync" / (r["id"] + ".json"))
                status = read(path, {})
                self.live(job, r, {}, stage=status.get("stage", "Iniciant el taller d’àudio"),
                          pct=status.get("pct"), lastNews=mtime(path))
        records = [r for r in records if r["tool"] != "audio"]
        if kind == "other":
            return t
        cfg = self.load(job, job / ("series.json" if series else "job.json"), {})
        data = cfg.get("job", {}) if series else cfg
        t.update(profile=data.get("profile"), crf=data.get("crf"), target=cfg.get("vmaf_target", 95),
                 hdr4k=hdr4k(job) if cfg and not series else data.get("hdr4k"))
        run = next((r for r in records if r.get("running")), {})
        failed = tail(safe(job, job / "auto.log")).splitlines()[-1:]
        if records and (mtime(job / "auto.log") or 0) < records[0]["start"]:
            failed = None  # An older error: what ran last is what counts.
        failed = failed[0].split("ERROR: ", 1)[1] if failed and "ERROR: " in failed[0] else None
        if records and records[0].get("code") and not records[0].get("stopped") and not failed:
            r = records[0]
            self.alert(job, f"{has_failed(r['tool'])}. Mira’n el registre.",
                       safe(job, job / r["log"]), "bad")
        t.update(patch=about(data, self.root), trim=about(data, self.root, "trim"))
        if series:
            self.series(job, cfg, t, run)
            if not t["episodes"]:  # still being prepared: the same steps as a film
                t["srcSize"] = self.total(job, cfg)
                t["step"] = ("calibrate" if run.get("tool") == "calibrate" else "encode" if t["cropsSeen"]
                             else "crf" if samples or t["crf"] is not None else "calibrate" if t["profile"] else "decisions")
            return t
        t.update(size=self.size("sortida", data.get("output")), srcSize=self.size("entrada", data.get("source")))
        t.update(self.quality(job, job, t))
        encoded = safe(job, job / "encode_state.json").exists() or t["align"] is not None
        t["cropsSeen"] = self.runs.reviewed(job) if encoded else self.runs.approved(job)
        if encoded and t["trim"]:
            t["step"] = "done" if t["align"] == "ok" else "encode"
        elif encoded:
            measured = t["vmaf"] or t["hdr4k"]
            t["step"] = "verify" if t["align"] != "ok" or not measured else "done" if t["cropsSeen"] and t["cropsDone"] else "crops"
        elif t["cropsSeen"] or t["patch"] or t["trim"]:
            t["step"] = "encode"
        elif samples or t["crf"] is not None:
            t["step"] = "crf"
        else:
            t["step"] = "calibrate" if t["profile"] else "decisions"
        t["verdict"] = verdict(t)
        if encoded and t["verdict"]["state"] != "publish":
            for reason in t["verdict"]["reasons"]:
                self.alert(job, reason, level="bad" if t["verdict"]["state"] == "reject" else "warn")
        auto = safe(job, job / "auto.log")
        last = tail(auto).splitlines()
        if failed and not run:
            self.alert(job, explain(failed), auto, "bad")
        elif (records and records[0]["tool"] == "auto" and records[0].get("code") is None and not records[0].get("stopped")
              and not run and not records[0].get("unknown") and last and not re.search("DONE|PAUSE", last[-1])):
            # Exit codes are lost when the app was closed, but the log says how far it got.
            self.alert(job, "El flux automàtic s’ha tallat a mitges. Torna’l a llançar: continua on era.", auto, "warn")
        elif last and "PAUSE: CRF" in last[-1] and not encoded and not t["cropsSeen"]:
            self.alert(job, "Mira els crops abans de confirmar el CRF.", auto)
        p = news(job, job)
        if p.get("error"):
            self.alert(job, "Ha fallat l’encode.", job / "encode.log", "bad")
            p = {}
        if run or p.get("live"):
            if run and run["tool"] not in ("encode", "auto", "chain", "patch", "trim"):
                p = {}
            self.live(job, run, p)
            stage = self.active[-1]["stage"]
            if stage in ("encode", "verify", "calibrate") or stage == "crops" and encoded:  # the crops of the samples come before
                t["step"] = stage
        elif p and not encoded:
            self.interrupted(job, job, p)
            t["cut"] = {k: p[k] for k in ("chunk", "chunks")} if p.get("chunk") and p["chunks"] else None
        return t

    def total(self, job, cfg):
        """Bytes of all the episodes."""
        try:
            return sum(path.stat().st_size for path in files(self.root, job, cfg)) or None
        except (Error, OSError, KeyError, TypeError):
            return None

    def interrupted(self, job, path, p):
        chunk = f" al chunk {p['chunk']} de {p['chunks']}" if p.get("chunk") and p["chunks"] else ""
        prefix = "" if job == path else f"{path.name}: "
        self.alert(job, f"{prefix}{'e' if prefix else 'E'}ncode interromput{chunk}.", path / "encode.log")

    def live(self, job, run, p, **fields):
        tool = run.get("tool", "encode")
        log = safe(job, job / run["log"]) if run.get("log") else None
        lines = tail(log).splitlines() if log else []
        active = dict(titleId=ident(job), ep=None, tool=tool, stage="encode" if p else tool,
                      external=not run.get("owned"), runId=run.get("id"), since=run.get("start"),
                      lastNews=None, chunk=None, chunks=None, frame=None, frames=None, fps=None, rate=None, total=None,
                      pct=None, eta=None, joining=False, waiting=False, done=None, expected=None,
                      etaAll=None, lastLine=None)
        active.update(fields)
        if tool == "auto" and not p:
            steps = re.findall(r"\] (calibrate|encode|verify|crops) ", tail(safe(job, job / "auto.log")))
            if steps:
                active["stage"] = steps[-1]
        active.update({k: v for k, v in p.items() if k in active})
        if lines and (mtime(log) or 0) > (active["lastNews"] or 0):
            active.update(lastNews=mtime(log), lastLine=lines[-1][-200:])
        news = active["lastNews"] or active["since"]
        # Only an encode writes all the time: one 4K calibration sample is minutes of silence.
        active["stale"] = news is None or time.time() - news > (90 if active["stage"] == "encode" else 1800)
        self.active.append(active)

    def series(self, job, cfg, t, run):
        log = safe(job, job / "series.log")
        lines = tail(log).splitlines()
        last = lines[-1].split("] ", 1)[-1] if lines else ""
        failure = re.match(r"(.+?): STOP,", last)
        waiting = "waiting for more sources" in last
        running = series_locked(job) or run.get("tool") == "series"
        steps = re.findall(r"\] (\S+): (encode|verify|FLAC|E-AC-3|SRT)", "\n".join(lines))
        ep, stage = steps[-1] if steps and running and not waiting else (None, None)
        t.update(expected=cfg.get("expected"), cropsSeen=self.runs.approved(job), stopPending=safe(job, job / "STOP").exists(), episodes=[])
        if failure:
            self.alert(job, f"{failure[1]}: ha fallat el procés de la sèrie.", log, "bad")
        if t["stopPending"]:
            msg = "S’aturarà en acabar l’episodi." if running else "Treu el fitxer STOP per reprendre la sèrie."
            self.alert(job, msg, log)
        rows = {r["ep"]: r for r in self.load(job, job / "series_summary.json", [])}
        paths = {d.name: d for d in children(safe(job, job / "episodes")) if d.is_dir()}
        names = paths.keys() | rows.keys()
        if failure:
            names.add(failure[1])
        current = {}
        missing, low, bad, unseen, unmeasured, loss = [], [], [], [], [], []
        approved = self.runs.seen_episodes(job)
        for name in sorted(names, key=natural):
            path, row = paths.get(name), rows.get(name, {})
            item = dict(ep=name, state="done" if row else "pending", size=None, align=None,
                        cropsDone=False, cropsSeen=False, cropsBad=False, sky=None, vmaf=scores(row))
            if row.get("size_gb") is not None:
                item["size"] = round(row["size_gb"] * 1e9)
            if path:
                data = self.load(job, path / "job.json", {})
                size = self.size("sortida", data.get("output") or row.get("output"))
                if size is not None:
                    item["size"] = size
                quality = self.quality(job, path, t, name)
                for key in ("align", "sky", "cropsDone", "cropsBad", "vmaf"):
                    item[key] = quality[key]
                ranking = path / "crops/crops.txt"
                item["cropsSeen"] = bool(item["cropsDone"] and name in approved and digest(ranking) == approved[name])
                if quality["align"] == "ok":
                    item["state"] = "done"
                if "bad" in (quality["align"], quality["dv"]):
                    item["state"] = "bad"
                    bad.append(name)
                p = news(job, path)
                if p.get("error"):
                    item["state"] = "failed"
                elif p.get("live") or name == ep:
                    item["state"] = "running"
                    if p:
                        current, ep, stage, running = p, name, "encode", True
                elif p and not row:
                    self.interrupted(job, path, p)
            if failure and name == failure[1] and item["state"] != "bad":
                item["state"] = "failed"
            if item["state"] == "done":
                if item["vmaf"] and item["vmaf"]["hmean"] < t["target"]:
                    item["state"] = "low"
                    low.append(name)
                elif not item["vmaf"] and not (path and hdr4k(path)):
                    unmeasured.append(name)
                if not item["cropsDone"]:
                    missing.append(name)
                elif item["cropsBad"]:
                    loss.append(name)
                elif not item["cropsSeen"]:
                    unseen.append(name)
            t["episodes"].append(item)
        done = sum(e["state"] in ("done", "low") for e in t["episodes"])
        if running or run:
            hours = [r["hours"] for r in rows.values() if (r.get("hours") or 0) >= .05]
            line = {}
            if running:  # its episodes, not something that runs for the whole of it
                line = dict(lastNews=mtime(log), lastLine=last or None, done=done, expected=t["expected"])
                if hours and t["expected"] is not None:
                    line["etaAll"] = statistics.mean(hours) * 3600 * max(0, t["expected"] - done)
            self.live(job, run, current, tool=run.get("tool", "series"), stage=stage or run.get("tool", "series"),
                      ep=ep, waiting=waiting, **line)
        reasons = []
        for label, episodes in (("Verificació fallida", bad), ("Hi has vist pèrdua", loss), ("Per sota de l’objectiu", low),
                                ("Sense VMAF sencer", unmeasured), ("Falten els crops", missing), ("Cal mirar els crops", unseen)):
            if episodes:
                reasons.append(f"{label}: " + (", ".join(episodes) if len(episodes) < 7 else f"{len(episodes)} episodis") + ".")
                self.alert(job, reasons[-1], log, "bad" if episodes is bad or episodes is loss else "warn")
        complete = t["expected"] is not None and done >= t["expected"]
        t["step"] = ("crops" if missing or unseen or loss else "done") if complete else "encode"
        if bad or loss:
            t["verdict"] = dict(state="reject", reasons=reasons)
        elif complete or reasons:
            t["verdict"] = dict(state="review", reasons=reasons) if reasons else dict(
                state="publish", reasons=["Tots els episodis alineats, amb la qualitat al nivell i els crops mirats."])

    def url(self, path):
        self.files[ident(path)] = path
        return "/api/v1/files/" + ident(path)

    def crop_items(self, job, ranking=None):
        ranking = safe(job, ranking or job / "crops/crops.txt")
        items = []
        for line in tail(ranking).splitlines():
            match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s+(\S+)\s+([^/\\:\s]+\.png)\s*", line)
            if not match:
                continue
            m, level, name = match.groups()
            try:
                file = safe(ranking.parent, ranking.parent / name)
            except Error:
                continue
            if file.is_file():
                # Sample crops record a local time, but the ID is the source second.
                sample = re.match(r"cal_crf[\d.]+_(\d+)_", name)
                stamp = re.search(r"(\d+(?:\.\d+)?)min", name)
                minute = float(stamp[1]) if stamp else None
                if sample:
                    minute = int(sample[1]) // 60
                frame = re.match(r"f(\d+)_", name)
                items.append(dict(m=float(m), level=level, url=self.url(file), minute=minute, frame=int(frame[1]) if frame else None))
        return items

    def detail(self, job):
        safe(self.root, job)
        self.alerts, self.active = [], []
        title = self.title(job)
        cfg = "series.json" if title["kind"] == "series" else "job.json"
        config = self.load(job, job / cfg, {})
        calibrations, crops, grids, logs = [], [], [], []
        for directory, dirs, names in job.walk():
            dirs[:] = sorted(d for d in dirs if not d.startswith("abans_") and not (directory / d).is_junction())
            rel = directory.relative_to(job)
            if directory.name == "samples":
                results = self.load(job, directory / "calibrate_results.json", [])
                scenes = self.load(job, directory / "scenes.json", {})
                calibrations.append(dict(dir=rel.parent.as_posix(), results=results, scenes=scenes or None))
            for name in sorted(names):
                if not (name.endswith(".log") or name == "gaps_all.txt"
                        or directory.name in ("crops", "comparacio_fosca")):
                    continue
                try:
                    path = safe(job, directory / name)
                except Error:
                    continue
                if path.suffix == ".log" or name == "gaps_all.txt":
                    self.logs[ident(path)] = path
                    logs.append(dict(id=ident(path), name=(rel / name).as_posix(), size=path.stat().st_size,
                                     mtime=mtime(path)))
                elif directory.name == "crops" and re.fullmatch(r"crops.*\.txt", name):
                    crops.append(dict(dir=rel.as_posix(), ranking=path.stem, rankingHash=digest(path),
                                      bad=digest(path) in self.runs.rejected(job), items=self.crop_items(job, path)))
                elif directory.name == "comparacio_fosca" and path.suffix == ".png":
                    minute = re.search(r"min(\d+)", name)
                    q = re.search(r"(\d+)pct", name)
                    grids.append(dict(url=self.url(path), minute=int(minute[1]) if minute else None,
                                      q=int(q[1]) if q else None, mode=path.stem.split("_")[-1]))
        encoded = mtime(job / "encode_state.json") or 0
        crops = [c for c in crops if c["ranking"] != "crops_moments"
                 or (mtime(job / c["dir"] / "crops_moments.txt") or 0) >= (mtime(job / c["dir"] / "../encode_state.json") or encoded)]
        logs.sort(key=lambda item: item["mtime"] or 0, reverse=True)
        scenes = next((c["scenes"] for c in calibrations if c["dir"] == "."), None)
        file = safe(job, job / cfg)
        return dict(title=title, config=config, fps=video_fps(job) if title["kind"] == "film" else None, rev=digest(file) if file.is_file() else None, scenes=scenes, calibrations=calibrations, crops=crops,
                    darkGrids=grids, logs=logs, runs=self.runs.records(job))
