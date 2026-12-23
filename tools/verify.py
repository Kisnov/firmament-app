"""Verify an encode against its source (read-only). Reads JOBDIR/job.json (+ encode_state.json if present).
usage: python verify.py JOBDIR [--full]
  default: frame counts, start pts, tracks, and ALIGNMENT windows (VMAF at offset -1/0/+1 frame) at fixed points
           and at every chunk boundary. Best offset must be 0 everywhere, otherwise A/V sync or a junction is wrong.
  --full : whole-film VMAF (pairs by order; ~45 min for 3 h 1080p) -> vmaf_full.json + summary for the NFO.
  --ssimu2: whole-film SSIMULACRA2 (FFVship, GPU) as a second opinion -> "ssimu2" in verify_result.json."""
import argparse, bisect, json, os, sys
from common import *

ap = argparse.ArgumentParser(); ap.add_argument("jobdir"); ap.add_argument("--full", action="store_true")
ap.add_argument("--ssimu2", action="store_true")
a = ap.parse_args()
jobdir = os.path.abspath(a.jobdir); os.chdir(jobdir)
job = json.load(open("job.json", encoding="utf-8"))
st = json.load(open("encode_state.json", encoding="utf-8")) if os.path.exists("encode_state.json") else {}
src, out, crop = job["source"], job["output"], job.get("crop")
LOG = os.path.join(jobdir, "verify.log")

vs, vo = video_info(src), video_info(out)
ps, po = count_packets(src), count_packets(out)
log(f"Source: {ps} packets, first frame {vs['first_pts']:.3f}s | Encode: {po} packets, first frame {vo['first_pts']:.3f}s", LOG)
log(f"(VC-1/BD sources can have 1 packet that decodes to no frame: encode = source-1 is OK if alignment passes)", LOG)
missing = ps - po
if not 0 <= missing <= 8:   # up to 8: leading packets of an open-GOP start decode to no frame (encode.py accepts the same)
    log(f"BAD frames: the encode has {po} and the source {ps}: " + (f"{missing} are missing" if missing > 0 else f"{-missing} too many")
        + ". Do NOT publish.", LOG)
if abs(vs["first_pts"] - vo["first_pts"]) > 0.002:
    log("WARNING: first frame pts differ -> check A/V sync", LOG)
if (vs["color_transfer"] == "smpte2084") != (vo["color_transfer"] == "smpte2084"):
    log(f"WARNING: colour transfer differs (source {vs['color_transfer']}, encode {vo['color_transfer']}): HDR lost/added", LOG)
print(run([MKVMERGE, "-i", out]).stdout)

fd = vs["fdur"]
# Length of the VIDEO (encoded frames), not the container duration: with audio longer than the video the 90 % point
# fell after the last frame = a false BAD window.
points = [vo["first_pts"] + po * fd * x for x in (0.1, 0.5, 0.9)] + [b - 5 for b in st.get("boundaries_s", [])]
bad = int(not 0 <= missing <= 8)
# Seek to the middle of a frame (as crops.py): MKV pts are rounded to 1 ms, so a seek point on a frame boundary can
# give the source and the encode different first frames = a false BAD window.
shown = frame_times(out)
at = lambda t: min(bisect.bisect_left(shown, t - fd / 2), po - 1)   # the frame shown at t
snap = lambda t: shown[at(t)] - fd / 2
for t in sorted(snap(p) for p in points):
    res = {}
    for off in (-1, 0, 1):
        res[off] = vmaf_pairs(out, src, crop=crop, ss=t, t=10, ref_ss=t + off * fd, log="align.json")["mean"]
    best = max(res, key=lambda o: (res[o], o == 0))   # exact tie (black/static window): 0, not the first key (-1)
    ok = best == 0 and res[0] > 85
    bad += not ok
    log(f"{'OK ' if ok else 'BAD'} t={t / 60:6.1f} min  offset-1 {res[-1]:5.1f} | 0 {res[0]:5.1f} | +1 {res[1]:5.1f}", LOG)
log("ALIGNMENT OK" if not bad else f"ALIGNMENT PROBLEMS: {bad} (windows or frame count). Do NOT publish; investigate junctions/sync.", LOG)

