"""Sync an audio track taken from ANOTHER release (e.g. a Catalan dub from a 1080p BD / WEB-DL) to the reference audio
of the target source, by cross-correlation on the music/effects both mixes share. Sources are only read.
usage:
  python audio_sync.py measure A TID_A REF TID_R JOBDIR [--step 30] [--win 20] [--thr 0.3] [--speed auto|1|25/23.976|..]
  python audio_sync.py apply   JOBDIR TID_A [--reencode]
  python audio_sync.py verify  FILE TID REF TID_R JOBDIR [--step 60] [--tol 1] [--search 10] [--cuts=T:DELTA,...]
TID = mkvmerge id = ffmpeg stream index (0 for a lone .flac/.ac3/.mka). Times below are on each file's own timeline.

measure: speed ratio first (1, 25 vs 23.976 PAL, 24 vs 23.976...: the one with the best correlation), then the offset of
  a WIN s window every STEP s (coarse search over the WHOLE reference at 1 kHz, refined at 8 kHz to ~0.1 ms) ->
  segments of constant offset (a jump = different cut: logo, extra/missing scene), each cut located with 3 s windows,
  linear drift per segment (a real drift re-measures with the corrected ratio). Only windows with corr >= --thr count:
  dialogue-only windows in different languages correlate poorly. An isolated window that disagrees is ignored (logged).
  Writes JOBDIR/audio_sync_<TID>.json (plan) + audio_sync.log, prints the mkvmerge args or the apply command.
apply: writes JOBDIR/audio_sync_<TID>.mka on the REF timeline (mux it as is, no --sync):
  * one segment, speed 1 -> mkvmerge --sync only (lossless, any codec)
  * cuts, lossless track (FLAC/PCM/TrueHD/DTS-HD MA/ALAC) -> PCM pieces + digital silence -> FLAC (PCM stays PCM);
    every piece is checked BIT-EXACT (md5) against the source. TrueHD/DTS-HD MA -> FLAC is a format change: ask first.
  * cuts, AC-3 / E-AC-3 (<= 5.1) -> source frames copied byte for byte + silence frames encoded with the same
    parameters; cut points move to frame boundaries: residual <= half a frame (16 ms at 1536 samples), reported.
  * speed change: lossless -> soxr resample -> FLAC. Lossy (or cuts in DTS core/AAC/...) = lossy -> lossy re-encode:
    refused unless --reencode, which needs the user's decision (same codec and bitrate; DTS -> E-AC-3, see ENCODER).
verify: offset of every high-correlation window over the whole film (k = 1), searched within +-SEARCH s (a whole-film
  search finds repeats of the same music cue). OK if all are within --tol ms. Where nothing matches it looks over the whole
  film too: two windows in a row at the same far offset are a stretch out of sync, not a repeat. --cuts (T = where the
  cut is in FILE, DELTA = offset after it minus before, both s) also samples every piece and looks closely around each cut.
  Run it on the finished .mka (or the final mux) vs the REF track."""
import argparse, copy, hashlib, json, math, os, sys
from fractions import Fraction
os.environ["OPENBLAS_NUM_THREADS"] = "1"   # its threads wait for one another in a loop: beside an encode, seconds became minutes
import numpy as np
from common import *

SR, CR = 8000, 1000              # fine / coarse analysis rates (front L+R mixed to mono, see pcm)
DEC = SR // CR
NTSC = 24000 / 1001
SPEEDS = {"1": 1.0, "25/23.976": 25 / NTSC, "23.976/25": NTSC / 25, "24/23.976": 24 / NTSC, "23.976/24": NTSC / 24,
          "25/24": 25 / 24, "24/25": 24 / 25}  # k = REF duration / A duration = A fps / REF fps (PAL dub on film: 25/23.976)
JUMP = 0.005                     # offsets closer than this are the same (true segments spread < 0.1 ms; slow drift chains)
FRAMED = ("ac3", "eac3")
LOSSLESS = ("flac", "truehd", "mlp", "alac", "wavpack", "tta")
# ffmpeg's own Opus, Vorbis and DTS encoders are experimental and it has no MP3 one. DTS has no good one at all: E-AC-3.
ENCODER = dict(opus="libopus", vorbis="libvorbis", mp3="libmp3lame", dts="eac3")
MOVED = (".ts", ".m2ts", ".mp4", ".m4v", ".m4a")   # mkvmerge makes these begin at 0: not the clock ffmpeg shows
# The clock of the file: holes in its timestamps become silence. Without it samples are counted as if they were joined.
CLOCK = "aresample=async=1:min_hard_comp=0.01"


def track(path, tid):
    s = probe(path, "-select_streams", str(tid), "-show_streams")["streams"][0]
    if s["codec_type"] != "audio":
        raise SystemExit(f"{path} stream {tid} is {s['codec_type']}, not audio")
    tags = s.get("tags") or {}
    f = probe(path, "-select_streams", str(tid), "-read_intervals", "%+#8", "-show_entries", "frame=pts_time:packet=pts_time")
    pf = f.get("packets_and_frames", [])          # ffprobe json puts both kinds in one list when both are asked for
    fr = [float(x["pts_time"]) for x in pf if x.get("type") == "frame" and x.get("pts_time") not in (None, "N/A")]
    pk = [float(x["pts_time"]) for x in pf if x.get("type") == "packet" and x.get("pts_time") not in (None, "N/A")]
    if not fr:
        raise SystemExit(f"{path} stream {tid}: no decoded frame in the first packets")
    if "DURATION" in tags:
        h, m, sec = tags["DURATION"].split(":"); dur = int(h) * 3600 + int(m) * 60 + float(sec)
    else:
        dur = float(s.get("duration") or probe(path, "-show_format")["format"]["duration"])
    codec, prof, rate = s["codec_name"], s.get("profile") or "", int(s["sample_rate"])
    pad, first = int(s.get("initial_padding") or 0), min(fr)
    # Encoder priming (MKV CodecDelay, E-AC-3 made by ffmpeg: 256 samples): the first packet is at -5.333 ms (stored
    # rounded, -5 ms). ffmpeg 8 drops it, first decoded sample at 0; ffmpeg 6 decodes it, first sample at -5.333 ms.
    primed = pad and pk and abs(first - min(pk)) < 0.0005
    if primed and abs(first + pad / rate) < 0.001:
        first = -pad / rate
    return dict(path=os.path.abspath(path), tid=tid, codec=codec, profile=prof, channels=s["channels"],
                layout=s.get("channel_layout"), rate=rate, bits=int(s.get("bits_per_raw_sample") or 0),
                bit_rate=int(s.get("bit_rate") or tags.get("BPS") or 0), duration=dur, lang=tags.get("language", "und"),
                # origin = decoded sample 0. first_pkt = exact start of frame 0, for frame-exact cuts.
                origin=first, first_pkt=first if primed else first - pad / rate if pad else (min(pk) if pk else first),
                lossless=codec in LOSSLESS or codec.startswith("pcm_") or (codec == "dts" and "MA" in prof))


