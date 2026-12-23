"""Chunked, resumable x265 / SVT-AV1 encode + final mux. Reads JOBDIR/job.json. Source is only read.
usage: python encode.py JOBDIR          (run it detached: tools\\run_detached.cmd encode JOBDIR)

Why chunks: a crash/shutdown only loses the current chunk (~15 min of film); re-run the same command to resume.
How chunks stay frame-exact (lessons from a long film):
  * boundaries are frame INDICES converted to half-frame times on the decoded timeline (-copyts, trim)
  * -fps_mode passthrough: ffmpeg never duplicates/drops frames (without it the last chunk got a duplicate)
  * every non-last chunk must contain exactly the expected number of frames (or those the source has there), else stop
  * A/V offset is MEASURED (first decoded pts of source vs joined video), never assumed
"""
import json, math, os, shutil, subprocess, sys, time
from common import *

jobdir = os.path.abspath(sys.argv[1])
job = json.load(open(os.path.join(jobdir, "job.json"), encoding="utf-8"))
LOG = os.path.join(jobdir, "encode.log")
src, out = job["source"], job["output"]
cdir = os.path.join(jobdir, "chunks"); os.makedirs(cdir, exist_ok=True)
if os.path.lexists(out):
    log(f"ERROR: there is already a file at {out} and it is not touched. If it is half a file of a mux that was cut, "
        "take it away and run this again: the finished chunks are kept.", LOG); sys.exit(1)

vi = video_info(src)
fps, fdur, s0 = vi["fps"], vi["fdur"], vi["first_pts"]
nc = round(job.get("chunk_minutes", 15) * 60 * fps)               # frames per chunk
nchunks = max(1, math.ceil((vi["duration"] - s0) * fps / nc))
T = lambda k: s0 + (k * nc - 0.5) * fdur                           # half-frame boundary before frame index k*nc
log(f"Source {os.path.basename(src)}: {fps:.3f} fps, first frame {s0:.3f}s, {nchunks} chunks x {nc} frames", LOG)

try:
    hdr = hdr_info(src)
except RuntimeError as e:
    log(f"ERROR: {e}", LOG); sys.exit(1)
enc = encoder_of(job)
preset = job.get("preset", DEFAULT_PRESET[enc])
w = int(job["crop"].split(":")[0]) if job.get("crop") else vi["width"]
ffmpeg, vargs = encoder_args(enc, profile_params(job), job.get("crf", 23), preset, hdr, w, job.get("film_grain", 0))
log(f"Colour: HDR10, MaxCLL/MaxFALL {hdr['maxcll']}/{hdr['maxfall']}" if hdr else "Colour: SDR -> BT.709 tags", LOG)
if hdr and hdr.get("hdr10plus"):
    log("NOTE: source has HDR10+: this encode keeps HDR10 only, the HDR10+ metadata is dropped", LOG)
if hdr and hdr["dovi"]:
    log("Dolby Vision in source: its RPU is re-injected after the join (profile 8.1, x265 only)", LOG)
log(f"Encoder {enc}, profile {job.get('profile', 'film')} CRF {job.get('crf', 23)} preset {preset}", LOG)
if job.get("film_grain"):
    log(f"NOTE: film grain synthesis {job['film_grain']} ON (adds synthetic grain: only if the user asked for it)", LOG)

# Now and not after hours of encoding
if (hdr and hdr["dovi"] and enc == "x265" and job.get("dolby_vision", True) and not shutil.which(DOVI_TOOL)
        and not os.path.exists(os.path.join(jobdir, "video_dv.mkv"))):
    log("ERROR: Dolby Vision source and dovi_tool is not installed: nothing was encoded", LOG); sys.exit(1)

tags = source_tags(src)
if tags:
    log("NOTE: HD source without colour tags: taken as BT.709", LOG)

# --- Chunks are only reusable with the settings that made them: fingerprint in chunks\params.json ---
fp = dict(source=os.path.basename(src), crop=job.get("crop"), extra_vf=job.get("extra_vf", ""), frames_per_chunk=nc,
          video_args=vargs, **({"source_tags": tags} if tags else {}))   # only when used: other jobs keep their old fingerprint
fpf = os.path.join(cdir, "params.json")
if os.path.exists(fpf):
    old = json.load(open(fpf, encoding="utf-8"))
    if old != fp:
        for key in fp:
            if old.get(key) != fp[key]:
                log(f"  {key}: chunks made with {old.get(key)!r}, job now asks {fp[key]!r}"
                    + (" (made before the colour fix: FFmpeg 8 changed their colours)" if key == "source_tags" else ""), LOG)
        log("ERROR: the existing chunks were encoded with other settings (above). Recycle chunks\\ to encode again "
            "with the new ones, or restore job.json to keep them.", LOG); sys.exit(1)
