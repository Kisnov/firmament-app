"""Supervised launches, approvals and what may run now."""
from contextlib import contextmanager
from importlib import import_module
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid

from tools import programs

from . import elsewhere, pair, scenes, serie, sound
from .base import Busy, Error, digest, hdr4k, read, require, restore, safe, toolbox, write
from .system import in_job, launch, lock, process, unlock
from .sources import probe, uhd_hdr, validate_mux

WORKSHOPS = dict(audio="audio_sync", tracks="tracks")  # those with a worker of their own, and the folder where it says how it goes
OURS = dict(series="season", auto="lossless", **{name: name for name in ("chain", "elsewhere", "episodes", "moments", "pair", "patch", "survey", "trim")})  # tools whose script is here, not in the toolbox
FIXED = 3  # samples of calibrate.py when it does not choose them itself (no scenes.json)


def series_locked(job):
    path = safe(job, job / "series.lock")
    if not path.exists():
        return False
    try:
        with path.open("rb") as f:
            lock(f)
            unlock(f)
        return False
    except OSError:
        return True


def crf(value):
    require(type(value) in (float, int) and 0 < value <= 63 and float(f"{value:g}") == value)
    return f"{value:g}"


def config(job):
    series = safe(job, job / "series.json").exists()
    path = safe(job, job / ("series.json" if series else "job.json"))
    data = read(path)
    require(isinstance(data, dict) and (not series or isinstance(data.get("job"), dict)), "Falta la configuració.")
    return path, data, data["job"] if series else data


def check_settings(cfg, job=None):
    require(cfg.get("profile") in ("digital", "film", "anim2d", "anim3d", "av1_anim", "av1_film"),
            "Cal triar un perfil compatible.")
    require(not cfg.get("crop") or re.fullmatch(r"\d+:\d+:\d+:\d+", str(cfg["crop"])))
    require(not cfg.get("extra_vf") and not cfg.get("x265_params") and not cfg.get("svtav1_params"),
            "Revisa els paràmetres personalitzats a mà.")
    require(all(type(i) is int and i >= 0 for i in cfg.get("flac_tids") or []))
    validate_mux(cfg, job)


def check_tree(folder):
    for directory, dirs, files in folder.walk(on_error=lambda exc: require(False, "Carpeta inaccessible.")):
        for name in dirs + files:
            path = directory / name
            require(not (path.is_symlink() or path.is_junction()), "Hi ha un enllaç dins la carpeta.")


def free(output):
    """What an old encode.py left half written when its mux was cut looks like this too. The app does not touch it: it could be a good file."""
    require(not output.exists(), f"A sortida ja hi ha «{output.name}» i no se sap que sigui un encode acabat d’aquest títol. Si és un fitxer a mitges "
            "d’un encode tallat, treu-lo d’allà i torna-ho a llançar: els trossos ja fets es conserven.", 409)


def check_dolby(root, cfg, meta):
    """encode.py needs dovi_tool at the end, after hours. A workspace with its own tools knows where it has its own."""
    if (meta.get("dovi") and not cfg["profile"].startswith("av1") and cfg.get("dolby_vision", True)
            and toolbox(root) != safe(root, root / "tools")):
        require(programs.find("dovi_tool"), "La font té Dolby Vision i falta el programa dovi_tool. Baixa’l de "
                f"github.com/quietvoid/dovi_tool/releases i posa’l a {programs.OWN or 'una carpeta del PATH'}.", 409)


def check_series(root, job, data):
    require(not (job / "STOP").exists(), f"Esborra el fitxer STOP de {Path('jobs', job.name)} abans de reprendre la sèrie.", 409)
    for override in [{}, *data.get("overrides", {}).values()]:
        cfg = {**data["job"], **override.get("job", {})}
        require(cfg.get("crf") == data["job"]["crf"])
        check_settings(cfg)
        for key in ("flac_tids", "eac3_tids", "srt_fix_tids"):
            require(all(type(i) is int and i >= 0 for i in override.get(key, data.get(key, []))))
        require(re.fullmatch(r"\d+k", override.get("eac3_bitrate", data.get("eac3_bitrate", "640k"))))
    full = data.get("full_vmaf", True)
    episodes = serie.plan(root, job, data)
    for ep, path, dest in episodes:
        finished = (job / "episodes" / ep / "encode_state.json").is_file() and dest.is_file()  # as series.py says it
        if not finished:
            free(dest)
        meta = probe(path) if full or not finished else {}
        if full:
            require(not uhd_hdr(meta), "A series.json, posa full_vmaf a false: una sèrie 4K HDR no es mesura sencera.", 409)
        if not finished:
            check_dolby(root, data["job"], meta)
    if "sample" in data:  # decided in the form: series.py would find out at that episode, days later
        require(serie.agrees(data, [path for _, path, _ in episodes]),
                "Les pistes d’algun episodi ja no són les que vas decidir. Repassa les decisions.", 409)
    # series.py would otherwise discover unprobed sources on its next rescan.
    if full:
        require(episodes and len(episodes) >= data.get("expected", 0),
                "Falten fonts per comprovar si la sèrie és 4K HDR.", 409)


