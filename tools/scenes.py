"""Pick the calibration samples from the source instead of fixed points (read-only on the source).
usage: python scenes.py SOURCE [--seconds 60] [--n 3] [--crop W:H:X:Y]      (calibrate.py --auto runs it itself)
1. Bitrate per second from the packet sizes (no decoding) + luma and spatial detail of every keyframe.
2. Windows every 5 s, away from the start and the credits. Candidates: the highest bitrate, the nearest to the median
   bitrate, the darkest that still cost bits, the most detailed.
3. Each candidate is decoded at 270p: SI/TI (ITU-T P.910, ffmpeg siti) and mean luma. Score = robust z-scores of
   bitrate + SI + TI. One sample per role, in this order: exigent (top score), fosca (darkest), representativa (median
   bitrate, keeps the size estimate honest), detall (top SI), moviment (top TI), then the next top scores.
Idea from Adrian-Gonzalez-E/encodelab (its code is AGPL: nothing copied)."""
import argparse, json, os, statistics
from common import *

ROLES = ("exigent", "fosca", "representativa", "detall", "moviment")


def spaced(wins, key, n, gap, taken=()):
    """The n best windows by key, each at least gap seconds from the others and from taken."""
    out = []
    for w in sorted(wins, key=key):
        if len(out) < n and all(abs(w["t"] - o["t"]) >= gap for o in [*out, *taken]):
            out.append(w)
    return out


def pick_scenes(src, seconds=60, n=3, crop=None):
    dur = video_info(src)["duration"]
    r = run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time,size", "-of", "csv=p=0", src])
    kbps = [0.0] * (int(dur) + 2)
    for ln in r.stdout.splitlines():   # HDR packets print extra side-data fields: only the first two count
        f = ln.split(",")
        if len(f) > 1 and f[0][:1].isdigit() and float(f[0]) < len(kbps):
            kbps[int(float(f[0]))] += int(f[1]) * 8 / 1000
    if not any(kbps):
        raise RuntimeError(f"{src}: no packet timestamps, cannot pick samples (use --points)")
    keys = frame_stats(src, crop, keyframes=True)
    mean = lambda v: sum(v) / len(v) if v else 0
    wins = []
    for t in range(int(dur * 0.04), int(dur * 0.92 - seconds), 5):
        kf = [k for k in keys if t <= k[0] < t + seconds]
        wins.append(dict(t=t, kbps=mean(kbps[t:t + int(seconds)]), luma=mean([k[1] for k in kf]), si=mean([k[2] for k in kf])))
    if not wins:
        raise RuntimeError(f"{src}: too short for {seconds:g} s samples")
    med = statistics.median(w["kbps"] for w in wins)
    p30 = sorted(w["kbps"] for w in wins)[len(wins) * 3 // 10]
    gap, cand = max(2 * seconds, 60), []   # 60 s apart at least: calibrate.py names its rows by the minute
    for key, k, pool in ((lambda w: -w["kbps"], 4, wins), (lambda w: abs(w["kbps"] - med), 2, wins),
                         (lambda w: w["luma"], 3, [w for w in wins if w["luma"] >= 20 and w["kbps"] >= p30]),
                         (lambda w: -w["si"], 3, wins)):
        cand += spaced(pool, key, k, gap, cand)
    for w in cand:   # the keyframes were a cheap first look: now every frame of the window
        fr = frame_stats(src, crop, ss=w["t"], t=seconds)
        ti = sorted(f[3] for f in fr)
        w.update(luma=mean([f[1] for f in fr]), si=mean([f[2] for f in fr]), ti=ti[len(ti) * 9 // 10] if ti else 0)   # TI p90: the max is a cut

    def z(k):
        m = statistics.median(w[k] for w in cand)
        mad = statistics.median(abs(w[k] - m) for w in cand) or 1
        return lambda w: (w[k] - m) / mad
    zs = [z("kbps"), z("si"), z("ti")]
    for w in cand:
        w["score"] = sum(f(w) for f in zs)
    by = dict(exigent=lambda w: -w["score"], fosca=lambda w: w["luma"], representativa=lambda w: abs(w["kbps"] - med),
              detall=lambda w: -w["si"], moviment=lambda w: -w["ti"])
    picks = []
    for role in [*ROLES, *["exigent"] * n][:n]:
        best = spaced([w for w in cand if w["luma"] >= 20 or role != "fosca"], by[role], 1, gap, picks)
        if best:
            picks.append({**best[0], "role": role})
    step = max(1, len(kbps) // 400)   # the bitrate curve the lab draws
    return dict(source=os.path.basename(src), seconds=seconds, n=n, crop=crop, duration=dur, step=step,
                kbps=[round(mean(kbps[i:i + step])) for i in range(0, len(kbps), step)], picks=picks,
                candidates=sorted(cand, key=lambda w: w["t"]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source"); ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--n", type=int, default=3); ap.add_argument("--crop")
    a = ap.parse_args()
    s = pick_scenes(a.source, a.seconds, a.n, a.crop)
    for w in sorted(s["candidates"], key=lambda w: -w["score"]):
        role = next((p["role"] for p in s["picks"] if p["t"] == w["t"]), "")
        print(f"min {w['t'] / 60:6.1f}  {w['kbps']:7.0f} kb/s  SI {w['si']:5.1f}  TI {w['ti']:5.1f}  luma {w['luma']:5.1f}  "
              f"score {w['score']:+6.2f}  {role}")
