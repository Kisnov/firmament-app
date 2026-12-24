"""Does an audio track of a film sound like another scene? Each one is compared with the one of the original version, on the music and effects
that both share. Only the source is read, and only what is far from its place is said: small delays are not looked at.
usage: elsewhere.py JOBDIR REF TID...        writes JOBDIR/elsewhere.json"""
import json
from pathlib import Path
import re
import subprocess
import sys
import time

RATE = 1000  # Hz: enough for music and effects, and an hour is 14 MB
WIN, STEP = 20, 10  # seconds
SURE = .7  # and the best window of a piece at least this: a theme that comes back reached .60 in a film, the weakest real piece .76
MATCH = .3  # correlation from which a window sounds like the original, as in audio_sync.py
NEAR = 2  # seconds: closer than this is its place
SAME = .05  # seconds between two windows of one piece


def decode(ffmpeg, source, wanted, folder, length, say):
    """A mono file of each (track, kind): "front", left and right, that hold little dialogue, or "all" of it. The file is read once, and all begin at 0."""
    args = [ffmpeg, "-v", "error", "-nostdin", "-progress", "pipe:1", "-i", source]
    for tid, kind in wanted:
        mono = "pan=mono|c0=0.5*c0+0.5*c1" if kind == "front" else "aformat=channel_layouts=mono"
        args += ["-map", f"0:{tid}", "-af", f"{mono},aresample={RATE}:async=1:min_hard_comp=0.01:first_pts=0", "-f", "f32le", str(folder / f"{tid}.{kind}")]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True) as proc:
        for line in proc.stdout:
            if line.startswith("out_time_us=") and line[12:].strip().isdigit() and length:
                say(min(1, int(line[12:]) / 1e6 / length))
    return proc.returncode


class Original:
    """The track of the original version, ready to look for a piece of sound anywhere in it."""
    def __init__(self, np, x):
        self.np, self.x = np, x
        self.n = 1 << (len(x) + WIN * RATE).bit_length()
        self.f = np.fft.rfft(x, self.n)
        self.e = np.concatenate([[0.0], np.cumsum(x * x)])
        self.floor = 1e-3 * self.e[-1] / max(1, len(x)) * WIN * RATE  # nearly silent stretches match nothing

    def curve(self, w, a, b):
        """Correlation of w with each start from a to b."""
        np, size = self.np, len(w)
        a, b = max(0, a), min(b, len(self.x) - size + 1)
        if b <= a:
            return a, np.zeros(0)
        if b - a > len(self.x) // 4:
            c = np.fft.irfft(self.f * np.conj(np.fft.rfft(w, self.n)), self.n)[a:b]
        else:
            r = self.x[a:b + size - 1]
            n = 1 << (len(r) + size).bit_length()
            c = np.fft.irfft(np.fft.rfft(r, n) * np.conj(np.fft.rfft(w, n)), n)[:b - a]
        return a, c / np.sqrt(np.maximum(self.e[a + size:b + size] - self.e[a:b], self.floor) * (w @ w))

    def here(self, w, at):
        """How much it sounds like its own place, with its sign: a track can have the polarity inverted."""
        _, c = self.curve(w, at - NEAR * RATE, at + NEAR * RATE + 1)
        return float(c[self.np.argmax(abs(c))]) if len(c) else 0.0

    def anywhere(self, w):
        """(start, correlation) of the only place where it sounds, or None. A held note is alike in many."""
        a, c = self.curve(w, 0, len(self.x))
        if not len(c):
            return None
        i = int(self.np.argmax(c))
        best = float(c[i])
        c[max(0, i - 50):i + 51] = -1
        return (a + i, best) if best >= MATCH and c.max() < .9 * best else None


def windows(np, original, x, say=lambda share, rows: None):
    """[t, "here"|"other"|None, offset, correlation] of each window. None: nothing to compare, as where there is only dialogue."""
    size, loud = WIN * RATE, .01 * (float(np.sqrt(np.mean(x * x))) or 1)
    rows, cut = [], range(0, len(x) - size + 1, STEP * RATE)
    for i in cut:
        w = x[i:i + size] - x[i:i + size].mean()
        rows.append([i, w, original.here(w, i) if w.std() >= loud else None])
    ahead = sum(c > 0 for _, _, c in rows if c and abs(c) >= MATCH) - sum(c < 0 for _, _, c in rows if c and abs(c) >= MATCH)
    sign, out = -1 if ahead < 0 else 1, []
    for n, (i, w, c) in enumerate(rows):
        say(n / len(rows), out)
        if c is None:
            out.append((i / RATE, None, 0, 0))
        elif sign * c >= MATCH:
            out.append((i / RATE, "here", 0, sign * c))
        else:
            found = original.anywhere(sign * w)
            far = found and abs(found[0] - i) > NEAR * RATE and found[1] > 2 * max(0, sign * c)
            out.append((i / RATE, "other", (found[0] - i) / RATE, found[1]) if far else (i / RATE, None, 0, 0))
    return out


