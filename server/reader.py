"""Read the small workspace artifacts. No tools run here."""
import os
import re
import shutil
import statistics
import time
from pathlib import Path

from . import complaints, pair
from .base import Error, digest, glance, hdr4k, ident, read, safe
from .runs import WORKSHOPS, series_locked
from .scenes import about
from .sky import video_fps
from .serie import files
from .sources import seconds

ENCODES = ("encode", "auto", "chain", "series", "patch", "trim")
LEAD = 8  # packets at the start of a source that may decode to no frame (an open GOP), as encode.py allows
SAMPLE = 60  # seconds that calibrate.py encodes at each point

NAMES = dict(analyze="l’anàlisi", survey="l’anàlisi", elsewhere="la comparació de les pistes d’àudio", calibrate="el calibratge", auto="el flux automàtic", chain="el flux d’encode", encode="l’encode",
             verify="la verificació", crops="els crops", episodes="els crops dels episodis", moments="els crops dels moments", pair="la comparació dels dos CRF", series="la sèrie",
             patch="el retoc", trim="el tall")


def has_failed(tool):
    name = NAMES.get(tool, tool)
    return f"{'Han' if name.startswith('els ') else 'Ha'} fallat {name}"


STEP = dict(analyze="source", survey="source", elsewhere="decisions", calibrate="calibrate", encode="encode", patch="encode", trim="encode", verify="verify",
            crops="crops", episodes="crops", moments="crops", pair="crf")  # the step of a title that each tool does

RETRY = dict(decisions="La font no s’ha tocat. Torna-la a provar des de les decisions. No cal per continuar.",
             source="La font no s’ha tocat. Torna-la a analitzar, o passa a les decisions.",
             calibrate="Torna a calibrar: les mostres ja mesurades s’aprofiten.",
             verify="L’encode ja està fet i no es perd. Torna’l a verificar.",
             crops="L’encode ja està fet i no es perd. Torna a fer els crops.")

# What encode.py says when it stops -> why, and what a person can do. The first that fits.
KEPT = "Els chunks acabats es conserven."
REMEDIES = (
    (r"No space left on device|not enough space on the disk", f"El disc s’ha omplert. Allibera espai i reprèn l’encode. {KEPT}"),
    (r"there is already a file at", f"A sortida ja hi ha un fitxer amb aquest nom, i no s’ha tocat: pot ser un encode bo. Mira què és abans de decidir res. {KEPT}"),
    (r"dovi_tool is not installed", "La font té Dolby Vision i falta el programa dovi_tool. Instal·la’l i torna-ho a provar: encara no s’ha encodat res."),
    (r"encoded with other settings", "Els chunks que hi ha són d’unes altres decisions. Torna a posar les d’abans, o recicla a mà la carpeta chunks per començar de nou."),
    (r"were set aside", "Algun chunk havia perdut frames i s’ha apartat. Reprèn-lo: només es refarà el que falta."),
    (r"finished file stays at", "L’encode està acabat, però no s’ha pogut deixar a sortida. Mira si hi ha espai i si la carpeta es pot escriure, i reprèn l’encode."),
)


def room(log):
    """Whether the disk is why, as far as its free space can tell now."""
    free = shutil.disk_usage(log.parent).free / 1e9
    return f"Al disc només queden {free:.0f} GB: allibera espai i reprèn l’encode." if free < 20 else "Al disc hi ha espai: reprèn l’encode."


def kept(folder):
    """Whether an encode that stopped left whole chunks to go on from."""
    return any(not path.name.endswith(".tmp.mkv") for path in children(folder / "chunks", "chunk_*.mkv"))


