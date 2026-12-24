"""Source discovery, media metadata and typed track decisions."""
import json
import ntpath
import re
import subprocess
import time
import unicodedata
from fnmatch import fnmatch
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from tools import programs

from .base import Error, ident, read, safe, write

MKVMERGE = programs.find("mkvmerge") or "mkvmerge"
FFPROBE = programs.find("ffprobe") or "ffprobe"
PROFILES = ("film", "digital", "anim2d", "anim3d", "av1_film", "av1_anim")
FLAGS = {
    "default": ("default_track", "--default-track-flag"),
    "forced": ("forced_track", "--forced-display-flag"),
    "hi": ("hearing_impaired", "--hearing-impaired-flag"),
    "commentary": ("commentary", "--commentary-flag"),
    "original": ("original", "--original-flag"),
}
# mkvmerge writes the bibliographic code of these languages in the old language field.
BIBLIO = dict(sqi="alb", hye="arm", eus="baq", mya="bur", zho="chi", ces="cze", nld="dut", fra="fre", kat="geo", deu="ger", ell="gre",
              isl="ice", mkd="mac", mri="mao", msa="may", fas="per", ron="rum", slk="slo", bod="tib", cym="wel")
# The two letters of the new field, as the three that the form uses.
TWO = dict(ca="cat", es="spa", en="eng", ja="jpn", eu="eus", gl="glg", fr="fra", it="ita", de="deu", pt="por", ko="kor", zh="zho", nl="nld",
           ru="rus", pl="pol", sv="swe", da="dan", no="nor", nb="nob", fi="fin", cs="ces", hu="hun", ro="ron", el="ell", tr="tur", ar="ara",
           he="heb", hi="hin", th="tha", vi="vie", id="ind", uk="ukr", hr="hrv", sr="srp", sk="slk", sl="slv", bg="bul", ms="msa")
LANG = r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{1,8})*"
CROP = r"[1-9]\d{0,4}:[1-9]\d{0,4}:\d{1,5}:\d{1,5}"


def _media(root, place="entrada", extensions=(".mkv",)):
    base = safe(root, root / place)
    for folder, dirs, files in base.walk():
        for name in dirs.copy():
            try:
                safe(root, folder / name)
            except Error:
                dirs.remove(name)
        for name in files:
            if name.lower().endswith(extensions):
                try:
                    yield safe(root, folder / name)
                except Error:
                    continue


def sources(root):
    jobs = safe(root, root / "jobs")
    known, folders = {}, {}
    for job in jobs.glob("*"):
        try:
            if not safe(root, job).is_dir():
                continue
            for file, key in (("job.json", "source"), ("series.json", "source_dir")):
                config = read(safe(root, job / file), {})
                if isinstance(config, dict) and isinstance(config.get(key), str) and not (config.get("patch") or config.get("trim")):
                    if key == "source":
                        known[Path(config[key])] = ident(job)
                    else:  # another season of the same folder is still free
                        folders.setdefault(Path(config[key]), []).append((str(config.get("pattern", "*")), ident(job)))
        except (Error, OSError):
            continue
    result = []
    for path in _media(root):
        try:
            stat = path.stat()
        except OSError:
            continue
        result.append(dict(id=ident(path), name=path.relative_to(root / "entrada").as_posix(),
                           size=stat.st_size, mtime=stat.st_mtime,
                           copying=time.time() - stat.st_mtime < 30,
                           titleId=known.get(path) or next((i for p, i in folders.get(path.parent, []) if fnmatch(path.name, p)), None)))
    return sorted(result, key=lambda row: row["name"].casefold())


def source_path(root, source_id):
    for path in _media(root):
        if ident(path) == source_id:
            return path
    raise Error(404, "No s’ha trobat la font.")


def same_name(one, other):
    """On a Mac, mkvmerge writes «à» as an «a» and its accent."""
    return unicodedata.normalize("NFC", one or "") == unicodedata.normalize("NFC", other or "")


