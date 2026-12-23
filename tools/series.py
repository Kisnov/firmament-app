"""Batch a whole series: per episode FLAC (audio_flac.py) / E-AC-3 (audio_eac3.py) / SRT fix (subs_fix.py) -> encode (encode.py) -> verify (verify.py). Resumable.
usage: python series.py SERIESDIR [--dry-run]      (run it detached: tools\\run_detached.cmd series SERIESDIR)

SERIESDIR/series.json (see jobs\\series.example.json) holds what is common to every episode; each episode gets
its own job folder SERIESDIR/episodes/<SxxEyy>/ with a normal job.json, so encode.py / verify.py work unchanged
and any episode can be re-run or inspected by hand.

Resume: every step leaves a result file (audio/audio_flac.json, encode_state.json, verify_result.json). Re-running
skips finished steps; encode.py itself resumes from the last finished chunk.
Downloads in progress: only sources whose size is stable and whose track layout matches the first episode are
taken. While fewer than "expected" episodes are finished, it rescans the source folder every few minutes.
Stops on the first failure (a systemic problem would otherwise repeat 25 times). Create SERIESDIR/STOP to stop
cleanly after the current episode."""
import argparse, fnmatch, json, os, re, subprocess, sys, time
from common import *

TOOLS = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(); ap.add_argument("seriesdir")
ap.add_argument("--dry-run", action="store_true", help="write the job.json files and print the plan, run nothing")
a = ap.parse_args()
sdir = os.path.abspath(a.seriesdir)
cfg = json.load(open(os.path.join(sdir, "series.json"), encoding="utf-8"))
LOG = os.path.join(sdir, "series.log")
STOP = os.path.join(sdir, "STOP")


def ep_id(path):
    m = re.search(r"S\d+E\d+", os.path.basename(path), re.I)
    return m.group(0).upper() if m else os.path.splitext(os.path.basename(path))[0]


def layout(path):
    """(type, codec, language) of every track: episodes must match the first one, or the job's track ids are wrong."""
    d = mkv_json(path)
    return [(t["type"], t["codec"], t["properties"].get("language")) for t in d["tracks"]]


def ready(path):
    """Size stable for 30 s and mkvmerge can read it (a file still being copied/downloaded fails one of the two)."""
    s1 = os.path.getsize(path); time.sleep(30)
    if os.path.getsize(path) != s1:
        return False
    try:
        layout(path); return True
    except RuntimeError:
        return False


def fill(x, jobdir):
    """{jobdir} placeholders in series.json strings/lists (e.g. the FLAC file in mkvmerge_extra)."""
    if isinstance(x, list):
        return [fill(i, jobdir) for i in x]
    return x.replace("{jobdir}", jobdir.replace("\\", "/")) if isinstance(x, str) else x


def out_name(src):
    name = os.path.splitext(os.path.basename(src))[0]
    for old, new in cfg.get("rename", []):
        name = name.replace(old, new)
    return os.path.join(cfg["output_dir"], name + ".mkv")


def step(tool, *args):
    """Run a tool in this console (its progress stays visible) and return its exit code."""
    return subprocess.run([sys.executable, "-u", os.path.join(TOOLS, tool), *args], cwd=TOOLS).returncode


def summary(rows):
    lines = [f"{'ep':<8}{'frames':>8}{'size GB':>9}{'Mb/s':>7}{'VMAF hm':>9}{'p1':>7}{'min':>7}{'FLAC MB':>9}"]
    for r in rows:
        lines.append(f"{r['ep']:<8}{r.get('frames', 0):>8}{r.get('size_gb', 0):>9.2f}{r.get('mbps', 0):>7.1f}"
                     f"{r.get('hmean', 0):>9.2f}{r.get('p1', 0):>7.2f}{r.get('min', 0):>7.2f}{r.get('flac_mb', 0):>9.0f}"
                     + ("  < target" if r.get("hmean", 99) < cfg.get("vmaf_target", 95) else ""))
    write_json(os.path.join(sdir, "series_summary.json"), rows)
    open(os.path.join(sdir, "series_summary.txt"), "w", encoding="utf-8").write("\n".join(lines) + "\n")


