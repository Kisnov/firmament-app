"""Encode again only some scenes of a finished encode and copy the rest as it is. Runs from the tools directory.
usage: patch.py FOLDER      (FOLDER/job.json has "patch": {"base": finished MKV, "job": its folder, "ranges": [{"from","to","crf"}]})

Frames are numbered in the order they are shown. A new piece must begin and end where the old video can be cut:
  * it begins at a key frame K, and takes the frames shown before K that need it (open GOP: they are stored after it);
  * it ends at the next key frame, whose own such frames are encoded again too, and left out of the copy;
  * that key frame opens the copy that follows: marked BLA instead of CRA, the HEVC way to say "nothing before me counts";
  * and no frame at the end of the new piece may have the number of that key frame: FFmpeg would lose it. If one has, the piece grows.
Nothing is trusted: every copied packet is compared with the old one, and every frame must keep its time. Then the joints are verified,
only the new frames are measured (a frame that is byte for byte the old one keeps its VMAF), and the crops are made.
"""
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))  # it runs as a script
from server.system import move_new  # noqa: E402

CRA, BLA = 21, 18  # NAL types; BLA_N_LP: no leading pictures follow


def clash(count, number):
    """Whether a key frame with this number may follow a new piece of so many frames, numbered from 0: FFmpeg looks for it among the last
    ones, that it still keeps as references, before it knows that they are over. None: a key frame that begins a sequence, always fine."""
    return number is not None and count - 64 <= number < count


def split(pieces, number):
    """Where a key frame clashes with the new piece before it, the end of that piece is made apart: it is numbered from 0 again, and stays below."""
    out = []
    for p in pieces:
        n = number(p["start"]) if p["kind"] == "copy" and out else None
        if n and out[-1]["kind"] == "new" and clash(out[-1]["last"] - out[-1]["first"], n):
            old = out.pop()
            out += [dict(old, last=old["last"] - n), dict(old, first=old["last"] - n)]
        out.append(p)
    return out


def plan(packets, ranges, number=lambda packet: None):
    """packets: [(pts, key)] as stored. Returns the pieces of the new video, in order: copies are (first, last) stored
    packets and the time below which they are left out; new ones are (first, last) shown frames. Ends are not included.
    number(i): the picture number that the i-th packet, a key frame, has in its header."""
    shown = {pts: i for i, pts in enumerate(sorted(p[0] for p in packets))}
    if len(shown) != len(packets):
        raise ValueError("two frames have the same time")
    keys = [i for i, p in enumerate(packets) if p[1]]
    if not keys or keys[0]:
        raise ValueError("the video does not begin with a key frame")
    ends = [*keys[1:], len(packets)]
    first = [min(shown[p[0]] for p in packets[a:b]) for a, b in zip(keys, ends)]  # first shown frame of each group
    new = []
    for r in sorted(ranges, key=lambda r: r["from"]):
        if not 0 <= r["from"] <= r["to"] < len(packets):
            raise ValueError("range outside the film")
        a = max(i for i, f in enumerate(first) if f <= r["from"])
        b = next((i for i, k in enumerate(keys) if shown[packets[k][0]] > r["to"]), len(keys))
        if new and a <= new[-1]["b"]:  # they touch: one piece, at the better quality
            new[-1].update(b=max(b, new[-1]["b"]), crf=min(r["crf"], new[-1]["crf"]))
        else:
            new.append(dict(a=a, b=b, crf=r["crf"]))
        last = new[-1]
        while last["b"] < len(keys) and number(keys[last["b"]]) == 0 and clash(shown[packets[keys[last["b"]]][0]] - first[last["a"]], 0):  # see split()
            last["b"] += 1
    pieces, at = [], 0
    for n in new:
        if n["a"] > at:
            pieces.append(copy(packets, keys, at, n["a"]))
        end = shown[packets[keys[n["b"]]][0]] if n["b"] < len(keys) else len(packets)
        pieces.append(dict(kind="new", first=first[n["a"]], last=end, crf=n["crf"]))
        at = n["b"]
    if at < len(keys):
        pieces.append(copy(packets, keys, at, len(keys)))
    return split(pieces, number)


def copy(packets, keys, a, b):
    start, end = keys[a], keys[b] if b < len(keys) else len(packets)
    after = packets[start][0] if a else None  # what is shown before its key frame belongs to the new piece
    kept = [i for i in range(start, end) if after is None or packets[i][0] >= after]
    return dict(kind="copy", start=start, end=end, after=after, count=len(kept))


