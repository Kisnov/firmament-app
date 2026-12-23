"""A new title made from a finished encode: some scenes encoded again (patch.py), or only some parts of it (trim.py)."""
from functools import lru_cache
from pathlib import Path
import shutil
import subprocess
import threading

from tools import programs

from .base import Error, ident, read, require, safe, write
from .sky import video_fps
from .sources import FFPROBE, _inspect, _number

FFMPEG = programs.find("ffmpeg") or "ffmpeg"
MOST = 40  # ranges in one go
SHORT = 12  # frames of the shortest part: half a second
looking = threading.Semaphore(2)  # pictures being read from a film at once


def place(job, ep):
    """(folder, name) of a film, or of one episode of a series."""
    if ep is None:
        return job, job.name
    folder = safe(job, job / "episodes")
    require(isinstance(ep, str) and folder.is_dir() and ep in {d.name for d in folder.iterdir()})
    return safe(folder, folder / ep), f"{job.name} {ep}"


def finished(root, job, ep):
    """(folder, name, job.json, frames, file) of an encode that can be worked on."""
    job, name = place(job, ep)
    config, state = read(safe(job, job / "job.json"), {}), read(safe(job, job / "encode_state.json"), {})
    check = read(safe(job, job / "verify_result.json"), {})
    total = state.get("total_frames")
    require(config.get("source") and config.get("output") and total and check.get("alignment_bad") == 0,
            "Només es pot fer amb un encode acabat i ben alineat.", 409)
    require(not config.get("trim"), "Aquest fitxer ja és un tall. Fes-ho des de l’encode sencer.", 409)
    base = safe(root / "sortida", Path(config["output"]))
    require(base.is_file(), "El fitxer encodat ja no hi és.", 409)
    return job, name, config, total, base


def new_title(root, found, word, key, what):
    """Makes the folder and its job.json; the encode it comes from is only read."""
    job, name, config, _, base = found
    source = Path(config["source"])
    require(source.is_relative_to(root / "entrada") and safe(root, source).is_file(), "La font ja no hi és, i cal per encodar els trossos nous.", 409)
    # pieces, joined video and final file
    require(shutil.disk_usage(root).free > 3 * base.stat().st_size, "No hi ha prou espai al disc: cal tres vegades la mida de l’encode.", 409)
    for n in range(1, 100):
        new = safe(root, root / "jobs" / f"{name} ({word} {n})")
        output = safe(root, root / "sortida" / f"{base.stem} ({word} {n}).mkv")
        if not new.exists() and not output.exists():
            break
    else:
        raise Error(409, "Ja n’hi ha massa d’aquest títol.")
    new.mkdir(parents=True)
    config = {k: v for k, v in config.items() if k not in ("patch", "trim")}
    write(new / "job.json", dict(config, output=output.as_posix(), fps=config.get("fps") or video_fps(job), **{
        key: dict(base=base.as_posix(), job=job.as_posix(), title=name, **what)}))
    return new


def ranges(rows, total):
    require(isinstance(rows, list) and 0 < len(rows) <= MOST, f"Tria entre 1 i {MOST} trossos.")
    for r in rows:
        require(isinstance(r, dict) and r.keys() == {"from", "to"} and all(type(x) is int for x in r.values())
                and 0 <= r["from"] <= r["to"] < total, "Hi ha un tros que surt de la durada del vídeo.")
    return sorted(rows, key=lambda r: r["from"])


def create(root, job, body):
    value = body.get("crf")
    require(type(value) in (int, float) and 0 < value <= 51, "Tria un CRF entre 1 i 51.")
    found = finished(root, job, body.get("ep"))
    return new_title(root, found, "retoc", "patch", dict(ranges=[dict(r, crf=value) for r in ranges(body.get("ranges"), found[3])]))


def create_trim(root, job, body):
    found = finished(root, job, body.get("ep"))
    rows = ranges(body.get("keep"), found[3])
    require(all(a["to"] < b["from"] - 1 for a, b in zip(rows, rows[1:])), "Hi ha trossos que se superposen o es toquen.")
    require(all(r["to"] - r["from"] >= SHORT - 1 for r in rows), "Cada part que es queda ha de durar mig segon o més.")
    require(rows != [{"from": 0, "to": found[3] - 1}], "No has tret res.")
    stream, _ = video(found[4])
    rate, mean = _number(stream.get("r_frame_rate")), _number(stream.get("avg_frame_rate"))
    require(not (rate and mean) or abs(rate / mean - 1) < .005,
            "Aquest vídeo no té sempre els mateixos frames per segon i el so quedaria fora de lloc: no es pot tallar.", 409)
    return new_title(root, found, "tall", "trim", dict(keep=[[r["from"], r["to"]] for r in rows]))


@lru_cache(64)
def _video(path, mtime):
    data = _inspect(FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                    "stream=width,height,start_time,r_frame_rate,avg_frame_rate,color_space,color_transfer:chapter=start_time:chapter_tags=title", "-of", "json", path)
    return data["streams"][0], data.get("chapters", [])