def ep_cfg(ep):
    """series.json "overrides": {"S01E05": {...}} replaces series keys (e.g. srt_fix_tids) and job keys (under "job")
    for episodes whose tracks differ (a 2014 series: E05/E06 have no forced subs, so the track ids shift)."""
    ov = cfg.get("overrides", {}).get(ep, {})
    return {**cfg, **ov, "job": {**cfg["job"], **ov.get("job", {})}}, json.dumps(ov, sort_keys=True)


def episode(src, ref_layouts):
    ep = ep_id(src)
    c, group = ep_cfg(ep)
    jobdir = os.path.join(sdir, "episodes", ep); os.makedirs(jobdir, exist_ok=True)
    out = out_name(src)
    job = dict(source=src.replace("\\", "/"), output=out.replace("\\", "/"),
               **{k: fill(v, jobdir) for k, v in c["job"].items()})
    write_json(os.path.join(jobdir, "job.json"), job, ensure_ascii=False)
    if a.dry_run:
        log(f"{ep}: would encode -> {os.path.basename(out)}", LOG); return None
    # Reference layout = first episode taken with the same overrides (no overrides = the normal episodes)
    if layout(src) != ref_layouts.setdefault(group, layout(src)):
        log(f"{ep}: STOP, track layout differs from the first episode -> check its tracks by hand "
            f"(different tracks: add an \"overrides\" entry for {ep} in series.json)", LOG); return False
    open(os.path.join(jobdir, "started"), "w").close()
    t0 = time.time()

    # 1. Lossless audio -> FLAC, bit-exact or nothing
    af = os.path.join(jobdir, "audio", "audio_flac.json")
    if c.get("flac_tids") and not (os.path.exists(af) and all(r["ok"] for r in json.load(open(af, encoding="utf-8")).values())):
        log(f"{ep}: FLAC of tracks {c['flac_tids']}", LOG)
        if step("audio_flac.py", src, os.path.join(jobdir, "audio"), *map(str, c["flac_tids"])):
            log(f"{ep}: STOP, FLAC not bit-exact (see {jobdir}\\audio\\audio_flac.log)", LOG); return False

    # 1b. Lossless secondary tracks -> E-AC-3 (loss accepted by the user), checked in sync with the source
    ae = os.path.join(jobdir, "audio", "audio_eac3.json")
    if c.get("eac3_tids") and not (os.path.exists(ae) and all(r["ok"] for r in json.load(open(ae, encoding="utf-8")).values())):
        log(f"{ep}: E-AC-3 {c.get('eac3_bitrate', '640k')} of tracks {c['eac3_tids']}", LOG)
        if step("audio_eac3.py", src, os.path.join(jobdir, "audio"), "--bitrate", c.get("eac3_bitrate", "640k"),
                *map(str, c["eac3_tids"])):
            log(f"{ep}: STOP, E-AC-3 check failed (see {jobdir}\\audio\\audio_eac3.log)", LOG); return False

    # 1c. SRT tracks -> extracted + OCR l/I fixes (the job muxes subs\sub_<TID>.srt instead of the source SRT)
    sf = os.path.join(jobdir, "subs", "subs_fix.json")
    if c.get("srt_fix_tids") and not (os.path.exists(sf) and all(r["ok"] for r in json.load(open(sf, encoding="utf-8")).values())):
        log(f"{ep}: SRT OCR fix of tracks {c['srt_fix_tids']}", LOG)
        if step("subs_fix.py", src, os.path.join(jobdir, "subs"), *map(str, c["srt_fix_tids"])):
            log(f"{ep}: STOP, SRT fix failed (see {jobdir}\\subs\\subs_fix.log)", LOG); return False

    # 2. Encode (chunked, resumable) + mux. encode_state.json is written only after the final mux.
    if not (os.path.exists(os.path.join(jobdir, "encode_state.json")) and os.path.exists(out)):
        log(f"{ep}: encode", LOG)
        if step("encode.py", jobdir):
            log(f"{ep}: STOP, encode failed (see {jobdir}\\encode.log)", LOG); return False

    # 3. Verify: alignment always, full VMAF if asked
    vr = os.path.join(jobdir, "verify_result.json")
    full = cfg.get("full_vmaf", True)
    # A result with alignment problems (verify.py writes it, then exits 1) is not a pass: verify again.
    done = (os.path.exists(vr) and not json.load(open(vr, encoding="utf-8"))["alignment_bad"]
            and (not full or os.path.exists(os.path.join(jobdir, "vmaf_full.json"))))
    if not done:
        log(f"{ep}: verify{' --full' if full else ''}", LOG)
        if step("verify.py", jobdir, *(["--full"] if full else []), *(["--ssimu2"] if cfg.get("ssimu2") else [])):
            log(f"{ep}: STOP, verify failed: alignment problems (see {jobdir}\\verify.log)", LOG); return False

    res = json.load(open(vr, encoding="utf-8"))
    row = dict(ep=ep, output=out, frames=res["packets_enc"], packets_src=res["packets_src"],
               size_gb=os.path.getsize(out) / 1e9, hours=(time.time() - t0) / 3600)
    row["mbps"] = os.path.getsize(out) * 8 / 1e6 / video_info(out)["duration"]
    if os.path.exists(af):
        row["flac_mb"] = sum(r["bytes_flac"] for r in json.load(open(af, encoding="utf-8")).values()) / 1e6
    vf = os.path.join(jobdir, "vmaf_full.json")
    if os.path.exists(vf):
        v = json.load(open(vf, encoding="utf-8")); row.update(hmean=v["hmean"], p1=v["p1"], min=v["min"])
    if res.get("ssimu2"):
        row.update(ssimu2=res["ssimu2"]["mean"], ssimu2_p5=res["ssimu2"]["p5"])
    if res["packets_src"] - res["packets_enc"] not in (0, 1, 2):
        log(f"{ep}: WARNING frames source {res['packets_src']} vs encode {res['packets_enc']} (alignment passed)", LOG)
    log(f"{ep}: DONE  {row['size_gb']:.2f} GB  {row['mbps']:.1f} Mb/s  VMAF hmean {row.get('hmean', 0):.2f}  "
        f"worst 1% {row.get('p1', 0):.2f}", LOG)
    return row


