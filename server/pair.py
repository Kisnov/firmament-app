"""Two CRFs of a calibration on the same pictures: source | first CRF | second CRF, the same window of the same frame. Runs from the tools directory.
usage: pair.py FOLDER CRF CRF --profile P [--crop W:H:X:Y]

Each CRF loses most in a place of its own, so every moment gives the worst window of each one. When they are nearly the same place it is one, the worst of the two together."""
import argparse
from pathlib import Path
import sys

W, H, STEP = 640, 360, 32
POINTS, SPAN = 4, (.05, .85)  # the moments of a sample that crops.py looks at


def ranking(crfs):
    return "crops_pair_" + "_".join(f"crf{crf:g}" for crf in crfs) + ".txt"


def rankings(folder, crf):
    """The comparisons of this folder where one of the two CRFs is this one."""
    return [path for path in sorted((folder / "crops").glob("crops_pair_*.txt")) if f"crf{crf:g}" in path.stem.split("_")]


def files(folder, profile, crfs):
    """[(id, source, encodes)] of the samples that were encoded with all of these CRFs."""
    found = []
    for src in sorted((folder / "samples").glob("src_*.mkv")):
        made = [src.with_name(f"enc_{src.stem[4:]}_{profile}_crf{crf:g}.mkv") for crf in crfs]
        if all(path.is_file() for path in made):
            found.append((src.stem[4:], src, made))
    return found


def windows(source, encodes):
    """[(x, y, [mean difference of each encode])]: one or two places. The pictures are numpy arrays of the same size."""
    import numpy as np

    ys, xs = np.arange(0, source.shape[0] - H + 1, STEP), np.arange(0, source.shape[1] - W + 1, STEP)
    wins = []
    for encode in encodes:
        total = np.pad(np.abs(source - encode), ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
        wins.append((total[ys[:, None] + H, xs + W] - total[ys[:, None], xs + W] - total[ys[:, None] + H, xs] + total[ys[:, None], xs]) / (W * H))
    spots = [np.unravel_index(int(win.argmax()), win.shape) for win in wins]
    (ay, ax), (by, bx) = spots
    if max(0, W - abs(int(ax) - int(bx)) * STEP) * max(0, H - abs(int(ay) - int(by)) * STEP) > W * H / 2:
        both = wins[0] + wins[1]
        spots = [np.unravel_index(int(both.argmax()), both.shape)]
    return [(int(xs[x]), int(ys[y]), [float(win[y, x]) for win in wins]) for y, x in spots]


def main(folder, crfs, profile, crop):
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    from concurrent.futures import ThreadPoolExecutor  # here: beside this script there is another queue.py
    import numpy as np
    import common
    from common import FFMPEG, fmt, subprocess, video_info

    dx, dy = map(int, crop.split(":")[2:]) if crop else (0, 0)
    out = folder / "crops"
    out.mkdir(exist_ok=True)
    stem = Path(ranking(crfs)).stem.removeprefix("crops_")
    rows, failed, samples = [], 0, files(folder, profile, crfs)
    for sid, src, made in samples:
        info = video_info(str(made[0]))
        start, fdur, length = info["first_pts"], info["fdur"], info["duration"]
        tags = getattr(common, "source_tags", lambda path: "")(str(src))  # older tools do not have it
        tags = tags and tags + ","

        def seek(t):  # the middle of the frame before: a rounded time cannot give two different frames (as crops.py does)
            return ["-copyts", "-seek_timestamp", "1", "-ss", fmt(start + (round((t - start) / fdur) - .5) * fdur, 4)]

        def luma(path, t, crop=None):
            r = subprocess.run([FFMPEG, "-v", "error", *seek(t), "-i", str(path), "-map", "0:v:0", "-vf", (f"crop={crop}," if crop else "") + "format=gray16le",
                                "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True)
            data = np.frombuffer(r.stdout, "<u2")
            return data.reshape(info["height"], info["width"]).astype(np.float32) if data.size == info["width"] * info["height"] else None

        for i in range(POINTS):
            t = start + length * (SPAN[0] + (SPAN[1] - SPAN[0]) * i / (POINTS - 1))
            for last in (False, False, False, False, True):
                first = luma(made[0], t)
                if last or first is not None and first.std() > 128 and np.median(first) > 20 * 256:  # not black or flat
                    break
                t = min(t + 2, start + length - 1)
            with ThreadPoolExecutor() as pool:
                source, second = pool.submit(luma, src, t, crop), pool.submit(luma, made[1], t)
            pictures = [source.result(), first, second.result()]
            if any(p is None for p in pictures):
                print(f"{sid} {i + 1}: no frame at {t:.1f} s", flush=True)
                failed += 1
                continue
            for n, (x, y, lost) in enumerate(windows(pictures[0], pictures[1:])):
                name = f"{stem}_{sid}_{i + 1}{'ab'[n]}_x{x}_y{y}.png"
                part = "crop={}:{}:{}:{},format=yuv420p10le"
                r = subprocess.run([FFMPEG, "-y", "-v", "error", *(a for path in (src, *made) for a in (*seek(t), "-i", str(path))), "-filter_complex",
                                    f"[0:v]{tags}{part.format(W, H, x + dx, y + dy)}[s];[1:v]{part.format(W, H, x, y)}[a];[2:v]{part.format(W, H, x, y)}[b];"
                                    "[s][a][b]hstack=3,format=rgb24", "-frames:v", "1", "-update", "1", str(out / name)], capture_output=True, text=True, errors="replace")
                if r.returncode or not (out / name).is_file():
                    print(f"{name}: {r.stderr.strip()[-300:]}", flush=True)
                    failed += 1
                    continue
                level = "dark" if np.median(first[y:y + H, x:x + W]) < .25 * first.max() else "mid/bright"
                rows.append((max(lost) / 64, f"{max(lost) / 64:6.2f}  {level:<10}  {lost[0] / 64:.2f}  {lost[1] / 64:.2f}  {name}"))
                print(rows[-1][1].strip(), flush=True)
    if not rows:
        sys.exit("ERROR: no picture could be made" if samples else "ERROR: no sample was encoded with both CRFs")
    # Written at the end and whole: what a person says of these pictures is bound to this file.
    done = out / (ranking(crfs) + ".tmp")
    done.write_text("\n".join(["The worst windows of both CRFs, ranked by mean |diff| with the source (10-bit code values): the highest, level, first CRF, second CRF:",
                               *(line for _, line in sorted(rows, reverse=True))]) + "\n", encoding="utf-8")
    done.replace(out / ranking(crfs))
    if failed:
        print(f"{failed} could not be made", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("crfs", type=float, nargs=2)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--crop")
    a = parser.parse_args()
    sys.exit(main(a.folder, a.crfs, a.profile, a.crop))
