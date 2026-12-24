"""What a finished file will weigh: its video shrinks with the CRF, every other track is copied whole."""
from pathlib import Path
import re

from .base import Error
from .serie import ep_id, files, probes


def kept(config, tracks):
    """The audio and subtitle tracks of the source that these decisions copy."""
    args, result = config.get("mkvmerge_source_args", ["--no-video"]), []
    for kind, option, drop in (("audio", "--audio-tracks", "--no-audio"), ("subtitles", "--subtitle-tracks", "--no-subtitles")):
        ids = set(map(int, args[args.index(option) + 1].split(","))) if option in args else None
        result += [t for t in tracks if t["type"] == kind and drop not in args and (ids is None or t["tid"] in ids)]
    return result


def added(config, job, tracks):
    """(bytes, exact) of each file that is muxed besides the source. One that is not made yet weighs about as the track it comes from, or None."""
    source = {t["tid"]: t["bytes"] for t in tracks}
    for arg in config.get("mkvmerge_extra", []):
        if arg.lower().endswith((".mka", ".srt")):
            path = Path(arg.replace("{jobdir}", str(job)))
            made = re.fullmatch(r"audio_(\d+)\.flac\.mka", path.name)
            yield (path.stat().st_size, True) if path.is_file() else (source.get(int(made[1])) if made else None, False)


def weigh(root, job, config):
    """{video, kept, unknown, rough} of a film or of all the episodes of a series, or None if a source cannot be read.
    `unknown` = audio that does not say its weight, so `kept` is without it; `rough` = not every weight was counted."""
    try:
        if "source_dir" in config:
            paths, over = files(root, job, config), config.get("overrides", {})
            rows = [(p, {**config["job"], **over.get(ep_id(p), {}).get("job", {})}, job / "episodes" / ep_id(p)) for p in paths]
        else:
            rows = [(Path(config["source"]), config, job)]
        metas = probes([p for p, *_ in rows])
        if not rows or None in metas:
            return None
        video, rest, unknown, rough = [], 0, 0, False
        for (_, settings, folder), meta in zip(rows, metas):
            tracks = kept(settings, meta["tracks"])
            film = next(t for t in meta["tracks"] if t["type"] == "video")
            video.append(film["bytes"])
            more = list(added(settings, folder, meta["tracks"]))
            rest += sum(t["bytes"] or 0 for t in tracks) + sum(b or 0 for b, _ in more) + meta["attached"]
            unknown += sum(b is None for b, _ in more) + sum(t["bytes"] is None for t in tracks if t["type"] == "audio")
            rough = rough or any(t["rough"] or t["bytes"] is None for t in (film, *tracks)) or not all(known for _, known in more)
        return dict(video=None if None in video else sum(video), kept=rest, unknown=unknown, rough=rough)
    except (Error, OSError, KeyError, TypeError, ValueError, IndexError, AttributeError, StopIteration):
        return None


def of(root, job, info):
    """The same for the detail of a title, while there is still something to decide with it."""
    title = info["title"]
    if title["kind"] in ("film", "series") and title["step"] in ("calibrate", "crf", "encode") and not (
            title.get("episodes") or title["patch"] or title["trim"]):
        return weigh(root, job, info["config"])