def _inspect(*args):
    data = subprocess.run(args, capture_output=True, timeout=60, check=True)
    return json.loads(data.stdout.decode("utf-8-sig"))


def _number(value):
    try:
        return float(Fraction(str(value)))
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def _language(props):
    """One code for each language: a file says "cat", another one "ca". The new field wins: without the old one, that reads "eng"."""
    code = props.get("language_ietf") or props.get("language")
    return TWO.get(code) or next((k for k, v in BIBLIO.items() if v == code), code)


def _weights(tracks, seconds, size):
    """Fills `bytes` of every track: what the muxer counted, else its bit rate by its length (`rough`), else None."""
    if sum(t["bytes"] or 0 for t in tracks) > 1.05 * size:  # counted for another file, and copied into this one (a little more is only compression)
        for t in tracks:
            t["bytes"] = None
    for t in tracks:
        rate = t.pop("rate")
        if t["bytes"] is None and rate and seconds:
            t.update(bytes=round(rate / 8 * seconds), rough=True)
    video = [t for t in tracks if t["type"] == "video"]
    if len(video) == 1 and video[0]["bytes"] is None and all(t["bytes"] is not None for t in tracks if t["type"] == "audio"):
        left = size - sum(t["bytes"] or 0 for t in tracks)  # subtitles weigh next to nothing
        video[0].update(bytes=left if left > 0 else None, rough=True)


def mark(path):
    """{encoder, crf} that x264 or x265 wrote in the first frame, or None. A clue: it can be taken out, and some discs carry it too."""
    try:
        head = subprocess.run([Path(FFPROBE).with_name("ffmpeg" + Path(FFPROBE).suffix), "-v", "error", "-nostdin", "-i", str(path), "-map", "0:v:0",
                               "-map_metadata", "-1", "-map_chapters", "-1", "-c", "copy", "-frames:v", "1", "-f", "matroska", "-"],
                              capture_output=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(rb"(x26[45]) (?:- core|\(build) ?\d+[ -~]*options: ([ -~]*)", head)
    if not found:
        return None
    crf = re.search(rb"\bcrf=([\d.]+)", found[2]) if b"rc=crf" in found[2] else None
    return dict(encoder=found[1].decode(), crf=float(crf[1]) if crf else None)


def hdr10plus(path, length):
    """Whether the picture carries HDR10+, looked for at three moments of it. None if it cannot be read."""
    try:
        data = _inspect(FFPROBE, "-v", "error", "-select_streams", "v:0", "-read_intervals", ",".join(f"{(length or 0) * x:.0f}%+#8" for x in (0, .35, .7)),
                        "-show_entries", "frame=pts_time:frame_side_data=side_data_type", "-of", "json", str(path))
        return any("2094-40" in d.get("side_data_type", "") for f in data["frames"] for d in f.get("side_data_list", []))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def probe(path):
    try:
        mkv = _inspect(MKVMERGE, "-J", str(path))
        info = _inspect(FFPROBE, "-v", "error", "-show_format", "-show_streams",
                        "-show_chapters", "-of", "json", str(path))
        streams = {s["index"]: s for s in info["streams"]}
        video = next((s for s in streams.values() if s["codec_type"] == "video"), {})
        tracks = []
        for t in mkv["tracks"]:
            p = t["properties"]
            s = streams.get(t["id"], {})
            tags = s.get("tags", {})
            bps = _number(p.get("tag_bps") or tags.get("BPS") or s.get("bit_rate"))
            events = _number(p.get("tag_number_of_frames") or tags.get("NUMBER_OF_FRAMES"))
            count = _number(p.get("tag_number_of_bytes") or tags.get("NUMBER_OF_BYTES"))
            tracks.append(dict(tid=t["id"], type=t["type"], codec=t["codec"],
                               bytes=int(count) if count else None, rough=False, rate=_number(s.get("bit_rate")) or (None if count else bps),
                               language=_language(p), old=p.get("language"),
                               name=p.get("track_name"), channels=p.get("audio_channels"),
                               kbps=round(bps / 1000) if bps is not None else None, profile=s.get("profile") if t["type"] == "audio" else None,
                               events=int(events) if t["type"] == "subtitles" and events is not None else None,
                               **{k: p.get(key, p.get("flag_" + key)) for k, (key, _) in FLAGS.items()}))
        length = _number(info.get("format", {}).get("duration"))
        _weights(tracks, length, path.stat().st_size)
        transfer = video.get("color_transfer")
        dv = any("DOVI" in item.get("side_data_type", "") for item in video.get("side_data_list", []))
        return dict(tracks=tracks, width=video.get("width"), height=video.get("height"),
                    fps=_number(video.get("avg_frame_rate")) or _number(video.get("r_frame_rate")),
                    duration=length, attached=sum(a.get("size", 0) for a in mkv.get("attachments", [])),
                    hdr=dv or (transfer in ("smpte2084", "arib-std-b67") if transfer else None),
                    dovi=dv, plus=hdr10plus(path, length) if transfer == "smpte2084" else False, made=mark(path), chapters=len(info["chapters"]) if "chapters" in info else None)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, StopIteration):
        raise Error(422, "No s’han pogut llegir les pistes de la font.") from None


