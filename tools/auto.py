"""From job.json to a verified encode with the documented rules, no decisions by hand except the look at the crops.
usage: python auto.py JOBDIR        (lab: Llançar -> auto; or tools\\run_detached.cmd auto JOBDIR)

job.json must hold source, output and profile (and the audio/subtitle mkvmerge args: those are a person's call).
1st run, while job.json has no "crf":
  crop      if job.json has none: analyze.py's detection; stops if the points disagree or the source is interlaced
  calibrate calibrate.py --auto --reuse with the profile; CRF = the smallest file, CRF >= 18, whose deciding samples
            all reach VMAF 95 (every role but 'fosca' decides; below CRF 18 is usually too heavy).
            If none of the profile's does (x265), it goes down one CRF at a time until one does, never below 18.
            Stops if 18 does not either, with its crops made: a person decides. A dark sample under 95 at that CRF
            gets comparison grids in JOBDIR\\comparacio_fosca\\ (source vs the CRF and the 2 lower ones measured,
            1:1, normal and brightened x4): a person judges it
  crops     crops.py --samples CRF, then writes crop and crf to job.json and STOPS: look at the crops in the lab
            (look before committing the CRF; edit "crf" in job.json to overrule it)
2nd run (job.json has "crf"): encode.py -> verify.py --full -> crops.py. Steps already done are skipped; encode.py
resumes by itself. Stops on the first failure. Log: JOBDIR\\auto.log (the lab reads its PAUSE line)."""
import json, math, os, subprocess, sys
from common import *

jobdir = os.path.abspath(sys.argv[1])
P = lambda *f: os.path.join(jobdir, *f)
LOG = P("auto.log")
job = json.load(open(P("job.json"), encoding="utf-8"))
src, TARGET = job["source"], 95
CRF_MIN = 18   # below CRF 18 (x265 1080p) is usually too much size -> ask first


def step(tool, *args):
    log(f"{tool} {' '.join(args)}", LOG)
    if subprocess.run([sys.executable, "-u", os.path.join(os.path.dirname(os.path.abspath(__file__)), tool + ".py"), *args]).returncode:
        log(f"ERROR: {tool} failed, stopping", LOG); sys.exit(1)


def save():
    write_json(P("job.json"), job, indent=2, ensure_ascii=False)


def sample_roles():
    """minute -> role ('exigent', 'fosca', 'representativa'...) of each calibration sample (scenes.json, --auto)."""
    f = P("samples", "scenes.json")
    return {int(p["t"] / 60): p["role"] for p in json.load(open(f, encoding="utf-8"))["picks"]} if os.path.exists(f) else {}


