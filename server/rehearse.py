"""Rehearse the Dolby Vision steps of encode.py before the hours of encoding. Run from the tools directory.
usage: rehearse.py JOBDIR

encode.py leaves Dolby Vision for the end, so a source whose metadata (RPU) cannot be used would only be known then. Here the whole RPU
is read first and left where encode.py looks for it (dv_rpu.bin): that time is not lost. Then a few frames of the start go through the
same steps: encode, trim, inject, mux. It cannot promise that the whole film will pass: encode.py and verify.py still check it.
"""
import json
from pathlib import Path
import shutil
import sys
import time

FRAMES = 48
LEAD = 8  # leading packets that decode to no frame: the most that encode.py accepts


def check(ok, text):
    if not ok:
        raise RuntimeError(text)


class Counted:
    """The video on its way to dovi_tool: writes down now and then how much has gone by."""

    def __init__(self, stream, file, total):
        self.stream, self.file, self.total, self.done, self.start, self.said = stream, file, total, 0, time.time(), 0

    def read(self, *size):
        data = self.stream.read(*size)
        self.done += len(data)
        if time.time() - self.said > 2:
            self.said = time.time()
            try:
                self.file.write_text(json.dumps(dict(pct=min(1, self.done / self.total), start=self.start)), "utf-8")
            except OSError:
                pass  # being read right now: the next one will do
        return data


def extract(c, src, out, crop, file):
    """The RPU of the whole source. How far it is goes to `file`, if the video says its size."""
    copy, video = getattr(c, "_copy_hevc_params_first", None), next(t for t in c.mkv_json(src)["tracks"] if t["type"] == "video")
    total = int(video["properties"].get("tag_number_of_bytes") or 0)
    if copy and total:
        c._copy_hevc_params_first = lambda stream, to: copy(Counted(stream, file, total), to)
    try:
        c.dovi_extract(src, out, crop=crop)
    finally:
        if copy:
            c._copy_hevc_params_first = copy


def packets(c, src, rpus):
    """Video packets of the source: what the muxer wrote, and counted again if the RPU does not agree."""
    video = next(t for t in c.mkv_json(src)["tracks"] if t["type"] == "video")
    said = int(video["properties"].get("tag_number_of_frames") or -1)
    return said if said == rpus else c.count_packets(src)


def leading(c, src, first):
    """Packets shown before the first frame that can be decoded."""
    rows = c.probe(src, "-select_streams", "v:0", "-read_intervals", "%+#40", "-show_entries", "packet=pts_time")["packets"]
    return sum(float(p["pts_time"]) < first - .001 for p in rows if "pts_time" in p)


def clip(c, job, folder, rpu, rpus, hdr):
    """The steps of encode.py on the first frames of the source."""
    src, vi = job["source"], c.video_info(job["source"])
    lead = leading(c, src, vi["first_pts"])
    check(0 <= rpus - (packets(c, src, rpus) - lead) <= LEAD, f"{rpus} RPUs do not match the frames of the source")
    path = lambda name: str(folder / name)
    width = int(job["crop"].split(":")[0]) if job.get("crop") else vi["width"]
    exe, args = c.encoder_args("x265", c.profile_params(job), job.get("crf", 23), job.get("preset", c.DEFAULT_PRESET["x265"]), hdr, width, quiet=True)
    vf = "setpts=PTS-STARTPTS" + (f",crop={job['crop']}" if job.get("crop") else "") + job.get("extra_vf", "")
    c.run([exe, "-hide_banner", "-v", "error", "-y", "-copyts", "-i", src, "-map", "0:v:0", "-an", "-sn", "-dn", "-map_chapters", "-1",
           "-vf", vf, "-fps_mode", "passthrough", "-frames:v", str(FRAMES), *args, path("clip.mkv")])
    n = c.count_packets(path("clip.mkv"))
    check(n > 0, "no frame of the start could be encoded")
    spare = ([f"0-{lead - 1}"] if lead else []) + ([f"{lead + n}-{rpus - 1}"] if lead + n < rpus else [])
    Path(path("edit.json")).write_text(json.dumps(dict(remove=spare)), "utf-8")
    c.run([c.DOVI_TOOL, "editor", "-i", str(rpu), "-j", path("edit.json"), "-o", path("clip.bin")])
    c.run([c.MKVEXTRACT, path("clip.mkv"), "tracks", f"0:{path('clip.hevc')}"])
    c.run([c.DOVI_TOOL, "inject-rpu", "-i", path("clip.hevc"), "--rpu-in", path("clip.bin"), "-o", path("dv.hevc")])
    made = c.run([c.MKVMERGE, "-q", "-o", path("dv.mkv"), "--default-duration", f"0:{vi['fps_str']}p", path("dv.hevc")], check=False)
    check(made.returncode < 2 and c.count_packets(path("dv.mkv")) == n, f"the remux lost frames: {made.stdout[-300:]}")
    check(c.hdr_info(path("dv.mkv"))["dovi"], "the clip does not say that it has Dolby Vision")
    c.dovi_extract(path("dv.mkv"), path("back.bin"))
    check(c.dovi_summary(path("back.bin"))[0] == n, "the clip does not carry one RPU per frame")
    return n


def main(jobdir, c):
    job = json.loads((jobdir / "job.json").read_text("utf-8"))
    if c.encoder_of(job) != "x265" or not job.get("dolby_vision", True):
        return 0
    hdr = c.hdr_info(job["source"])
    if not (hdr and hdr["dovi"]):
        return 0
    vi, crop = c.video_info(job["source"]), job.get("crop")
    # a "crop" of the whole picture takes nothing away: the metadata still has to say where the black bars are
    cut = bool(crop) and crop != f"{vi['width']}:{vi['height']}:0:0"
    source, rpu, done = Path(job["source"]).stat(), jobdir / "dv_rpu.bin", jobdir / "dv_rehearsal.json"
    made = dict(source=Path(job["source"]).name, size=source.st_size, mtime=source.st_mtime, crop=cut)
    if rpu.exists():
        if done.exists() and json.loads(done.read_text("utf-8")) == made:
            return 0
        # encode.py would take it as it is, and nothing says that it was made for this source and crop.
        rpu.rename(jobdir / time.strftime("dv_rpu.abans_%Y%m%d_%H%M%S.bin"))
    folder = jobdir / "dv_rehearsal"
    folder.mkdir(exist_ok=True)
    try:
        c.log("Dolby Vision rehearsal: reading the metadata of the whole source")
        whole = folder / "rpu.bin"
        extract(c, job["source"], str(whole), made["crop"], folder / "read.json")
        rpus = c.dovi_summary(str(whole))[0]
        c.log(f"Dolby Vision rehearsal: {rpus} RPUs, trying them on a clip of the start")
        n = clip(c, job, folder, whole, rpus, hdr)
        done.write_text(json.dumps(made), "utf-8")
        whole.rename(rpu)
        c.log(f"Dolby Vision rehearsal OK: {n} frames")
        return 0
    except (RuntimeError, OSError, LookupError, TypeError, ValueError, AttributeError) as error:
        c.log(f"Dolby Vision rehearsal FAILED, nothing was encoded: {error}")
        return 1
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # only what was made here


if __name__ == "__main__":
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    import common
    sys.exit(main(Path(sys.argv[1]), common))