else:
    if any(f.startswith("chunk_") and not f.endswith(".tmp.mkv") for f in os.listdir(cdir)):
        log("NOTE: chunks without params.json (made before this check): assumed to match the current job.json", LOG)
    write_json(fpf, fp)

# --- Frames of every finished chunk: chunks\frames.json ---
countf = os.path.join(cdir, "frames.json")
frames = json.load(open(countf, encoding="utf-8")) if os.path.exists(countf) else {}


def source_frames(k):
    """Frames the source has in chunk k, from its packet times. None if some have no time."""
    start, end = T(k), T(k + 1) if k < nchunks - 1 else float("inf")
    d = probe(src, "-select_streams", "v:0", "-show_entries", "packet=pts_time",
              "-read_intervals", (f"{max(0.0, start - 10):.3f}" if k else "") + "%" + (f"{end + 2:.3f}" if k < nchunks - 1 else ""))
    times = [p.get("pts_time") for p in d.get("packets", [])]
    return None if None in times else sum(start <= float(t) < end for t in times)


def damaged(k, name):
    """A finished chunk that has lost frames (a power cut can leave a file with its size and not its content)."""
    try:
        n = count_packets(name)
    except (RuntimeError, LookupError, ValueError):
        return True
    want = frames.get(os.path.basename(name)) or (nc if k < nchunks - 1 else None)
    if want is None:   # the last one, from before the counts were kept: the end may have 1-2 packets without picture
        want = source_frames(k)
        return want is not None and not 0 <= want - n <= 2
    return n != want


def set_aside(name):
    os.rename(name, os.path.join(cdir, time.strftime("aside_%Y%m%d_%H%M%S_") + os.path.basename(name)))
    frames.pop(os.path.basename(name), None); write_json(countf, frames)


# Only the newest one can have been cut by a power loss; the count after the join looks at all of them.
done = [k for k in range(nchunks) if os.path.exists(os.path.join(cdir, f"chunk_{k:03d}.mkv"))]
if done:
    k = max(done, key=lambda k: os.path.getmtime(os.path.join(cdir, f"chunk_{k:03d}.mkv")))
    name = os.path.join(cdir, f"chunk_{k:03d}.mkv")
    if damaged(k, name):
        log(f"NOTE: chunk {k + 1} lost frames after it was finished (power cut?): set aside and encoded again", LOG)
        set_aside(name)

chunks = []
for k in range(nchunks):
    name = os.path.join(cdir, f"chunk_{k:03d}.mkv"); chunks.append(name)
    if os.path.exists(name):
        continue
    last = k == nchunks - 1
    trim = (f"trim=start={T(k):.4f}" if k else "trim=start=0") + ("" if last else f":end={T(k + 1):.4f}")
    vf = (tags and tags + ",") + f"{trim},setpts=PTS-STARTPTS" + (f",crop={job['crop']}" if job.get("crop") else "") + job.get("extra_vf", "")
    seek = ["-ss", f"{max(0.0, T(k) - 10):.3f}"] if k else []
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-stats", "-progress", os.path.join(cdir, "progress.txt"),
           "-copyts", *seek, "-i", src,
           "-map", "0:v:0", "-an", "-sn", "-dn", "-map_chapters", "-1", "-vf", vf, "-fps_mode", "passthrough",
           *([] if last else ["-frames:v", str(nc)]),
           *vargs, "-y", name + ".tmp.mkv"]
    log(f"Chunk {k + 1}/{nchunks}: frames {k * nc}-{'end' if last else (k + 1) * nc - 1}", LOG)
    t0 = time.time()
    if subprocess.run(cmd).returncode != 0:
        log(f"ERROR: ffmpeg failed on chunk {k}", LOG); sys.exit(1)
    try:
        n = count_packets(name + ".tmp.mkv")
    except RuntimeError:   # ffmpeg exits 0 with no frame to encode and leaves an MKV ffprobe can't read
        if not (last and k):
            raise
        n = 0
    if last and n == 0 and k:   # the container duration (audio) ran past the last video frame: no such chunk
        os.remove(name + ".tmp.mkv"); chunks.pop(); nchunks -= 1
        log(f"Chunk {k + 1} is empty (the video ends at the previous chunk): dropped", LOG)
        break
    if last or n != nc:
        real = source_frames(k)
        if last and real is not None and not 0 <= real - n <= 2:
            log(f"WARNING: the source has {real} frames in the last chunk and {n} came out: verify.py will tell", LOG)
        elif not last and n != real:
            log(f"ERROR: chunk {k} has {n} frames, expected {nc}. Investigate before continuing.", LOG); sys.exit(1)
        elif not last:
            log(f"NOTE: the source skips {nc - n} frames in this chunk: the encode keeps the same gap", LOG)
    settle(name + ".tmp.mkv")
    frames[os.path.basename(name)] = n; write_json(countf, frames)   # before the name: it is only read for chunks that exist
    os.replace(name + ".tmp.mkv", name)
    log(f"Chunk {k + 1} OK: {n} frames in {(time.time() - t0) / 60:.1f} min ({n / (time.time() - t0):.1f} fps)", LOG)