def dark_compare(minute, crfs, prof):
    """Grids source | CRF... of the sample at `minute`: 3 frames (25/50/75 %), the 960x540 window where crfs[0]
    differs most from the source, 1:1, normal and brightened (luma x4). Returns the folder."""
    import numpy as np
    sd, out = P("samples"), P("comparacio_fosca")
    os.makedirs(out, exist_ok=True)
    src = os.path.join(sd, next(f for f in os.listdir(sd) if f.startswith("src_") and int(f[4:-4]) // 60 == minute))
    encs = [os.path.join(sd, f"enc_{os.path.basename(src)[4:-4]}_{prof}_crf{c:g}.mkv") for c in crfs]
    W, H, cx, cy = (int(v) for v in job["crop"].split(":"))
    ww, wh = min(960, W), min(540, H)
    vi = video_info(encs[0])

    def luma(path, n, crop):
        r = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-i", path, "-map", "0:v:0", "-vf",
                            f"select='eq(n\\,{n})',{crop}format=gray16le", "-frames:v", "1", "-f", "rawvideo", "-"],
                           capture_output=True)
        return np.frombuffer(r.stdout, dtype="<u2").reshape(H, W).astype(np.float32)

    tags = source_tags(src)
    files = [(src, "FONT", f"{tags and tags + ','}crop={job['crop']},")] + [(e, f"CRF {c:g}", "") for e, c in zip(encs, crfs)]
    font = "fontfile='C\\:/Windows/Fonts/arialbd.ttf'" if os.name == "nt" else "font='Sans\\:bold'"
    lay = {2: "0_0|w0_0", 3: "0_0|w0_0|w0+w1_0", 4: "0_0|w0_0|0_h0|w0_h0"}[len(files)]
    for q in (0.25, 0.5, 0.75):
        n = int(vi["duration"] * vi["fps"] * q)
        d = np.abs(luma(encs[0], n, "") - luma(src, n, f"crop={job['crop']},"))
        ii = np.pad(d, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        ys, xs = np.arange(0, H - wh + 1, 32), np.arange(0, W - ww + 1, 32)
        win = (ii[ys[:, None] + wh, xs[None, :] + ww] - ii[ys[:, None], xs[None, :] + ww]
               - ii[ys[:, None] + wh, xs[None, :]] + ii[ys[:, None], xs[None, :]])
        yi, xi = np.unravel_index(int(win.argmax()), win.shape)
        x, y = int(xs[xi]), int(ys[yi])
        for mode, lut in (("normal", ""), ("aclarida", ",lutyuv=y='clip((val-64)*4+64,0,1023)'")):
            fc = ";".join(f"[{i}:v]select='eq(n\\,{n})',{c}format=yuv420p10le,crop={ww}:{wh}:{x}:{y}{lut},drawtext="
                          f"{font}:text='{lab}':x=12:y=12:fontsize=32:fontcolor=yellow:box=1:boxcolor=black@0.6[v{i}]"
                          for i, (_, lab, c) in enumerate(files))
            fc += ";" + "".join(f"[v{i}]" for i in range(len(files))) + f"xstack=inputs={len(files)}:layout={lay},format=rgb24"
            run([FFMPEG, "-hide_banner", "-v", "error", "-y", *(a for f, _, _ in files for a in ("-i", f)),
                 "-filter_complex", fc, "-update", "1", "-frames:v", "1", os.path.join(out, f"min{minute}_{int(q * 100)}pct_{mode}.png")])
    return out


def measured(prof):
    """({crf: its rows} of the CRFs with every sample measured, [(size, crf)] of those that reach the target)."""
    role, sets = sample_roles(), {}
    for r in json.load(open(P("samples", "calibrate_results.json"), encoding="utf-8")):
        if r["set"] == prof and (not role or r["minute"] in role):     # not those of samples chosen another time
            sets.setdefault(r["crf"], []).append(r)
    full = max(len(rs) for rs in sets.values())
    sets = {c: rs for c, rs in sets.items() if len(rs) == full}
    return sets, [(sum(r["size"] for r in rs) / len(rs), crf) for crf, rs in sets.items()
                  if crf >= CRF_MIN and min(r["hmean"] for r in key(rs)) >= TARGET]


def key(rs):
    """The samples that decide: all but the dark one. No roles -> every sample."""
    role = sample_roles()
    return [r for r in rs if role.get(r["minute"]) != "fosca"] or rs


newer = lambda f, than: os.path.exists(P(f)) and os.path.getmtime(P(f)) >= os.path.getmtime(P(than))

if job.get("crf") is None:
    if not job.get("crop"):
        dur = video_info(src)["duration"]
        crops, inter, prog = crop_idet(src, [dur * x for x in (0.1, 0.25, 0.4, 0.55, 0.7, 0.85)])
        if inter / ((inter + prog) or 1) > 0.05:
            log("ERROR: interlaced source: needs a deinterlace decision, not automatic", LOG); sys.exit(1)
        if len(crops) != 1:
            log(f"ERROR: crop not consistent {dict(crops)}: set \"crop\" in job.json", LOG); sys.exit(1)
        job["crop"] = next(iter(crops)); save()
        log(f"Crop {job['crop']}", LOG)
    prof = job.get("profile", "film")
    calibrate = ("calibrate", src, jobdir, "--crop", job["crop"], "--profile", prof, "--auto", "--reuse")
    crops = lambda c: step("crops", jobdir, "--samples", f"{c:g}", "--profile", prof, "--crop", job["crop"])
    step(*calibrate)
    sets, ok = measured(prof)
    x265 = encoder_of(prof) == "x265"      # the CRF of the others is another scale: nothing to go down to
    for lower in range(math.ceil(min((c for c in sets if c >= CRF_MIN), default=CRF_MIN)) - 1, CRF_MIN - 1, -1) if x265 else ():
        if ok:
            break
        log(f"No CRF measured reaches VMAF {TARGET} on the deciding samples: trying CRF {lower}", LOG)
        step(*calibrate, "--crf", str(lower))
        sets, ok = measured(prof)
    if not ok:
        near = max(sets, key=lambda c: min(r["hmean"] for r in key(sets[c])))
        if x265 and CRF_MIN in sets:
            crops(CRF_MIN)     # what the person needs to decide
        log(f"ERROR: no CRF >= {CRF_MIN} reaches VMAF {TARGET} on the deciding samples (closest: CRF {near:g}, worst "
            f"{min(r['hmean'] for r in key(sets[near])):.2f}). Below CRF {CRF_MIN} is usually too heavy: look at the crops "
            "and decide, or calibrate by hand (calibrate.py --crf)", LOG); sys.exit(1)
    size, crf = min(ok)
    if crf == max(sets):
        log(f"NOTE: CRF {crf:g} is the highest one measured: a higher CRF may also pass, smaller (calibrate.py --crf)", LOG)
    crops(crf)
    for r in sets[crf]:
        if sample_roles().get(r["minute"]) == "fosca" and r["hmean"] < TARGET:
            low = sorted(c for c in sets if c < crf)[-2:]       # up to 2 lower CRFs measured, to compare against
            out = dark_compare(r["minute"], [crf] + low[::-1], prof)
            log(f"NOTE: dark sample min {r['minute']} is VMAF {r['hmean']:.2f} at CRF {crf:g} (< {TARGET}): VMAF over-rates "
                f"noise in near-black. Look at {out} (source vs CRF {', '.join(f'{c:g}' for c in [crf] + low[::-1])}, "
                "1:1, normal and brightened x4): banding or lost detail = lower the CRF; softer grain only when "
                "brightened = keep it", LOG)
    job["crf"] = int(crf) if crf == int(crf) else crf; save()
    log(f"CRF {crf:g} is the smallest that keeps the deciding samples >= {TARGET} ({size:.1%} of the source), written to "
        "job.json. Look at its crops (lab, Crops tab), then run auto again to encode", LOG)
    log(f"PAUSE: CRF {crf:g}", LOG); sys.exit(0)

if not (os.path.exists(P("encode_state.json")) and os.path.isfile(job["output"])):
    step("encode", jobdir)
if not (newer("verify_result.json", "encode_state.json") and newer("vmaf_full.json", "encode_state.json")):
    step("verify", jobdir, "--full")
if not newer(os.path.join("crops", "crops.txt"), "encode_state.json"):
    step("crops", jobdir)
vf = json.load(open(P("vmaf_full.json"), encoding="utf-8"))
log(f"DONE: alignment OK, whole-film VMAF hmean {vf['hmean']:.2f} (worst 1% {vf['p1']:.2f}). The lab gives the verdict", LOG)
