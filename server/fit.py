"""How much a loose subtitle has to be moved, from when its lines begin and when those of a subtitle that is in time do. It proposes: a person says yes."""
from bisect import bisect_left
from collections import Counter
from pathlib import Path
import re
import subprocess
import tempfile

from . import pgs, subs
from .base import require
from .fonts import text

FAR = 600  # seconds, the most that is looked for
STEP, NEAR = .1, .25  # seconds: of the histogram, and how close two beginnings are to be the same
# 140 pairs of 70 videos: the right ones have 2.6 times the lines of any other shift, and those of different videos never got to 1.3
CLEAR, SHARE, LEAST = 1.4, .25, 9
ROWS = 3  # of the beginning, of the middle and of the end
DRAWING = re.compile(r"m( -?[\d.]+){2}[ mnlbspc\d.-]*$")  # an ASS can draw with its lines
BESIDE = 5  # seconds: a line that is further than this is not shown beside


def nearest(starts, t):
    """The place of the one that is closest to a moment."""
    i = bisect_left(starts, t)
    return min((k for k in (i - 1, i) if 0 <= k < len(starts)), key=lambda k: abs(starts[k] - t))


def apart(starts):
    """One for each moment: the signs of an ASS can begin a hundred at a time."""
    out = []
    for t in sorted(starts):
        if not out or t - out[-1] > STEP:
            out.append(t)
    return out


def shift(loose, right):
    """(seconds, lines that begin together, those of the best shift that is not this one) of all the beginnings; None without any."""
    loose, right = apart(loose), apart(right)
    bins, low = Counter(), 0
    for t in loose:
        while low < len(right) and right[low] < t - FAR:
            low += 1
        for i in range(low, len(right)):
            if right[i] > t + FAR:
                break
            bins[round((right[i] - t) / STEP)] += 1
    if not bins:
        return None
    sums = {k: sum(bins[k + d] for d in (-2, -1, 0, 1, 2)) for k in bins}
    best = max(sums, key=lambda k: (sums[k], bins[k]))
    other = max((n for k, n in sums.items() if abs(k - best) * STEP > 1), default=0)
    gaps = sorted(d for t in loose for d in [right[nearest(right, t + best * STEP)] - t] if abs(d - best * STEP) <= NEAR)
    if not gaps:
        return None
    off = gaps[len(gaps) // 2]
    return off, together(loose, right, off), other


def together(loose, right, off):
    return sum(abs(right[nearest(right, t + off)] - t - off) <= NEAR for t in loose)


def propose(loose, right):
    """(milliseconds, lines that begin together), or None when no shift stands out."""
    found = shift(loose, right)
    if not found:
        return None
    off, same, other = found
    few = min(len(apart(loose)), len(apart(right)))
    return (round(off * 1000), same) if same >= max(LEAST, CLEAR * other, SHARE * few) else None


class Track:
    """One subtitle track of a file: when its lines begin, and what some of them say."""

    def __init__(self, path, tid):
        file = str(path), path.stat().st_mtime_ns
        self.drawn = subs._codecs(*file).get(tid) == subs.PGS
        if self.drawn:
            self.rows = pgs.taken(str(path), tid, lambda shown: [(s.t, s.read()) for s in shown])  # a few MB
        else:
            tracks = plain(path) if path.suffix.lower() in (".srt", ".ass") else subs._tracks(*file)
            require(tid in tracks, "D’aquesta pista no es pot saber quan surt cada línia.")
            self.rows = sorted(row for row in tracks[tid] if not DRAWING.match(row[1]))
        self.starts = [t for t, _ in self.rows]

    def say(self, places):
        """{place: {text} or {w,h,image}}; a picture that needs the one before is not there."""
        if not self.drawn:
            return {i: dict(text=self.rows[i][1]) for i in places}
        return {i: subs.image(*picture) for i in places if (picture := pgs.drawn(self.rows[i][1]))}


def plain(path):
    """The lines of a loose text subtitle, however it is written."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder, "a" + path.suffix)
        copy.write_text(text(path), encoding="utf-8")
        return subs._tracks(str(copy), path.stat().st_mtime_ns)


def look(path, tid, ours, ref):
    """What to propose for a loose subtitle beside one of the video that is in time, with lines of the two to compare."""
    try:
        with subs.reading:
            loose, right = Track(path, tid), Track(ours, ref)
            found = propose(loose.starts, right.starts)
            if not found:
                return dict(ms=None)
            ms, same = found
            off = ms / 1000
            # Only where the video's subtitle says something: an opening or a song that it does not have tells nothing
            shown = [i for i, t in enumerate(loose.starts) if right.starts[0] - BESIDE <= t + off <= right.starts[-1] + BESIDE
                     and (not i or t - loose.starts[i - 1] > STEP)]
            middle = max(0, len(shown) // 2 - ROWS // 2)
            parts = [shown[:ROWS], shown[middle:middle + ROWS], shown[-ROWS:]]
            near = {i: nearest(right.starts, loose.starts[i] + off) for part in parts for i in part}
            near = {i: k for i, k in near.items() if abs(right.starts[k] - loose.starts[i] - off) <= BESIDE}
            mine, theirs = loose.say({i for part in parts for i in part}), right.say(set(near.values()))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
        require(False, "No s’han pogut llegir els dos subtítols.")
    return dict(ms=ms, same=same, count=len(apart(loose.starts)), parts=[[dict(
        t=loose.starts[i] + off, mine=mine.get(i), beside=theirs.get(near.get(i)),
        gap=round(loose.starts[i] + off - right.starts[near[i]], 2) if i in near else None) for i in part] for part in parts])