def as_bla(data):
    """The same access unit with its CRA slices called BLA (length-prefixed NAL units, one byte each)."""
    out, i = bytearray(data), 0
    while i + 4 < len(out):
        size = int.from_bytes(out[i:i + 4], "big")
        if out[i + 4] >> 1 & 63 == CRA:
            out[i + 4] = out[i + 4] & 0x81 | BLA << 1
        i += 4 + size
    if i != len(out):
        raise ValueError("unexpected NAL layout")
    return bytes(out)


def headers(extradata):
    """VPS, SPS and PPS of an hvcC record (its SEI only tells how it was encoded); any other codec, all of it."""
    if len(extradata) < 23 or extradata[0] != 1 or extradata[21] & 3 != 3:
        return extradata
    found, i = [], 23
    for _ in range(extradata[22]):
        kind, count = extradata[i] & 63, int.from_bytes(extradata[i + 1:i + 3], "big")
        i += 3
        for _ in range(count):
            size = int.from_bytes(extradata[i:i + 2], "big")
            if kind in (32, 33, 34):
                found.append(extradata[i + 2:i + 2 + size])
            i += 2 + size
    return found


def main(folder):
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    import common as c

    job = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
    state = folder / "encode_state.json"
    if not (state.exists() and Path(job["output"]).is_file()):
        encode(c, folder)
    python, tools = [sys.executable, "-B", "-u"], Path.cwd()
    if code := subprocess.call([*python, "verify.py", str(folder)]):
        return code
    news = [p for p in json.loads(state.read_text(encoding="utf-8"))["pieces"] if p["kind"] == "new"]
    os.chdir(folder)  # vmaf_pairs only takes a relative log
    scores = measure(c, folder, job, news)
    os.chdir(tools)
    if code := subprocess.call([*python, "crops.py", str(folder)]):
        return code
    ranges = job["patch"]["ranges"][:24]
    worst = [min(range(r["from"], r["to"] + 1), key=scores.__getitem__) if scores else (r["from"] + r["to"]) // 2 for r in ranges]
    return subprocess.call([*python, str(Path(__file__).with_name("moments.py")), str(folder), *map(str, dict.fromkeys(worst))])


def measure(c, folder, job, news):
    """vmaf_full*.json of the new file: the old scores, with those of the new pieces in their place. None when the old one has none."""
    old = Path(job["patch"]["job"])
    file, done = old / "vmaf_full_frames.json", old / "encode_state.json"
    if not file.is_file() or file.stat().st_mtime < done.stat().st_mtime:
        print("The old encode has no VMAF of every frame: nothing to complete", flush=True)
        return None
    data = json.loads(file.read_text(encoding="utf-8"))
    frames = data["frames"]
    total = json.loads((folder / "encode_state.json").read_text(encoding="utf-8"))["total_frames"]
    if len(frames) != total:
        print("The old VMAF is not of this file: left out", flush=True)
        return None
    src, out, shown = c.video_info(job["source"]), c.video_info(job["output"]), c.frame_times(job["output"])
    changed = {i for p in news for i in range(p["first"], p["last"])}
    for p in news:
        # A few copied frames on each side: motion looks at its neighbours, and they must score what they scored.
        a, b = max(0, p["first"] - 8), min(total, p["last"] + 8)
        at = lambda info: info["first_pts"] + shown[a] - shown[0] - info["fdur"] / 2
        n = c.vmaf_pairs(job["output"], job["source"], crop=job.get("crop"), ss=max(0, at(out)), ref_ss=max(0, at(src)),
                         t=shown[b - 1] - shown[a] + .75 * src["fdur"], log="vmaf_piece.json")["frames"]
        rows = json.loads(Path("vmaf_piece.json").read_text(encoding="utf-8"))["frames"]
        if n != b - a:
            raise RuntimeError(f"VMAF measured {n} frames, expected {b - a}")
        for i, row in enumerate(rows, a):
            # The first and the last of the window lack a neighbour.
            if i not in changed and a + 2 <= i < b - 2 and abs(row["metrics"]["vmaf"] - frames[i]["metrics"]["vmaf"]) > .5:
                raise RuntimeError(f"copied frame {i} does not score what it did: the pieces are not where they should be")
            if i in changed:
                frames[i] = dict(row, frameNum=i)
        print(f"VMAF of frames {p['first']}-{p['last'] - 1} measured", flush=True)
    v = [f["metrics"]["vmaf"] for f in frames]
    hmean, ordered, block = len(v) / sum(1 / (x + 1) for x in v) - 1, sorted(v), round(1800 / src["fdur"])
    Path("vmaf_full_frames.json").write_text(json.dumps(dict(data, frames=frames, pooled_metrics={}, aggregate_metrics={})), encoding="utf-8")
    Path("vmaf_full.json").write_text(json.dumps(dict(
        frames=total, hmean=hmean, mean=sum(v) / total, p1=ordered[total // 100], min=ordered[0],
        per_30min=[sum(x) / len(x) for x in (v[i:i + block] for i in range(0, total, block))]), indent=1), encoding="utf-8")
    print(f"VMAF full: hmean {hmean:.2f} | worst 1% {ordered[total // 100]:.2f} | min {ordered[0]:.2f}", flush=True)
    return v


def encode(c, folder):
    job = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
    build(c, folder, job, job["patch"], lambda stored, number: plan(stored, job["patch"]["ranges"], number))


def build(c, folder, job, what, planned, rest=None):
    """Makes job["output"] from the pieces that planned(packets, number) gives. A piece may have "shift": how many seconds later than in the
    old video it is shown. rest(stop): mkvmerge arguments of everything but the video; the default is all that the old file has."""
    base, src, out = what["base"], job["source"], Path(job["output"])
    work = folder / "chunks"
    work.mkdir(exist_ok=True)
    logfile = str(folder / "encode.log")
    log = lambda text: c.log(text, logfile)

    def stop(text):
        log("ERROR: " + text)
        sys.exit(1)

    if out.exists():
        stop("the output exists already")

    def packets(path):
        r = c.run([c.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,flags,data_hash",
                   "-show_data_hash", "md5", "-of", "compact=p=0", str(path)])
        rows = re.findall(r"pts_time=([\d.-]+)\|flags=(\S)[^|\n]*\|data_hash=MD5:(\w+)", r.stdout)
        return [(float(t), k == "K", h) for t, k, h in rows]

    def extradata(path):
        text = c.run([c.FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_data", "-show_entries", "stream=extradata",
                      "-of", "default=nk=1:nw=1", str(path)]).stdout
        return bytes.fromhex("".join(re.findall(r"^[0-9a-f]{8}: ((?:[0-9a-f]{2,4} )+)", text, re.M)).replace(" ", ""))

    info, old = c.video_info(src), c.video_info(base)
    hevc = old["codec"] == "hevc"
    log(f"Source {Path(src).name}: {info['fps']:.3f} fps, patch of {Path(base).name}")
    stored = packets(base)

    def number(i):
        if hevc:
            t = stored[i][0]  # the seek may land one key frame before
            text = c.run([c.FFMPEG, "-hide_banner", "-copyts", "-seek_timestamp", "1", "-ss", f"{t:.4f}", "-i", base, "-map", "0:v:0", "-c", "copy",
                          "-frames:v", "1", "-bsf:v", f"noise=drop='lt(pts*tb\\,{t - .0005:.4f})',trace_headers", "-f", "null", "-"]).stderr
            return next((int(n) for n in re.findall(r"slice_pic_order_cnt_lsb .*= (\d+)", text)), None)

    pieces = planned(stored, number)
    old_times = sorted(p[0] for p in stored)
    frames = lambda p: (old_times[p["first"]:p["last"]] if p["kind"] == "new"
                        else sorted(q[0] for q in stored[p["start"]:p["end"]] if p["after"] is None or q[0] >= p["after"]))
    times = [t + p.get("shift", 0) for p in pieces for t in frames(p)]  # when each frame of the new video must be shown
    total, fresh = len(times), sum(p["last"] - p["first"] for p in pieces if p["kind"] == "new")
    log(f"Patch: {fresh} of {total} frames are encoded again, {total - fresh} are copied, {len(pieces)} pieces")

    hdr = c.hdr_info(src)
    was = json.loads(Path(what["job"], "encode_state.json").read_text(encoding="utf-8"))
    dv, tags = bool(was.get("dolby_vision")), was.get("source_tags") or ""  # the new pieces take the colours as the old ones did
    enc = c.encoder_of(job)
    width = int(job["crop"].split(":")[0]) if job.get("crop") else info["width"]
    # Half a frame before frame k of the old video, that has the times of the source: where the source jumps, k / fps is another frame.
    offset = info["first_pts"] - old_times[0]
    edge = lambda k: offset + (old_times[k] - info["fdur"] / 2 if k < len(old_times) else old_times[-1] + info["fdur"] / 2)
    names = []
    for i, p in enumerate(pieces):
        name = work / f"piece_{i:03}.mkv"
        names.append(name)
        log(f"Chunk {i + 1}/{len(pieces)}: " + (f"frames {p['first']}-{p['last'] - 1}, encoded again at CRF {p['crf']:g}" if p["kind"] == "new"
                                                else f"{p['count']} frames copied"))
        if name.exists():
            continue
        part = str(name.with_suffix(".part.mkv"))
        if p["kind"] == "new":
            exe, args = c.encoder_args(enc, c.profile_params(job), p["crf"], job.get("preset", c.DEFAULT_PRESET[enc]), hdr, width,
                                       job.get("film_grain", 0))
            first, last, count = p["first"], p["last"], p["last"] - p["first"]
            vf = ((tags and tags + ",") + f"trim=start={edge(first) if first else 0:.4f}:end={edge(last):.4f},setpts=PTS-STARTPTS"
                  + (f",crop={job['crop']}" if job.get("crop") else "") + job.get("extra_vf", ""))
            seek = ["-ss", f"{max(0.0, edge(first) - 10):.3f}"] if first else []
            code = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-stats", "-progress", str(work / "progress.txt"),
                                   "-copyts", *seek, "-i", src, "-map", "0:v:0", "-an", "-sn", "-dn", "-map_chapters", "-1", "-vf", vf,
                                   "-fps_mode", "passthrough", "-frames:v", str(count), *args, "-y", part]).returncode
            if code:
                stop(f"ffmpeg failed on piece {i}")
            if headers(extradata(part)) != headers(extradata(base)):
                stop("this encoder writes other headers than the old video: they cannot live in one file")
            if dv:
                inject(c, folder, base, part, first, count, len(stored), info["fps_str"])
        else:
            count = p["count"]
            t = stored[p["start"]][0]
            keep = f"noise=drop='lt(pts*tb\\,{t - .0005:.4f})'" if p["after"] is not None else "null"
            c.run([c.FFMPEG, "-v", "error", "-copyts", *(["-seek_timestamp", "1", "-ss", f"{t:.4f}"] if p["start"] else []), "-i", base, "-map", "0:v:0",
                   "-c", "copy", "-copypriorss", "1", "-map_chapters", "-1", "-bsf:v", keep, "-strict", "unofficial", "-frames:v", str(count),
                   "-write_crc32", "0", "-y", part])
            if hevc and p["after"] is not None:
                mark(c, part)
        if (n := c.count_packets(part)) != count:
            stop(f"piece {i} has {n} frames, expected {count}")
        os.replace(part, name)

    starts, at = [], 0
    for p in pieces:
        starts.append(at)
        at += p["last"] - p["first"] if p["kind"] == "new" else p["count"]
    joined = folder / "video_joined.mkv"

    def join(shifts):
        """Appends the pieces; returns how late each one begins, in ms."""
        args = [a for i, (n, ms) in enumerate(zip(names, shifts)) for a in (*(["--sync", f"0:{ms}"] if ms else []), ("+" if i else "") + str(n))]
        r = c.run([c.MKVMERGE, "-q", "-o", str(joined), *args], check=False)
        if r.returncode >= 2:
            stop("join failed: " + r.stdout[-500:])
        got = sorted(p[0] for p in packets(joined))
        if len(got) != total:
            stop(f"the joined video has {len(got)} frames, expected {total}")
        return [round((got[k] - times[k]) * 1000) for k in starts]

    # Matroska times are whole ms, so each joint can move what follows by one: with many of them it would add up.
    # (Not with mkvmerge --timestamps: it changes the frame rate of the track, and players and VMAF go by it.)
    late = join([0] * len(names))
    if any(x != late[0] for x in late):
        late = join([0, *(a - b for a, b in zip(late, late[1:]))])

    track = next(t for t in c.mkv_json(base)["tracks"] if t["type"] == "video")
    props = track["properties"]
    others = rest(stop) if rest else ["--no-video", str(base), "--track-order", ",".join(
        "0:0" if t["id"] == track["id"] else f"1:{t['id']}" for t in c.mkv_json(base)["tracks"])]
    final = folder / "final.mkv"
    r = c.run([c.MKVMERGE, "-o", str(final), "--language", "0:" + (props.get("language_ietf") or props.get("language", "und")),
               "--track-name", "0:" + props.get("track_name", ""), "--default-track-flag", f"0:{'yes' if props.get('default_track') else 'no'}",
               *(["--sync", f"0:{-late[0]}"] if late[0] else []), *c.mkvmerge_color(hdr), str(joined),
               *others], check=False)
    if r.returncode >= 2:
        stop("mkvmerge: " + r.stdout[-800:])

    log("Comparing the new file with the old one, packet by packet")
    now = packets(final)
    if len(now) != total:
        stop(f"the new video has {len(now)} frames, expected {total}")
    if (rate := c.video_info(str(final))["fps_str"]) != old["fps_str"]:
        stop(f"the new video says {rate} fps, the old one {old['fps_str']}")
    drift = max(abs(a - b) for a, b in zip(sorted(p[0] for p in now), times))
    if drift > .0021:
        stop(f"a frame moved {drift * 1000:.0f} ms")
    at = marked = 0
    for p in pieces:
        if p["kind"] == "new":
            at += p["last"] - p["first"]
            continue
        want = [q for q in stored[p["start"]:p["end"]] if p["after"] is None or q[0] >= p["after"]]
        if any(abs(now[at + i][0] - q[0] - p.get("shift", 0)) > .0021 for i, q in enumerate(want)):
            stop("a copied frame is not shown when it was")
        differ = [i for i, q in enumerate(want) if now[at + i][2] != q[2]]
        if differ and not (hevc and differ == [0] and p["after"] is not None):
            stop(f"{len(differ)} copied frames are not equal to the old ones")
        marked += len(differ)
        at += len(want)
    log(f"Copied frames: {total - fresh} equal, {marked} of them only marked as the start of a piece; times within {drift * 1000:.0f} ms")
    for k in starts[1:]:
        text = c.run([c.FFMPEG_FULL if old["codec"] == "av1" else c.FFMPEG, "-v", "error", "-seek_timestamp", "1", "-ss", f"{max(0, times[k] - 2):.3f}", "-t", "4",
                      "-i", str(final), "-map", "0:v:0", "-f", "null", "-"]).stderr.strip()
        if text:
            stop(f"the joint at {times[k]:.1f} s does not decode well: {text[-300:]}")
    out.parent.mkdir(exist_ok=True)
    try:
        move_new(final, out)
    except FileExistsError:
        stop("the output exists already")
    # verify.py looks at 10 s around each joint, from 5 s before it
    joints = [max(info["first_pts"] + 5.1, offset + times[k] - info["fdur"] / 2) for k in starts[1:]]
    (folder / "encode_state.json").write_text(json.dumps(dict(
        total_frames=total, new_frames=fresh, dolby_vision=dv, source_tags=tags, boundaries_s=joints, pieces=pieces), indent=1), encoding="utf-8")
    log(f"DONE: {out}")