# --- Join ---
video = os.path.join(jobdir, "video_joined.mkv")


def join(shifts):
    """Appends the chunks, each one so many ms later."""
    return run([MKVMERGE, "-q", "-o", video] + [a for k, (c, ms) in enumerate(zip(chunks, shifts))
               for a in (*(["--sync", f"0:{ms}"] if ms else []), ("+" if k else "") + c)], check=False)


r = join([0] * len(chunks))
total = count_packets(video) if r.returncode < 2 else -1
expected = sum(frames.get(os.path.basename(c)) or (nc if c != chunks[-1] else count_packets(c)) for c in chunks)
log(f"Joined video: {total} frames", LOG)
if total != expected:
    bad = [c for k, c in enumerate(chunks) if damaged(k, c)]
    for c in bad:
        set_aside(c)
    if bad:
        log(f"ERROR: {', '.join(map(os.path.basename, bad))} had lost frames and were set aside: run this again to encode only those", LOG)
        sys.exit(1)
    log(f"ERROR: join failed or lost frames (chunks hold {expected}): {r.stdout[-500:]}", LOG); sys.exit(1)

# A jump of the source inside a chunk is kept, but one where two chunks meet is lost: each chunk starts at 0 and follows the last frame.
shown = frame_times(src)
if len(shown) < total:
    log("NOTE: the source has frames without a time: jumps between chunks are not looked for", LOG)
else:
    firsts = [next((t for t in shown if t >= T(k)), None) if k else s0 for k in range(len(chunks))]
    starts = [sum(frames.get(os.path.basename(c)) or count_packets(c) for c in chunks[:k]) for k in range(len(chunks))]

    def late():
        """How many ms after its time in the source each chunk begins."""
        got = frame_times(video)
        return [round((got[n] - got[0] - (t - s0)) * 1000) for n, t in zip(starts, firsts)]

    off = late()
    if max(map(abs, off)) > fdur * 500:
        log("NOTE: the source jumps where two chunks meet: joined again with the same jump", LOG)
        r = join([0, *(a - b for a, b in zip(off, off[1:]))])
        if r.returncode >= 2 or count_packets(video) != total or max(map(abs, late())) > 2:
            log(f"ERROR: the chunks do not begin when the source says: {r.stdout[-500:]}", LOG); sys.exit(1)

# --- Dolby Vision: the source RPU (profile 8.1) re-injected into the joined x265 stream ---
# RPUs are per source PACKET; leading packets that decode to no frame (open-GOP start: a UHD film 3) have one too, so
# the first (RPUs - encoded frames) are dropped. verify.py checks the result (count + L1 vs luma alignment at lag 0).
dv = bool(hdr and hdr["dovi"] and enc == "x265" and job.get("dolby_vision", True))
if hdr and hdr["dovi"] and not dv:
    log("NOTE: source has Dolby Vision, this encode keeps HDR10 only"
        + (" (no DV injection for SVT-AV1)" if enc != "x265" else " (job dolby_vision=false)"), LOG)
