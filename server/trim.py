"""Keep only some parts of a finished encode, in one new file. Runs from the tools directory.
usage: trim.py FOLDER      (FOLDER/job.json has "trim": {"base": finished MKV, "job": its folder, "keep": [[first, last]]}, shown frames)

Picture: whole groups are copied and only the frames between a cut and the nearest key frame are encoded again (see patch.py).
Sound: lossless with a simple packet (FLAC, PCM) is cut at the sample and stays lossless; any other codec is never encoded again: its own packets
are copied, and each part begins at most half a packet early or late, an error that does not add up.
Subtitles and chapters: every time goes through one function, moved(), that takes out what is not kept.
"""
from fractions import Fraction
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

import patch

EXACT = ("flac", "alac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_s16be", "pcm_s24be")
FLAGS = dict(default_track="default-track-flag", forced_track="forced-display-flag", enabled_track="track-enabled-flag",
             flag_hearing_impaired="hearing-impaired-flag", flag_visual_impaired="visual-impaired-flag",
             flag_text_descriptions="text-descriptions-flag", flag_original="original-flag", flag_commentary="commentary-flag")


def plan(packets, keep, crf, number=lambda packet: None):
    """The pieces of patch.build for the parts that stay: [(first, last)] shown frames, both included, in order."""
    times = sorted(p[0] for p in packets)
    shown = {t: i for i, t in enumerate(times)}
    keys = [i for i, p in enumerate(packets) if p[1]]
    if len(shown) != len(packets) or not keys or keys[0]:
        raise ValueError("this video cannot be cut")
    at = [shown[packets[k][0]] for k in keys]  # when each key frame is shown
    first = [min(shown[p[0]] for p in packets[a:b]) for a, b in zip(keys, [*keys[1:], len(packets)])] + [len(packets)]  # and its group begins
    step = (times[-1] - times[0]) / max(1, len(times) - 1)
    pieces, done, before = [], 0, -1
    for a, last in keep:
        end = last + 1
        if not before < a < end <= len(packets):
            raise ValueError("a part is outside the film, or before the one that goes first")
        before = last
        shift = times[0] + done * step - times[a]
        i = next((i for i, n in enumerate(at) if n >= a), len(at))  # the first key frame that can open a copy
        j = max(j for j, n in enumerate(first) if n <= end)         # the copy ends where this group begins
        new = lambda x, y: dict(kind="new", first=x, last=y, crf=crf, shift=shift)
        if i < j and at[i] == a and pieces and pieces[-1]["kind"] == "copy":  # a copy only follows a new piece: the last group before it is made new
            old = pieces.pop()
            g = max(n for n, k in enumerate(keys) if k < old["end"])
            begin = at[g]
            if keys[g] > old["start"]:
                pieces.append(dict(patch.copy(packets, keys, keys.index(old["start"]), g), shift=old["shift"]))
                begin = first[g]
            pieces.append(dict(kind="new", first=begin, last=first[g + 1], crf=crf, shift=old["shift"]))
        while i < j and (at[i] > a or pieces) and number(keys[i]) == 0 and patch.clash(at[i] - a or pieces[-1]["last"] - pieces[-1]["first"], 0):
            i += 1
        if i >= j:
            pieces.append(new(a, end))
        else:
            if at[i] > a:
                pieces.append(new(a, at[i]))
            pieces.append(dict(patch.copy(packets, keys, i, j), shift=shift))
            if first[j] < end:
                pieces.append(new(first[j], end))
        done += end - a
    return patch.split(pieces, number)


def uneven(times, step):
    """Whether some frame is not where the frame rate says: the sound is cut by it."""
    start = min(times)
    return any(abs(t - start - i * step) > step / 2 for i, t in enumerate(sorted(times)))


def moved(t, spans):
    """The time in the new file of a time of the old one; what is taken out has the time of what follows it."""
    return sum(min(max(t, a), b) - a for a, b in spans)


def expression(var, spans, tb):
    """moved(), for a bitstream filter, in units of the track."""
    return "+".join(f"clip({var},{round(a / tb)},{round(b / tb)})-{round(a / tb)}" for a, b in spans)


