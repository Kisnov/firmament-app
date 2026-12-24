"""The comparison of the audio tracks of a film with the original one (elsewhere.py), and a piece of any of them to listen to."""
from importlib.util import find_spec
from pathlib import Path
import subprocess

from .base import Error, read, require, safe
from .scenes import FFMPEG
from .sources import probe
from .system import gentle

HEARD = 20  # seconds


def source(root, job):
    require(not (job / "series.json").exists(), "Això només es pot fer amb una pel·lícula.", 409)
    path = safe(root / "entrada", Path(read(safe(job, job / "job.json"), {})["source"]))
    require(path.is_file(), "La font ja no és a entrada.", 409)
    return path


def audio(path):
    return [t["tid"] for t in probe(path)["tracks"] if t["type"] == "audio"]


def command(root, job, options):
    """The arguments of elsewhere.py: the original track, and those that are compared with it."""
    require(options.keys() == {"ref", "tids"} and isinstance(options["tids"], list))
    tids, known = [options["ref"], *options["tids"]], audio(source(root, job))
    require(len(tids) > 1 and all(type(t) is int and t in known for t in tids) and len(set(tids)) == len(tids))
    require(find_spec("numpy"), "Cal instal·lar NumPy per comparar els àudios.", 409)
    return [str(job), *map(str, tids)]


def about(root, job):
    """What the last comparison found: {ref, tracks:[{tid, pieces:[{from,to,off,corr}], known, total}]}, or null if there is none of this file."""
    path = source(root, job)
    stat, found = path.stat(), read(safe(job, job / "elsewhere.json"), {})
    return dict(ref=found["ref"], tracks=found["tracks"]) if found.get("stamp") == [stat.st_size, stat.st_mtime_ns] else None


def so_far(job):
    """The same of the comparison that is running, up to where it is, or null."""
    folders = sorted(job.glob("elsewhere_*"), key=lambda p: p.name)
    return read(safe(job, folders[-1] / "now.json"), None) if folders else None


def piece(root, job, tid, at):
    """WAV of some seconds of a track, in stereo."""
    path = source(root, job)
    require(tid in audio(path))
    try:
        data = gentle([FFMPEG, "-v", "error", "-nostdin", "-ss", str(at), "-i", str(path), "-map", f"0:{tid}", "-t", str(HEARD), "-ac", "2", "-ar", "48000",
                       "-c:a", "pcm_s16le", "-f", "wav", "-"], capture_output=True, timeout=120, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        raise Error(422, "No s’ha pogut llegir aquest tros de so.") from None
    require(len(data) > 1000, "En aquest moment no hi ha so.")
    return data