def spoiled(log, run):
    """Where a source that is cut or damaged stops giving frames ("m:ss"), or None. encode.py ends there with no error in its log: FFmpeg
    made a chunk without a frame, and counting them is what failed."""
    said = tail(log).rsplit("] Source ", 1)[-1]
    chunk = re.findall(r"Chunk (\d+)/\d+: frames (\d+)-", said)
    fps = re.search(r": (\d+(?:\.\d+)?) fps,", said[:300])
    if run and chunk and fps and not re.search(r"^\[[\d:]+\] ERROR", said, re.M):
        if re.search(r"in count_packets\b", tail(run)) and f"chunk_{int(chunk[-1][0]) - 1:03d}.mkv.tmp.mkv" in tail(run):
            seconds = int(int(chunk[-1][1]) / float(fps[1]))
            return f"{seconds // 60}:{seconds % 60:02d}"


def remedy(log, run=None):
    """Why an encode stopped and what to do, from its log and from what its run printed."""
    text = reason(log, run)
    return text if kept(log.parent) else text.replace(KEPT, "").replace("  ", " ").replace("reprèn l’encode", "torna-ho a provar").replace("reprendre’l", "tornar-ho a provar").strip()


def reason(log, run):
    if at := spoiled(log, run):
        return (f"La font sembla tallada o malmesa: a partir de {at}, com a molt tard, ja no en surt cap frame. Torna-la a copiar i a analitzar. "
                "Abans de tornar a encodar, recicla a mà la carpeta chunks: l’últim chunk fet pot estar incomplet.")
    said = tail(log).rsplit("] Source ", 1)[-1]
    error = (re.findall(r"^\[[\d:]+\] ERROR:? *(.+)", said, re.M) or [""])[-1]
    for pattern, text in REMEDIES:
        if re.search(pattern, error) or run and re.search(pattern, tail(run)):
            return text
    failed, begun = re.match(r"ffmpeg failed on chunk (\d+)", error), re.findall(r"Chunk (\d+)/\d+:", said)
    if failed or begun and not error and "Joined video" not in said:  # without an error: encode.py itself was stopped
        return f"S’ha aturat al chunk {int(failed[1]) + 1 if failed else begun[-1]}. {KEPT} {room(log)} Si torna a fallar al mateix lloc, mira’n el registre."
    return f"{KEPT} Mira’n el registre abans de reprendre’l."


def explain(text):
    """What auto.py says when it stops, for a person."""
    if match := re.fullmatch(r"(\w+) failed, stopping", text):
        return f"{has_failed(match[1])} i el flux automàtic d’aquest títol s’ha aturat."
    if text.startswith("interlaced source"):
        return "La font és entrellaçada i aquest flux no desentrellaça."
    if text.startswith("crop not consistent"):
        return "El retall no és igual a tota la pel·lícula: tria’l a les decisions."
    if text.startswith("no CRF"):
        return "Cap CRF de 18 o més arriba a l’objectiu. Mira els crops i decideix."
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
    if title.get("absent"):
        return result("pending", "El fitxer final ja no és a sortida. Si l’has mogut tu, no cal que facis res.")
    if title.get("trim"):  # nothing to measure or compare: it is a copy, but for the few frames beside each cut
        return result("publish", "Les unions són correctes. La resta és una còpia de l’encode.") if title["align"] else result(
            "pending", "Encara no s’ha tallat.")
    if not title["align"]:
        return result("pending", "Falta verificar l’alineament.")
    scores = title["vmaf"] or {}
    blocks = (scores.get("per30") or [])[:-1]  # Omit short credits block.
    mean, target = scores.get("hmean"), title["target"]
    why = list(title.get("doubts") or [])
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


def doubts(check):
    """What verify.py measured and only wrote down: an encode that is not as long as its source, or does not start with it."""
    why = []
    source, encode = check.get("packets_src"), check.get("packets_enc")
    if source is not None and encode is not None and not 0 <= source - encode <= LEAD:
        n = lambda x: f"{x:,}".replace(",", ".")
        why.append(f"L’encode té {n(encode)} frames i la font {n(source)}: {'hi falta un tros' if encode < source else 'en té de més'}.")
    first, start = check.get("first_pts_src"), check.get("first_pts_enc")
    if first is not None and start is not None and abs(start - first) > .002:
        why.append(f"La imatge comença {abs(start - first) * 1000:.0f} ms {'després' if start > first else 'abans'} que a la font. Comprova que el so hi vagi a l’hora.")
    return why