def sound(packets, spans, late=False):
    """packets: [(time, duration, key)]. Which ones stay, as [(first, last, how much later in seconds)]. late: a part may begin after a gap
    (TrueHD, that can only begin every 0.1 s), so that it is never out of time."""
    parts, clock, start = [], 0.0, 0.0  # clock: where the sound of the new file has got to; start: where the picture has
    for a, b in spans:
        heads = [i for i, p in enumerate(packets) if p[2] and a - 1 < p[0] < b]
        if late:
            head = next((i for i in heads if packets[i][0] >= a - .0005), None)
        else:
            if heads and clock < start - packets[heads[0]][1]:
                clock = start  # there was a silence without packets
            head = min(heads, key=lambda i: abs(packets[i][0] - a - clock + start), default=None)
        if head is not None:
            t, size, _ = packets[head][:3]
            shift = start - a if late or t - a > clock - start + size else clock - t
            last = head
            while last + 1 < len(packets) and packets[last + 1][0] + packets[last + 1][1] / 2 <= b:
                last += 1
            parts.append((head, last, shift))
            clock = packets[last][0] + packets[last][1] + shift
        start += b - a
    return parts


def pictures(times, spans):
    """Which packets of a picture subtitle stay, as [(first, last)]. The last one before a part comes too: it says what is on screen (often nothing)."""
    parts, before = [], 0
    for a, b in spans:
        inside = [i for i in range(before, len(times)) if times[i] < b]
        ahead = [i for i in inside if times[i] < a]
        inside = inside[max(0, len(ahead) - 1):]
        if inside:
            parts.append((inside[0], inside[-1]))
            before = inside[-1] + 1
    return parts


def chapters(xml, spans, lead=0):
    """The chapters of the old file (mkvextract's XML) with the times of the new one; those with nothing left are out."""
    root = ET.fromstring(xml)
    read = lambda text: sum(Fraction(x) * u for x, u in zip(text.strip().split(":"), (3600, 60, 1)))
    end = sum(b - a for a, b in spans)

    def write(t):
        ns = round(t * 10**9)
        return f"{ns // 3600 // 10**9:02}:{ns // 60 // 10**9 % 60:02}:{ns // 10**9 % 60:02}.{ns % 10**9:09}"

    left = 0
    for edition in root.findall("EditionEntry"):
        atoms = edition.findall("ChapterAtom")
        starts = [read(a.findtext("ChapterTimeStart")) for a in atoms]
        for n, atom in enumerate(atoms):
            start = moved(starts[n], spans)
            if start >= (moved(starts[n + 1], spans) if n + 1 < len(atoms) else end):
                edition.remove(atom)
                continue
            left += 1
            atom.find("ChapterTimeStart").text = write(start + lead if start else 0)
            for child in [*atom.findall("ChapterTimeEnd"), *atom.findall("ChapterAtom")]:
                atom.remove(child)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") if left else None


def main(folder):
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    import common as c

    job = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
    state = folder / "encode_state.json"
    if not (state.exists() and Path(job["output"]).is_file()):
        what, old = job["trim"], c.video_info(job["trim"]["base"])
        first, fdur = old["first_pts"], old["fdur"]
        spans = [(first + a * fdur, first + (b + 1) * fdur) for a, b in what["keep"]]
        if not what["keep"][0][0]:
            spans[0], first = (0, spans[0][1]), 0  # with whatever is heard before the first picture

        def planned(stored, number):
            if uneven([p[0] for p in stored], fdur):
                c.log("ERROR: variable frame rate: the sound cannot be cut where the picture is", str(folder / "encode.log"))
                sys.exit(1)
            return plan(stored, what["keep"], job["crf"], number)

        patch.build(c, folder, job, what, planned, lambda stop: rest(c, folder, what["base"], spans, first, stop))
    return check(c, folder, job, json.loads(state.read_text(encoding="utf-8"))["pieces"])


def listed(c, path, index):
    r = c.run([c.FFPROBE, "-v", "error", "-select_streams", str(index), "-show_entries", "packet=pts_time,duration_time,flags,data_hash",
               "-show_data_hash", "md5", "-of", "compact=p=0", str(path)])
    rows = [dict(x.split("=", 1) for x in line.split("|") if "=" in x) for line in r.stdout.splitlines()]
    return [(float(p["pts_time"]), float(p["duration_time"]) if p.get("duration_time", "N/A") != "N/A" else 0.0, "K" in p["flags"], p["data_hash"]) for p in rows if "data_hash" in p]


