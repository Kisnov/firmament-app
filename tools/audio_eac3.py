"""Lossless audio (DTS-HD MA, TrueHD, LPCM, FLAC) -> E-AC-3, for secondary tracks where some loss is accepted to gain
compatibility (Dolby plays everywhere) and size. NEVER use it on a lossy source (lossy -> lossy = never).
usage: python audio_eac3.py SOURCE OUTDIR [--bitrate 640k] TID [TID ...]   (TID = mkvmerge id = ffmpeg stream index)
Writes OUTDIR/audio_<TID>.eac3.mka + audio_eac3.json. Each track is checked before it is accepted:
  * same channel count, same first pts (-copyts keeps the source timeline, so mkvmerge keeps the A/V offset)
  * duration within one E-AC-3 frame (1536 samples)
  * cross-correlation lag 0 samples vs the source at 3 points (catches encoder priming/delay) with high correlation"""
import argparse, json, os, subprocess, sys
import numpy as np
from common import *

ap = argparse.ArgumentParser()
ap.add_argument("source"); ap.add_argument("outdir"); ap.add_argument("tids", nargs="+", type=int)
ap.add_argument("--bitrate", default="640k")
a = ap.parse_args()
src, outdir = a.source, os.path.abspath(a.outdir)
os.makedirs(outdir, exist_ok=True)
LOG = os.path.join(outdir, "audio_eac3.log")
SR, WIN, MAXLAG = 48000, 10.0, 4800          # 10 s windows, search +-100 ms


def astream(path, idx):
    return probe(path, "-select_streams", str(idx), "-show_streams", "-show_format")


def origin(path, idx, padding):
    """Where the first decoded sample is. ffmpeg 6 also decodes the 256 samples that the encoder puts before the sound."""
    t = float(probe(path, "-select_streams", str(idx), "-read_intervals", "%+#1", "-show_entries", "frame=pts_time")["frames"][0]["pts_time"])
    return -padding / SR if padding and abs(t + padding / SR) < 0.001 else t


def first_pts(path, idx):
    d = probe(path, "-select_streams", str(idx), "-read_intervals", "%+#1", "-show_entries", "packet=pts_time")
    return float(d["packets"][0]["pts_time"])


PCM = ["-ac", "1", "-ar", str(SR), "-f", "f32le"]   # whole track, mono downmix, float32 (~0.5 GB per 45 min)


def pcm(path, idx):
    """Decoded from the start on purpose: -ss seeks gave erratic 16-48 sample lags on DTS-HD MA / E-AC-3
    (a 2014 series), the full decode is sample-exact and also applies the E-AC-3 CodecDelay (priming) exactly as a
    player does."""
    r = subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-i", path, "-map", f"0:{idx}", *PCM, "-"],
                       capture_output=True, check=True)
    return np.frombuffer(r.stdout, dtype=np.float32)


def lag(x, y):
    """Lag (samples) of y relative to x by FFT cross-correlation, and the normalized correlation at that lag."""
    n = min(len(x), len(y)); x, y = x[:n] - x[:n].mean(), y[:n] - y[:n].mean()
    size = 1 << (2 * n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(y, size) * np.conj(np.fft.rfft(x, size)), size)
    c = np.concatenate([c[-MAXLAG:], c[:MAXLAG + 1]])
    k = int(np.argmax(c)); best = k - MAXLAG
    return best, c[k] / (np.sqrt((x * x).sum() * (y * y).sum()) or 1)


