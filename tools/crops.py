"""100% crops: source | encode | |diff| x48, with the crop window where the encode differs most (worst case of each frame).
usage: python crops.py JOBDIR [--n 20]                     after the encode: N points over the film (job.json source/output)
       python crops.py JOBDIR --samples CRF --profile P [--crop W:H:X:Y]
                                                           after calibrate (no job.json needed): 4 points per sample,
                                                           samples\\src_* vs enc_*_P_crfCRF
       [--w 640 --h 360]
Skips near-black/flat frames (+5 s, up to 5 tries; samples: +5 s inside the sample). Output: JOBDIR\\crops\\*.png +
a ranking txt (mean |diff| of the window, 10-bit code values). HDR PQ code values shown as is (washed look, same for both)."""
import argparse, glob, json, os, re
import numpy as np
from common import *

ap = argparse.ArgumentParser()
ap.add_argument("jobdir")
ap.add_argument("--n", type=int, default=20)
ap.add_argument("--samples", type=float, metavar="CRF", help="crops of the calibration samples at this CRF")
ap.add_argument("--profile", help="calibration profile (default: job.json profile)")
ap.add_argument("--crop", help="W:H:X:Y (default: job.json crop; before job.json exists, give it with --samples)")
ap.add_argument("--w", type=int, default=640)
ap.add_argument("--h", type=int, default=360)
a = ap.parse_args()
jp = os.path.join(a.jobdir, "job.json")
job = json.load(open(jp, encoding="utf-8")) if os.path.exists(jp) else {}
if a.crop:
    job["crop"] = a.crop
if a.profile:
    job["profile"] = a.profile
cx, cy = (int(v) for v in job["crop"].split(":")[2:]) if job.get("crop") else (0, 0)
dst = os.path.join(a.jobdir, "crops"); os.makedirs(dst, exist_ok=True)


def crops(src, out, n, tag, span=(0.03, 0.97), step=5):
    """n points over [span] of out's duration. Returns ranking rows."""
    vo = video_info(out)
    W, H, fd, t0 = vo["width"], vo["height"], vo["fdur"], vo["first_pts"]
    # Seek to the middle of a frame: MKV pts are rounded to 1 ms, so a seek point on a frame boundary can give
    # the source and the encode different frames (credits of a film, 2026-11-13: one frame apart, diff 47 vs 1-2).
    snap = lambda t: t0 + (round((t - t0) / fd) - 0.5) * fd
    seek = lambda t: ["-copyts", "-seek_timestamp", "1", "-ss", fmt(snap(t), 4)]

    def luma(path, t, crop=None):
        r = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", *seek(t), "-i", path, "-map", "0:v:0", "-vf",
                            (f"crop={crop}," if crop else "") + "format=gray16le", "-frames:v", "1", "-f", "rawvideo", "-"],
                           capture_output=True)
        b = np.frombuffer(r.stdout, dtype="<u2")
        return b.reshape(H, W).astype(np.float32) if b.size == W * H else None

    tags = source_tags(src)
    tags = tags and tags + ","
    rows = []
    for i in range(n):
        t = t0 + vo["duration"] * (span[0] + (span[1] - span[0]) * i / max(1, n - 1))
        for k in range(5):
            e = luma(out, t)
            if (e is not None and e.std() > 128 and np.percentile(e, 50) > 20 * 256) or k == 4:   # not black/flat,
                break                                                  # else the 5th try is kept (e and s at the SAME t)
            t = min(t + step, t0 + vo["duration"] - 1)
        s = luma(src, t, job.get("crop"))
        if e is None or s is None:
            print(f"{tag} {i + 1:2d} t={t:7.1f} s: no frame decoded, skipped"); continue
        d = np.abs(e - s)
        ii = np.pad(d, ((1, 0), (1, 0))).cumsum(0).cumsum(1)          # integral image: mean |diff| of every window
        ys, xs = np.arange(0, H - a.h + 1, 32), np.arange(0, W - a.w + 1, 32)
        win = (ii[ys[:, None] + a.h, xs[None, :] + a.w] - ii[ys[:, None], xs[None, :] + a.w]
               - ii[ys[:, None] + a.h, xs[None, :]] + ii[ys[:, None], xs[None, :]]) / (a.w * a.h)
        yi, xi = np.unravel_index(int(win.argmax()), win.shape)
        x, y = int(xs[xi]), int(ys[yi])
        name = f"{tag}{i + 1:02d}_{t / 60:05.1f}min_x{x}_y{y}.png"
        # format on both: an 8-bit source (1080p BD) vs the 10-bit encode would otherwise be blended at a depth
        # ffmpeg picks, and the x48 gain assumes 10-bit
        fc = (f"[0:v]{tags}crop={a.w}:{a.h}:{x + cx}:{y + cy},format=yuv420p10le[a];"
              f"[1:v]crop={a.w}:{a.h}:{x}:{y},format=yuv420p10le[b];"
              f"[a]split[a1][a2];[b]split[b1][b2];[a2][b2]blend=all_mode=difference,format=yuv420p10le,"
              f"lutyuv=y='clip(val*48,0,1023)':u=512:v=512[d];[a1][b1][d]hstack=3,format=rgb24")
        r = run([FFMPEG, "-y", "-hide_banner", "-v", "error", *seek(t), "-i", src, *seek(t), "-i", out,
                 "-filter_complex", fc, "-frames:v", "1", "-update", "1", os.path.join(dst, name)], check=False)   # -update: a % in the folder is not a pattern
        lvl = "dark" if np.percentile(e[y:y + a.h, x:x + a.w], 50) < 0.25 * e.max() else "mid/bright"
        m = float(win.max()) / 64
        rows.append((m, name, lvl, r.returncode))
        print(f"{tag} {i + 1:2d} t={t / 60:6.1f} min  window x{x} y{y}  mean|diff| {m:.2f}  {lvl}  rc {r.returncode}")
    return rows


if a.samples is None:
    rows, rank = crops(job["source"], job["output"], a.n, ""), "crops.txt"
else:
    prof = job["profile"]
    crf = f"{a.samples:g}"
    rows, rank = [], f"crops_samples_crf{crf}.txt"
    for s in sorted(glob.glob(os.path.join(a.jobdir, "samples", "src_*.mkv"))):
        sid = re.search(r"src_(\w+)\.mkv$", s).group(1)
        e = os.path.join(a.jobdir, "samples", f"enc_{sid}_{prof}_crf{crf}.mkv")
        if not os.path.exists(e):
            print(f"missing {os.path.basename(e)}"); continue
        rows += crops(s, e, 4, f"cal_crf{crf}_{sid}_", span=(0.05, 0.85), step=2)
with open(os.path.join(dst, rank), "w", encoding="utf-8") as fh:
    fh.write("Worst window per frame, ranked by mean |diff| (10-bit code values):\n")
    for m, name, lvl, rc in sorted(rows, reverse=True):
        fh.write(f"{m:6.2f}  {lvl:<10}  {name}{'' if rc == 0 else '  FFMPEG FAILED'}\n")
if rows and all(rc for *_, rc in rows):
    sys.exit("ERROR: FFmpeg could not write any crop")
print(f"ranking -> crops\\{rank}")