def video(base):
    try:
        return _video(str(base), base.stat().st_mtime_ns)
    except (OSError, subprocess.SubprocessError, ValueError, LookupError):
        raise Error(422, "No s’ha pogut llegir el fitxer encodat.") from None


def film(root, job, ep):
    """What the cutting page needs of a finished encode."""
    *_, total, base = finished(root, job, ep)
    stream, chapters = video(base)
    first, fps = _number(stream.get("start_time")) or 0, _number(stream["r_frame_rate"])
    return dict(frames=total, fps=fps, chapters=[dict(frame=max(0, round((float(c["start_time"]) - first) * fps)), name=(c.get("tags") or {}).get("title"))
                                                 for c in chapters if float(c["start_time"]) * fps < total])


def tone(stream, span):
    """The filters that bring HDR10 to the range of a normal screen ("" if it is not HDR10)."""
    return (f"zscale=t=linear:npl=200,format=gbrpf32le,zscale=p=bt709,tonemap=hable,zscale=t=bt709:m=bt709:r={span},"
            if stream.get("color_transfer") == "smpte2084" else "")


def frame(root, job, ep, n):
    """One picture of a finished encode, as a small JPEG. HDR is brought to the range of a normal screen: it is only to find the place."""
    *_, total, base = finished(root, job, ep)
    require(0 <= n < total, "El vídeo no arriba fins aquí.")
    stream, _ = video(base)
    at = (_number(stream.get("start_time")) or 0) + (n - .5) / _number(stream["r_frame_rate"])
    with looking:
        try:
            return subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-seek_timestamp", "1", "-ss", f"{max(0, at):.4f}", "-i", str(base), "-map", "0:v:0", "-frames:v", "1",
                                   "-vf", f"scale=960:-2,{tone(stream, 'pc')}format=yuvj420p", "-q:v", "3", "-f", "mjpeg", "-"],
                                  capture_output=True, timeout=60, check=True, creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            raise Error(422, "No s’ha pogut llegir aquesta imatge.") from None


def poster(root, state, job, ep):
    """A picture to know a title by: from its encode if it is whole, from its source if not. Kept in `state/posters`."""
    job, _ = place(job, ep)
    series = read(safe(job, job / "series.json"), None)
    config = dict(source=Path(series["source_dir"]) / series["sample"]) if series and series.get("sample") else read(safe(job, job / "job.json"), {})
    whole = (job / "encode_state.json").is_file() or (job / "verify_result.json").is_file()
    for folder, name in (("sortida", config.get("output") if whole else None), ("entrada", config.get("source"))):
        if name and Path(name).is_relative_to(root / folder) and safe(root / folder, Path(name)).is_file():
            file = Path(name)
            break
    else:
        raise Error(404, "Aquest títol no té cap vídeo per ensenyar.")
    seen = file.stat()
    kept = safe(state, state / "posters" / f"{ident(file)}-{seen.st_mtime_ns}-{seen.st_size}.jpg")
    if kept.is_file():
        return kept.read_bytes()
    stream, _ = video(file)
    with looking:
        try:
            length = _number(_inspect(FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(file))["format"]["duration"])
            # the most usual of a few key frames: neither a fade nor a black one
            data = subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-skip_frame", "nokey", "-ss", f"{length * .3:.2f}", "-i", str(file), "-map", "0:v:0", "-frames:v", "1",
                                   "-vf", f"thumbnail=8,scale=720:-2,{tone(stream, 'pc')}format=yuvj420p", "-q:v", "4", "-f", "mjpeg", "-"],
                                  capture_output=True, timeout=90, check=True, creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).stdout
        except (OSError, subprocess.SubprocessError, ValueError, LookupError):
            data = b""
    require(data, "No s’ha pogut llegir cap imatge d’aquest vídeo.", 422)
    write(kept, data)
    return data


def about(config, root, key="patch"):
    """What a title says of the encode it comes from, or None."""
    made = config.get(key)
    if not made:
        return None
    job = Path(made["job"])
    parts = job.relative_to(root / "jobs").parts if job.is_relative_to(root / "jobs") else (job.name,)
    origin = dict(titleId=ident(root / "jobs" / parts[0]), ep=parts[-1] if len(parts) > 1 else None, name=made["title"])
    if key == "trim":
        return dict(origin, parts=len(made["keep"]), frames=sum(b - a + 1 for a, b in made["keep"]))
    return dict(origin, scenes=len(made["ranges"]), crf=made["ranges"][0]["crf"])


def command(root, job, config, key):
    base, output = safe(root / "sortida", Path(config[key]["base"])), safe(root / "sortida", Path(config["output"]))
    safe(root / "jobs", Path(config[key]["job"]))  # its scores are read too
    require(base.is_file() and safe(root / "entrada", Path(config["source"])).is_file(), "Falta l’encode original o la font.", 409)
    require(not output.exists() or (job / "encode_state.json").is_file(), "La sortida ja existeix.", 409)
    return key, [str(job)]
