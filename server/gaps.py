"""Pieces that a source lacks: moments where its picture or its sound jump forward. Read from the times of the packets, nothing is decoded."""
import subprocess

LEAST = .2  # seconds: less than this is how two pieces of a disc are joined, or a rounded time
NEAR = .5  # picture and sound are not cut at the same packet


def jumps(times, step):
    """[(from, seconds)] of the frames of a video, given in any order."""
    times = sorted(times)
    return [(a + step, b - a - step) for a, b in zip(times, times[1:]) if b - a - step > max(LEAST, 3 * step)]


def read(c, path):
    """({video: jumps}, {audio: jumps}) by stream index. `c` is the common.py of the workspace's tools."""
    streams = [s for s in c.probe(path, "-show_streams")["streams"] if not s["disposition"].get("attached_pic")]
    video = next(s["index"] for s in streams if s["codec_type"] == "video")
    sound = {s["index"]: [] for s in streams if s["codec_type"] == "audio"}
    frames, ends = [], {}
    with subprocess.Popen([c.FFPROBE, "-v", "error", "-show_entries", "packet=stream_index,pts_time,duration_time", "-of", "csv=p=0", path],
                          stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace") as run:
        for line in run.stdout:
            index, at, lasts, *_ = line.rstrip().split(",") + ["", ""]
            if not index.isdecimal() or at in ("N/A", ""):
                continue
            index, at = int(index), float(at)
            if index == video:
                frames.append(at)
            elif index in sound:
                if index in ends and at - ends[index] > LEAST:
                    sound[index].append((ends[index], at - ends[index]))
                ends[index] = max(ends.get(index, 0), at + (0 if lasts in ("N/A", "") else float(lasts)))
    if run.returncode or len(frames) < 2:
        raise RuntimeError(f"ffprobe ended with {run.returncode}, {len(frames)} frames read")
    steps = sorted(b - a for a, b in zip(sorted(frames), sorted(frames)[1:]))
    return jumps(frames, steps[len(steps) // 2]), sound


def together(picture, sound):
    """[(from, seconds, picture too, [audio streams])]: what jumps at the same moment is one."""
    found = [[at, long, True, []] for at, long in picture]
    for index, rows in sound.items():
        for at, long in rows:
            same = next((f for f in found if at < f[0] + f[1] + NEAR and f[0] < at + long + NEAR), None)
            if same is None:
                found.append(same := [at, long, False, []])
            if index not in same[3]:
                same[3].append(index)
    return sorted(map(tuple, found))


def report(c, name, path):
    """Prints a line for each jump of one file. A file that cannot be read is said, and stops nothing."""
    try:
        picture, sound = read(c, path)
    except (RuntimeError, OSError, LookupError, ValueError, StopIteration) as error:
        print(f"  {name} | jumps not known: {error}", flush=True)
        return
    found = together(picture, sound)
    for at, long, seen, heard in found:
        print(f"  {name} | jump at {at:.3f} of {long:.3f} s | {'picture' if seen else 'no picture'} | audio {','.join(map(str, heard)) or 'none'} of {len(sound)}", flush=True)
    if not found:
        print(f"  {name} | no jumps", flush=True)
