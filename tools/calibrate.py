"""Calibrate CRF/params with VMAF on short samples (read-only on the source; samples go to JOBDIR/samples).
usage: python calibrate.py SOURCE JOBDIR --crop 1920:1040:0:16 --profile anim2d [--crf 18 20 22]
       [--params NAME=x265params ... | svtav1:NAME=svtav1params ...] [--points 0.15 0.40 0.75] [--seconds 60]
       [--preset slow] [--av1-preset 4] [--av1-crf 20 24 28] [--ssimu2] [--auto [N]]
Profiles: film | digital | anim2d | anim3d (x265) | av1_film | av1_anim (SVT-AV1) | av1hdr (SVT-AV1-HDR fork,
standalone EncApp through a y4m pipe), see common.PROFILES.
CRF lists: each profile uses its own range; --crf overrides the x265 sets, --av1-crf the AV1 sets (both AV1 encoders).
Custom sets: NAME=params is x265, svtav1:NAME=params is SVT-AV1, svtav1hdr:NAME=params is SVT-AV1-HDR.
--auto [N]: instead of --points, N samples (default 3) picked from the source by scenes.py: the most demanding
window, the darkest, a representative one... (bitrate, SI/TI, luma). The choice is kept in samples\\scenes.json, so a
later --auto run (--reuse too) takes the same samples.
--ssimu2: also SSIMULACRA2 (FFVship, GPU) per encode: mean and 5th percentile, plus an equal-size table. Second
opinion next to VMAF (better at very high fidelity, sees grain/texture loss VMAF forgives).
Target: VMAF harmonic mean >= 95 on EVERY sample; look at worst 1% too. Compare param sets at EQUAL SIZE: the
summary interpolates each set's worst-sample VMAF at the other sets' sizes (CRF scales differ between encoders)."""
import argparse, json, math, os, time
from common import *

ap = argparse.ArgumentParser()
ap.add_argument("source"); ap.add_argument("jobdir")
ap.add_argument("--crop"); ap.add_argument("--crf", nargs="+", type=float)
ap.add_argument("--av1-crf", nargs="+", type=float)
ap.add_argument("--profile", nargs="+", default=["film"], choices=list(PROFILES))
ap.add_argument("--params", nargs="*", default=[], help="extra custom sets NAME=x265params or svtav1:NAME=params")
ap.add_argument("--points", nargs="+", type=float, default=[0.15, 0.40, 0.75])
ap.add_argument("--auto", nargs="?", type=int, const=3, metavar="N", help="N samples picked by scenes.py (default 3)")
ap.add_argument("--seconds", type=float, default=60); ap.add_argument("--preset", default=DEFAULT_PRESET["x265"])
ap.add_argument("--av1-preset", default=DEFAULT_PRESET["svtav1"])
ap.add_argument("--target", type=float, default=95.0, help="VMAF target for the size-at-target line")
ap.add_argument("--ssimu2", action="store_true", help="also SSIMULACRA2 (FFVship on the GPU)")
ap.add_argument("--reuse", action="store_true",
                help="reuse existing enc_<sample>_<set>_crf<N>.mkv (VMAF is re-measured). Only when that set's params "
                     "did not change since: the file name does not encode them")
a = ap.parse_args()

# sets: (name, encoder, params, crf list)
def crfs(enc, prof=None):
    own = a.crf if enc == "x265" else a.av1_crf
    if own:
        return own
    if prof:
        return PROFILES[prof]["crf"]
    same = [p for p in a.profile if encoder_of(p) == enc]   # custom set: range of a profile of the same encoder
    return PROFILES[same[0]]["crf"] if same else PROFILES[{"svtav1": "av1_film", "svtav1hdr": "av1hdr"}.get(enc, "film")]["crf"]

sets = [(p, encoder_of(p), PROFILES[p]["params"], crfs(encoder_of(p), p)) for p in a.profile]
for spec in a.params:
    enc = "x265"
    if spec.split("=", 1)[0].count(":") and spec.split(":", 1)[0] in ENCODERS:
        enc, spec = spec.split(":", 1)
    name, params = spec.split("=", 1)
    sets.append((name, enc, params, crfs(enc)))

