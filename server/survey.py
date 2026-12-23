"""Analysis of a title: analyze.py on its source, then the pieces that it lacks (gaps.py). Runs from the tools directory.
Of a series: analyze.py on its sample episode, then picture size, interlacing and lacking pieces of every one.
usage: survey.py SOURCE [FOLDER PATTERN]"""
import glob
from pathlib import Path
import re
import subprocess
import sys

import gaps  # beside this file


def label(path):
    match = re.search(r"S\d+E\d+", Path(path).name, re.I)
    return match[0].upper() if match else Path(path).stem


def main(sample, folder=None, pattern=None):
    if code := subprocess.call([sys.executable, "-B", "-u", "analyze.py", sample, "--darkness"]):
        return code
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    import common
    from common import crop_idet, video_info

    if folder is None:
        print("== Jumps: reading the whole file", flush=True)
        return gaps.report(common, "source", sample)
    episodes = sorted(glob.glob(str(Path(glob.escape(folder)) / pattern)))
    print(f"== Episodes: {len(episodes)}", flush=True)
    for path in episodes:
        info = video_info(path)
        found, inter, prog = crop_idet(path, [info["duration"] * x for x in (.25, .5, .75)])
        boxes = [list(map(int, box.split(":"))) for box in found] or [[info["width"], info["height"], 0, 0]]
        left, top = min(b[2] for b in boxes), min(b[3] for b in boxes)
        width, height = max(b[0] + b[2] for b in boxes) - left, max(b[1] + b[3] for b in boxes) - top
        print(f"  {label(path)} | picture {width}:{height}:{left}:{top} of {info['width']}x{info['height']}"
              f" | {inter}/{inter + prog} interlaced", flush=True)
    print("== Jumps: reading every file whole", flush=True)
    for path in episodes:
        gaps.report(common, label(path), path)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