def pieces(rows):
    """(pieces that sound like another scene, what each window is, seconds that could be compared, seconds in all). A window is "h" (here), "e" (elsewhere)
    or "-" (not known). One alone that sounds like another place says nothing: two that agree do."""
    found = []
    for t, what, off, corr in rows:
        if what != "other":
            continue
        # A piece does not go on past another one that is sure: each second belongs to one.
        passed = max((p["last"] for p in found if p["n"] >= 2 and abs(p["off"] - off) > SAME), default=-1)
        last = next((p for p in reversed(found) if abs(p["off"] - off) <= SAME and t - p["last"] <= 3 * STEP and p["last"] > passed), None)
        if last:
            last.update(last=t, n=last["n"] + 1, corr=max(corr, last["corr"]))
        else:
            found.append(dict(first=t, last=t, off=off, n=1, corr=corr))
    out = []
    for p in found:
        if p["n"] >= 2 and p["corr"] >= SURE:
            out.append({"from": round(max(p["first"], out[-1]["to"] if out else 0), 1), "to": round(p["last"] + WIN, 1), "off": round(p["off"], 2), "corr": round(p["corr"], 2)})
    marks = "".join("e" if any(p["from"] <= t <= p["to"] - WIN for p in out) else "h" if what == "here" else "-" for t, what, *_ in rows)
    known = [t for (t, *_), mark in zip(rows, marks) if mark != "-"]
    seconds = sum(min(WIN, b - a) for a, b in zip(known, [*known[1:], float("inf")]))
    return out, marks, seconds, (rows[-1][0] + WIN if rows else 0)


def track(tid, rows, length):
    found, marks, known, _ = pieces(rows)
    return dict(tid=tid, pieces=found, marks=marks, step=STEP, known=round(known), total=round(length))


def keep(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), "utf-8")
    tmp.replace(path)


def clear(job):
    """Throw away the sound that a run decoded, also one that was stopped, and nothing else: only one runs for a title. Another file there stays."""
    for folder in job.glob("elsewhere_*"):
        if re.fullmatch(r"elsewhere_\d+", folder.name) and folder.is_dir() and not folder.is_symlink():
            for path in folder.iterdir():
                if re.fullmatch(r"\d+\.(front|all)|now\.json(\.tmp)?", path.name):
                    path.unlink()
            if not any(folder.iterdir()):
                folder.rmdir()


def main(job, ref, *tids):
    from common import FFMPEG, FFPROBE  # the workspace's own tools
    import numpy as np
    job = Path(job)
    source = Path(json.loads((job / "job.json").read_text("utf-8"))["source"])
    stamp = [source.stat().st_size, source.stat().st_mtime_ns]
    data = json.loads(subprocess.run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(source)],
                                     capture_output=True, check=True).stdout)
    channels = {s["index"]: s.get("channels") or 2 for s in data["streams"] if s["codec_type"] == "audio"}
    ref, tids = int(ref), [int(t) for t in tids]
    # The front channels only when both have a centre: a stereo mix carries everything in its two.
    kinds = {t: "front" if min(channels[ref], channels[t]) >= 6 else "all" for t in tids}
    clear(job)
    folder = job / f"elsewhere_{time.time_ns()}"
    folder.mkdir()
    shown = [-1.0]

    def say(share):
        if share - shown[0] >= .005 or share >= 1:
            shown[0] = share
            print(f"== {share:.3f}", flush=True)

    told = [0.0]

    def so_far(n, share, rows, tid, length):
        """What the page draws meanwhile, in the folder of this run: it goes with it."""
        say(.5 + .5 * (n + share) / len(tids))
        if rows and time.monotonic() - told[0] > 1.5:
            told[0] = time.monotonic()
            keep(folder / "now.json", dict(ref=ref, tracks=[*out, track(tid, rows, length)]))

    try:
        print("Reading the audio", flush=True)
        if decode(FFMPEG, str(source), [*((ref, kind) for kind in sorted(set(kinds.values()))), *kinds.items()], folder, float(data["format"].get("duration") or 0), lambda x: say(x * .5)):
            return 1
        out, originals = [], {}
        for n, tid in enumerate(tids):
            print(f"Comparing track {tid} ({n + 1}/{len(tids)})", flush=True)
            kind = kinds[tid]
            if kind not in originals:
                originals = {kind: Original(np, np.fromfile(folder / f"{ref}.{kind}", np.float32).astype(np.float64))}
            x = np.fromfile(folder / f"{tid}.{kind}", np.float32).astype(np.float64)
            out.append(track(tid, windows(np, originals[kind], x, lambda share, rows: so_far(n, share, rows, tid, len(x) / RATE)), len(x) / RATE))
            say(.5 + .5 * (n + 1) / len(tids))
            print(f"Track {tid}: {len(out[-1]['pieces'])} pieces from another scene, {out[-1]['known']} of {out[-1]['total']} s compared", flush=True)
        keep(job / "elsewhere.json", dict(stamp=stamp, ref=ref, tracks=out))
        return 0
    finally:
        clear(job)


if __name__ == "__main__":
    sys.path[0] = str(Path.cwd())
    sys.exit(main(*sys.argv[1:]))
