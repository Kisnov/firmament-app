"""Comparison crops of chosen frames, in the shape crops.py gives them. Runs from the tools directory.
usage: moments.py FOLDER FRAME..."""
import json
from pathlib import Path
import re
import sys

W, H = 640, 360


def main(folder, frames):
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    import numpy as np
    import common
    from common import FFMPEG, fmt, run, subprocess, video_info

    job = json.loads((folder / "job.json").read_text(encoding="utf-8-sig"))
    src, out = job["source"], job["output"]
    dx, dy = map(int, job["crop"].split(":")[2:]) if job.get("crop") else (0, 0)
    tags = getattr(common, "source_tags", lambda path: "")(src)  # older tools do not have it
    tags = tags and tags + ","
    info, shown = video_info(out), common.frame_times(out)
    ranking = folder / "crops/crops_moments.txt"
    ranking.parent.mkdir(exist_ok=True)
    rows = {}
    if ranking.is_file() and ranking.stat().st_mtime >= (folder / "encode_state.json").stat().st_mtime:
        for line in ranking.read_text(encoding="utf-8").splitlines()[1:]:
            rows[int(re.search(r" f(\d+)_", line)[1])] = line

    def luma(path, seek, crop=None):
        r = subprocess.run([FFMPEG, "-v", "error", *seek, "-i", path, "-map", "0:v:0", "-vf",
                            (f"crop={crop}," if crop else "") + "format=gray16le", "-frames:v", "1", "-f", "rawvideo", "-"],
                           capture_output=True, check=True)
        return np.frombuffer(r.stdout, "<u2").reshape(info["height"], info["width"]).astype(np.float32)

    failed = 0
    for i, frame in enumerate(frames, 1):
        # The middle of the frame before: a rounded timestamp cannot give two different frames (as crops.py does).
        t = shown[frame] - .5 * info["fdur"]
        seek = ["-copyts", "-seek_timestamp", "1", "-ss", fmt(max(0, t), 4)]
        try:
            a, b = luma(src, seek, job.get("crop")), luma(out, seek)
            total = np.pad(np.abs(a - b), ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
            ys, xs = np.arange(0, a.shape[0]-H+1, 32), np.arange(0, a.shape[1]-W+1, 32)
            win = (total[ys[:, None]+H, xs+W] - total[ys[:, None], xs+W] - total[ys[:, None]+H, xs] + total[ys[:, None], xs])/(W*H)
            j, k = np.unravel_index(int(win.argmax()), win.shape)
            x, y = int(xs[k]), int(ys[j])
            name = f"f{frame}_{(shown[frame] - shown[0])/60:05.1f}min_x{x}_y{y}.png"
            part = f"crop={W}:{H}:{{}}:{{}},format=yuv420p10le"
            run([FFMPEG, "-y", "-v", "error", *seek, "-i", src, *seek, "-i", out, "-filter_complex",
                 f"[0:v]{tags}{part.format(x+dx, y+dy)},split[a][a2];[1:v]{part.format(x, y)},split[b][b2];"
                 "[a2][b2]blend=all_mode=difference,format=yuv420p10le,lutyuv=y='clip(val*48,0,1023)':u=512:v=512[d];"
                 "[a][b][d]hstack=3,format=rgb24", "-frames:v", "1", "-update", "1", str(ranking.parent / name)])
        except (subprocess.CalledProcessError, ValueError, SystemExit, RuntimeError) as exc:
            print(f"{i}/{len(frames)} frame {frame}: {exc}", flush=True)
            failed += 1
            continue
        dark = np.median(b[y:y+H, x:x+W]) < .25*b.max()
        rows[frame] = f"{win.max()/64:6.2f}  {'dark' if dark else 'mid/bright':<10}  {name}"
        ranking.write_text("\n".join(["Worst window of each chosen frame, ranked by mean |diff| (10-bit code values):",
                                      *sorted(rows.values(), key=lambda r: -float(r.split()[0]))]) + "\n", encoding="utf-8")
        print(f"{i}/{len(frames)} {rows[frame].strip()}", flush=True)
    return min(failed, 1)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), [int(x) for x in sys.argv[2:]]))