def desc(t):
    return (f"{os.path.basename(t['path'])} #{t['tid']} {t['codec']} {t['profile']} {t['channels']}ch {t['lang']}"
            f" | starts {t['origin'] * 1000:.1f} ms | {t['duration'] / 60:.2f} min")


def pcm(tracks, jobdir, clock):
    """Mono 8 kHz float32 of each track, decoded from the start (sample-exact; -ss seeks are not), cached in
    JOBDIR/audio_sync_cache (one ffmpeg pass per file: a UHD remux is read once for all its tracks).
    Front L+R only (channels 0+1 in every standard layout), not a full downmix: in 5.1/7.1 the dialogue is mostly in
    the centre, so L+R is mostly music/effects = what two languages share (idea from a 2022 tracker guide that syncs
    on the L channel in Audacity). Film excerpt, Catalan 5.1 vs Spanish 7.1: 16/20 usable windows vs 10/20 with the
    downmix, same offsets. Only when both tracks are multichannel (see the end of this function).
    The full downmix is decoded too (same pass) for locating cuts: there the dialogue helps (a dub follows the
    lip-sync); with L+R only, the 6.4 s synthetic cut moved from 149.9 to 146.9 s (truth 150.0) and 1-frame cuts
    lost their waveform evidence. Returns [(L+R, downmix)] per track.
    clock: for each track, whether holes in its timestamps count (CLOCK). Not for a track to be cut: apply counts samples."""
    cache = os.path.join(jobdir, "audio_sync_cache"); os.makedirs(cache, exist_ok=True)
    files, todo = [], {}
    for t, held in zip(tracks, clock):
        st = os.stat(t["path"])
        key = hashlib.sha1(f"{t['path']}|{st.st_size}|{st.st_mtime_ns}|{t['tid']}|{held}".encode()).hexdigest()[:12]
        pair = tuple(os.path.join(cache, f"{key}_{t['tid']}_{m}.f32") for m in ("lr", "mix")); files.append(pair)
        if not all(map(os.path.exists, pair)) and pair not in [x[2] for x in todo.get(t["path"], [])]:
            todo.setdefault(t["path"], []).append((t, held, pair))
    for path, items in todo.items():
        log(f"decoding {os.path.basename(path)} tracks {[t['tid'] for t, *_ in items]} ({SR} Hz)", LOG)
        args = [FFMPEG, "-hide_banner", "-v", "error", "-y", "-i", path]
        for t, held, (lr, mix) in items:
            hold = [CLOCK] if held else []
            pan = ["pan=mono|c0=0.5*c0+0.5*c1"] if t["channels"] >= 2 else []
            for fn, how in ((lr, hold + pan), (mix, hold)):
                args += ["-map", f"0:{t['tid']}", *(["-af", ",".join(how)] if how else []), "-ac", "1", "-ar", str(SR), "-f", "f32le", fn + ".tmp"]
        run(args)
        for *_, pair in items:
            for fn in pair:
                os.replace(fn + ".tmp", fn)
    # L+R only when BOTH have a centre (>= 6 ch). A 2.0 dub is a fold-down: its L/R carry the centre and surrounds,
    # which are not in a 5.1 reference's L/R -> false peaks (synthetic AC-3 2.0 from the Japanese 7.1: L+R gave
    # +25..32 ms where the full downmix gave 0.0 at corr 1.00). Then both use the full downmix.
    lr = all(t["channels"] >= 6 for t in tracks)
    log(f"matching on {'front L+R (both multichannel)' if lr else 'the full downmix (a track has < 6 channels)'}", LOG)
    out = []
    for pair in files:
        x_lr, x_mix = (np.fromfile(fn, dtype=np.float32) for fn in pair)
        out.append((x_lr if lr else x_mix, x_mix))
    return out


class Sig:
    def __init__(self, xs, origin):
        (x, self.mix), self.origin = xs, origin               # x = front L+R (matching), mix = downmix (cuts)
        self.f, self.dur = x, len(x) / SR
        n = len(x) // DEC * DEC
        self.c = x[:n].reshape(-1, DEC).mean(1, dtype=np.float64)     # 1 kHz (boxcar low-pass, same on both sides)
        self.rms = float(np.sqrt(np.mean(self.c ** 2))) or 1.0

    def flipped(self):
        """The same track with its polarity inverted: it sounds alike and never correlates."""
        new = copy.copy(self); new.f, new.mix, new.c = -self.f, -self.mix, -self.c
        return new

    def seg(self, t, d, k=1.0, rate=SR, mix=False):
        """(content from own time t lasting d s resampled to the REF timescale, its exact start time) or None."""
        x = self.mix if mix else self.f if rate == SR else self.c
        n = int(d * k * rate)
        if k == 1.0:
            i = int(round((t - self.origin) * rate))
            if i < 0 or i + n > len(x):
                return None
            return x[i:i + n].astype(np.float64), self.origin + i / rate
        pos = (t - self.origin) * rate + np.arange(n) / k
        if pos[0] < 0 or pos[-1] >= len(x) - 1:
            return None
        i0 = int(pos[0])
        return np.interp(pos - i0, np.arange(int(pos[-1]) + 2 - i0), x[i0:int(pos[-1]) + 2]), t


