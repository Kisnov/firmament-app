"""What an encode leaves behind once it is inside the final file: its chunks and the video without sound. To the Recycle Bin, and only when asked."""
import os
from pathlib import Path

from .base import Error, read, require, safe
from .system import fits, recycle

PIECES = ("chunks", "video_joined.mkv", "video_dv.mkv")
AIR = .98  # the final file holds the whole video: it cannot weigh less, but for what the container adds


def weigh(path):
    """(bytes, last change) of a file, or of all that is in a folder."""
    files = [path] if path.is_file() else [safe(path, folder / name) for folder, _, names in path.walk() for name in names]
    stats = [f.stat() for f in files]
    return sum(s.st_size for s in stats), max((s.st_mtime for s in stats), default=0)


def spent(root, folder):
    """{piece: bytes} of a film or an episode whose final file is there, whole and verified. Any doubt, and there is none."""
    try:
        config, state, check = (read(safe(folder, folder / f"{name}.json"), {}) for name in ("job", "encode_state", "verify_result"))
        output = safe(root / "sortida", Path(config["output"]))
        made = (folder / "encode_state.json").stat().st_mtime
        if (check.get("alignment_bad") != 0 or check.get("dolby_vision_bad") or check.get("packets_enc", state["total_frames"]) != state["total_frames"]
                or (folder / "verify_result.json").stat().st_mtime < made):
            return {}
        size, found = output.stat().st_size, {}
        for piece in PIECES:
            path = safe(folder, folder / piece)
            if not path.exists():
                continue
            found[path], changed = weigh(path)
            if changed > made or Path(config["source"]).is_relative_to(path) or piece != "chunks" and size < found[path] * AIR:
                return {}
        return found
    except (Error, OSError, KeyError, TypeError, AttributeError):
        return {}


def left(root, job, title):
    """{piece: bytes} of a whole title. Of a series, only once it is complete."""
    if title["gone"] or title["step"] not in ("crops", "done") or title["verdict"]["state"] == "reject":
        return {}
    folders = [safe(job, job / "episodes" / e["ep"]) for e in title["episodes"]] if title["kind"] == "series" else [job]
    return {path: size for folder in folders for path, size in spent(root, folder).items()}


def about(root, job, title):
    """{bytes} that can go, or None."""
    size = sum(left(root, job, title).values())
    return dict(bytes=size) if size else None


def sweep(root, job, title, body):
    """`bytes` is what the person was told: if there is something else now, they are asked again."""
    require(body.keys() == {"bytes"} and type(body["bytes"]) is int)
    found = left(root, job, title)
    total = sum(found.values())
    require(total and total == body["bytes"], "Els trossos han canviat des que ho vas mirar. Torna-hi.", 409)
    require(fits(job, total), "No hi cap a la Paperera, i Windows esborraria per sempre el que en sobra. No s’ha tocat res: buida-la, o fes-la més gran a les seves propietats.", 409)
    for path in found:
        require(recycle(path) and not os.path.lexists(path), f"No s’ha pogut enviar tot a la Paperera: {path.relative_to(job)} encara hi és. Potser el té obert un altre programa.", 409)
    return dict(bytes=total)
