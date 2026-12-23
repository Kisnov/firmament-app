"""Playing a finished encode in the page. Its own picture packets are copied into fragmented MP4, so what is seen is the encode;
only a browser that cannot decode it gets a converted one, and the page says so. Browsers do not read DTS or TrueHD: the sound goes as FLAC."""
from functools import lru_cache
import re
import subprocess

from .base import Error, read, require, safe
from .scenes import FFMPEG, place, tone
from .sources import FFPROBE, _inspect, _number

TEXT = ("subrip", "ass", "ssa", "mov_text", "webvtt", "text")
H264 = {"Constrained Baseline": "42E0", "Baseline": "4200", "Main": "4D40", "High": "6400", "High 10": "6E00"}


def encoded(root, job, ep):
    """The file of an encode that got to its end, well aligned or not."""
    job, _ = place(job, ep)
    output = read(safe(job, job / "job.json"), {}).get("output")
    require(output and (safe(job, job / "encode_state.json").is_file() or safe(job, job / "verify_result.json").is_file()),
            "Aquest encode encara no està acabat.", 409)
    file = safe(root / "sortida", root / "sortida" / output)
    require(file.is_file(), "El fitxer encodat ja no hi és.", 409)
    return file


def codec(video):
    """The name a browser knows this picture by, or None."""
    level, profile = video.get("level") or 0, video.get("profile")
    match video.get("codec_name"):
        case "hevc" if profile in ("Main", "Main 10"):
            return f"hvc1.{'1.6' if profile == 'Main' else '2.4'}.L{level}.B0"
        case "h264" if profile in H264:
            return f"avc1.{H264[profile]}{level:02X}"
        case "av1" if profile == "Main":
            return f"av01.0.{level:02}M.{'10' if '10' in video.get('pix_fmt', '') else '08'}"


@lru_cache(64)
def _streams(path, mtime):
    return _inspect(FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", path)


def about(file):
    try:
        data = _streams(str(file), file.stat().st_mtime_ns)
        video = next(s for s in data["streams"] if s["codec_type"] == "video" and not s["disposition"].get("attached_pic"))
        tracks = dict(audio=[], subtitle=[])
        for s in data["streams"]:
            if s["codec_type"] in tracks:
                tags = s.get("tags", {})
                row = dict(index=s["index"], codec=s["codec_name"], language=tags.get("language"), name=tags.get("title"), default=bool(s["disposition"]["default"]))
                tracks[s["codec_type"]].append(dict(row, channels=s.get("channels")) if s["codec_type"] == "audio" else dict(
                    row, text=s["codec_name"] in TEXT, styled=s["codec_name"] in ("ass", "ssa")))
        return video, dict(duration=_number(data["format"]["duration"]), start=_number(video.get("start_time")) or 0, fps=_number(video["r_frame_rate"]),
                           width=video["width"], height=video["height"], codec=codec(video), format=video["codec_name"],
                           hdr=video.get("color_transfer") in ("smpte2084", "arib-std-b67"),
                           dovi=any("DOVI" in d.get("side_data_type", "") for d in video.get("side_data_list", [])),
                           audio=tracks["audio"], subs=tracks["subtitle"])
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, StopIteration):
        raise Error(422, "No s’ha pogut llegir el fitxer encodat.") from None


@lru_cache(1)
def h264():
    """The encoder of the graphics card if it works here: the processor may be busy with an encode."""
    card = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
    test = subprocess.run([FFMPEG, "-v", "quiet", "-f", "lavfi", "-i", "color=s=256x256", "-frames:v", "1", *card, "-f", "null", "-"], timeout=30)
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"] if test.returncode else card


def command(file, video, audio, at, convert):
    """FFmpeg from the key frame before `at`, with every frame at its own time in the film."""
    if convert:
        picture = ["-vf", f"scale='min(1920,iw)':-2,{tone(video, 'tv')}format=yuv420p", *h264(), "-bf", "0", "-g", "48"]
    else:
        picture = ["-c:v", "copy", *(["-tag:v", "hvc1"] if video["codec_name"] == "hevc" else [])]
    sound = [] if audio is None else ["-map", f"0:{audio}", "-c:a", "flac", "-sample_fmt", "s16"]
    # frag_discont keeps the times of the film; negative_cts_offsets, those of the frames shown out of order.
    return [FFMPEG, "-v", "quiet", "-nostdin", *(["-hwaccel", "auto"] if convert else []), "-copyts", "-seek_timestamp", "1", "-ss", f"{max(0, at - .5):.3f}",
            "-i", str(file), "-map", f"0:{video['index']}", *sound, "-map_chapters", "-1", "-map_metadata", "-1", *picture, "-avoid_negative_ts", "disabled",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof+frag_discont+negative_cts_offsets", "-f", "mp4", "-"]


@lru_cache(16)
def _subtitles(path, mtime, index):
    return subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-copyts", "-i", path, "-map", f"0:{index}", "-f", "webvtt", "-"],
                          capture_output=True, timeout=300, check=True).stdout.decode()


def get(root, job, route, query):
    file = encoded(root, job, query.get("ep"))
    video, info = about(file)

    def track(key, rows):
        value = query.get(key, "")
        require(re.fullmatch(r"[0-9]{1,4}", value) and int(value) in [t["index"] for t in rows])
        return int(value)

    match route:
        case []:
            return info
        case ["stream"]:
            at = query.get("t", "0")
            require(re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6})?", at) and float(at) <= info["duration"] and query.get("convert", "0") in ("0", "1"))
            args = command(file, video, track("audio", info["audio"]) if "audio" in query else None, float(at), query.get("convert") == "1")
            return subprocess.Popen(args, stdout=subprocess.PIPE)
        case ["subs"]:
            index = track("n", [t for t in info["subs"] if t["text"]])
            try:
                return dict(vtt=_subtitles(str(file), file.stat().st_mtime_ns, index))
            except (OSError, subprocess.SubprocessError, ValueError):
                raise Error(422, "No s’han pogut llegir aquests subtítols.") from None
    raise Error(404, "No s’ha trobat el recurs.")