class Runs:
    def __init__(self, root, state, launcher=None):
        self.root, self.state = Path(root), Path(state)
        self.launcher = launcher or launch
        self.children = {}
        self.in_job = in_job()
        self.lock = threading.Lock()
        self.marks = threading.Lock()
        self.approvals = safe(self.state, self.state / "approvals.json")
        self.lost = []  # alerts about state files that could not be read
        self.answers()

    @contextmanager
    def guard(self):
        self.state.mkdir(parents=True, exist_ok=True)
        with self.lock, (self.state / "launch.lock").open("a+b") as f:
            try:
                lock(f)
            except OSError:
                raise Busy("Hi ha una altra operació en curs.")
            yield

    def answers(self):
        """What the person said of each title. Damaged = nothing is approved."""
        return restore(self.approvals, {}, "el fitxer de les teves aprovacions", self.lost)

    def mark(self, path, **fields):
        """How a run ended, in its record. If it cannot be written now, the next look tries again."""
        with self.marks:
            try:
                write(path, dict(read(path), **fields))
            except (Error, OSError):
                pass

    def records(self, job):
        folder = safe(job, job / "lab_runs")
        records = []
        for path in folder.glob("*.json"):
            # Written before and after the launch and never again until the end: a damaged one is from before a power cut.
            r = restore(safe(job, path), {}, f"el registre d’una execució de {job.name}", self.lost)
            if r.get("id") != path.stem:
                continue
            child = self.children.get(r["id"])
            alive = False
            if r.get("code") is None:
                if child and child.pid == r.get("pid") and child.filetime == r.get("filetime"):
                    code = child.poll()
                    alive = code is None
                    if not alive:
                        r["code"] = code
                        self.mark(path, code=code)
                elif r.get("gone"):
                    pass
                elif type(r.get("pid")) is int and r["pid"] > 0 and isinstance(r.get("start"), (int, float)):
                    alive = process(r)
                    if alive is False:  # said once: Windows may give its number to another program later
                        self.mark(path, gone=True)
                else:  # the server died while starting it: unsure for a minute, not for ever
                    alive = None if time.time() - (r.get("start") or 0) < 60 else False
            owner = read(safe(self.state, self.state / "owners" / path.name))
            owned = owner == [str(job), r.get("pid"), r.get("filetime")] and bool(r.get("filetime"))
            records.append(dict(r, running=bool(alive), unknown=alive is None, owned=owned))
        return sorted(records, key=lambda r: r["start"], reverse=True)

    def history(self):
        jobs = safe(self.root, self.root / "jobs")
        if not jobs.exists():
            return
        for job in jobs.iterdir():
            if job.is_dir():
                yield job, self.records(safe(jobs, job))

    def busy(self, only=None, beside=()):
        """One heavy run at a time; a decision only has to wait for its own title, and not for the tools in `beside`."""
        from .reader import external
        for job, records in self.history():
            if (only is None or job == only) and (any((r["running"] or r["unknown"]) and r.get("tool") not in beside for r in records)
                    or series_locked(job) or external(job)):
                raise Busy(f"Hi ha feina en curs a {job.name}.")

    def evidence(self, job, final=False):
        item = self.answers().get(str(job), {}).get("final" if final else "samples")
        if not item:
            return False
        path, _, cfg = config(job)
        ranking = safe(job, job / item["path"])
        return (cfg.get("crf") == item["crf"] and digest(path) == item["config"]
                and ranking.is_file() and digest(ranking) == item["hash"])

    def reviewed(self, job):
        return self.evidence(job, True)

    def approved(self, job):
        return self.evidence(job) or self.reviewed(job)

    def measured(self, folder, cfg, value):
        """Every expected sample was measured with this profile and CRF, on this source."""
        rows = read(safe(folder, folder / "samples/calibrate_results.json"), [])
        scenes = read(safe(folder, folder / "samples/scenes.json"), {})
        if scenes and cfg.get("source") and scenes.get("source") != Path(cfg["source"]).name:
            return False
        rows = [r for r in rows if r.get("set") == cfg.get("profile")]
        done = {r["minute"] for r in rows if r["crf"] == value}
        want = {int(p["t"]) // 60 for p in scenes.get("picks", [])}
        return want <= done if want else len(done) >= FIXED and {r["minute"] for r in rows} <= done

    def seen_episodes(self, job):
        return self.answers().get(str(job), {}).get("episodes", {})

    def rejected(self, job):
        """Hashes of the rankings where the person saw loss."""
        return set(self.answers().get(str(job), {}).get("rejected", []))

    def judge(self, job, value, seen=None, crf=None):
        """Keeps the latest answer on a ranking: seen(record) writes a yes, None is a no, to `crf` too if it is of its samples."""
        items = self.answers()
        mine = items.setdefault(str(job), {})
        mine["rejected"] = [h for h in mine.get("rejected", []) if h != value] + ([] if seen else [value])
        if seen:
            seen(mine)
        else:
            mine["episodes"] = {k: h for k, h in mine.get("episodes", {}).items() if h != value}
            for key in ("final", "samples"):
                if mine.get(key, {}).get("hash") == value or key == "samples" and crf is not None and mine.get(key, {}).get("crf") == crf:
                    del mine[key]
        write(self.approvals, items)

    def approve_episode(self, job, name, value, no):
        require(name in os.listdir(job / "episodes"))
        folder = safe(job, job / "episodes" / name / "crops")
        ranking = safe(folder, folder / "crops.txt")
        require(ranking.is_file() and digest(ranking) == value and any(folder.glob("*.png")),
                "Els crops han canviat des que els vas obrir. Torna’ls a mirar.", 409)
        self.judge(job, value, None if no else lambda mine: mine.setdefault("episodes", {}).update({name: value}))
        return {"ep": name}

    def approve(self, job, body):
        path, data, cfg = config(job)
        no = body.get("reject", False)
        require(type(no) is bool)
        if "ep" in body:
            require(path.name == "series.json" and isinstance(body["ep"], str))
            return self.approve_episode(job, body["ep"], body.get("rankingHash"), no)
        value = body.get("crf")
        filename = f"crops_samples_crf{crf(value)}.txt"
        for folder in [job, *job.glob("calib*")]:
            pairs = [p.name for p in pair.rankings(folder, value)]
            for name in (filename, *pairs, "crops.txt"):
                ranking = safe(job, folder / "crops" / name)
                if not ranking.is_file() or digest(ranking) != body.get("rankingHash"):
                    continue
                if name == "crops.txt":
                    encoded = safe(job, job / "encode_state.json")
                    require(folder == job and encoded.is_file() and ranking.stat().st_mtime >= encoded.stat().st_mtime,
                            "Els crops no són de l’últim encode.", 409)
                lines = ranking.read_text(encoding="utf-8-sig").splitlines()[1:]
                require(any(line.endswith(".png") and safe(ranking.parent, ranking.parent / line.split()[-1]).is_file()
                            for line in lines), "No hi ha crops per revisar.", 409)
                final = name == "crops.txt"
                if no:
                    require(name not in pairs, "Una comparació de dos CRF no es rebutja: mira els crops del CRF.")
                    self.judge(job, body["rankingHash"], crf=None if final else value)
                    return {"crf": value}
                require(final or self.measured(folder, cfg, value),
                        "Falten mostres per mesurar amb aquest perfil i CRF. Torna a calibrar.", 409)
                if cfg.get("crf") != value:
                    require(not final and not serie.begun(job) and not (job / "encode_state.json").exists(),
                            "El CRF no coincideix amb la configuració.", 409)
                    cfg["crf"] = value
                    write(path, data)
                record = dict(crf=value, config=digest(path), hash=body["rankingHash"], path=str(ranking.relative_to(job)))
                own = safe(folder, folder / "crops" / filename)
                took = digest(own) if name in pairs and own.is_file() else None  # an earlier no to the same CRF

                def yes(mine):
                    mine.update({"final" if final else "samples": record})
                    mine["rejected"] = [h for h in mine["rejected"] if h != took]

                self.judge(job, record["hash"], yes)
                return {"crf": value}
        raise Error(409, "Els crops han canviat des que els vas obrir. Torna’ls a mirar.")

    def command(self, job, action, options):
        require(isinstance(options, dict) and action in ("analyze", "elsewhere", "calibrate", "crops", "verify", "encode", "series", "patch", "trim"))
        keys = {"elsewhere": {"ref", "tids"}, "calibrate": {"crfs"}, "crops": {"crf", "crfs", "ep", "missing", "frames"}}
        require(options.keys() <= keys.get(action, set()))
        check_tree(job)
        path, data, cfg = config(job)
        jd = str(job)
        made = next((key for key in ("patch", "trim") if cfg.get(key)), None)  # from another encode
        require(action == made if action in ("patch", "trim") else not made or made == "patch" and action in ("verify", "crops") and not {"crf", "crfs"} & options.keys(),
                "Aquest títol surt d’un altre encode: això no s’hi pot fer.", 409)
        if action == made:
            return scenes.command(self.root, job, cfg, made)
        if action == "elsewhere":
            return action, sound.command(self.root, job, options)
        if "missing" in options:
            require(path.name == "series.json" and options == {"missing": True})
            return "episodes", [jd]
        frames = options.get("frames")
        require(frames is None or isinstance(frames, list) and 0 < len(frames) <= 24
                and all(type(f) is int and 0 <= f < 10**7 for f in frames))
        if "ep" in options:
            require(path.name == "series.json" and options.keys() <= {"ep", "frames"} and options["ep"] in os.listdir(job / "episodes"))
            episode = safe(job, job / "episodes" / options["ep"])
            source = Path(read(episode / "job.json", {})["source"])
            require(safe(job if source.is_relative_to(job) else self.root / "entrada", source).is_file(),
                    "La font d’aquest episodi ja no hi és.", 409)
            return ("moments", [str(episode), *map(str, frames)]) if frames else ("crops", [str(episode)])
        if action in ("encode", "series"):
            require(self.approved(job), "Cal aprovar el CRF i els crops abans d’encodar.", 409)
            crf(cfg["crf"])
        if action == "series":
            require(path.name == "series.json")
            check_series(self.root, job, data)
            return "series", [jd]
        series = path.name == "series.json"
        if series:
            require(action in ("analyze", "calibrate", "crops") and (action != "crops" or "crf" in options or "crfs" in options))
            source = serie.sample(self.root, job, data)
        else:
            source = safe(self.root / "entrada", Path(cfg["source"]))
            require(source.is_file(), "No es troba la font.")
        if action == "analyze":
            return "survey", [str(source), *([data["source_dir"], data["pattern"]] if series else [])]
        if not series:
            output = safe(self.root / "sortida", Path(cfg["output"]))
            require(output.suffix.lower() == ".mkv")
        if not made:  # it has the settings of an encode that is already made
            check_settings(cfg, job)
        profile = cfg["profile"]
        crop = ["--crop", cfg["crop"]] if cfg.get("crop") else []
        if action == "calibrate":
            if not series and not options and cfg.get("crf") is None:
                return "auto", [jd]
            args = [str(source), jd, "--auto", "--reuse", "--profile", profile, *crop]
            if options:
                values = options["crfs"]
                require(isinstance(values, list) and 0 < len(values) <= 32)
                args += ["--av1-crf" if profile.startswith("av1") else "--crf", *map(crf, values)]
            return "calibrate", args
        if "crfs" in options:  # two of them, on the same pictures
            values = options["crfs"]
            require(options.keys() == {"crfs"} and isinstance(values, list) and len(values) == 2 and crf(values[0]) != crf(values[1]))
            values = sorted(values)
            require(len(pair.files(job, profile, values)) == len(list((job / "samples").glob("src_*.mkv"))) > 0,
                    "Falten mostres d’algun d’aquests dos CRF. Torna a calibrar.", 409)
            return "pair", [jd, *map(crf, values), "--profile", profile, *crop]
        if series:
            return "crops", [jd, "--samples", crf(options["crf"]), "--profile", profile, *crop]
        if frames:
            require(options.keys() == {"frames"} and (job / "encode_state.json").is_file() and output.is_file(),
                    "Encara no hi ha cap encode per comparar.", 409)
            return "moments", [jd, *map(str, frames)]
        if action == "crops":
            return "crops", [jd, "--samples", crf(options["crf"]), "--profile", profile, *crop] if options else [jd]
        meta = probe(source)
        short = hdr4k(job) or uhd_hdr(meta)
        if action == "verify":
            return "verify", [jd] if short else [jd, "--full"]
        if not (job / "encode_state.json").is_file():
            free(output)
        check_dolby(self.root, cfg, meta)
        return ("chain" if short else "auto"), [jd]

    def plan(self, job, action, options):
        try:
            return self.command(job, action, options)
        except (TypeError, ValueError, KeyError, AttributeError):
            raise Error(422, "Revisa la configuració del títol.") from None

    def post(self, job, action, body, run_id=None, workshop=None):
        with self.guard():
            if action == "stop-after-episode":
                require(not body and safe(job, job / "series.json").is_file())
                marker = safe(job, job / "STOP")
                if not marker.exists():
                    marker.touch(exist_ok=False)
                return {"stopPending": True}
            if action == "approve":
                self.busy(job)
                return self.approve(job, body)
            for folder, records in self.history():
                for r in records:
                    if action == "stop" and r["id"] == run_id:
                        require(not body and r["owned"] and r["running"] and process(r, stop=True),
                                "No es pot identificar aquesta execució.", 409)
                        path = safe(folder, folder / "lab_runs" / (run_id + ".json"))
                        with self.marks:
                            write(path, dict(read(path), stopped=True))
                        if r["tool"] == "elsewhere":
                            for _ in range(20):  # its programs may still be closing their files; what stays goes at the next run
                                try:
                                    elsewhere.clear(folder)
                                    break
                                except OSError:
                                    time.sleep(.1)
                        return {"runId": run_id, "tool": r["tool"]}
                    if action == "runs" and r.get("requestId") and r["requestId"] == body.get("requestId"):
                        require(folder == job and (r["tool"] if r["tool"] in WORKSHOPS else None) == workshop and r["request"] == body,
                                "Identificador de petició repetit.", 409)
                        return {"runId": r["id"]}
            require(action == "runs", "Execució desconeguda.", 404)
            request = body.get("requestId")
            require(isinstance(request, str) and 0 < len(request) <= 128
                    and (workshop or body.keys() <= {"requestId", "action", "options"}))
            light = workshop == "tracks" or workshop == "audio" and body.get("action") == "measure" or not workshop and body.get("action") in ("analyze", "elsewhere", "crops") and "missing" not in (body.get("options") or {})
            self.busy(job if light else None)  # a minute's work can go beside another title's encode
            rid = uuid.uuid4().hex
            if workshop:
                import_module("." + workshop, __package__).command(job, body)
                tool, args = workshop, [str(job), rid]
                tools = Path(__file__).resolve().parents[1]
                program = ["-m", f"server.{workshop}job"]
            else:
                tool, args = self.plan(job, body.get("action"), body.get("options", {}))
                tools = toolbox(self.root)
                script = Path(__file__).with_name(OURS[tool] + ".py") if tool in OURS else safe(tools, tools / (tool + ".py"))
                program = [str(script)]
            folder = safe(job, job / "lab_runs")
            path = folder / (rid + ".json")
            log = path.with_suffix(".log")
            record = dict(id=rid, job=job.name, tool=tool, args=subprocess.list2cmdline(args),
                          log=log.relative_to(job).as_posix(), start=time.time(), code=None,
                          requestId=request, request=body)
            # Lab imports any record with a pid, even during startup.
            write(path, record)
            try:
                child = self.launcher([sys.executable, "-B", "-u", *program, *args], tools, log)
            except OSError:
                write(path, dict(record, code=-1))
                raise Error(500, "No s’ha pogut iniciar l’eina.")
            self.children[rid] = child
            self.in_job = getattr(child, "in_job", self.in_job)
            write(safe(self.state, self.state / "owners" / path.name), [str(job), child.pid, child.filetime])
            write(path, dict(record, pid=child.pid, filetime=child.filetime))
            return {"runId": rid}