a.source = os.path.abspath(a.source)   # before the chdir: a relative SOURCE would point into samples\
sd = os.path.join(a.jobdir, "samples"); os.makedirs(sd, exist_ok=True); os.chdir(sd)
vi = video_info(a.source); dur = vi["duration"]
width = int(a.crop.split(":")[0]) if a.crop else vi["width"]
hdr = hdr_info(a.source)   # HDR10 sources: keep PQ/BT.2020 + mastering metadata, like encode.py
times = [dur * p for p in a.points]
if a.auto:
    from scenes import pick_scenes
    want = dict(source=os.path.basename(a.source), seconds=a.seconds, n=a.auto, crop=a.crop)
    sc = json.load(open("scenes.json", encoding="utf-8")) if os.path.exists("scenes.json") else {}
    if {k: sc.get(k) for k in want} != want:
        print("Picking the samples (bitrate, SI/TI, luma)...", flush=True)
        sc = pick_scenes(a.source, a.seconds, a.auto, a.crop)
        write_json("scenes.json", sc)
    for w in sc["picks"]:
        print(f"sample min {w['t'] / 60:5.1f}  {w['role']:<15} {w['kbps']:6.0f} kb/s  SI {w['si']:5.1f}  TI {w['ti']:5.1f}  "
              f"luma {w['luma']:5.1f}", flush=True)
    times = [w["t"] for w in sc["picks"]]
    if len(times) < a.auto:
        print(f"NOTE: only {len(times)} samples fit in this source (asked {a.auto})", flush=True)
if note := vmaf_note(width, hdr):
    print(note, flush=True)


def whole(out, src):
    """An encode of a sample that was not cut half way: as many frames as its sample, but for leading ones without picture."""
    try:
        return 0 <= count_packets(src) - count_packets(out) <= 16
    except (RuntimeError, LookupError, ValueError):
        return False


if (tags := source_tags(a.source)) and not os.path.exists("source_tags.txt"):   # samples from before the colour fix are not comparable
    for old in [f for f in os.listdir(".") if f.startswith("enc_")]:
        os.replace(old, "old_" + old)
    if os.path.exists("calibrate_results.json"):
        os.replace("calibrate_results.json", "old_calibrate_results.json")
    with open("source_tags.txt", "w", encoding="utf-8") as fh:
        fh.write(tags + "\n")
rows = []   # (sample minute, set name, crf, hmean, p1, min, size ratio, seconds, fps, ssimu2 mean, ssimu2 p5)
for t in times:
    src = f"src_{int(t)}.mkv"
    if not os.path.exists(src):   # -c copy cut: starts on a keyframe, identical bits to the source
        run([FFMPEG, "-hide_banner", "-v", "error", "-y", "-ss", fmt(t), "-i", a.source, "-t", fmt(a.seconds),
             "-map", "0:v:0", "-c", "copy", "tmp_" + src])
        os.replace("tmp_" + src, src)   # the name only when it is whole: --reuse trusts it
    for name, enc, params, crf_list in sets:
        preset = a.preset if enc == "x265" else a.av1_preset
        for crf in crf_list:
            out = f"enc_{int(t)}_{name}_crf{crf:g}.mkv"
            reused = a.reuse and os.path.exists(out) and whole(out, src)
            t0 = time.time()
            if not reused:
                run_encode(enc, params, crf, preset, hdr, width, src, "tmp_" + out,
                           vf=",".join(filter(None, [tags, a.crop and f"crop={a.crop}"])) or None)
                os.replace("tmp_" + out, out)
            el = time.time() - t0
            v = vmaf_pairs(out, src, crop=a.crop, log="cal.json")
            ratio = os.path.getsize(out) / os.path.getsize(src)
            fps = None if reused else v["frames"] / el
            ss = ssimu2(out, src, crop=a.crop) if a.ssimu2 else None
            rows.append((int(t / 60), name, crf, v["hmean"], v["p1"], v["min"], ratio, el, fps,
                         ss and ss["mean"], ss and ss["p5"]))
            # Every measurement into samples\calibrate_results.json (lab.py charts it); a re-run replaces its own rows
            keys = ("minute", "set", "crf", "hmean", "p1", "min", "size", "seconds", "fps", "ssimu2", "ssimu2_p5")
            res = [r for r in (json.load(open("calibrate_results.json", encoding="utf-8"))
                               if os.path.exists("calibrate_results.json") else [])
                   if (r["minute"], r["set"], r["crf"]) != rows[-1][:3]]
            write_json("calibrate_results.json", res + [dict(zip(keys, rows[-1]), encoder=enc, target=a.target)])
            print(f"min {int(t/60):>3} {name:<10} CRF {crf:<5g} VMAF {v['hmean']:6.2f}  worst1% {v['p1']:6.2f}  "
                  f"min {v['min']:6.2f}  size {ratio:5.1%}  " + ("(reused encode)" if reused else f"{el:5.0f}s ({fps:.1f} fps)")
                  + (f"  SSIMU2 {ss['mean']:6.2f} p5 {ss['p5']:6.2f} (offset {ss['offset']:+d}, window "
                     + " ".join(f"{o:+d}:{m:.1f}" for o, m in ss["window"].items()) + ")" if ss else ""),
                  flush=True)