def absent(output):
    """Whether a finished file is not where it was made. None: nobody wrote down where."""
    return not os.path.isfile(output) if output else None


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
    if re.search(r"^\[[\d:]+\] ERROR", current, re.M):  # the name of the source is in the log too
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


def tried(job, crf):
    """Whether the samples of this CRF were compared with the source: what a person looks at before a yes."""
    return crf is not None and any((folder / f"crops/crops_samples_crf{crf:g}.txt").is_file() or pair.rankings(folder, crf) for folder in (job, *job.glob("calib*")))


def remaining(p):
    """Share of an encode that is still to do, or None. The chunk where it was cut starts again."""
    if p.get("joining"):
        return 0
    if not p.get("chunk") or not p["chunks"]:
        return None
    if p["total"]:
        return p["frames"] / p["total"] if p["chunk"] == p["chunks"] else 1 - (p["chunk"] - 1) * p["frames"] / p["total"]
    return 1 - (p["chunk"] - 1) / p["chunks"]


def pace(rows):
    """Seconds an episode takes, from those that are done. A row of a moment only read back what was there."""
    hours = [r["hours"] for r in rows if (r.get("hours") or 0) >= .05]
    return statistics.mean(hours) * 3600 if hours else None


def news(job, path):
    """The progress of `path`, a title or an episode of it. What an encode of ours wrote before it ended is not somebody else at work."""
    p = progress(path)
    if p.get("live"):
        runs = ((record, read(record, {})) for record in children(job / "lab_runs", "*.json"))
        if any(r.get("tool") in ENCODES and (r.get("stopped") or r.get("gone") or r.get("code") is not None)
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


def group(config):
    """The release group that a title's own file names end with, or None."""
    names = [config.get("output"), config.get("output_dir"), *(pair[-1] for pair in config.get("rename") or [] if pair)]
    found = (re.search(r"(?:\]|\b(?:x26[45]|AV1))-(\w+)(?:\.mkv)?$", str(name or "")) for name in names)
    return next((m[1] for m in found if m), None)


def converting(lines):
    """Whether the tracks that go to FLAC are being made now, before the encode (lossless.py)."""
    said = [line for line in lines if line.startswith("FLAC: ")]
    return bool(said) and said[-1].startswith("FLAC: tracks")


def comparing(job, run):
    """(which, of how many, episode) whose crops a run is making after a series, or None."""
    found = re.findall(r"(?m)^Crops (\d+)/(\d+) (.+?)\s*$", tail(safe(job, job / run["log"]))) if run.get("tool") in ("series", "episodes") else None
    return found and (int(found[-1][0]), int(found[-1][1]), found[-1][2])


def natural(name):
    return [int(s) if s.isdigit() else s for s in re.split(r"(\d+)", name)]


class Reader:
    def __init__(self, root, runs, sky):
        self.root, self.runs, self.sky = root, runs, sky
        self.logs, self.files, self.known, self.heard = {}, {}, {}, {}

    def snapshot(self):
        with glance():
            return self.scan()

    def scan(self):
        self.alerts, self.active = [], []
        titles = []
        for job in children(safe(self.root, self.root / "jobs")):
            if not job.is_dir():
                continue
            try:
                job.name.encode()
            except UnicodeEncodeError:  # Linux allows it, but no answer can carry that name
                self.alerts.append(dict(titleId=None, level="warn", text="Hi ha una carpeta a jobs amb un nom que no es pot llegir. Canvia-li el nom."))
                continue
            try:
                titles.append(self.title(job))
            except (Error, OSError, TypeError, KeyError, ValueError, AttributeError):
                self.alert(job, "No s’han pogut llegir totes les dades.")
                titles.append(self.empty(job, "other"))
        return dict(titles=titles, alerts=self.alerts, active=self.active)

    def alert(self, job, text, log=None, level="warn", **more):
        row = dict(titleId=ident(job), level=level, text=text, **more)
        if log and log.is_file():
            row["logId"] = ident(log)
            self.logs[ident(log)] = log
        self.alerts.append(row)

    def failure(self, job, tool, log, text=None):
        """A tool of a film ended badly: at which step, and what can be done."""
        encoded = safe(job, job / "encode_state.json").exists()
        check = read(safe(job, job / "verify_result.json"), {})
        wrong = check.get("alignment_bad") or check.get("dolby_vision_bad")
        if tool == "chain":  # it does all the steps: the first one without its result is the one that failed
            tool = "encode" if not encoded else "verify" if not check or wrong else "crops"
        step = STEP.get(tool)
        if tool == "crops" and not encoded:  # those of the samples
            step = "crf"
        more = dict(step=step) if step else {}
        if step == "encode":
            more.update(help=remedy(safe(job, job / "encode.log"), log), kept=kept(job) and not spoiled(safe(job, job / "encode.log"), log))
        elif step == "verify" and wrong:
            more["help"] = "El vídeo no quadra amb la font, i tornar-lo a verificar donarà el mateix. Mira’n el registre."
        elif step:
            more["help"] = RETRY.get(step, "Torna a fer la comparació." if tool == "pair" else "Torna a fer els crops de les mostres.")
        self.alert(job, text or f"{has_failed(tool)}.{'' if step else ' Mira’n el registre.'}", log, "bad", **more)

    def complaints(self, job, records):
        """FFmpeg found the source damaged while it was encoded. Nothing is said when it did not: it does not see everything."""
        logs, paths = [], []
        for r in reversed(records):  # the oldest first: a chunk that is encoded again leaves behind what was said of it
            if r["tool"] in ("encode", "auto", "chain", "series") and r.get("log"):
                log = safe(job, job / r["log"])
                try:
                    logs.append(self.heard.setdefault(log, complaints.Log()).update(log))
                    paths.append(log)
                except OSError:
                    continue
        if spots := complaints.spots(logs):
            self.alert(job, complaints.text(spots), paths[spots[0][2]], spots=[dict(ep=ep, t=int(at)) for ep, at, _ in spots],
                       help="Quan l’encode estigui fet, mira aquell moment i compara’l amb la font. FFmpeg no ho nota tot: pot haver-hi altres trossos malmesos.")

    def unchanged(self, path, make, *beside):
        """make(), again only when one of these files has changed. What was written just now may change again with the same date."""
        try:
            stamps = [(s.st_ino, s.st_size, s.st_mtime_ns) for s in map(os.stat, (path, *beside))]
        except OSError:
            self.known.pop(path, None)
            return make()
        found = self.known.get(path)
        if found and found[0] == stamps:
            return found[1]
        value = make()
        if time.time() - max(s[2] for s in stamps) / 1e9 > 2:
            self.known[path] = stamps, value
        return value

    def load(self, job, path, default):
        try:
            path = safe(job, path)
            data = self.unchanged(path, lambda: read(path, default))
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
        return dict(doubts=doubts(check), align=align, dv=dv, sky=sky, vmaf=vmaf, cropsDone=crops,
                    cropsBad=crops and digest(ranking) in self.runs.rejected(job),
                    ssimu2=dict(mean=ss.get("mean"), p5=ss.get("p5")) if ss else None)

    @staticmethod
    def empty(job, kind):
        return dict(id=ident(job), name=job.name, kind=kind, gone=False, mtime=mtime(job), profile=None,
                    crf=None, target=95, step=None, size=None, srcSize=None, vmaf=None, ssimu2=None,
                    align=None, dv=None, hdr4k=None, cropsDone=False, cropsSeen=False, cropsBad=False,
                    verdict=dict(state="pending", reasons=[]), sky=None, cut=None, patch=None, trim=None, group=None)

    def title(self, job):
        series = safe(job, job / "series.json").exists()
        film = any(safe(job, job / name).exists() for name in ("job.json", "encode.log", "encode_state.json"))
        samples = safe(job, job / "samples").is_dir() or any(children(job, "calib*"))
        kind = "series" if series else "film" if film else "calibration" if samples else "other"
        t = self.empty(job, kind)
        records = self.runs.records(job)
        for r in records:
            if r["tool"] in WORKSHOPS and r["running"]:
                path = safe(job, job / WORKSHOPS[r["tool"]] / (r["id"] + ".json"))
                status = read(path, {})
                self.live(job, r, {}, stage=status.get("stage", "Començant"),
                          pct=status.get("pct"), lastNews=mtime(path))
        records = [r for r in records if r["tool"] not in WORKSHOPS]
        if kind == "other":
            return t
        cfg = self.load(job, job / ("series.json" if series else "job.json"), {})
        data = cfg.get("job", {}) if series else cfg
        t.update(profile=data.get("profile"), crf=data.get("crf"), target=cfg.get("vmaf_target", 95),
                 hdr4k=hdr4k(job) if cfg and not series else data.get("hdr4k"), group=group(cfg))
        run = next((r for r in records if r.get("running")), {})
        failed = tail(safe(job, job / "auto.log")).splitlines()[-1:]
        if records and (mtime(job / "auto.log") or 0) < records[0]["start"]:
            failed = None  # An older error: what ran last is what counts.
        failed = failed[0].split("ERROR: ", 1)[1] if failed and "ERROR: " in failed[0] else None
        if records and records[0].get("code") and not records[0].get("stopped") and not failed:
            r = records[0]
            log = safe(job, job / r["log"])
            if r["tool"] == "chain" and "Dolby Vision rehearsal FAILED" in tail(log):
                self.alert(job, "Ha fallat l’assaig de Dolby Vision, i l’encode no ha començat.", log, "bad", step="encode",
                           help="No s’ha perdut res. Mira’n el registre abans de tornar-ho a provar.")
            elif r["tool"] in ("auto", "chain") and "\nFLAC: FAILED" in tail(log):
                self.alert(job, "No s’ha pogut passar l’àudio a FLAC, i l’encode no ha començat.", log, "bad", step="encode",
                           help="La font no s’ha tocat. Torna-ho a provar, o desmarca el FLAC a les decisions i la pista es copiarà tal com és.")
            elif r["tool"] != "series" or not re.search(r": STOP,.*$", tail(safe(job, job / "series.log"))):  # the series says it better
                self.failure(job, r["tool"], log)
        self.complaints(job, records)
        t.update(patch=about(data, self.root), trim=about(data, self.root, "trim"))
        if series:
            self.series(job, cfg, t, run, records)
            if not t["episodes"]:  # still being prepared: the same steps as a film
                t["srcSize"] = self.total(job, cfg)
                t["step"] = ("calibrate" if run.get("tool") == "calibrate" else "encode" if t["cropsSeen"]
                             else "crf" if samples or t["crf"] is not None else "calibrate" if t["profile"] else "decisions")
            return t
        t.update(size=self.size("sortida", data.get("output")), srcSize=self.size("entrada", data.get("source")))
        t.update(self.quality(job, job, t))
        encoded = safe(job, job / "encode_state.json").exists() or t["align"] is not None
        t["absent"] = encoded and absent(data.get("output"))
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
        gone = t.pop("absent")
        del t["doubts"]
        if encoded and t["verdict"]["state"] != "publish" and (not gone or t["verdict"]["state"] == "reject"):
            for reason in t["verdict"]["reasons"]:
                self.alert(job, reason, level="bad" if t["verdict"]["state"] == "reject" else "warn")
        p = news(job, job)
        told = failed or any(a["titleId"] == t["id"] and a.get("step") == "encode" for a in self.alerts)  # it failed: that says more than a cut
        if p and not told and (gone or not encoded) and not (run or p.get("live") or p.get("error")):  # the old results stay while it is encoded again
            if gone:
                t["step"] = "encode"
            left = remaining(p)
            secs = left and (left * p["total"] / p["fps"] if p["total"] and p["fps"] else (work(job, data) or 0) * left)
            t["cut"] = self.cut(job, records, p["lastNews"], chunk=p["chunk"], chunks=p["chunks"], left=left, secs=secs or None, crops=tried(job, t["crf"]))
        auto = safe(job, job / "auto.log")
        last = tail(auto).splitlines()
        if failed and not run:
            tool = re.fullmatch(r"(\w+) failed, stopping", failed)
            if tool:
                logs = [job / r["log"] for r in records[:1]] + [job / "encode.log"] * (tool[1] == "encode")  # auto.log only says which tool failed
                self.failure(job, tool[1], next((log for log in logs if safe(job, log).is_file()), auto), explain(failed))
            else:
                self.alert(job, explain(failed), auto, "bad", **{"step": "crf"} if failed.startswith("no CRF") else {})
        elif (not t["cut"] and records and records[0]["tool"] == "auto" and records[0].get("code") is None and not records[0].get("stopped")
              and not run and not records[0].get("unknown") and last and not re.search("DONE|PAUSE", last[-1])):
            # Exit codes are lost when the app was closed, but the log says how far it got.
            self.alert(job, "El flux automàtic s’ha tallat a mitges. Torna’l a llançar: continua on era.", auto, "warn")
        elif last and "PAUSE: CRF" in last[-1] and not encoded and not t["cropsSeen"]:
            self.alert(job, "Mira els crops abans de confirmar el CRF.", auto)
        if p.get("error"):
            if not run and not any(a["titleId"] == t["id"] and a.get("step") == "encode" for a in self.alerts):
                self.failure(job, "encode", job / "encode.log")
            p = {}
        if run or p.get("live"):
            if run and run["tool"] not in ("encode", "auto", "chain", "patch", "trim"):
                p = {}
            self.live(job, run, p)
            stage = self.active[-1]["stage"]
            if stage in ("encode", "verify", "calibrate") or stage == "crops" and encoded:  # the crops of the samples come before
                t["step"] = stage
        return t

    def total(self, job, cfg):
        """Bytes of all the episodes."""
        try:
            return sum(path.stat().st_size for path in files(self.root, job, cfg)) or None
        except (Error, OSError, KeyError, TypeError):
            return None

    @staticmethod
    def cut(job, records, at, hand=False, **fields):
        """An encode that began and neither ended nor failed. `at` = its last sign of life, `hand` = somebody stopped it."""
        hand = hand or any(r.get("stopped") and r["tool"] in ENCODES and (mtime(job / "lab_runs" / (r["id"] + ".json")) or 0) >= at for r in records)
        return dict(dict(ep=None, chunk=None, chunks=None, left=None, secs=None, missing=None), at=at, hand=hand, **fields)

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
        if tool == "chain" and lines and "] Dolby Vision rehearsal: " in lines[-1]:
            active["stage"], p = "rehearse", {}  # an encode that was cut may have left its progress there
            seen = read(job / "dv_rehearsal" / "read.json", {}) if "reading" in lines[-1] else {}
            if seen.get("pct"):
                active["pct"], spent = seen["pct"], time.time() - seen["start"]
                active["eta"] = spent * (1 / seen["pct"] - 1) if spent > 10 else None
        if tool == "elsewhere" and (said := [line for line in lines if line.startswith("== ")]):
            active["pct"] = float(said[-1][3:])
            if at := re.findall(r"(?m)^Comparing track \d+ \((\d+)/(\d+)\)", "\n".join(lines)):
                active["done"], active["expected"] = int(at[-1][0]) - 1, int(at[-1][1])
        if tool in ("auto", "chain") and converting(lines):
            active["stage"], p = "FLAC", {}
        active.update({k: v for k, v in p.items() if k in active})
        if lines and (mtime(log) or 0) > (active["lastNews"] or 0):
            active.update(lastNews=mtime(log), lastLine=lines[-1][-200:])
        news = active["lastNews"] or active["since"]
        # Only an encode writes all the time: one 4K calibration sample is minutes of silence.
        active["stale"] = news is None or time.time() - news > (90 if active["stage"] == "encode" else 1800)
        self.active.append(active)

    def series(self, job, cfg, t, run, records):
        log = safe(job, job / "series.log")
        lines = tail(log).splitlines()
        last = lines[-1].split("] ", 1)[-1] if lines else ""
        failure = re.match(r"(.+?): STOP,", last)
        waiting = "waiting for more sources" in last
        running = series_locked(job) or run.get("tool") == "series"
        steps = re.findall(r"\] (\S+): (encode|verify|FLAC|E-AC-3|SRT)", "\n".join(lines))
        crops = comparing(job, run)
        waiting = waiting and not crops
        ep, stage = steps[-1] if steps and running and not waiting and not crops else (None, None)
        t.update(expected=cfg.get("expected"), cropsSeen=self.runs.approved(job), stopPending=safe(job, job / "STOP").exists(), episodes=[])
        if failure:
            name, why = failure[1], last[failure.end():].strip()
            what, todo = ("l’encode", remedy(safe(job, job / "episodes" / name / "encode.log"), safe(job, job / records[0]["log"]) if records else None)) if why.startswith("encode failed") else (
                "la verificació", "El vídeo no quadra amb la font. Mira’n el registre abans de reprendre la sèrie.") if why.startswith("verify failed") else (
                "la comprovació de les pistes", "No són com les del primer episodi. Mira’n el registre abans de reprendre la sèrie.") if why.startswith("track layout") else (
                "la preparació de l’àudio o dels subtítols", "Mira’n el registre abans de reprendre la sèrie.")
            self.alert(job, f"{name}: ha fallat {what}, i la sèrie s’ha aturat.", log, "bad", help=todo)
        if t["stopPending"]:
            msg = "S’aturarà en acabar l’episodi." if running else f"Esborra el fitxer STOP de {Path('jobs', job.name)} per reprendre la sèrie."
            self.alert(job, msg, log)
        rows = {r["ep"]: r for r in self.load(job, job / "series_summary.json", [])}
        paths = {d.name: d for d in children(safe(job, job / "episodes")) if d.is_dir()}
        names = paths.keys() | rows.keys()
        if failure:
            names.add(failure[1])
        current, halves = {}, []
        missing, low, bad, unseen, unmeasured, loss, odd, gone, rest = [], [], [], [], [], [], [], [], []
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
                if size:
                    item["size"] = size
                quality = self.quality(job, path, t, name)
                for key in ("align", "sky", "cropsDone", "cropsBad", "vmaf"):
                    item[key] = quality[key]
                ranking = path / "crops/crops.txt"
                item["cropsSeen"] = bool(item["cropsDone"] and name in approved and digest(ranking) == approved[name])
                item["state"] = "done" if quality["align"] == "ok" else "pending"  # a row of the summary is no proof of what is there now
                away = item["state"] == "done" and absent(data.get("output") or row.get("output"))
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
                elif p and (away or not row):
                    halves.append((p["lastNews"], name))
            if failure and name == failure[1] and item["state"] != "bad":
                item["state"] = "failed"
            if item["state"] == "done":
                if path and away:
                    gone.append(name)
                if path and quality["doubts"]:
                    odd.append(name)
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
            if item["state"] in ("pending", "running", "failed"):
                rest.append(name)
            t["episodes"].append(item)
        done = sum(e["state"] in ("done", "low") for e in t["episodes"])
        if running or run:
            line = {}
            if running:  # its episodes, not something that runs for the whole of it
                line = dict(lastNews=mtime(log), lastLine=last or None, done=done, expected=t["expected"])
                if pace(rows.values()) and t["expected"] is not None:
                    line["etaAll"] = pace(rows.values()) * max(0, t["expected"] - done)
            if crops:  # the encodes are over
                stage, ep = "crops", crops[2]
                line.update(done=crops[0] - 1, expected=crops[1], pct=(crops[0] - 1) / crops[1], etaAll=None)
            self.live(job, run, current, tool=run.get("tool", "series"), stage=stage or run.get("tool", "series"),
                      ep=ep, waiting=waiting, **line)
        reasons = []
        named = lambda label, episodes: f"{label}: " + (", ".join(episodes) if len(episodes) < 7 else f"{len(episodes)} episodis") + "."
        for label, episodes in (("Verificació fallida", bad), ("Hi has vist pèrdua", loss), ("El vídeo no fa la llargada de la font o no comença igual", odd), ("Per sota de l’objectiu", low),
                                ("Sense VMAF sencer", unmeasured), ("Falten els crops", missing), ("Cal mirar els crops", unseen)):
            if episodes:
                reasons.append(named(label, episodes))
                if (episodes is missing or episodes is unseen) and (running or crops):  # they come at the end, and nobody can approve them until then
                    continue
                self.alert(job, reasons[-1], log, "bad" if episodes is bad or episodes is loss else "warn")
        enough = t["expected"] is not None and done >= t["expected"]
        complete = enough and not rest  # one more than expected counts too
        t["step"] = ("crops" if missing or unseen or loss else "done") if complete else "encode"
        began = steps[-1][0] if steps and steps[-1][0] not in rows else None
        at, half = max([*halves, (mtime(log) or 0, began)], key=lambda half: half[0])
        if at and t["episodes"] and not (running or complete or any(e["state"] in ("failed", "bad") for e in t["episodes"])):
            left = max(len(rest), t["expected"] - done) if t["expected"] else None
            t["cut"] = self.cut(job, records, at, "STOP file found" in last, ep=half or began, missing=left, crops=tried(job, t["crf"]),
                                secs=left and pace(rows.values()) and left * pace(rows.values()))
        if bad or loss:
            t["verdict"] = dict(state="reject", reasons=reasons)
        elif enough and rest:
            t["verdict"] = dict(state="pending", reasons=[named("Encara no estan acabats", rest), *reasons])
        elif gone:
            t["verdict"] = dict(state="pending", reasons=[named("El fitxer final ja no és a sortida", gone) + " Si l’has mogut tu, no cal que facis res.", *reasons])
        elif complete or reasons:
            t["verdict"] = dict(state="review", reasons=reasons) if reasons else dict(
                state="publish", reasons=["Tots els episodis alineats, amb la qualitat al nivell i els crops mirats."])

    def url(self, path):
        self.files[ident(path)] = path
        return "/api/v1/files/" + ident(path)

    def crop_items(self, job, ranking=None):
        ranking = safe(job, ranking or job / "crops/crops.txt")
        return self.unchanged(ranking, lambda: self.read_crops(ranking), ranking.parent)

    def read_crops(self, ranking):
        items = []
        for line in tail(ranking).splitlines():
            match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s+(\S+)\s+(?:(\d+\.\d+)\s+(\d+\.\d+)\s+)?([^/\\:\s]+\.png)\s*", line)
            if not match:
                continue
            m, level, first, second, name = match.groups()
            try:
                file = safe(ranking.parent, ranking.parent / name)
            except Error:
                continue
            if file.is_file():
                # Sample crops record a local time, but the ID is the source second.
                sample = re.match(r"(?:cal|pair_crf[\d.]+)_crf[\d.]+_(\d+)_", name)
                stamp = re.search(r"(\d+(?:\.\d+)?)min", name)
                minute = float(stamp[1]) if stamp else None
                if sample:
                    minute = int(sample[1]) // 60
                frame = re.match(r"f(\d+)_", name)
                items.append(dict(m=float(m), level=level, url=self.url(file), minute=minute, frame=int(frame[1]) if frame else None,
                                  **(dict(each=[float(first), float(second)]) if first else {})))  # of a comparison of two CRFs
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