class Ref(Sig):
    def prep(self, maxwin):
        self.nfft = 1 << int(len(self.c) + maxwin * CR).bit_length()
        self.F = np.fft.rfft(self.c, self.nfft)
        self.e = np.concatenate([[0.0], np.cumsum(self.c * self.c)])

    def search(self, w, near=None, span=None):
        """Best start (REF time) of coarse window w anywhere in the REF (or within +-span s of REF time near)
        + normalised correlation."""
        L = len(w); w = w - w.mean(); ww = float(w @ w); j0 = 0
        if span is None:
            c = np.fft.irfft(self.F * np.conj(np.fft.rfft(w, self.nfft)), self.nfft)[:len(self.c) - L + 1]
            e = self.e[L:] - self.e[:-L]
        else:
            j0, j1 = max(int((near - span - self.origin) * CR), 0), int((near + span - self.origin) * CR) + 1
            r = self.c[j0:max(j1, 0) + L]
            if len(r) < L:
                return near, 0.0
            n = 1 << len(r).bit_length()
            c = np.fft.irfft(np.fft.rfft(r, n) * np.conj(np.fft.rfft(w, n)), n)[:len(r) - L + 1]
            e = self.e[j0 + L:j0 + len(r) + 1] - self.e[j0:j0 + len(c)]
        nc = c / np.sqrt(np.maximum(e, 1e-3 * self.e[-1] / len(self.c) * L) * ww)        # floor: near-silent REF stretches
        j = int(np.argmax(nc)); best = float(nc[j])
        # Tonal/periodic content (a held note: a film, 28:38, corr 0.98 at +208 ms and -0.72 at the true lag) has many
        # equal peaks: a window whose second peak (> 50 ms away) reaches 90% of the best tells nothing -> corr 0.
        nc[max(j - 50, 0):j + 51] = -1
        return self.origin + (j0 + j) / CR, best if nc.max() < 0.9 * best else 0.0


def refine(A, R, ta, k, off, win, span=0.01):
    """(offset s, corr, peak at the search edge) at 8 kHz within +-span of off: t_REF = k * t_A + offset."""
    s = A.seg(ta, win, k)
    if s is None:
        return None
    w, ta = s; w = w - w.mean(); L, m = len(w), int(span * SR)
    i = int(round((k * ta + off - R.origin) * SR))
    if i - m < 0 or i + m + L > len(R.f) or not w.any():
        return None
    r = R.f[i - m:i + m + L].astype(np.float64)
    c = np.correlate(r, w, "valid")
    e = np.concatenate([[0.0], np.cumsum(r * r)]); e = e[L:] - e[:-L]
    nc = c / np.sqrt(np.maximum(e, 1e-12) * (w @ w))
    j = int(np.argmax(nc)); frac = 0.0
    if 0 < j < 2 * m:                                                 # parabolic peak -> sub-sample lag
        y0, y1, y2 = nc[j - 1:j + 2]; d = y0 - 2 * y1 + y2
        frac = 0.5 * (y0 - y2) / d if d < 0 else 0.0
    return R.origin + (i - m + j + frac) / SR - k * ta, float(nc[j]), j in (0, 2 * m)


def scan(A, R, k, times, win, thr, span=None):
    out = []
    for ta in times:
        s = A.seg(ta, win, k, CR)
        if s is None or s[0].std() < 0.01 * A.rms:                    # silence: nothing to match
            continue
        tr, c = R.search(s[0], k * s[1], span); off = tr - k * s[1]
        w = dict(t=round(float(ta), 3), off=off, corr=c, good=False)
        if c >= thr:
            f = refine(A, R, ta, k, off, win)
            if f:
                w.update(off=f[0], corr=f[1], good=f[1] >= thr and not f[2])
        out.append(w)
    return out


def segments(wins, win, thr):
    """Runs of windows with the same offset. An offset counts if >= 2 windows have it, or one with corr >= 2 * thr;
    others are ignored (false matches, or windows straddling a cut, which give an in-between offset)."""
    good = [w for w in wins if w["good"]]
    vals = sorted(w["off"] for w in good); clusters = []
    for v in vals:
        if clusters and v - clusters[-1][-1] < JUMP:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    valid = [float(np.median(c)) for c in clusters if len(c) >= 2 or
             max(w["corr"] for w in good if c[0] <= w["off"] <= c[-1]) >= 2 * thr]
    segs = []
    for w in good:
        o = min(valid, key=lambda v: abs(v - w["off"])) if valid else None
        if o is None or abs(o - w["off"]) >= JUMP:
            log(f"  ignored window t={w['t'] / 60:.2f} min off {w['off'] * 1000:+.1f} ms corr {w['corr']:.2f}", LOG)
            continue
        if segs and segs[-1][0] == o:
            segs[-1][1].append(w)
        else:
            segs.append((o, [w]))
    segs = [s for _, s in segs]
    res = []
    for s in segs:
        t = np.array([w["t"] for w in s]); o = np.array([w["off"] for w in s])
        slope = float(np.polyfit(t, o, 1)[0]) if len(s) >= 5 else 0.0
        res.append(dict(t0=float(t[0]), t1=float(t[-1] + win), n=len(s), off=float(np.median(o)), slope=slope,
                        spread_ms=float((o.max() - o.min()) * 1000), corr=float(np.median([w["corr"] for w in s]))))
    return res


def flips(A, R, k, si, sj, thr, M=60.0, W=1.0, ST=0.5):
    """Share of 1 s windows (every 0.5 s, up to M s each side of the si/sj boundary) on the wrong side of the best
    single change point between si's and sj's offset. An edit shifts every sound at once (a film's Catalan dub 36:04, 85:21:
    0-3 %); a dub whose own mix has elements at both offsets keeps flipping (28:21: every channel, LFE too)."""
    lab = []
    for t in np.arange(max(si["t1"] - M, si["t0"]), min(sj["t0"] + M, sj["t1"]) - W, ST):
        ci, cj = ((lambda f: f[1] if f else 0.0)(refine(A, R, t, k, o, W, 0.005)) for o in (si["off"], sj["off"]))
        if max(ci, cj) >= thr and abs(ci - cj) >= 0.1:
            lab.append(int(cj > ci))
    lab = np.array(lab, dtype=int)
    if len(lab) < 10:
        return 0.0
    c1 = np.concatenate([[0], np.cumsum(lab)])
    wrong = c1 + (len(lab) - np.arange(len(lab) + 1)) - (c1[-1] - c1)   # sj labels before s + si labels after s
    return float(wrong.min() / len(lab))


