"""Source defect check (read-only): colour tags, levels/range, chroma shift.
usage: python defects.py SOURCE [--crop W:H:X:Y] [--per-point N]
Only the defects with a simple, objective fix (docs\\encoding-guides.md).
A SUSPECT is a hint, not proof: confirm on 100% crops / another release before proposing a fix.
Also called from analyze.py."""
import argparse
import numpy as np
from common import *

POINTS = (0.1, 0.25, 0.4, 0.55, 0.7, 0.85)
CHROMA_TOL = 1.5    # luma px. Synthetic test 2026-11-13: an unshifted 4K clip measures +0.4 x / +0.4..0.9 y (siting,
                    # chroma blur), a 4 px shift measures exactly 4.0 more.
SUB_FRAC = 0.01     # share of a frame's pixels clearly outside video range


def check_tags(s):
    """Tags vs what the stream type implies. Our tools write BT.709 (SDR) or BT.2020/PQ (HDR) tags at encode."""
    space, prim, trc, rng = (s.get(k) for k in ("color_space", "color_primaries", "color_transfer", "color_range"))
    out = [f"matrix={space} primaries={prim} transfer={trc} range={rng} chroma_location={s.get('chroma_location')}"]
    sus = []
    if trc in ("smpte2084", "arib-std-b67"):
        if (space, prim) != ("bt2020nc", "bt2020"):
            sus.append(f"HDR transfer with matrix/primaries {space}/{prim} (expected bt2020nc/bt2020)")
    else:
        hd = (s.get("height") or 0) >= 720
        for name, v in (("matrix", space), ("primaries", prim), ("transfer", trc)):
            if v in ("bt470bg", "smpte170m", "bt470m", "smpte240m") and hd:
                sus.append(f"HD stream with SD {name} tag {v}: real matrix may be BT.601 (encode.py would write BT.709)")
            elif v and v not in ("bt709", "unknown"):
                sus.append(f"{name} tag {v}: not BT.709 (encode.py would write BT.709)")
    if dovi_profile(s) == 5:
        sus.append("Dolby Vision profile 5: without its metadata the colours are false. encode.py does not support it")
    if rng == "pc":
        sus.append("range tagged FULL (pc): BD/UHD video is limited; encode.py writes limited")
    return out, sus


