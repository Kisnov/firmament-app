"""Analysis of a series: analyze.py on its sample episode, then picture size and interlacing of every one. Runs from the tools directory.
usage: survey.py SAMPLE FOLDER PATTERN"""
import glob
from pathlib import Path
import re
import subprocess
import sys


def main(sample, folder, pattern):
    if code := subprocess.call([sys.executable, "-B", "-u", "analyze.py", sample, "--darkness"]):
        return code
    sys.path[0] = str(Path.cwd())  # the workspace's own tools
    from common import crop_idet, video_info

    episodes = sorted(glob.glob(str(Path(glob.escape(folder)) / pattern)))
    print(f"== Episodes: {len(episodes)}", flush=True)
    for path in episodes:
        name = Path(path).name
        match = re.search(r"S\d+E\d+", name, re.I)
        info = video_info(path)
        found, inter, prog = crop_idet(path, [info["duration"] * x for x in (.25, .5, .75)])
        boxes = [list(map(int, box.split(":"))) for box in found] or [[info["width"], info["height"], 0, 0]]
        left, top = min(b[2] for b in boxes), min(b[3] for b in boxes)
        width, height = max(b[0] + b[2] for b in boxes) - left, max(b[1] + b[3] for b in boxes) - top
        print(f"  {match[0].upper() if match else Path(path).stem} | picture {width}:{height}:{left}:{top} of {info['width']}x{info['height']}"
              f" | {inter}/{inter + prog} interlaced", flush=True)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