def mark(c, path):
    first = subprocess.run([c.FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy", "-frames:v", "1", "-f", "data", "-"],
                           capture_output=True, check=True).stdout
    with open(path, "r+b") as f:
        at = f.read(len(first) + (1 << 20)).find(first)
        if at < 0:
            raise RuntimeError("the first frame of a copy was not found")
        f.seek(at)
        f.write(as_bla(first))


def inject(c, folder, base, part, first, count, total, fps):
    """Dolby Vision: the new piece gets the metadata its frames had in the old file."""
    rpu = folder / "dv_rpu.bin"
    if not rpu.exists():
        c.dovi_extract(base, str(rpu) + ".tmp")
        os.replace(str(rpu) + ".tmp", rpu)
    if (n := c.dovi_summary(str(rpu))[0]) != total:
        raise RuntimeError(f"the old file has {n} Dolby Vision frames and {total} of picture")
    cut, edit, plain, full = (folder / name for name in ("dv_piece.bin", "dv_edit.json", "piece.hevc", "piece_dv.hevc"))
    drop = [f"{a}-{b - 1}" for a, b in ((0, first), (first + count, total)) if b > a]
    edit.write_text(json.dumps({"remove": drop}), encoding="utf-8")
    c.run([c.DOVI_TOOL, "editor", "-i", str(rpu), "-j", str(edit), "-o", str(cut)])
    shown = c.exact_times([t * 1000 for t in c.frame_times(part)], 1000 / float(Fraction(fps)))
    c.run([c.MKVEXTRACT, part, "tracks", f"0:{plain}"])
    c.run([c.DOVI_TOOL, "inject-rpu", "-i", str(plain), "--rpu-in", str(cut), "-o", str(full)])
    if count < 3:  # too little for mkvmerge to know what it is; so few are shown in the order they are stored
        c.run([c.FFMPEG, "-v", "error", "-f", "hevc", "-framerate", fps, "-i", str(full), "-c", "copy", "-bsf:v", f"setts=ts=N/({fps})/TB", "-y", part])
        return
    times = folder / "piece_times.txt"  # a bare HEVC has none, and the source may jump inside the piece
    times.write_text("# timestamp format v2\n" + "".join(f"{t:.6f}\n" for t in shown), encoding="utf-8")
    r = c.run([c.MKVMERGE, "-q", "-o", part, "--timestamps", f"0:{times}", str(full)], check=False)
    if r.returncode >= 2:
        raise RuntimeError("mkvmerge: " + r.stdout[-500:])


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