def frames(src, crop, per_point):
    """(Y, U, V) float32 planes of per_point frames (1 s apart) at each POINT, after the crop. 4:2:0 only."""
    vi = video_info(src)
    w, h = (int(x) for x in crop.split(":")[:2]) if crop else (vi["width"], vi["height"])
    step = max(1, round(vi["fps"]))
    cs = (w // 2) * (h // 2)
    fs = w * h + 2 * cs
    for p in POINTS:
        r = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-ss", fmt(vi["duration"] * p), "-i", src, "-map", "0:v:0",
                            "-vf", (f"crop={crop}," if crop else "") + f"select='not(mod(n\\,{step}))'", "-fps_mode", "passthrough",
                            "-frames:v", str(per_point), "-pix_fmt", "yuv420p16le", "-f", "rawvideo", "-"], capture_output=True)
        buf = np.frombuffer(r.stdout, dtype="<u2")
        for i in range(len(buf) // fs):
            f = buf[i * fs:(i + 1) * fs]
            yield (f[:w * h].reshape(h, w).astype(np.float32), f[w * h:w * h + cs].reshape(h // 2, w // 2).astype(np.float32),
                   f[w * h + cs:].reshape(h // 2, w // 2).astype(np.float32))


def _shift(a, b, axis, maxs=6):
    """Sub-pixel shift d of b vs a along axis (b's features sit +d px from a's), normalized correlation peak."""
    n = a.shape[axis]
    sa = np.take(a, range(maxs, n - maxs), axis=axis)
    c = np.array([float(np.mean(sa * np.take(b, range(maxs + d, n - maxs + d), axis=axis))) for d in range(-maxs, maxs + 1)])
    i = int(c.argmax())
    frac = 0.0
    if 0 < i < len(c) - 1 and (c[i - 1] - 2 * c[i] + c[i + 1]):
        frac = 0.5 * (c[i - 1] - c[i + 1]) / (c[i - 1] - 2 * c[i] + c[i + 1])
    return i - maxs + frac, c[i]


def _edges(p, axis):
    g = np.abs(np.diff(p, axis=axis))
    g -= g.mean()
    s = g.std()
    return g / s if s else g


def report(src, crop=None, per_point=8):
    s = probe(src, "-select_streams", "v:0", "-show_streams")["streams"][0]
    pix, hdr = s.get("pix_fmt") or "", s.get("color_transfer") in ("smpte2084", "arib-std-b67")
    print("\n== Source defects (tags / levels / chroma shift; SUSPECT = check on crops before any fix)")
    out, sus = check_tags(s)
    res = [("Tags", out, sus)]
    if not pix.startswith("yuv420p"):
        res.append(("Levels/Chroma", [f"pix_fmt {pix}: checks only for 4:2:0"], []))
    else:
        # samples are 16-bit (yuv420p16le): video black/white = 16/235 << 8 whatever the source depth
        black, white, m = 16 << 8, 235 << 8, 4 << 8
        sub, sup, lo, hi, sh = [], [], [], [], {"U": {"x": [], "y": []}, "V": {"x": [], "y": []}}
        for y, u, v in frames(src, crop, per_point):
            sub.append(float(np.mean(y < black - m))); sup.append(float(np.mean(y > white + m)))
            lo.append(float(np.percentile(y, 0.1))); hi.append(float(np.percentile(y, 99.9)))
            yd = y[:y.shape[0] // 2 * 2, :y.shape[1] // 2 * 2].reshape(y.shape[0] // 2, 2, y.shape[1] // 2, 2).mean(axis=(1, 3))
            for ax, axis in (("x", 1), ("y", 0)):
                ey = _edges(yd, axis)
                for pl, c in (("U", u), ("V", v)):
                    d, corr = _shift(ey, _edges(c, axis), axis)
                    if corr > 0.15:
                        sh[pl][ax].append(2 * d)            # chroma px -> luma px
        if not sub:
            res.append(("Levels/Chroma", ["no frames decoded"], []))
        else:
            sub, sup = np.array(sub), np.array(sup)
            q = lambda x: round(x / 256 * 4) / 4         # back to 8-bit units for the log
            out = [f"{len(sub)} frames (8-bit units, video range 16-235): darkest p0.1 {q(min(lo)):g} | brightest p99.9 "
                   f"{q(max(hi)):g} | frames with >{SUB_FRAC:.0%} pixels below 12: {np.mean(sub > SUB_FRAC):.0%} | above 239: "
                   f"{np.mean(sup > SUB_FRAC):.0%}"]
            sus = []
            if np.mean(sub > SUB_FRAC) > 0.05 or np.mean(sup > SUB_FRAC) > 0.05:
                sus.append("large areas outside video range in many frames: full-range content tagged limited? "
                           "(fix = real conversion, not a tag: extra_vf ',scale=in_range=pc:out_range=tv')")
            if not hdr and min(lo) > black + (16 << 8) and max(hi) < white - (20 << 8):
                sus.append("no frame reaches black or white: compressed levels? (can be the grade: compare with another release)")
            res.append(("Levels", out, sus))
            out, sus = [], []
            for pl in ("U", "V"):
                mx, my = (float(np.median(sh[pl][a])) if sh[pl][a] else float("nan") for a in ("x", "y"))
                out.append(f"{pl} vs luma edges: x {mx:+.2f} y {my:+.2f} luma px ({len(sh[pl]['x'])}/{len(sh[pl]['y'])} frames "
                           f"with edges; clean sources measure about +0.4/+0.4..0.9, tolerance {CHROMA_TOL})")
                if abs(mx) > CHROMA_TOL or abs(my) > CHROMA_TOL:
                    sus.append(f"{pl} plane offset {mx:+.2f}/{my:+.2f} luma px: chroma shift? (confirm on crops: colour fringe on "
                               f"one side of lines; intentional chromatic aberration is not a defect)")
            res.append(("Chroma", out, sus))
    total = []
    for name, out, sus in res:
        for line in out:
            print(f"  {name}: {line}")
        for line in sus:
            print(f"  {name}: SUSPECT {line}")
        total += sus
    print(f"  -> {'no suspect: write a clean source in the release notes' if not total else f'{len(total)} SUSPECT(s): confirm on crops, then ask the user'}")
    return total


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--crop")
    ap.add_argument("--per-point", type=int, default=8, help="frames per point, 1 s apart (6 points)")
    a = ap.parse_args()
    report(a.source, a.crop, a.per_point)
