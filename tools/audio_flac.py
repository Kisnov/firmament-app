"""Lossless audio conversion: DTS-HD MA (or any lossless track) -> FLAC or LPCM, verified bit-exact. Source is only read.
usage: python audio_flac.py SOURCE OUTDIR TID [TID ...] [--pcm]   (TID = mkvmerge track id = ffmpeg stream index)
Writes OUTDIR/audio_<TID>.flac.mka + audio_flac.json (--pcm: audio_<TID>.pcm.mka + audio_pcm.json, LPCM for the most
compatible lossless option). Each track is checked before it is accepted:
  * MD5 of the decoded PCM (whole track) identical between source and output -> bit-exact
  * same first pts (-copyts keeps the source timeline, so mkvmerge keeps the A/V offset)
Bit depth follows the decoder (24-bit DTS-HD MA -> 24-bit FLAC/LPCM, 16-bit -> 16-bit)."""
import json, os, sys
from common import *

args = [x for x in sys.argv[1:] if x != "--pcm"]
kind = "pcm" if "--pcm" in sys.argv else "flac"
src, outdir, tids = args[0], os.path.abspath(args[1]), [int(x) for x in args[2:]]
os.makedirs(outdir, exist_ok=True)
LOG = os.path.join(outdir, f"audio_{kind}.log")


def astream(path, idx):
    d = probe(path, "-select_streams", str(idx), "-show_streams")
    return d["streams"][0]


def first_pts(path, idx):
    d = probe(path, "-select_streams", str(idx), "-read_intervals", "%+#1", "-show_entries", "packet=pts_time")
    return float(d["packets"][0]["pts_time"])


def bits(st):
    """Bit depth as a string. Lossless codecs report bits_per_raw_sample; LPCM (pcm_s16le/s24le) only bits_per_sample."""
    return str(st.get("bits_per_raw_sample") or st.get("bits_per_sample") or "?")


def pcm_md5(path, idx):
    """MD5 of the whole decoded PCM (s32le keeps 24-bit samples intact; equal MD5 = equal samples AND count)."""
    return run([FFMPEG, "-hide_banner", "-v", "error", "-i", path, "-map", f"0:{idx}", "-c:a", "pcm_s32le",
                "-f", "md5", "-"]).stdout.strip()


# ONE pass over the source for all tracks: each track is decoded once and feeds both its conversion (when the output
# is not there yet) and the MD5 of its PCM. Before: 2 full reads of the remux per track.
sts = {tid: astream(src, tid) for tid in tids}
outs = {tid: os.path.join(outdir, f"audio_{tid}.{kind}.mka") for tid in tids}
md5f = {tid: os.path.join(outdir, f"md5_src_{tid}.txt") for tid in tids}
cmd, new = [FFMPEG, "-hide_banner", "-v", "error", "-copyts", "-y", "-i", src], []
for tid in tids:
    st = sts[tid]
    log(f"Track {tid}: {st['codec_name']} {st.get('profile', '')} {st['channels']}ch "
        f"{bits(st)}-bit -> {kind.upper()}", LOG)
    if kind == "pcm" and bits(st) not in ("16", "24"):
        log(f"  BAD: no LPCM codec for {bits(st)}-bit", LOG); sys.exit(1)
    codec = ["-c:a", f"pcm_s{bits(st)}le"] if kind == "pcm" else ["-c:a", "flac", "-compression_level", "8"]
    if not os.path.exists(outs[tid]):
        cmd += ["-map", f"0:{tid}", "-map_metadata", "-1", "-map_chapters", "-1", *codec, outs[tid] + ".tmp.mka"]
        new.append(tid)
    cmd += ["-map", f"0:{tid}", "-c:a", "pcm_s32le", "-f", "md5", md5f[tid]]
run(cmd)
for tid in new:
    os.replace(outs[tid] + ".tmp.mka", outs[tid])

res = {}
for tid in tids:
    st, out = sts[tid], outs[tid]
    fo = astream(out, 0)
    m_src, m_out = open(md5f[tid]).read().strip(), pcm_md5(out, 0)
    os.remove(md5f[tid])
    p_src, p_out = first_pts(src, tid), first_pts(out, 0)
    size_src = int(st.get("tags", {}).get("NUMBER_OF_BYTES", 0)) or None
    size_out = os.path.getsize(out)
    ok = m_src == m_out and abs(p_src - p_out) < 0.001 and bits(fo) == bits(st)
    res[tid] = {"ok": ok, "md5_src": m_src, f"md5_{kind}": m_out, "first_pts_src": p_src, f"first_pts_{kind}": p_out,
                "bits": bits(fo), "bytes_src": size_src, f"bytes_{kind}": size_out}
    log(f"  {'OK ' if ok else 'BAD'} {m_src} vs {m_out} | first pts {p_src:.3f} / {p_out:.3f} s | "
        f"{bits(fo)}-bit | "
        + (f"{size_src / 1e9:.2f} GB -> {size_out / 1e9:.2f} GB ({size_out / size_src:.0%})" if size_src
           else f"{size_out / 1e9:.2f} GB"), LOG)

json.dump(res, open(os.path.join(outdir, f"audio_{kind}.json"), "w", encoding="utf-8"), indent=1)
bad = [t for t, r in res.items() if not r["ok"]]
log("ALL TRACKS BIT-EXACT" if not bad else f"PROBLEMS on tracks {bad}: do NOT mux these", LOG)
sys.exit(1 if bad else 0)