def rest(c, folder, base, spans, lead, stop):
    """Cuts everything but the picture into one file, and says how mkvmerge must take it."""
    tracks = c.mkv_json(base)["tracks"]
    streams = [s for s in c.probe(base, "-show_streams")["streams"] if s["codec_type"] in ("video", "audio", "subtitle")
               and not s.get("disposition", {}).get("attached_pic")]
    others = [(t, s) for t, s in zip(tracks, streams, strict=True) if t["type"] != "video"]
    args, graph, wanted, order, total = [], [], {}, ["0:0"], sum(b - a for a, b in spans)
    number = {"audio": 0, "subtitles": 0}
    for n, (t, s) in enumerate(others):
        kind, codec = t["type"], s["codec_name"]
        k, number[kind] = number[kind], number[kind] + 1
        out = f"{'a' if kind == 'audio' else 's'}:{k}"
        if kind == "audio" and codec in EXACT:
            rate, bits = int(s["sample_rate"]), int(s.get("bits_per_raw_sample") or s.get("bits_per_sample") or 16)
            late, cuts = float(s.get("start_time") or 0), "".join(f"[i{n}_{i}]" for i in range(len(spans)))
            fmt = "s16" if bits <= 16 else "s32"
            graph.append(f"[0:{s['index']}]" + (f"adelay=delays={round(late * rate)}S:all=1," if late > 0 else "") + f"asplit={len(spans)}{cuts}")
            for i, (a, b) in enumerate(spans):
                x, y = round(a * rate), round(b * rate)
                graph.append(f"[i{n}_{i}]atrim=start_sample={x}:end_sample={y},asetpts=N/SR/TB,apad=whole_len={y - x}[o{n}_{i}]")
            graph.append("".join(f"[o{n}_{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=0:a=1,aformat=sample_fmts={fmt}[t{n}]")
            args += ["-map", f"[t{n}]", f"-c:{out}", "flac" if codec == "alac" else codec]
            if codec in ("flac", "alac"):
                args += [f"-compression_level:{out}", "8", *([f"-bits_per_raw_sample:{out}", str(bits)] if bits > 16 else [])]
        else:
            packets = listed(c, base, s["index"])
            args += ["-map", f"0:{s['index']}", f"-c:{out}", "copy"]
            if kind == "audio":
                parts = sound(packets, spans, codec in ("truehd", "mlp"))
                late = [round(shift * 1000) for *_, shift in parts]
                pts = "PTS" + "".join(f"+between(PTS,{round(packets[a][0] * 1000)},{round(packets[b][0] * 1000)})*({ms})" for (a, b, _), ms in zip(parts, late))
                moves = f"ts='{pts}'"
            elif t["codec"] in ("HDMV PGS", "VobSub") or not all(p[1] for p in packets):
                parts = pictures([p[0] for p in packets], spans)
                moves = f"ts='{expression('PTS', spans, Fraction(1, 1000))}'"
            else:
                parts = [(i, i) for i, p in enumerate(packets) if moved(p[0] + p[1], spans) - moved(p[0], spans) > .0015]
                start, end = (expression(v, spans, Fraction(1, 1000)) for v in ("PTS", "(PTS+DURATION)"))
                moves = f"ts='{start}':duration='{end}-({start})'"
                runs = []
                for i, _ in parts:  # one line after another: one run
                    runs[-1:] = [(runs[-1][0], i)] if runs and runs[-1][1] == i - 1 else [*runs[-1:], (i, i)]
                parts = runs
            wanted[n] = [p[3] for a, b, *_ in parts for p in packets[a:b + 1]]
            if not wanted[n]:
                print(f"Track {t['id']} has nothing left", flush=True)
            stay = "+".join(f"between(n,{p[0]},{p[1]})" for p in parts) or "0"
            args += [f"-bsf:{out}", "noise=drop='" + f"not({stay})".replace(",", "\\,") + "',setts=" + moves.replace(",", "\\,")]
    file = folder / "rest.mkv"
    taken = []
    if others:
        script = folder / "rest.txt"
        script.write_text(";\n".join(graph), encoding="utf-8")
        c.run([c.FFMPEG, "-v", "error", "-copyts", "-i", base, *(["-/filter_complex", str(script)] if graph else []), *args, "-map_chapters", "-1",
               "-max_interleave_delta", "0", "-avoid_negative_ts", "disabled", "-y", str(file)])
        for n, want in wanted.items():
            if [p[3] for p in listed(c, file, n)] != want:
                stop(f"track {others[n][0]['id']}: the packets kept are not those of the old file")
        for n, (t, s) in enumerate(others):
            p = t["properties"]
            taken += ["--language", f"{n}:{p.get('language_ietf') or p.get('language', 'und')}", "--track-name", f"{n}:{p.get('track_name', '')}"]
            if lead > .0005:  # the picture begins later than 0, as in the old file
                taken += ["--sync", f"{n}:{round(lead * 1000)}"]
            for key, flag in FLAGS.items():
                if key in p:
                    taken += [f"--{flag}", f"{n}:{'yes' if p[key] else 'no'}"]
            order.append(f"1:{n}")
        taken += ["--no-chapters", "--no-global-tags", "--no-track-tags", str(file)]
    r = c.run([c.MKVEXTRACT, base, "chapters"], check=False)
    names = chapters(r.stdout.lstrip("\ufeff"), spans, lead) if "<Chapters>" in r.stdout else None
    if names:
        (folder / "chapters.xml").write_text(names, encoding="utf-8")
    print(f"Sound, subtitles and chapters cut to {total:.3f} s", flush=True)
    return [*taken, *(["--chapters", str(folder / "chapters.xml")] if names else []), "--no-video", "--no-audio", "--no-subtitles", "--no-chapters",
            "--no-global-tags", "--no-track-tags", base, "--track-order", ",".join(order)]


def alike(c, job, codec, at, ref, count):
    """PSNR of some frames of the new file against the source. Not VMAF: in a few frames that hardly move it prefers the wrong ones."""
    crop = f"crop={job['crop']}," if job.get("crop") else ""
    cut = f"trim=end_frame={count},setpts=N/(FRAME_RATE*TB),format=yuv420p10le"
    r = c.run([c.FFMPEG_FULL if codec == "av1" else c.FFMPEG, "-hide_banner", "-seek_timestamp", "1", "-ss", f"{at:.4f}", "-i", job["output"],
               "-seek_timestamp", "1", "-ss", f"{ref:.4f}", "-i", job["source"], "-lavfi",
               f"[0:v:0]{cut}[a];[1:v:0]{crop}{cut}[b];[a][b]psnr=shortest=1", "-an", "-sn", "-f", "null", "-"])
    return float(re.findall(r"average:(\S+)", r.stderr)[-1])


def check(c, folder, job, pieces):
    """Every new piece against the source, one frame before and after too: the right place must be the best. Writes verify_result.json."""
    src, out = c.video_info(job["source"]), c.video_info(job["output"])
    at = bad = 0
    for p in pieces:
        n = p["last"] - p["first"] if p["kind"] == "new" else p["count"]
        if p["kind"] == "new":
            place = lambda info, frame: max(0, info["first_pts"] + (frame - .5) * info["fdur"])
            res = {off: alike(c, job, out["codec"], place(out, at), place(src, p["first"] + off), min(n, round(10 / src["fdur"])))
                   for off in (-1, 0, 1) if p["first"] + off >= 0}
            ok = res[0] > 25 and res[0] >= max(res.values()) - .5  # nothing moves: all the same
            bad += not ok
            c.log(f"{'OK ' if ok else 'BAD'} frames {at}-{at + n - 1}: " + " | ".join(f"{k:+d} {v:.1f} dB" for k, v in res.items()), str(folder / "verify.log"))
        at += n
    c.log("ALIGNMENT OK" if not bad else f"ALIGNMENT PROBLEMS: {bad} pieces", str(folder / "verify.log"))
    dv = None
    if json.loads((folder / "encode_state.json").read_text(encoding="utf-8")).get("dolby_vision"):
        c.dovi_extract(job["output"], str(folder / "dv_check.bin"))
        dv = int(c.dovi_summary(str(folder / "dv_check.bin"))[0] != at)
        c.log("DOLBY VISION OK" if not dv else "DOLBY VISION PROBLEMS: not one record for each frame", str(folder / "verify.log"))
    (folder / "verify_result.json").write_text(json.dumps(dict(alignment_bad=bad, dolby_vision_bad=dv)), encoding="utf-8")
    return 1 if bad or dv else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
