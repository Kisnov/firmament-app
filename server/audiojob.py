"""Detached audio worker, started by Runs."""
import math
from pathlib import Path
import re
import subprocess
import sys
import traceback
import uuid

from tools import programs

from . import audio, sources
from .base import Error, read, safe, toolbox, write
from .runs import require
from .system import move_new, recycle

FFMPEG = programs.find("ffmpeg") or "ffmpeg"


def tool(root, *args, seen=None):
    out = []
    # The app answers for what it says is in sync: it checks with its own copy, whatever tools the workspace has.
    folder = Path(__file__).resolve().parents[1] / "tools" if args[0] == "verify" else toolbox(root)
    with subprocess.Popen([sys.executable, "-B", "-u", folder / "audio_sync.py", *map(str, args)], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf8", errors="replace") as proc:
        for line in proc.stdout:
            print(line, end="", flush=True)
            out.append(line)
            if seen:
                seen(line)
    return subprocess.CompletedProcess(args, proc.returncode, "".join(out))


def decode(work, key, tmp, progress, base):
    d = work.data[key]
    path = work.source(key)
    name = key+".s16"
    target = work.owned(name)
    if d["stamp"] != audio.stamp(path):
        d = work.data[key] = audio.side(work.root, dict(sourceId=audio.ident(path), tid=d["info"]["tid"]))
    info = d["info"]
    if d["samples"] and target.exists() and all(work.owned(f"{key}.{i}").exists() for i in range(4, 9)):
        return
    stage = "Descodificant el teu fitxer" if key == "ref" else "Descodificant el so nou"
    progress(stage, base)
    args = [FFMPEG, "-v", "error", "-nostdin", "-progress", "pipe:1", "-i", path, "-map", f"0:{info['tid']}",
            # a hole in the timestamps of the ref is silence in the film; the new track is cut by counting its samples
            *(["-af", "aresample=async=1:min_hard_comp=0.01"] if key == "ref" else []),
            "-ac", "1", "-ar", str(audio.RATE), "-f", "s16le", tmp / name]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as proc:
        for line in proc.stdout:
            if line.startswith("out_time_us=") and line[12:].strip().isdigit():
                progress(stage, base+.29*min(1, int(line[12:])/1e6/info["duration"]))
        require(proc.wait() == 0 and audio.stamp(path) == d["stamp"], "No s’ha pogut descodificar la pista.")
    progress("Calculant la forma d’ona", base+.30)
    np = audio.numpy()
    x = np.memmap(tmp / name, dtype="<i2", mode="r")
    samples = len(x)
    pairs = audio.peaks(x, 256)
    del x
    for level in range(4, 9):
        if level > 4:
            starts = np.arange(0, len(pairs), 4)
            pairs = np.column_stack((np.minimum.reduceat(pairs[:, 0], starts),
                                     np.maximum.reduceat(pairs[:, 1], starts)))
        work.save(f"{key}.{level}", pairs.tobytes())
    d.update(samples=samples, v=uuid.uuid4().hex)
    work.save(name, tmp / name)


def measure(work, tmp, progress):
    for i, key in enumerate(audio.SIDES):
        decode(work, key, tmp, progress, i*.32)
    progress("Mesurant la sincronització", .65)
    a, r = (work.data[k]["info"] for k in ("dub", "ref"))
    decoded = 0

    def seen(line):  # the tool reports steps, not a percentage
        nonlocal decoded
        if "] decoding " in line:
            progress("Preparant la comparació", .65+.1*decoded)
            decoded += 1
        elif "] matching on " in line:
            progress("Comprovant la velocitat", .85)
        elif "] scanning " in line:
            progress("Comparant els dos sons, punt per punt", .9)

    short = min(a["duration"], r["duration"]) < 180
    result = tool(work.root, "measure", a["path"], a["tid"], r["path"], r["tid"], tmp,
                  *(["--step", 5, "--win", 8] if short else []), seen=seen)
    if result.returncode:
        require("no segment with enough correlation" in result.stdout, "Ha fallat la mesura.")
        end = a["origin"] + work.data["dub"]["samples"]/audio.RATE
        plan = dict(a=a, ref=r, speed="1", k=1, windows=[], cuts=[],
                    pieces=[dict(a0=a["origin"], a1=end, off=0)])
    else:
        plan = read(tmp / work.filename)
    baseline = {k: plan[k] for k in ("k", "speed", "pieces")}
    plan.update(baseline=baseline, measured=not result.returncode, version=0,
                versions=[work.data[key]["v"] for key in audio.SIDES])
    work.data.update(verify=None, output=None)
    work.save(work.filename, plan)


def first(path, tid):
    rows = sources._inspect(sources.FFPROBE, "-v", "error", "-select_streams", str(tid), "-read_intervals", "%+#8",
                            "-show_entries", "packet=pts_time", "-of", "json", str(path))["packets"]
    return min(float(p["pts_time"]) for p in rows if p.get("pts_time") not in (None, "N/A"))


def mux(ref, extra, track, output, late=0):
    """Returns where mkvmerge has put each track of ref and the new one: {(file, tid): tid}. late: ms the new one is moved."""
    def tracks(path):
        return sources._inspect(sources.MKVMERGE, "-J", path)["tracks"]

    args = [sources.MKVMERGE, "-q", "-o", output]
    order = []
    for index, file in enumerate((ref, extra)):
        items = tracks(file)
        require(not index or len(items) == 1, "La pista nova no és vàlida.")
        for t in items:
            tid, kind = t["id"], t["type"]
            if index:
                require(kind == "audio")
                args.extend(["--language", f"{tid}:{track['language']}", "--track-name", f"{tid}:{track['name']}"])
            if kind == "audio" and (index or track["default"]):
                args.extend(["--default-track-flag", f"{tid}:{int(index and track['default'])}"])
            lang = track["language"] if index else t["properties"].get("language", "und")
            rank = {"ca": 1, "cat": 1, "es": 2, "spa": 2}.get(lang.lower().split("-")[0], 3)
            order.append((rank if kind == "audio" else 0 if kind == "video" else 4,
                          f"{index}:{tid}", (kind, t["codec"])))
            if index and late:
                args.extend(["--sync", f"{tid}:{late}"])
        args.append(file)
    order.sort(key=lambda row: row[0])
    args.extend(["--track-order", ",".join(row[1] for row in order)])
    require(subprocess.run(args).returncode in (0, 1), "Ha fallat la combinació de pistes.")
    require([(t["type"], t["codec"]) for t in tracks(output)] == [row[2] for row in order],
            "Les pistes del resultat no coincideixen amb les esperades.")
    return {tuple(map(int, row[1].split(":"))): i for i, row in enumerate(order)}


def build(root, plan, tmp, reencode=False):
    """The new track on the clock of the ref, and how far (ms) it may be from it."""
    tid = plan["a"]["tid"]
    write(tmp / f"audio_sync_{tid}.json", plan)
    result = tool(root, "apply", tmp, tid, *(["--reencode"] if reencode else []))
    require(result.returncode == 0, "No s’ha pogut preparar la pista.")
    tol = int(re.findall(r"--tol (\d+)", result.stdout)[-1])
    # A speed difference left alone on purpose adds its own slow drift, half of it at each end of a piece.
    drift = abs(plan["baseline"]["k"] - plan["k"]) if plan["measured"] else 0
    tol += math.ceil(drift*max(p["a1"]-p["a0"] for p in plan["pieces"])/2*1000)
    return tmp / f"audio_sync_{tid}.mka", tol


def verify(root, plan, extra, tol, tmp, both=None, late=0):
    """Compares the new track with the ref. both: (new, ref) tracks of extra, when it is the finished file with the two, and
    late (s) how far mkvmerge has moved them."""
    new, tid = both or (0, plan["ref"]["tid"])
    ref = extra if both else plan["ref"]["path"]
    duration = plan["ref"]["duration"]
    cuts = [(plan["k"]*p["a1"]+p["off"]+late, q["off"]-p["off"]) for p, q in zip(plan["pieces"], plan["pieces"][1:])]
    check = tool(root, "verify", extra, new, ref, tid, tmp, "--tol", tol, "--cuts=" + ",".join(f"{t:.3f}:{d:.6f}" for t, d in cuts),
                 "--step", min(60, max(1, int(duration/15))), "--win", 8 if duration < 180 else 20)
    v = read(tmp / "audio_sync_verify.json")
    require(v and check.returncode == int(not v["ok"]), "No s’ha pogut verificar la pista.")
    # verify scans the finished file. Map its timestamps back to the dub clock.
    for window in v["windows"]:
        for piece in plan["pieces"]:
            t = (window["t"] - late - piece["off"])/plan["k"]
            if t <= piece["a1"]:
                break
        window["t"] = max(piece["a0"], min(t, piece["a1"]))
    return dict(ok=v["ok"], windows=v["windows"], tol=tol, blind=v["blind"])


def add(job, body, tmp, progress):
    work, plan = audio.command(job, body)
    ref = work.source("ref")
    progress("Preparant la pista nova", .05)
    extra, tol = build(work.root, plan, tmp, body.get("reencode"))
    progress("Verificant la sincronització", .48)
    v = verify(work.root, plan, extra, tol, tmp)
    work.data["verify"] = dict(v, rev=body["rev"])
    write(work.config, work.data)
    require(v["ok"] or body.get("accept"), "La verificació ha fallat. Escolta la pista abans de continuar.")
    progress("Combinant les pistes", .72)
    dest = audio.destination(work, body)
    output = tmp / "result.mkv"
    where = mux(ref, extra, body["track"], output)
    tid = plan["ref"]["tid"]
    late = first(output, where[0, tid]) - first(ref, tid)
    if abs(late) > .0015:  # mkvmerge makes a TS or an MP4 begin at 0: the new track has to go with it
        where = mux(ref, extra, body["track"], output, round(late*1000))
        progress("Verificant el fitxer acabat", .85)
        final = verify(work.root, plan, output, tol + 1, tmp, (where[1, 0], where[0, tid]), late)
        work.data["verify"] = dict(final, rev=body["rev"])
        write(work.config, work.data)
        require(final["ok"] or body.get("accept"), "La verificació ha fallat. Escolta la pista abans de continuar.")
    dest.parent.mkdir(exist_ok=True)
    try:
        move_new(output, safe(work.root, dest))
    except FileExistsError:
        raise Error(409, f"A sortida ja hi ha un altre fitxer que es diu {dest.name}.") from None
    work.data.update(done=body["rev"], output=dest.name)
    write(work.config, work.data)


def main(job, rid):
    work = audio.Work(job)
    body = read(safe(job, job / "lab_runs" / (rid+".json")))["request"]
    status = work.path(rid+".json")
    require(not status.exists(), "Ja existeix el registre de progrés.")

    def progress(stage, pct, error=None):
        write(status, dict(stage=stage, pct=pct, error=error))

    try:
        progress("Iniciant el taller d’àudio", 0)
        folder = work.path(rid)
        folder.mkdir()
        try:
            if body["action"] == "measure":
                measure(work, folder, progress)
            else:
                add(job, body, folder, progress)
        finally:
            if not recycle(folder):
                print(f"Left where it was, not in the trash: {folder}", flush=True)
        progress("Enllestit", 1)
    except Exception as exc:
        traceback.print_exc()
        progress("S’ha aturat", None, str(exc) if isinstance(exc, Error) else "Ha fallat el procés. Consulta el registre.")
        sys.exit(1)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