def unmix(A, R, k, segs, thr, MAX=0.15):
    """A segment whose boundaries flip (flips >= MAX) is not an edit: no cut can fix a mix that has elements at both
    offsets, and the dub's dialogue was recorded to the picture. Between two equal offsets it is merged back (left as
    the dub has it); otherwise warned."""
    out, i = list(segs), 1
    while i < len(out):
        f = flips(A, R, k, out[i - 1], out[i], thr)
        log(f"  boundary A {out[i - 1]['t1'] / 60:.2f}/{out[i]['t0'] / 60:.2f} min: {f:.0%} of 1 s windows flip", LOG)
        a, b = out[i - 1], out[i]
        if i + 1 < len(out) and abs(a["off"] - out[i + 1]["off"]) < JUMP:
            f = max(f, flips(A, R, k, b, out[i + 1], thr))
        if f < MAX:
            i += 1
            continue
        if i + 1 < len(out) and abs(a["off"] - out[i + 1]["off"]) < JUMP:
            c = out[i + 1]; n = a["n"] + c["n"]; wa, wc = a["n"] / n, c["n"] / n
            log(f"  MIXED: A {b['t0'] / 60:.2f}-{b['t1'] / 60:.2f} min at {ms(b['off'])} = elements of A's own mix at "
                f"both offsets, not an edit -> left as is (no cut; listen there)", LOG)
            out[i - 1:i + 2] = [dict(t0=a["t0"], t1=c["t1"], n=n, off=wa * a["off"] + wc * c["off"],
                                     slope=wa * a["slope"] + wc * c["slope"],
                                     spread_ms=max(a["spread_ms"], c["spread_ms"], abs(a["off"] - c["off"]) * 1000),
                                     corr=wa * a["corr"] + wc * c["corr"])]
        else:
            log(f"  WARNING MIXED: boundary A {a['t1'] / 60:.2f}/{b['t0'] / 60:.2f} min flips between the offsets: "
                "the cut may not fix it, listen there", LOG)
            i += 1
    return out


def _ref(R, x, t, n):
    """n REF samples of x (R.f or R.mix) from REF time t, zero-padded outside the track."""
    i = int(round((t - R.origin) * SR)); r = np.zeros(n); j0, j1 = max(i, 0), min(i + n, len(x))
    if j1 > j0:
        r[j0 - i:j1 - i] = x[j0:j1]
    return r


def _split(x, yi, yj, d):
    """Cut s (sample) maximising sum(x*yi before s) + sum(x*yj after s + d): x matches yi, then (d removed) yj."""
    x = x - x.mean(); yi = yi - yi.mean(); yj = yj - yj.mean()
    ci = np.concatenate([[0.0], np.cumsum(x * yi)]); cj = np.concatenate([[0.0], np.cumsum(x * yj)])
    s = np.arange(0, len(x) - d + 1)
    return s, ci[s] + (cj[len(x)] - cj[s + d])


def _peak(s, sc):
    best, base = sc.max(), np.median(sc)
    near = s[sc >= best - 0.1 * (best - base)] if best > base else s   # flat evidence = uncertain
    return int(s[np.argmax(sc)]), int(near.max() - near.min())