if dv:
    vdv = os.path.join(jobdir, "video_dv.mkv")
    # older than a chunk = made from a previous encode (chunks redone at another CRF): inject again
    if not os.path.exists(vdv) or os.path.getmtime(vdv) < max(map(os.path.getmtime, chunks)):
        rpu =os.path.join(jobdir, "dv_rpu.bin")
        if not os.path.exists(rpu):
            log("Dolby Vision: extracting the source RPU -> profile 8.1"
                + (", L5 active area offsets 0 (letterbox cropped)" if job.get("crop") else ""), LOG)
            dovi_extract(src, rpu + ".tmp", crop=bool(job.get("crop")))
            os.replace(rpu + ".tmp", rpu)
        n_rpu, _ = dovi_summary(rpu)
        lead = n_rpu - total
        log(f"Dolby Vision: source RPU {n_rpu} frames, encode {total} frames -> drop the first {lead}", LOG)
        if not 0 <= lead <= 8:
            log("ERROR: RPU/frame count mismatch not explained by leading undecodable packets. Investigate.", LOG); sys.exit(1)
        rpu_use = rpu
        if lead:
            rpu_use = os.path.join(jobdir, "dv_rpu_trim.bin")
            ed = os.path.join(jobdir, "dv_edit.json")
            json.dump({"remove": [f"0-{lead - 1}"]}, open(ed, "w", encoding="utf-8"))
            run([DOVI_TOOL, "editor", "-i", rpu, "-j", ed, "-o", rpu_use])
        hevc, hevc_dv = os.path.join(jobdir, "video_joined.hevc"), os.path.join(jobdir, "video_dv.hevc")
        # a bare HEVC has no times: at a constant rate, a jump of the source would close and leave the sound behind
        when = os.path.join(jobdir, "video_times.txt")
        run([MKVEXTRACT, video, "tracks", f"0:{hevc}", "timestamps_v2", f"0:{when}.tmp"])
        with open(when + ".tmp") as fh:
            times = [float(x) for x in fh if x.strip() and x[0] != "#"][:total]   # one more: where the last one ends
        with open(when, "w") as fh:
            fh.write("# timestamp format v2\n" + "".join(f"{t:.6f}\n" for t in exact_times(times, fdur * 1000)))
        run([DOVI_TOOL, "inject-rpu", "-i", hevc, "--rpu-in", rpu_use, "-o", hevc_dv])
        r = run([MKVMERGE, "-q", "-o", vdv + ".tmp.mkv", "--timestamps", f"0:{when}", hevc_dv], check=False)
        if r.returncode >= 2 or count_packets(vdv + ".tmp.mkv") != total:
            log(f"ERROR: DV remux failed or frame count changed: {r.stdout[-500:]}", LOG); sys.exit(1)
        os.replace(vdv + ".tmp.mkv", vdv)
        for f in (hevc, hevc_dv, when, when + ".tmp"):
            os.remove(f)
        log(f"Dolby Vision: RPU injected -> {os.path.basename(vdv)}", LOG)
    video = vdv

# --- Measured A/V offset: first decoded frame of the output must sit at the source's first decoded pts ---
j0 = video_info(video)["first_pts"]
off_ms = round((s0 - j0) * 1000)
log(f"First frame pts: source {s0:.3f}s, encode {j0:.3f}s -> mkvmerge --sync 0:{off_ms}", LOG)

# --- Final mux: video from the encode, everything else from the source (job decides which tracks) ---
# mkvmerge_extra: options + extra files appended after the source (e.g. FLAC from audio_flac.py, --track-order)
final = os.path.join(jobdir, "final.mkv")   # here first: a cut mux must not leave half a file under the final name
cmd = [MKVMERGE, "-o", final, "--language", f"0:{job.get('video_language', vi['lang'])}", "--default-track-flag", "0:yes",
       *(["--sync", f"0:{off_ms}"] if off_ms else []),
       *mkvmerge_color(hdr),
       video, *job.get("mkvmerge_source_args", ["--no-video"]), src, *job.get("mkvmerge_extra", [])]
r = run(cmd, check=False)
if r.returncode >= 2:
    log(f"ERROR mkvmerge: {r.stdout[-800:]}", LOG); sys.exit(1)
made = next((t for t in mkv_json(final)["tracks"] if t["type"] == "video"), None)
said = made and made["properties"].get("tag_number_of_frames")
if not made or said and int(said) != total:
    log(f"ERROR: the final mux has {said or 'no'} video frames, expected {total}", LOG); sys.exit(1)
settle(final)
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
try:
    place(final, out)
except OSError as e:
    log(f"ERROR: the finished file stays at {final}: {e}", LOG); sys.exit(1)
write_json(os.path.join(jobdir, "encode_state.json"),
           dict(chunks=[os.path.basename(c) for c in chunks], frames_per_chunk=nc, sync_ms=off_ms, total_frames=total, dolby_vision=dv,
                source_tags=tags, boundaries_s=[T(k) for k in range(1, nchunks)]))
log(f"DONE: {out}  ->  now run: python verify.py {jobdir}", LOG)