def uhd_hdr(meta):
    """4K HDR, or not known: its VMAF is not measured whole."""
    if not meta.get("width") or not meta.get("height"):
        return True
    return bool((meta["width"] >= 3840 or meta["height"] >= 2160) and (meta.get("hdr") is not False or meta.get("dovi")))


@lru_cache(64)
def seconds(path, stamp):
    try:
        return _number(_inspect(FFPROBE, "-v", "error", "-show_format", "-of", "json", path)["format"].get("duration"))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def _filename(name):
    if (not isinstance(name, str) or not name.strip() or name != name.strip()
            or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or ntpath.isreserved(name)):
        raise Error(422, "El nom de fitxer no és vàlid.")
    return name


def create(root, body):
    job = safe(root, root / "jobs" / _filename(body.get("name")))
    output = safe(root, root / "sortida" / _filename(body.get("output")))
    if output.suffix.lower() != ".mkv":
        raise Error(422, "La sortida ha de ser un fitxer MKV.")
    source = source_path(root, body.get("sourceId"))
    if output.exists() or job.exists():
        raise Error(409, "Ja existeix la carpeta o el fitxer de sortida.")
    try:
        job.mkdir(parents=True)
    except FileExistsError:
        raise Error(409, "Ja existeix la carpeta.") from None
    write(job / "job.json", dict(source=source.as_posix(), output=output.as_posix()))
    return {"id": ident(job)}


def _require(ok):
    if not ok:
        raise Error(422, "Revisa el perfil, el retall i les pistes seleccionades.")


def validate_mux(config, job=None):
    """Recheck disk arguments before launch, including legacy series templates."""
    syntax = {
        "--audio-tracks": r"\d+(?:,\d+)*",
        "--subtitle-tracks": r"\d+(?:,\d+)*",
        "--language": rf"\d+:{LANG}",
        "--track-name": r"\d+:[^\x00-\x1f]*",
        "--track-order": r"\d+:\d+(?:,\d+:\d+)*",
        **{flag: r"\d+:(?:0|1|yes|no)" for _, flag in FLAGS.values()},
    }
    _require(isinstance(config, dict))
    for key in ("mkvmerge_source_args", "mkvmerge_extra"):
        args = config.get(key, ["--no-video"] if key == "mkvmerge_source_args" else [])
        _require(isinstance(args, list) and all(isinstance(s, str) for s in args))
        if key == "mkvmerge_source_args":
            _require("--no-video" in args)
        it = iter(args)
        for arg in it:
            if arg in ("--no-video", "--no-audio", "--no-subtitles"):
                continue
            if arg in syntax:
                _require(re.fullmatch(syntax[arg], next(it, "")))
                continue
            _require(key == "mkvmerge_extra")
            if job and Path(arg).is_absolute():
                safe(job, Path(arg))
                _require(arg.lower().endswith((".mka", ".srt")))
            else:
                _require(re.fullmatch(r"\{jobdir\}/(?:audio|subs|srt)/[\w.-]+\.(?:mka|srt)", arg))


