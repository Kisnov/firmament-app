"""The source of a film at the moments where the analysis looks for the crop, whole: the page draws the crops on it, and a person picks one."""
from pathlib import Path
import statistics

from .base import read, require, safe
from .pictures import picture
from .scenes import tone, video
from .sources import _number, seconds

POINTS = (.1, .25, .4, .55, .7, .85)  # as analyze.py, that looks at 20 seconds from each one


def look(root, job, n):
    """JPEG of the n-th moment, 1280 px wide. HDR is brought to the range of a normal screen."""
    require(0 <= n < len(POINTS))
    require(not (job / "series.json").exists(), "Això només es pot mirar en una pel·lícula.", 409)
    source = safe(root / "entrada", Path(read(safe(job, job / "job.json"), {})["source"]))
    require(source.is_file(), "La font ja no és a entrada.", 409)
    stream, _ = video(source)
    length = seconds(str(source), source.stat().st_mtime_ns)
    require(length, "La font no diu quant dura.")
    start = _number(stream.get("start_time")) or 0
    for more in range(0, 20, 4):  # a fade or a black frame does not show where the picture ends
        at = start + length * POINTS[n] + more
        small = picture(source, at, "scale=64:36,format=gray", ["-f", "rawvideo"])
        if small and statistics.pstdev(small) > 3:
            break
    data = picture(source, at, f"scale=1280:-2,{tone(stream, 'pc')}format=yuvj420p", ["-q:v", "3", "-f", "mjpeg"])
    require(data, "No s’ha pogut llegir aquesta imatge.")
    return data