if not cfg["job"].get("crf") and not a.dry_run:
    sys.exit("series.json: job.crf is not set (calibrate first)")
if not a.dry_run:
    # One instance per series: two runs (2026-10-16: a relaunch while one was running) encoded the same
    # chunk into the same .tmp file at once. The OS drops the lock when the process dies, so it never goes stale.
    _lock = open(os.path.join(sdir, "series.lock"), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(_lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("Another series.py is already running on this folder: nothing to do here", LOG); sys.exit(0)
log(f"Series {sdir}: {encoder_of(cfg['job'])} profile {cfg['job'].get('profile')} CRF {cfg['job'].get('crf')}, "
    f"expecting {cfg.get('expected', '?')} episodes in {cfg['source_dir']}", LOG)
if not a.dry_run:
    os.makedirs(cfg["output_dir"], exist_ok=True)
rows, refs = {}, {}
while True:
    named = re.compile(fnmatch.translate(cfg.get("pattern", "*.mkv")), re.I).match   # capitals do not count, as on Windows
    srcs = sorted(os.path.join(cfg["source_dir"], n) for n in os.listdir(cfg["source_dir"]) if named(n) and not n.startswith("."))
    for src in [s for s in srcs if ep_id(s) not in rows]:
        if os.path.exists(STOP):
            log("STOP file found: stopping cleanly (delete it and run again to resume)", LOG); sys.exit(0)
        started = os.path.exists(os.path.join(sdir, "episodes", ep_id(src), "started"))  # resume: no need to wait
        if not a.dry_run and not started and not ready(src):
            log(f"{ep_id(src)}: still downloading, later", LOG); continue
        r = episode(src, refs)
        if r is False:
            sys.exit(1)
        if r:
            rows[r["ep"]] = r; summary([rows[k] for k in sorted(rows)])
    if a.dry_run or len(rows) >= cfg.get("expected", 0):
        break
    log(f"{len(rows)}/{cfg.get('expected')} episodes done, waiting for more sources (rescan in 5 min)", LOG)
    time.sleep(300)
log(f"SERIES DONE: {len(rows)} episodes. Summary: {os.path.join(sdir, 'series_summary.txt')}", LOG)