def options(track, tid):
    return ["--language", f"{tid}:{track['language']}", "--track-name", f"{tid}:{track['name']}",
            *(x for key, (_, flag) in FLAGS.items() for x in (flag, f"{tid}:{int(track[key])}"))]


def flac_file(folder, tid):
    """Where audio_flac.py leaves a track, as an argument of mkvmerge."""
    return f"{folder}/audio/audio_{tid}.flac.mka"


def exact(track):
    """Whether FLAC keeps all that a track has. mkvmerge calls DTS:X "DTS-HD Master Audio" too: only ffprobe tells it, and its objects would be lost."""
    return track.get("profile") == "DTS-HD MA"


def mux(tracks, order, metadata, job=None):
    """The arguments of these decisions. The tracks that go to FLAC are files of their own, in the folder of the `job`, or of each episode."""
    _require(isinstance(tracks, list) and isinstance(order, list))
    types = {t["tid"]: t["type"] for t in metadata["tracks"]}
    kept = {}
    seen = set()
    for track in tracks:
        _require(isinstance(track, dict))
        tid = track.get("tid")
        _require(type(tid) is int and tid in types and tid not in seen and type(track.get("keep")) is bool)
        seen.add(tid)
        if track["keep"]:
            kept[tid] = track
    videos = [i for i in types if types[i] == "video"]
    _require(len(videos) == 1 and set(types) - seen <= set(videos))
    video = videos[0]
    _require(video not in seen or video in kept)
    _require(all(type(i) is int for i in order) and len(order) == len(set(order)))
    _require(set(order) - {video} == set(kept) - {video})
    source = {t["tid"]: t for t in metadata["tracks"]}
    _require(all(type(t.get("flac", False)) is bool for t in kept.values()))
    flac = [i for i in order if kept.get(i, {}).get("flac")]
    if not all(exact(source[i]) for i in flac):
        raise Error(422, "Només es pot passar a FLAC una pista DTS-HD MA sense DTS:X.")
    args, extra = ["--no-video"], []
    for kind, option, drop in (("audio", "--audio-tracks", "--no-audio"),
                               ("subtitles", "--subtitle-tracks", "--no-subtitles")):
        ids = [str(i) for i in order if types[i] == kind and i not in flac]
        args.extend([option, ",".join(ids)] if ids else [drop])
    config = {"mkvmerge_source_args": args}
    for tid, track in kept.items():
        language = track.get("language")
        _require(isinstance(language, str) and re.fullmatch(LANG, language))
        if tid == video:
            config["video_language"] = language
            continue
        _require(isinstance(track.get("name"), str))
        _require(all(type(track.get(key)) is bool for key in FLAGS))
        if tid not in flac:
            args.extend(options(track, tid))
    folder = job.as_posix() if job else "{jobdir}"
    for tid in flac:
        extra += [*options(kept[tid], 0), flac_file(folder, tid)]
    # encode.py adds the encoded video as file 0, the source as file 1.
    sequence = order if video in order else [video, *order]
    place = {video: "0:0", **{tid: f"{n}:0" for n, tid in enumerate(flac, 2)}}
    config["mkvmerge_extra"] = [*extra, "--track-order", ",".join(place.get(i, f"1:{i}") for i in sequence)]
    config["flac_tids"] = flac
    validate_mux(config, job)
    return config


