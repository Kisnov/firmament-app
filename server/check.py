"""Does a finished file hold what the person decided? Tracks, flags, lengths and picture size, against job.json."""
from pathlib import Path
import re
import subprocess

from .base import Error
from .sources import BIBLIO, FFPROBE, FLAGS, MKVMERGE, _inspect, same_name

KIND = {"audio": "àudio", "subtitles": "subtítols", "video": "vídeo"}
MARK = dict(default="pista per defecte", forced="forçats", hi="per a sords", commentary="comentaris", original="versió original")
RANK = {"video": 0, "audio": 1, "subtitles": 2}
SHORT, SAME = 2, 1  # seconds: audio shorter than the video, audio as long as it was in the source


def tracks(path):
    try:
        found = _inspect(MKVMERGE, "-J", str(path))["tracks"]
        if any(t["type"] in ("audio", "video") and "tag_duration" not in t["properties"] for t in found):  # some versions of mkvmerge keep it to themselves
            tags = {s["index"]: s.get("tags", {}) for s in _inspect(FFPROBE, "-v", "error", "-show_streams", "-of", "json", str(path))["streams"]}
            for t in found:
                if length := tags.get(t["id"], {}).get("DURATION"):
                    t["properties"].setdefault("tag_duration", length)
        return found
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise Error(422, f"No s’han pogut llegir les pistes de {Path(path).name}.") from None


def wanted(cfg, source):
    """The tracks encode.py asked mkvmerge for, in order: its own arguments, read back. Also whether the order was asked for."""
    copies = {}  # number of a file made from a track of the source: that track
    files, order = {0: ([(0, "video")], {("--language", 0): cfg["video_language"]} if cfg.get("video_language") else {})}, []

    def close(number, found, options):
        keep = {"audio": options.pop("--audio-tracks", None), "subtitles": options.pop("--subtitle-tracks", None)}
        drop = {k for k, flag in (("video", "--no-video"), ("audio", "--no-audio"), ("subtitles", "--no-subtitles")) if options.pop(flag, None)}
        files[number] = ([(tid, kind) for tid, kind in found
                          if kind not in drop and (keep.get(kind) is None or str(tid) in keep[kind].split(","))], options)

    def collect(args, number, found=None):
        options, it = {}, iter(args)
        for arg in it:
            if arg == "--track-order":
                order.extend(next(it).split(","))
            elif arg.startswith("--no-"):
                options[arg] = True
            elif arg in ("--audio-tracks", "--subtitle-tracks"):
                options[arg] = next(it)
            elif arg.startswith("--"):
                tid, _, value = next(it).partition(":")
                options[arg, int(tid)] = value
            else:  # one file with one track
                if made := re.search(r"audio_(\d+)\.\w+\.mka$", arg):
                    copies[number] = int(made[1])
                close(number, [(0, "subtitles" if arg.lower().endswith(".srt") else "audio")], options)
                options, number = {}, number + 1
        if found is not None:
            close(number, found, options)

    collect(cfg.get("mkvmerge_source_args", ["--no-video"]), 1, [(t["id"], t["type"]) for t in source])
    collect(cfg.get("mkvmerge_extra", []), 2)
    rows = {f"{n}:{tid}": dict(id=(n, tid), source=tid if n == 1 else copies.get(n), type=kind, options={k[0]: v for k, v in options.items() if isinstance(k, tuple) and k[1] == tid})
            for n, (found, options) in files.items() for tid, kind in found}
    ordered = [rows.pop(key) for key in order if key in rows]
    return ordered + sorted(rows.values(), key=lambda r: RANK.get(r["type"], 3)), bool(order)


def seconds(track):
    try:
        hours, minutes, rest = track["properties"]["tag_duration"].split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(rest)
    except (KeyError, ValueError):
        return None


def problems(cfg, output):
    """What a person must know before this file leaves the house. An empty list is a clean file."""
    source = Path(cfg["source"])
    if not source.is_file():
        return ["La font ja no hi és i no es poden comprovar les pistes."]
    origin = tracks(source)
    try:
        expected, ordered = wanted(cfg, origin)
    except (ValueError, StopIteration):
        return ["Aquest títol té arguments posats a mà i no se’n poden comprovar les pistes."]
    found = tracks(output)
    if not ordered:
        found = sorted(found, key=lambda t: RANK.get(t["type"], 3))
    if [t["type"] for t in found] != [w["type"] for w in expected]:
        def count(types):
            return ", ".join(f"{types.count(k)} de {name}" for k, name in KIND.items())
        return [f"Les pistes no són les que vas decidir. Esperades: {count([w['type'] for w in expected])}. "
                f"Al fitxer: {count([t['type'] for t in found])}."]
    out = []
    length = next((seconds(t) for t in found if t["type"] == "video"), None)
    for number, (track, want) in enumerate(zip(found, expected)):
        props, options = track["properties"], want["options"]
        who = f"La pista {number} ({KIND.get(track['type'], track['type'])})"
        language = options.get("--language")
        if language and language.lower() not in {str(props.get(k)).lower() for k in ("language", "language_ietf")} | {
                k for k, v in BIBLIO.items() if v == props.get("language")}:
            out.append(f"{who} hauria de ser en «{language}» i és en «{props.get('language_ietf') or props.get('language')}».")
        for key, (name, flag) in FLAGS.items():
            marked = options.get(flag) in ("1", "yes", "")
            if flag in options and bool(props.get(name, props.get("flag_" + name))) != marked:
                out.append(f"{who} {'no porta' if marked else 'porta'} la marca de {MARK[key]}, i vas decidir que {'sí' if marked else 'no'}.")
        if "--track-name" in options and not same_name(options["--track-name"], props.get("track_name")):
            out.append(f"{who} s’hauria de dir «{options['--track-name']}» i es diu «{props.get('track_name') or ''}».")
        if track["type"] == "audio":
            mine = seconds(track)
            if mine is None or length is None:
                out.append(f"{who} no diu quant dura.")
            elif length - mine > SHORT:
                before = seconds(next((t for t in origin if want["source"] == t["id"]), {}))
                if before is None or before - mine > SAME:
                    out.append(f"{who} s’acaba {length - mine:.0f} s abans que el vídeo.")
    size = next((t["properties"].get("pixel_dimensions") for t in found if t["type"] == "video"), None)
    crop = "x".join(cfg["crop"].split(":")[:2]) if cfg.get("crop") else next(
        (t["properties"].get("pixel_dimensions") for t in origin if t["type"] == "video"), None)
    if size != crop:
        out.append(f"La imatge fa {size} i hauria de fer {crop}.")
    return out