def locate(A, R, k, si, sj, win):
    """Cut between segments si and sj, searched from the last window that matched si to the first that matched sj.
    1) 2 s windows every 0.25 s on the matching signal, corr at si's and at sj's offset: the cut is the change point
       of their difference (robust: a film's Catalan dub, 85:21 and 28:48 where sample products on the downmix said 85:48 and
       28:35). Uncertainty = where the split is within one window's worth of evidence.
    2) Exact position: sample-by-sample products of A with the REF at both offsets within +-1.5 s of it, kept when
       decisive (M&E at the cut; tells 1-frame jumps apart).
    3) No evidence in 1) (dialogue-only scene): 10 ms RMS envelopes of the full downmix over the whole range (a dub's
       speech follows the lip-sync; synthetic 6.4 s cut: 149.9 s for 150.0), if they are more certain."""
    lo, hi = max(si["t1"] - win, A.origin), min(sj["t0"] + win, A.origin + A.dur - 1)
    delta = sj["off"] - si["off"]                                     # REF seconds: >0 REF has more, <0 A has more
    dA = -delta / k if delta < 0 else 0.0                             # A seconds to remove
    D = int(round(-delta * SR)) if delta < 0 else 0                   # same, REF-scale samples
    if dA >= hi - lo - 4:
        raise SystemExit(f"cut near A {lo / 60:.2f} min: {dA:.1f} s to remove but only {hi - lo:.1f} s between the "
                         "segments: lower --step")
    W, ST = 2.0, 0.25
    ts = np.arange(lo, hi - W, ST); cen = ts + W / 2
    cc = lambda t, o: (lambda f: max(f[1], 0.0) if f else 0.0)(refine(A, R, t, k, o, W, 0.005))
    d = np.array([cc(t, si["off"]) - cc(t, sj["off"]) for t in ts])
    cand = cen[cen + dA <= cen[-1]]
    sc = np.array([d[cen < s].sum() - d[cen > s + dA].sum() for s in cand])
    b = int(np.argmax(sc)); near = cand[sc >= sc[b] - 1.0]
    cut_t, unc = float(cand[b]), float(near.max() - near.min() + ST)
    how = "2 s windows"
    if np.abs(d).max() >= 0.3 and unc <= 3:
        x, x0 = A.seg(cut_t - 1.5, 3.0 + dA, k)
        n = len(x)
        s2, sc2 = _split(x, _ref(R, R.f, k * x0 + si["off"], n), _ref(R, R.f, k * x0 + sj["off"], n), D)
        c2, u2 = _peak(s2, sc2)
        if u2 < 0.5 * SR:
            cut_t, unc, how = x0 + c2 / (k * SR), max(u2 / SR, 0.01), "2 s windows + waveform"
    else:
        HOP = SR // 100
        env = lambda v: np.sqrt((v[:len(v) // HOP * HOP].reshape(-1, HOP) ** 2).mean(1))
        x, x0 = A.seg(lo, hi - lo, k, mix=True); n = len(x)
        s3, sc3 = _split(env(x), env(_ref(R, R.mix, k * x0 + si["off"], n)), env(_ref(R, R.mix, k * x0 + sj["off"], n)),
                         D // HOP)
        c3, u3 = _peak(s3, sc3)
        if u3 * HOP / SR < unc and abs(delta) >= 0.1:                # envelopes can't tell 1-frame jumps apart
            cut_t, unc, how = x0 + c3 * HOP / (k * SR), u3 * HOP / SR, "envelopes (no shared M&E near the cut)"
    if how == "2 s windows" and unc > ST:
        # evidence equal over that range: inserted silence / removed audio where A is quietest (a film's Catalan dub 28:21:
        # 208 ms of silence put into the music by the evidence peak was heard as a cut)
        db = lambda t: (lambda s: 20 * np.log10(np.sqrt(np.mean(s[0] ** 2)) + 1e-9) if s else np.inf)(
            A.seg(t - 0.05, dA + 0.1, k, mix=True))
        grid = np.arange(near.min(), near.max() + ST, 0.01); lev = np.array([db(t) for t in grid])
        q = float(grid[int(np.argmin(lev))])
        how += f", put at the quietest point of that range ({lev.min():.0f} dBFS, {db(cut_t):.0f} at the peak)"
        cut_t = q
    log(f"    cut by {how} (searched {lo / 60:.2f}-{hi / 60:.2f} min)", LOG)
    return dict(a1=float(cut_t), a0=float(cut_t + dA), delta=float(delta), uncertainty=float(unc),
                sure=bool(np.abs(d).max() >= 0.3))


def ms(x):
    return f"{x * 1000:+.1f} ms"


def measure(a):
    At, Rt = track(a.A, a.tid_a), track(a.ref, a.tid_r)
    log(f"A   {desc(At)}", LOG); log(f"REF {desc(Rt)}", LOG)
    xa, xr = pcm([At, Rt], a.jobdir, (False, True))
    A, R = Sig(xa, At["origin"]), Ref(xr, Rt["origin"]); R.prep(a.win * 1.1)
    inverted = False
    log(f"duration ratio REF/A = {R.dur / A.dur:.5f} (25/23.976 = {25 / NTSC:.5f}, 24/23.976 = {24 / NTSC:.5f})", LOG)
    if a.speed == "auto":
        probes = A.origin + np.linspace(0.05, 0.95, 12) * (A.dur - 2 * a.win)

        def scores(A):
            c = {name: [w["corr"] for w in scan(A, R, k, probes, a.win, a.thr)] for name, k in SPEEDS.items()}
            return {name: float(np.percentile(v, 75)) if v else 0.0 for name, v in c.items()}  # upper quartile: dialogue windows score low
        sc = scores(A)
        if max(sc.values()) < a.thr:
            other = scores(A.flipped())
            if max(other.values()) >= a.thr:
                log("INVERTED: A has the opposite polarity of the REF. Compared the other way round; the track is not changed", LOG)
                A, sc, inverted = A.flipped(), other, True
        log("speed scores (corr, upper quartile of 12 windows): " + ", ".join(f"{n} {v:.2f}" for n, v in sc.items()), LOG)
        name = max(sc, key=sc.get)
        if sc[name] < a.thr:
            log(f"WARNING: no speed ratio correlates (best {name} {sc[name]:.2f}). Different mix/master, or a "
                "pitch-corrected speed change (time-stretched PAL): check by hand", LOG)
    else:
        name = a.speed
    k = SPEEDS[name] if name in SPEEDS else float(Fraction(name))
    times = np.arange(A.origin, A.origin + A.dur - a.win, a.step)
    for it in range(3):
        log(f"scanning {len(times)} windows of {a.win:g} s every {a.step:g} s, k = {k:.7f}", LOG)
        wins = scan(A, R, k, times, a.win, a.thr)
        segs = segments(wins, a.win, a.thr)
        if not segs:
            raise SystemExit("no segment with enough correlation: lower --thr or check the tracks")
        long = [s for s in segs if s["n"] >= 5]
        drift = sum(s["slope"] * s["n"] for s in long) / max(sum(s["n"] for s in long), 1)
        if it == 2 or not long or max(abs(s["slope"]) * (s["t1"] - s["t0"]) for s in long) < 0.002:
            break
        log(f"drift {drift * 3.6e6:+.1f} ms/h: re-measuring with k = {k + drift:.7f}", LOG)
        k += drift; name = f"{k:.7f}"
    good = [w for w in wins if w["good"]]
    log(f"{len(good)}/{len(wins)} windows with corr >= {a.thr} | {len(segs)} segment(s):", LOG)
    for i, s in enumerate(segs):
        log(f"  seg {i + 1}: A {s['t0'] / 60:7.2f}-{s['t1'] / 60:7.2f} min  {s['n']:3d} win  offset {ms(s['off'])}"
            f"  spread {s['spread_ms']:.2f} ms  drift {s['slope'] * 3.6e6:+.2f} ms/h  corr {s['corr']:.2f}", LOG)
    segs = unmix(A, R, k, segs, a.thr)
    cuts = []
    for si, sj in zip(segs, segs[1:]):
        c = locate(A, R, k, si, sj, a.win); cuts.append(c)
        what = (f"A has {-c['delta']:.3f} s extra: remove A {c['a1'] / 60:.4f}-{c['a0'] / 60:.4f} min"
                if c["delta"] < 0 else f"REF has {c['delta']:.3f} s extra: insert silence at A {c['a1'] / 60:.4f} min")
        log(f"  cut: {what} (uncertainty {c['uncertainty']:.2f} s{'' if c['sure'] else ', NO shared M&E near it'})"
            + (" -> LISTEN there: the position may be off by seconds (dialogue only around it)"
               if c["uncertainty"] > 1 else ""), LOG)
    pieces = [dict(a0=At["origin"], a1=At["origin"] + A.dur, off=s["off"]) for s in segs]
    pieces[0]["a0"] = A.origin
    for i, c in enumerate(cuts):
        pieces[i]["a1"], pieces[i + 1]["a0"] = c["a1"], c["a0"]
    plan = dict(a=At, ref=Rt, speed=name, k=k, inverted=inverted, win=a.win, step=a.step, thr=a.thr, segments=segs, cuts=cuts,
                pieces=pieces, windows=[dict(w, off=round(w["off"] * 1000, 3), corr=round(w["corr"], 3)) for w in wins])
    fn = os.path.join(a.jobdir, f"audio_sync_{a.tid_a}.json")
    json.dump(plan, open(fn, "w", encoding="utf-8"), indent=1)
    if len(pieces) == 1 and k == 1.0:
        d = round(segs[0]["off"] * 1000)
        log(f"RESULT: constant offset {ms(segs[0]['off'])} -> lossless: mkvmerge ... --sync {a.tid_a}:{d} -a {a.tid_a} "
            f"\"{At['path']}\"  (or apply: audio_sync_{a.tid_a}.mka)", LOG)
    else:
        lossy = not At["lossless"]
        log(f"RESULT: {'speed ' + name + ', ' if k != 1.0 else ''}{len(pieces)} piece(s) -> python audio_sync.py apply "
            f"\"{a.jobdir}\" {a.tid_a}" + (" (speed change of a LOSSY track = re-encode: user decision, --reencode)"
                                           if lossy and k != 1.0 else ""), LOG)
    log(f"plan: {fn}", LOG)


def silence_src(t, n=None):
    return f"anullsrc=r={t['rate']}:cl={t['layout']}" + (f",atrim=end_sample={n}" if n else "")


def speed_filter(t, k):
    """Resample by k with soxr (content plays k times longer): relabel the rate to Q, resample to P, relabel back."""
    f = Fraction(k).limit_denominator(1_000_000); p, q = f.numerator, f.denominator
    m = math.ceil(8000 / q); p, q = p * m, q * m
    return f",asetrate={q},aresample={p}:resampler=soxr:precision=28,asetrate={t['rate']}"


def layout_pieces(plan, sr):
    """[('sil', n) | ('a', s0, s1, out_pos)] in output samples (REF time 0 = sample 0) and source samples."""
    t, k, pos, parts = plan["a"], plan["k"], 0, []
    for p in plan["pieces"]:
        s0, s1 = round((p["a0"] - t["origin"]) * sr), round((p["a1"] - t["origin"]) * sr)
        gap = round((k * (t["origin"] + s0 / sr) + p["off"]) * sr) - pos
        if gap > 0:
            parts.append(("sil", gap)); pos += gap
        elif gap < 0:
            s0 += math.ceil(-gap / k)
        s0 = max(s0, 0)            # the last piece may end a few samples past the real end: atrim just stops there
        if s1 > s0:
            parts.append(("a", s0, s1, pos)); pos += round((s1 - s0) * k)
    return parts


def build_pcm(plan, out, codec_args):
    t, k = plan["a"], plan["k"]
    parts = layout_pieces(plan, t["rate"])
    fmt = "s16" if 0 < t["bits"] <= 16 else "s32"
    na = sum(1 for p in parts if p[0] == "a")
    g = [f"[0:{t['tid']}]asetpts=N/SR/TB,asplit={na}" + "".join(f"[s{i}]" for i in range(na))] if na > 1 else []
    labels, ia = [], 0
    for j, p in enumerate(parts):
        af = f"aformat=sample_fmts={fmt}:channel_layouts={t['layout']}"
        if p[0] == "sil":
            g.append(f"{silence_src(t, p[1])},{af}[p{j}]")
        else:   # asetpts=N/SR/TB: sample index from the first decoded sample = the analysis timeline
            src = f"[s{ia}]" if na > 1 else f"[0:{t['tid']}]asetpts=N/SR/TB,"
            g.append(f"{src}atrim=start_sample={p[1]}:end_sample={p[2]},asetpts=PTS-STARTPTS"
                     f"{speed_filter(t, k) if k != 1.0 else ''},{af}[p{j}]")
            ia += 1
        labels.append(f"[p{j}]")
    g.append("".join(labels) + f"concat=n={len(parts)}:v=0:a=1[out]")
    fc = ";".join(g)
    exe = FFMPEG_FULL if k != 1.0 else FFMPEG
    log(f"building {os.path.basename(out)}: {len(parts)} parts ({na} from A), {' '.join(codec_args)}", LOG)
    run([exe, "-hide_banner", "-v", "error", "-y", "-i", t["path"], "-filter_complex", fc, "-map", "[out]",
         "-map_metadata", "-1", "-map_chapters", "-1", *codec_args, "-metadata:s:a:0", f"language={t['lang']}",
         out + ".tmp.mka"])
    os.replace(out + ".tmp.mka", out)
    return parts, fmt


def md5s(path, tid, ranges, fmt):
    """md5 of the decoded samples [s0, s1) of each range, one decoding pass."""
    n = len(ranges)
    g = f"[0:{tid}]asetpts=N/SR/TB,aformat=sample_fmts={fmt},asplit={n}" + "".join(f"[s{i}]" for i in range(n))
    g += "".join(f";[s{i}]atrim=start_sample={a}:end_sample={b}[o{i}]" for i, (a, b) in enumerate(ranges))
    tmp = [os.path.join(os.path.dirname(LOG), f"md5_{i}.txt") for i in range(n)]
    args = [FFMPEG, "-hide_banner", "-v", "error", "-y", "-i", path, "-filter_complex", g]
    for i in range(n):
        args += ["-map", f"[o{i}]", "-c:a", f"pcm_{fmt}le", "-f", "md5", tmp[i]]
    run(args)
    res = [open(x).read().strip() for x in tmp]
    for x in tmp:
        os.remove(x)
    return res


def build_framed(plan, out):
    """AC-3/E-AC-3: copy source frames byte for byte, fill gaps with silence frames of the same parameters."""
    t = plan["a"]; c = t["codec"]
    raw = out + ".src." + c
    run([FFMPEG, "-hide_banner", "-v", "error", "-y", "-i", t["path"], "-map", f"0:{t['tid']}", "-c", "copy", "-f", c, raw])
    pk = probe(raw, "-show_entries", "packet=pos,size,duration_time")["packets"]
    fd = float(pk[0]["duration_time"])
    if any(abs(float(p["duration_time"]) - fd) > 1e-6 for p in pk):
        raise SystemExit("variable frame duration: not supported, use the lossless/re-encode path")
    data = open(raw, "rb").read()
    frames = [data[int(p["pos"]):int(p["pos"]) + int(p["size"])] for p in pk]
    pieces, k = plan["pieces"], plan["k"]
    gaps = [p["off"] - q["off"] for q, p in zip(pieces, pieces[1:])]
    sil = []
    if any(g > fd / 2 for g in gaps):
        sraw = out + ".sil." + c
        run([FFMPEG, "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", silence_src(t), "-t",
             str(max(gaps) + 1), "-c:a", c, "-b:a", str(t["bit_rate"]), "-f", c, sraw])
        sp = probe(sraw, "-show_entries", "packet=pos,size,duration_time")["packets"]
        if abs(float(sp[0]["duration_time"]) - fd) > 1e-6:
            raise SystemExit("silence frames differ in duration from the source frames")
        sd = open(sraw, "rb").read()
        sil = [sd[int(p["pos"]):int(p["pos"]) + int(p["size"])] for p in sp][2:]   # skip the encoder's first frames
        os.remove(sraw)
    fp, chunks, T0, nout, rep = t["first_pkt"], [], None, 0, []
    for p in pieces:
        i0 = max(round((p["a0"] - fp) / fd), 0); i1 = min(round((p["a1"] - fp) / fd), len(frames))
        rs = fp + i0 * fd + p["off"]                                  # REF time where frame i0 belongs
        if T0 is None:
            if rs < 0:
                n = math.ceil(-rs / fd - 1e-9); i0 += n; rs += n * fd
            T0 = rs
        else:
            n = round((rs - (T0 + nout * fd)) / fd)
            if n > 0:
                if n > len(sil):
                    raise SystemExit("not enough silence frames")
                chunks += sil[:n]; nout += n
            elif n < 0:
                i0 -= n
        if i1 <= i0:
            continue
        rep.append(dict(a0=fp + i0 * fd, frames=i1 - i0, residual_ms=((T0 + nout * fd) - (fp + i0 * fd + p["off"])) * 1000))
        chunks += frames[i0:i1]; nout += i1 - i0
    sync = round(T0 * 1000)
    rep[0]["residual_ms"] += sync - T0 * 1000
    es = out + ".es." + c
    with open(es, "wb") as fh:
        fh.write(b"".join(chunks))
    run([MKVMERGE, "-q", "-o", out, "--language", f"0:{t['lang']}", "--sync", f"0:{sync}", es])
    os.remove(raw); os.remove(es)
    for r in rep:
        log(f"  piece A {r['a0'] / 60:8.3f} min, {r['frames']} frames copied, residual {r['residual_ms']:+.1f} ms", LOG)
    worst = max(abs(r["residual_ms"]) for r in rep)
    log(f"  frames: {nout} out ({sum(r['frames'] for r in rep)} source, {nout - sum(r['frames'] for r in rep)} silence)"
        f", start {sync} ms; worst residual {worst:.1f} ms (frame {fd * 1000:.1f} ms)", LOG)
    return worst


def first_packet(path, tid):
    rows = probe(path, "-select_streams", str(tid), "-read_intervals", "%+#8", "-show_entries", "packet=pts_time")["packets"]
    return min(float(p["pts_time"]) for p in rows if p.get("pts_time") not in (None, "N/A"))


def bitrate(t):
    """b/s of a lossy track. When the file does not say it (AAC in an MKV without statistics), from its first 10 minutes."""
    if t["bit_rate"]:
        return t["bit_rate"]
    rows = [p for p in probe(t["path"], "-select_streams", str(t["tid"]), "-read_intervals", "%+600", "-show_entries",
                             "packet=size,duration_time")["packets"] if p.get("duration_time") not in (None, "N/A")]
    return round(sum(int(p["size"]) for p in rows) * 8 / sum(float(p["duration_time"]) for p in rows) / 1000) * 1000


def apply(a):
    plan = json.load(open(os.path.join(a.jobdir, f"audio_sync_{a.tid_a}.json"), encoding="utf-8"))
    t, k, pieces = plan["a"], plan["k"], plan["pieces"]
    out = os.path.join(a.jobdir, f"audio_sync_{a.tid_a}.mka")
    log(f"apply: {desc(t)} | speed {plan['speed']} | {len(pieces)} piece(s)", LOG)
    tol = 1
    if len(pieces) == 1 and k == 1.0:
        d = round(pieces[0]["off"] * 1000)
        copy_at = lambda ms: run([MKVMERGE, "-q", "-o", out, "-D", "-S", "-B", "-M", "-T", "--no-chapters", "--no-global-tags",
                                  "-a", str(t["tid"]), "--sync", f"{t['tid']}:{ms}", t["path"]])
        used, want = d, pieces[0]["off"] * 1000
        copy_at(0 if t["path"].lower().endswith(MOVED) else d)
        if t["path"].lower().endswith(MOVED):
            moved = first_packet(out, 0) - first_packet(t["path"], t["tid"])
            log(f"  mkvmerge moves this container by {ms(moved)}: undone", LOG)
            want -= moved * 1000
            used = round(want)
            copy_at(used)
        log(f"  lossless: mkvmerge --sync {t['tid']}:{used} (residual {used - want:+.2f} ms)", LOG)
    elif t["lossless"]:
        if t["codec"].startswith("pcm_"):
            ca = ["-c:a", t["codec"]]
        else:
            ca = ["-c:a", "flac", "-compression_level", "8"] + (["-bits_per_raw_sample", "24"] if t["bits"] > 16 else [])
            if t["codec"] != "flac":
                log(f"  NOTE: {t['codec']} {t['profile']} -> FLAC is a format change (compatibility): user decision", LOG)
        parts, fmt = build_pcm(plan, out, ca)
        if k == 1.0:                                                 # prove the copied pieces are bit-exact
            ap = [p for p in parts if p[0] == "a"]
            src = md5s(t["path"], t["tid"], [(p[1], p[2]) for p in ap], fmt)
            dst = md5s(out, 0, [(p[3], p[3] + p[2] - p[1]) for p in ap], fmt)
            for p, x, y in zip(ap, src, dst):
                log(f"  piece A samples {p[1]}-{p[2]} -> out {p[3]}: {'BIT-EXACT' if x == y else 'DIFFERENT'}", LOG)
            if src != dst:
                raise SystemExit("bit-exact check FAILED: do not use the output")
        for p in parts:
            if p[0] == "sil":
                log(f"  silence {p[1]} samples ({p[1] / t['rate'] * 1000:.1f} ms)", LOG)
    elif t["codec"] in FRAMED and k == 1.0 and t["channels"] <= 6:
        tol = math.ceil(build_framed(plan, out) + 1)
    elif a.reencode:
        codec, rate = ENCODER.get(t["codec"], t["codec"]), bitrate(t)
        if codec == "eac3" and t["channels"] > 6:
            raise SystemExit("more than 5.1 channels: there is no encoder for this track")
        log(f"  RE-ENCODE (lossy -> lossy, user decision): {t['codec']} -> {codec} {rate // 1000} kb/s", LOG)
        build_pcm(plan, out, ["-c:a", codec, "-b:a", str(rate)])
    else:
        raise SystemExit(f"{t['codec']} with {'a speed change' if k != 1.0 else 'cuts'} needs a lossy -> lossy "
                         "re-encode: ask the user, then run apply with --reencode")
    log(f"wrote {out} -> check it: python audio_sync.py verify \"{out}\" 0 \"{plan['ref']['path']}\" "
        f"{plan['ref']['tid']} \"{a.jobdir}\" --tol {tol}", LOG)


def elsewhere(F, R, wins, win, thr):
    """Windows that match nothing nearby, looked for over the whole REF: a run of them (>= 2, no good one between) at one
    and the same offset is a stretch out of sync by that much. A repeated cue gives a lone window, or offsets that differ."""
    run, found = [], []
    for w in [*wins, None]:
        if w and not w["good"]:
            run += [x for x in scan(F, R, 1.0, [w["t"]], win, thr) if x["good"]]
            continue
        for x in run:
            if sum(abs(x["off"] - y["off"]) < JUMP for y in run) >= 2:
                found.append(x)
        run = []
    return found


def misplaced(F, R, cut, delta, thr, reach=30.0, W=2.0, ST=0.5):
    """A cut some seconds away from its place: what lies between belongs to the offset of the other side of it. 2 s windows
    outwards from the cut, up to where the sound is right again. One window that shows it, or None (< ~3.5 s, or no evidence)."""
    for start, step, off in ((cut - W, -ST, delta), (cut + max(delta, 0), ST, -delta)):
        wrong, right = [], 0
        for t in start + step * np.arange(int(reach / ST)):
            here, there = ((lambda f: f[1] if f else 0.0)(refine(F, R, t, 1.0, o, W, 0.005)) for o in (0.0, off))
            if max(here, there) < thr or abs(here - there) < 0.1:
                continue
            if there > here:
                wrong.append(dict(t=round(float(t), 3), off=off, corr=there, good=True)); right = 0
            else:
                right += 1
                if right == 2:
                    break
        if len(wrong) >= 4:
            return wrong[len(wrong) // 2]
    return None


def verify(a):
    Ft, Rt = track(a.file, a.tid), track(a.ref, a.tid_r)
    log(f"verify {desc(Ft)}  vs  REF {desc(Rt)}", LOG)
    xf, xr = pcm([Ft, Rt], a.jobdir, (True, True))
    F, R = Sig(xf, Ft["origin"]), Ref(xr, Rt["origin"]); R.prep(a.win * 1.1)
    # Search +-SEARCH s around 0 first: a whole-film search lands on repeats of the same music cue (one film: a window
    # matched 11.6 min away at corr 0.74 while its 4 s pieces matched at 0.00 ms, corr 0.99).
    times = np.arange(F.origin, F.origin + F.dur - a.win, a.step)
    wins = scan(F, R, 1.0, times, a.win, a.thr, a.search)
    enough = max(5, 0.25 * len(wins))
    if sum(w["good"] for w in wins) < enough:
        other = scan(F.flipped(), R, 1.0, times, a.win, a.thr, a.search)
        if sum(w["good"] for w in other) >= enough:
            log("INVERTED: the opposite polarity of the REF. Compared the other way round", LOG)
            F, wins = F.flipped(), other
    enough = sum(w["good"] for w in wins) >= enough
    more = elsewhere(F, R, wins, a.win, a.thr)
    cuts = [tuple(map(float, c.split(":"))) for c in a.cuts.split(",") if c]
    begin = F.origin
    for t, delta in [*cuts, (F.origin + F.dur, 0.0)]:                 # every piece, however short, at its ends and its middle
        if cuts and t - begin >= a.win:
            more += scan(F, R, 1.0, np.linspace(begin, t - a.win, 3), a.win, a.thr, a.search)
        begin = t + max(delta, 0)
    more += filter(None, (misplaced(F, R, t, delta, a.thr) for t, delta in cuts if abs(delta) > 2 * JUMP))
    seen = {w["t"] for w in more}
    wins = sorted([w for w in wins if w["t"] not in seen] + more, key=lambda w: w["t"])
    good = [w for w in wins if w["good"]]
    bad = [w for w in good if abs(w["off"]) * 1000 > a.tol]
    for w in wins:
        log(f"  {w['t'] / 60:7.2f} min  {ms(w['off'])}  corr {w['corr']:.2f}"
            + ("" if not w["good"] else ("  <-- OUT OF TOLERANCE" if w in bad else "  ok")), LOG)
    offs = np.array([w["off"] * 1000 for w in good]) if good else np.zeros(1)
    ok = enough and not bad
    # The longest stretch with nothing to compare. Not an error (dialogue, silence, a dub that ends early), but nobody has checked it.
    marks = [min(F.origin, R.origin), *(x for w in good for x in (w["t"], w["t"] + a.win)), R.origin + R.dur]
    blind = max(zip(marks, marks[1:]), key=lambda p: p[1] - p[0])
    blind = [round(x, 1) for x in blind] if blind[1] - blind[0] > max(5 * a.step, 0.25 * R.dur) else None
    log(f"{'OK' if ok else 'BAD'}: {len(good)}/{len(wins)} windows with corr >= {a.thr}, offset "
        f"{offs.min():+.2f} .. {offs.max():+.2f} ms (median {np.median(offs):+.2f} ms = "
        f"{np.median(offs) * Rt['rate'] / 1000:+.1f} samples at {Rt['rate']} Hz), tolerance {a.tol} ms"
        + (f", {len(bad)} out of tolerance" if bad else "")
        + (f" | nothing to compare from {blind[0] / 60:.1f} to {blind[1] / 60:.1f} min" if blind else ""), LOG)
    json.dump(dict(file=Ft, ref=Rt, ok=bool(ok), windows=wins, blind=blind),
              open(os.path.join(a.jobdir, "audio_sync_verify.json"), "w", encoding="utf-8"), indent=1)
    sys.exit(0 if ok else 1)


ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
sub = ap.add_subparsers(dest="cmd", required=True)
m = sub.add_parser("measure"); m.add_argument("A"); m.add_argument("tid_a", type=int); m.add_argument("ref")
m.add_argument("tid_r", type=int); m.add_argument("jobdir")
m.add_argument("--speed", default="auto"); m.add_argument("--step", type=float, default=30)
p = sub.add_parser("apply"); p.add_argument("jobdir"); p.add_argument("tid_a", type=int)
p.add_argument("--reencode", action="store_true")
v = sub.add_parser("verify"); v.add_argument("file"); v.add_argument("tid", type=int); v.add_argument("ref")
v.add_argument("tid_r", type=int); v.add_argument("jobdir"); v.add_argument("--step", type=float, default=60)
v.add_argument("--tol", type=float, default=1.0); v.add_argument("--search", type=float, default=10.0)
v.add_argument("--cuts", default="")
for x in (m, v):
    x.add_argument("--win", type=float, default=20); x.add_argument("--thr", type=float, default=0.3)
a = ap.parse_args()
a.jobdir = os.path.abspath(a.jobdir); os.makedirs(a.jobdir, exist_ok=True)
LOG = os.path.join(a.jobdir, "audio_sync.log")
{"measure": measure, "apply": apply, "verify": verify}[a.cmd](a)