# ONE pass over the source for all tracks: each track is decoded once and feeds both its E-AC-3 encode (when the
# output is not there yet) and the mono PCM for the sync check (temporary .f32 file). Before: 2 full reads per track.
sts = {tid: astream(src, tid)["streams"][0] for tid in a.tids}
outs = {tid: os.path.join(outdir, f"audio_{tid}.eac3.mka") for tid in a.tids}
raws = {tid: os.path.join(outdir, f"pcm_src_{tid}.f32") for tid in a.tids}
cmd, new = [FFMPEG, "-hide_banner", "-v", "error", "-copyts", "-y", "-i", src], []
for tid in a.tids:
    st = sts[tid]
    log(f"Track {tid}: {st['codec_name']} {st.get('profile', '')} {st['channels']}ch -> E-AC-3 {a.bitrate}", LOG)
    wanted = float(a.bitrate.lower().rstrip("k")) * (1000 if a.bitrate.lower().endswith("k") else 1)
    if not os.path.exists(outs[tid]) or int(astream(outs[tid], 0)["streams"][0].get("bit_rate") or 0) != wanted:
        cmd += ["-map", f"0:{tid}", "-map_metadata", "-1", "-map_chapters", "-1", "-c:a", "eac3", "-b:a", a.bitrate,
                outs[tid] + ".tmp.mka"]
        new.append(tid)
    cmd += ["-map", f"0:{tid}", *PCM, raws[tid]]
run(cmd)
for tid in new:
    os.replace(outs[tid] + ".tmp.mka", outs[tid])

res = {}
for tid in a.tids:
    st, out = sts[tid], outs[tid]
    o = astream(out, 0); so = o["streams"][0]
    p_src, p_out = first_pts(src, tid), first_pts(out, 0)
    # Track duration: the source container duration can belong to the video, so use the stream's own tag/packets
    h, m, s = (st.get("tags") or {}).get("DURATION", "0:0:0").split(":")
    dur_src = int(h) * 3600 + int(m) * 60 + float(s)
    dur_out = float(o["format"]["duration"])
    xs, xo = np.fromfile(raws[tid], dtype=np.float32), pcm(out, 0)
    os.remove(raws[tid])
    pad = int(so.get("initial_padding") or 0)
    early = round((origin(src, tid, 0) - origin(out, 0, pad)) * SR)   # samples that xo has before xs begins
    xo = xo[early:] if 0 < early <= pad else xo
    lags = []
    for p in (0.1, 0.5, 0.9):
        i = int(len(xs) * p); w = slice(i, i + int(WIN * SR))
        lg, corr = lag(xs[w].astype(np.float64), xo[w].astype(np.float64))
        lags.append(dict(t=round(i / SR, 1), lag=lg, corr=round(float(corr), 4)))
    # The E-AC-3 encoder primes 256 samples: its first packet sits at -5.333 ms (CodecDelay, which mkvmerge keeps).
    # Decoders drop those samples, so the first pts may be early by that much; the lag test proves the real sync.
    delay = pad / SR
    ok = (so["channels"] == st["channels"] and abs(p_src - p_out) < 0.001 + max(delay, 256 / SR)
          and abs(dur_src - dur_out) < 1536 / SR and all(x["lag"] == 0 and x["corr"] > 0.95 for x in lags))
    size_src = int((st.get("tags") or {}).get("NUMBER_OF_BYTES", 0)) or None
    size_out = os.path.getsize(out)
    res[tid] = dict(ok=ok, bitrate=a.bitrate, channels=so["channels"], layout=so.get("channel_layout"),
                    first_pts_src=p_src, first_pts_eac3=p_out, dur_src=dur_src, dur_eac3=dur_out, lags=lags,
                    bytes_src=size_src, bytes_eac3=size_out)
    log(f"  {'OK ' if ok else 'BAD'} {so['channels']}ch {so.get('channel_layout')} | first pts {p_src:.3f} / {p_out:.3f} s"
        f" | duration {dur_src:.3f} / {dur_out:.3f} s | lag/corr "
        + ", ".join(f"{x['lag']}/{x['corr']}" for x in lags) + " | "
        + (f"{size_src / 1e9:.2f} GB -> {size_out / 1e9:.2f} GB ({size_out / size_src:.0%})" if size_src
           else f"{size_out / 1e9:.2f} GB"), LOG)

json.dump(res, open(os.path.join(outdir, "audio_eac3.json"), "w", encoding="utf-8"), indent=1)
bad = [t for t, r in res.items() if not r["ok"]]
log("ALL TRACKS OK (in sync)" if not bad else f"PROBLEMS on tracks {bad}: do NOT mux these", LOG)
sys.exit(1 if bad else 0)