# --- Dolby Vision (encode.py injected the source RPU): config record P8, one RPU per frame, and the RPU aligned with
# the picture. L1 avg_pq is constant within a shot, so its frame-to-frame change spikes at cuts, like the measured
# luma: cross-correlated per 60 s window, the best lag must be 0 (windows without a cut in the RPU are skipped). ---
dv_bad = 0
if st.get("dolby_vision"):
    import re
    import numpy as np
    sd = probe(out, "-select_streams", "v:0", "-show_streams")["streams"][0].get("side_data_list", [])
    cfg = [d for d in sd if d.get("side_data_type") == "DOVI configuration record"]
    prof = cfg[0].get("dv_profile") if cfg else None
    rpu = os.path.join(jobdir, "dv_check.bin")
    dovi_extract(out, rpu)
    n_rpu, _ = dovi_summary(rpu)
    l1 = np.array(dovi_l1_avg(rpu, os.path.join(jobdir, "dv_check_l1.csv")), dtype=float)
    ok = prof == 8 and n_rpu == po
    dv_bad += not ok
    log(f"{'OK ' if ok else 'BAD'} Dolby Vision: config record profile {prof}, RPU {n_rpu} frames vs {po} encoded", LOG)
    # Windows of 10 s centred on RPU L1 changes (shot changes), up to 10 spread over the film: fixed windows often
    # have none (one film: 196 L1 changes in 140 min).
    chg = np.flatnonzero(np.diff(l1)) + 1
    chg = chg[(chg > 150) & (chg < len(l1) - 150)]
    picks = chg[np.linspace(0, len(chg) - 1, min(10, len(chg))).round().astype(int)] if len(chg) else []
    checked = 0
    for t in sorted(shown[int(k) - 120] for k in picks):
        r = run([FFMPEG, "-hide_banner", "-v", "error", "-copyts", "-seek_timestamp", "1", "-ss", fmt(t), "-t", "10",
                 "-i", out, "-map", "0:v:0", "-vf",
                 "scale=480:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-f", "null", "-"])
        fr = re.findall(r"pts_time:([\d.]+)\s+lavfi\.signalstats\.YAVG=([\d.]+)", r.stdout)
        idx = np.array([at(float(p)) for p, _ in fr])
        y = np.diff(np.array([float(v) for _, v in fr]))
        corr = {}
        for lag in range(-3, 4):
            j = idx + lag
            if j.min() < 0 or j.max() >= len(l1):
                continue
            b = np.diff(l1[j])
            if b.std() == 0 or y.std() == 0:
                continue
            corr[lag] = float(np.mean((y - y.mean()) / y.std() * (b - b.mean()) / b.std()))
        if 0 not in corr:
            log(f"n/a Dolby Vision t={t / 60:6.1f} min: no shot change in this window", LOG)
            continue
        checked += 1
        # Either sign: a shot that opens dark and flares up steps down where its average (the RPU) steps up.
        best = max(corr, key=lambda k: abs(corr[k]))
        ok = best == 0 and abs(corr[0]) > 0.2
        dv_bad += not ok
        log(f"{'OK ' if ok else 'BAD'} Dolby Vision t={t / 60:6.1f} min  RPU vs picture corr: "
            + " | ".join(f"{k:+d} {v:.2f}" for k, v in sorted(corr.items())), LOG)
    if checked < 3:
        dv_bad += 1
        log(f"BAD Dolby Vision: only {checked} windows could be checked (need 3)", LOG)
    log("DOLBY VISION OK" if not dv_bad else f"DOLBY VISION PROBLEMS: {dv_bad}. Do NOT publish.", LOG)
    bad += dv_bad

# Machine-readable result (series.py reads it); exit code 1 = alignment problems, with or without --full.
result = dict(packets_src=ps, packets_enc=po, first_pts_src=vs["first_pts"], first_pts_enc=vo["first_pts"],
              alignment_bad=bad, dolby_vision_bad=dv_bad if st.get("dolby_vision") else None)
write_json("verify_result.json", result)

if bad:
    sys.exit("Fix alignment first; full VMAF by frame order would be meaningless.")
if a.full:
    if note := vmaf_note(vo["width"], vo["color_transfer"] == "smpte2084"):
        log(note, LOG)
    log("Full VMAF running...", LOG)
    v = vmaf_pairs(out, src, crop=crop, log="vmaf_full_frames.json")
    seg = round(30 * 60 / fd)
    segs = [sum(v["per_frame"][i:i + seg]) / len(v["per_frame"][i:i + seg]) for i in range(0, len(v["per_frame"]), seg)]
    summary = dict(frames=v["frames"], hmean=v["hmean"], mean=v["mean"], p1=v["p1"], min=v["min"], per_30min=segs)
    write_json("vmaf_full.json", summary)
    log(f"VMAF full: hmean {v['hmean']:.2f} | mean {v['mean']:.2f} | worst 1% {v['p1']:.2f} | min {v['min']:.2f} | "
        f"30-min blocks {' '.join(f'{x:.1f}' for x in segs)}", LOG)
    log("A block much lower than the rest = misalignment there, not quality. Investigate before publishing.", LOG)
if a.ssimu2:
    log("SSIMULACRA2 running...", LOG)
    links = []   # FFVship writes an .ffindex next to its inputs: give it hardlinks here, nothing new in entrada\ or sortida\
    try:
        for f, name in ((out, "ssimu2_enc.mkv"), (src, "ssimu2_src.mkv")):
            if os.path.exists(name):
                os.remove(name)
            os.link(f, name); links.append(name)
        s = ssimu2(*links, crop=crop)
        result["ssimu2"] = {k: s[k] for k in ("mean", "p5", "min", "frames", "offset")}
        write_json("verify_result.json", result)
        log(f"SSIMULACRA2: mean {s['mean']:.2f} | worst 5% {s['p5']:.2f} | min {s['min']:.2f} (frame offset {s['offset']})", LOG)
    except (RuntimeError, OSError) as e:   # a second opinion: its failure must not fail the verify (series.py would stop)
        log(f"WARNING: SSIMULACRA2 not measured: {e}", LOG)
    finally:
        for name in links:
            os.remove(name)