print("\nSummary (per param set / CRF): worst sample hmean, average size")
curve = {}   # set -> [(avg size, worst hmean, worst p1)] sorted by size
for name, enc, _, crf_list in sets:
    for crf in crf_list:
        r = [x for x in rows if x[1] == name and x[2] == crf]
        pt = (sum(x[6] for x in r) / len(r), min(x[3] for x in r), min(x[4] for x in r))
        if a.ssimu2:
            pt += (min(x[9] for x in r), min(x[10] for x in r))
        curve.setdefault(name, []).append(pt)
        print(f"  {name:<10} {enc:<9} CRF {crf:<5g} worst hmean {pt[1]:6.2f} | worst p1 {pt[2]:6.2f} "
              + (f"| SSIMU2 worst mean {pt[3]:6.2f} worst p5 {pt[4]:6.2f} " if a.ssimu2 else "")
              + f"| avg size {pt[0]:5.1%} | " + (f"avg {sum(f) / len(f):.1f} fps" if (f := [x[8] for x in r if x[8]]) else "reused"))
    curve[name].sort()


def at_size(pts, s, k):
    """Value k (1 = worst hmean, 2 = worst p1, 3/4 = SSIMU2 worst mean/p5) interpolated at size s, linear in log(size). None outside the range."""
    for (s0, *v0), (s1, *v1) in zip(pts, pts[1:]):
        if s0 <= s <= s1:
            f = 0.0 if s1 == s0 else (math.log(s) - math.log(s0)) / (math.log(s1) - math.log(s0))
            return v0[k - 1] + f * (v1[k - 1] - v0[k - 1])
    return None


def size_at(pts, target):
    """Average size at which the worst-sample hmean reaches target (inverse of the curve), None if not bracketed."""
    for (s0, h0, *_), (s1, h1, *_) in zip(pts, pts[1:]):
        if min(h0, h1) <= target <= max(h0, h1) and h0 != h1:
            f = (target - h0) / (h1 - h0)
            return math.exp(math.log(s0) + f * (math.log(s1) - math.log(s0)))
    return None


if len(sets) > 1:
    names = [s[0] for s in sets]
    print(f"\nEqual size (interpolated in log size; '-' = outside that set's measured range, add CRFs to cover it)")
    print(f"  size at worst hmean {a.target:g}: " + " | ".join(
        f"{n} {size_at(curve[n], a.target):.1%}" if size_at(curve[n], a.target) else f"{n} -" for n in names))
    sizes = sorted({s for n in names for s, *_ in curve[n]})   # exact: rounded sizes fall outside their own curve
    print("  avg size | " + " | ".join(f"{n:>16}" for n in names) + "   (worst hmean / worst p1)")
    for s in sizes:
        cells = []
        for n in names:
            h, p1 = at_size(curve[n], s, 1), at_size(curve[n], s, 2)
            cells.append(f"{h:7.2f} / {p1:6.2f}" if h is not None else f"{'-':>16}")
        print(f"  {s:7.1%}  | " + " | ".join(cells))
    if a.ssimu2:
        print("  avg size | " + " | ".join(f"{n:>16}" for n in names) + "   (SSIMU2 worst mean / worst p5)")
        for s in sizes:
            cells = []
            for n in names:
                m, p5 = at_size(curve[n], s, 3), at_size(curve[n], s, 4)
                cells.append(f"{m:7.2f} / {p5:6.2f}" if m is not None else f"{'-':>16}")
            print(f"  {s:7.1%}  | " + " | ".join(cells))
