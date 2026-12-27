"""What the subtitles of a source say, to tell one track from another before choosing."""
from base64 import b64encode
from functools import lru_cache
from pathlib import Path
import re
import subprocess
import tempfile
import threading

from . import pgs
from .base import read, require, safe
from .play import TEXT
from .scenes import FFMPEG
from .serie import ep_id, files
from .sources import FFPROBE, _inspect
from .system import gentle

SHOWN = 8
PGS = "hdmv_pgs_subtitle"
NOISE = re.compile(r"\[[^\]]+\]|\([^)]+\)|^-?\s*[A-ZÀ-Ý][A-ZÀ-Ý .'’\d]+:", re.M)  # how the tracks for the deaf write sounds and who speaks
CUE = re.compile(r"^((?:\d+:)?\d\d:\d\d\.\d{3}) --> .*\n((?:.+\n?)+)", re.M)
reading = threading.Lock()  # one file at a time: it is read whole, and the next question is often about another track of the same one


def seconds(clock):
    total = 0
    for part in clock.split(":"):
        total = total * 60 + float(part)
    return total


def lines(vtt):
    """[(second, text)] of a WebVTT file, without its marks."""
    rows = [(seconds(at), re.sub(r"<[^>]*>", "", text).replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ").replace("&amp;", "&").strip())
            for at, text in CUE.findall(vtt)]
    return [(at, text) for at, text in rows if text]


@lru_cache(8)
def _codecs(path, stamp):
    streams = _inspect(FFPROBE, "-v", "error", "-select_streams", "s", "-show_entries", "stream=index,codec_name", "-of", "json", path)["streams"]
    return {s["index"]: s.get("codec_name") for s in streams}


@lru_cache(8)
def _tracks(path, stamp):
    """Every text track of a file, in one reading: {tid: lines}."""
    ids = [i for i, codec in _codecs(path, stamp).items() if codec in TEXT]
    if not ids:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        out = [arg for i in ids for arg in ("-map", f"0:{i}", "-f", "webvtt", str(Path(folder, f"{i}.vtt")))]
        gentle([FFMPEG, "-v", "error", "-nostdin", "-copyts", "-i", path, *out], capture_output=True, timeout=900, check=True)
        return {i: lines(Path(folder, f"{i}.vtt").read_text("utf-8", "replace")) for i in ids}


@lru_cache(16)
def _pictures(path, stamp, tid):
    """The same of a track of pictures, that are given drawn."""
    count, some = pgs.pictures(path, tid, SHOWN)
    return dict(count=count, noise=0, rows=[dict(t=t, **image(*picture)) for t, *picture in some])


def image(w, h, png):
    return dict(w=w, h=h, image="data:image/png;base64," + b64encode(png).decode())


def spread(rows, n=SHOWN):
    """Some of them, from the first to the last."""
    if len(rows) <= n:
        return rows
    at = [round(i * (len(rows) - 1) / (n - 1)) for i in range(n)]
    noisy = [i for i, (_, text) in enumerate(rows) if NOISE.search(text)]
    # What tells a track for the deaf apart has to be seen: up to three of those lines, each in the place of the nearest one
    while noisy and len(set(noisy) & set(at)) < min(3, len(noisy)):
        far, k, i = min((abs(i - a), k, i) for i in noisy if i not in at for k, a in enumerate(at) if a not in noisy)
        at[k] = i
    at.sort()
    return [rows[i] for i in at]


def get(root, job, ep, tid):
    series = read(safe(job, job / "series.json"), None)
    if series:
        path = next((p for p in files(root, job, series) if ep_id(p) == ep), None)
    else:
        source = read(safe(job, job / "job.json"), {}).get("source")
        path = source and safe(root / "entrada", Path(source))
    require(path and path.is_file(), "La font ja no hi és.", 404)
    try:
        with reading:
            file = str(path), path.stat().st_mtime_ns
            if _codecs(*file).get(tid) == PGS:
                return _pictures(*file, tid)
            tracks = _tracks(*file)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        require(False, "No s’han pogut llegir els subtítols de la font.")
    require(tid in tracks, "D’aquesta pista no es pot veure què diu.")
    rows = tracks[tid]
    return dict(count=len(rows), noise=sum(bool(NOISE.search(text)) for _, text in rows), rows=[dict(t=at, text=text) for at, text in spread(rows)])