def retire(job):
    """Samples and crops made with other settings prove nothing now, and --reuse would take them. Set aside, not deleted."""
    old = [d for d in (safe(job, job / "samples"), safe(job, job / "crops")) if d.is_dir()]
    if old:
        aside = safe(job, job / time.strftime("abans_%Y%m%d_%H%M%S"))
        try:
            aside.mkdir()
            for folder in old:
                folder.rename(aside / folder.name)
        except OSError:
            raise Error(409, "No s’han pogut apartar les mostres anteriors. Tanca el programa que les tingui obertes.") from None


def turned(*groups):
    """Whether no DTS-HD MA is left as it was in any of these (tracks, metadata): then the name of the finished file has to say FLAC."""
    kept = [t for tracks, metadata in groups for t in tracks if t["keep"]
            and "DTS-HD Master" in next(m.get("codec") or "" for m in metadata["tracks"] if m["tid"] == t["tid"])]
    return bool(kept) and all(t.get("flac") for t in kept)


def flac_name(name):
    return re.sub(r"\bDTS-HD[ .]?MA\b", "FLAC", name)


def by_hand(config, tids=(), job=None):
    """Whether it has arguments that mux() does not write: the form cannot read them back, and would lose them. `tids` = flac_tids."""
    args, extra = config.get("mkvmerge_source_args", ["--no-video"]), config.get("mkvmerge_extra", [])
    own = {"--no-video", "--no-audio", "--no-subtitles", "--audio-tracks", "--subtitle-tracks", "--language",
           "--track-name", *(flag for _, flag in FLAGS.values())}
    folder, files, it = job.as_posix() if job else "{jobdir}", [], iter(extra[:-2])
    for arg in it:  # besides the order there are only the files of the tracks that go to FLAC, each one after its options
        if arg.startswith("--"):
            if arg not in own or not next(it, "").startswith("0:"):
                return True
        else:
            files.append(arg)
    return (any(a.startswith("-") and a not in own for a in args) or bool(extra) and extra[-2:-1] != ["--track-order"]
            or sorted(files) != sorted(flac_file(folder, tid) for tid in tids) or args != ["--no-video"] and not extra)


def decisions(root, job, body):
    file = safe(root, job / "job.json")
    config = read(file)
    if (job / "encode_state.json").exists():
        raise Error(409, "Aquest títol ja està encodat: les decisions ja no es poden canviar.")
    _require(isinstance(config, dict) and isinstance(config.get("source"), str))
    if by_hand(config, config.get("flac_tids") or [], job):
        raise Error(409, "Aquest títol té pistes o arguments posats a mà. Canvia’ls directament al job.json.")
    profile, crop = body.get("profile"), body.get("crop")
    _require(profile in PROFILES and (crop is None or isinstance(crop, str) and re.fullmatch(CROP, crop)))
    path = safe(root, Path(config["source"]))
    _require(path.is_relative_to(root / "entrada") and path.is_file() and path.suffix.lower() == ".mkv")
    metadata = probe(path)
    if crop:
        width, height, left, top = map(int, crop.split(":"))
        _require(metadata["width"] and metadata["height"]
                 and left + width <= metadata["width"] and top + height <= metadata["height"])
    config.update(mux(body.get("tracks"), body.get("order"), metadata, job))
    if not config["flac_tids"]:
        del config["flac_tids"]
    if isinstance(config.get("output"), str):
        output = Path(config["output"])
        before = config.pop("output_dts", output.name)  # its name before FLAC, to have it back
        name = flac_name(before) if turned((body["tracks"], metadata)) else before
        if name != before:
            config["output_dts"] = before
        if name != output.name:
            if output.with_name(name).exists():
                raise Error(409, f"A sortida ja hi ha «{name}», que és com s’hauria de dir el fitxer final.")
            config["output"] = output.with_name(name).as_posix()
    if (config.get("profile"), config.get("crop") or None) != (profile, crop or None):
        retire(job)
        config.pop("crf", None)
    config.update(profile=profile, crop=crop)
    config.update({key: metadata[key] for key in ("width", "height", "hdr", "dovi", "fps")})
    write(file, config)
    return {"id": ident(job)}
