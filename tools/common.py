"""Shared paths and helpers for the encode tools. Read-only on sources; all output goes to the job folder."""
import collections, json, os, shutil, subprocess, sys, time, re

import programs

# A missing program keeps its bare name: running it then fails with that name in the error.
FFMPEG = programs.find("ffmpeg", *programs.X265) or "ffmpeg"
FFPROBE, MKVMERGE, MKVPROPEDIT, MKVEXTRACT, DOVI_TOOL, FFVSHIP = (
    programs.find(n) or n for n in ("ffprobe", "mkvmerge", "mkvpropedit", "mkvextract", "dovi_tool", "FFVship"))
SVTAV1_HDR = programs.find("SvtAv1EncApp") or "SvtAv1EncApp"   # SVT-AV1-HDR fork, fed y4m by a pipe: calibrate.py only
# AV1 encodes and VMAF of AV1 files. It can be the same ffmpeg, when that one has SVT-AV1.
FFMPEG_FULL = programs.find("ffmpeg", *programs.AV1) or FFMPEG
os.environ.setdefault("SVT_LOG", "2")   # SVT-AV1 prints its own banner/config to stderr: warnings and errors only
if os.name == "nt":   # Below Normal, inherited by ffmpeg/x265 children: the PC stays responsive
    import ctypes
    _k32 = ctypes.windll.kernel32
    _k32.GetCurrentProcess.restype = ctypes.c_void_p
    _k32.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    _k32.SetPriorityClass(_k32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL_PRIORITY_CLASS
else:
    os.nice(max(0, 10 - os.getpriority(os.PRIO_PROCESS, 0)))   # never up: only root may

# Profiles per content type. "crf" = starting range for calibrate.py; the final CRF is ALWAYS chosen with VMAF.
# "encoder" = x265 (default) | svtav1. CRF scales differ (x265 0-51, SVT-AV1 0-63): compare encoders at EQUAL SIZE.
PROFILES = {
    # CALIBRATED on a 35 mm film ( fine grain, 1080p BD): CRF 23 -> VMAF 96.7-96.9 hmean, worst 1% >= 93.8.
    # High psy-rd/psy-rdoq + no-sao/no-strong-intra-smoothing keep the grain; qcomp 0.7 + ipratio/pbratio
    # 1.3/1.2 keep quality even between scenes/frame types (+1.4 VMAF at equal size vs the plain set).
    # A 2014 documentary on BD (digital + CGI + grainy 2D animation, very dark, 2026-10): CRF 22 -> worst sample 95.37
    # (E06, heaviest ep) / 96.76 (E01), ~10-55% of a 28-34 Mb/s AVC source. "digital" ties at equal size.
    "film": dict(crf=[21, 23, 25], params=(
        "aq-mode=3:aq-strength=0.9:psy-rd=2.0:psy-rdoq=1.5:no-sao=1:deblock=-1,-1:"
        "no-strong-intra-smoothing=1:qcomp=0.7:ipratio=1.3:pbratio=1.2:rc-lookahead=60:bframes=8:ref=5")),
    # Modern digital live action (little/no grain). Starting point, NOT calibrated yet.
    "digital": dict(crf=[20, 22, 24], params=(
        "aq-mode=3:aq-strength=0.8:psy-rd=1.5:psy-rdoq=1.0:no-sao=1:deblock=-1,-1:"
        "no-strong-intra-smoothing=1:rc-lookahead=60:bframes=8:ref=5")),
    # 2D animation / anime (line art, flat colour, gradients). Lower psy avoids ringing around lines;
    # aq-mode 3 + 10-bit fight banding in flat areas.
    # CALIBRATED on 2 modern BD anime films (2026-10): CRF 20 -> worst-sample hmean 95.7 (one clean,
    # very dark) / 97.0 (the other), ~4-9% of a 30-36 Mb/s AVC source. Fine dither-like grain overlays
    # (the second) get smoothed: psy-rd 2 / the "film" set keep no more grain at equal size, and keeping it
    # needs ~CRF 16 film (40% size) -> not worth it. VMAF worst 1% sits ~88 on those grain shots at any CRF.
    # OLD CEL ANIME SHOT ON FILM (a 1997 BD, real film grain, 2026-10): use "film", not anim2d. At equal size
    # film >= anim2d (film CRF 18 worst 95.62 @30% vs anim2d CRF 16 95.48 @27%) and keeps the grain.
    # 4K HDR10 REMASTER OF OLD CEL ANIME WITH HEAVY DNR (a 1995 UHD, 2026-10-19): little grain left, so anim2d
    # ~= film at equal size (anim2d slightly ahead on hmean). anim2d CRF 17 -> worst 95.32 @9% of an 88 Mb/s HEVC
    # source (CRF 18: 95.01 @7%); film CRF 20 95.13 @8%. Worst 1% ~90 at any setting. VMAF on PQ values (not HDR-aware).
    # 4K HDR DV MODERN 2D FILM (a 2023 UHD, 81 Mb/s HEVC, 2026-11-11): worst sample (min 49) needs
    # CRF 17: 95.13 (worst 1% 88.7) @5.9% avg (measured); CRF 16 95.41 @6.7%, CRF 18 94.83 @5.3%. vs av1_anim (tune 1) at equal size: same worst hmean
    # (95 at 5.6% both) but worst 1% ~3.5 lower (85.4 vs 88.8) and min 80.8 vs 89; av1 tune 0 (VQ): hmean -0.1, p1 -1.
    # limit-sao (sao=1:limit-sao=1) -0.12 at equal size -> keep no-sao. hdr10-opt is already on for HDR (x265_color).
    "anim2d": dict(crf=[18, 20, 22], params=(
        "aq-mode=3:aq-strength=0.8:psy-rd=1.0:psy-rdoq=1.0:no-sao=1:deblock=0,0:"
        "no-strong-intra-smoothing=1:rc-lookahead=60:bframes=8:ref=6")),
    # 3D/CGI animation (Pixar-like: smooth gradients, fine texture, very banding-prone).
    # CALIBRATED on a 2025 CGI film on BD (CGI with fine render noise, 38 Mb/s AVC,
    # 2026-11-21): CRF 22 -> worst-sample hmean 96.00 (worst 1% 90.4) @7.6% avg; full film 96.65, worst 1% 91.87.
    # CRF 24 still passes (95.09 @5.2%) but 100% crops show the fine render noise (fur, textures) smoothed -> 22.
    # anim2d ties at equal size (95.97 vs 96.00 @7.6%).
    "anim3d": dict(crf=[19, 21, 23], params=(
        "aq-mode=3:aq-strength=0.9:psy-rd=1.5:psy-rdoq=1.0:no-sao=1:deblock=-1,-1:"
        "no-strong-intra-smoothing=1:rc-lookahead=60:bframes=8:ref=5")),
    # --- SVT-AV1 (mainline 4.2, libsvtav1 in FFMPEG_FULL). Starting points from public guides, NOT calibrated. ---
    # Preset 4 (~quality/speed knee; 2 = slower, a bit smaller). tune 1 = PSNR (SVT default; the log calls it
    # "PSNR"); tune 0 (VQ) is contested: compare it as a custom set at equal size, don't trust guides.
    # irefresh-type=2 = closed-GOP key frames; keyint left at the default (~5 s). tile-columns is added from the width
    # (encoder_args). Colour/HDR10 come from svtav1_color(). NO luminance-qp-bias: it assumes SDR gamma, not PQ.
    # Film grain synthesis (film_grain in job.json) is OFF: it ADDS synthetic grain = alters the image (ask first).
    # Grainy live action / film: variance boost 2 (textured), QM from 0.
    "av1_film": dict(encoder="svtav1", crf=[16, 20, 24], params=(
        "tune=1:enable-variance-boost=1:variance-boost-strength=2:tf-strength=1:sharpness=1:"
        "enable-qm=1:qm-min=0:irefresh-type=2")),
    # 2D animation / anime line art: variance boost 1 (strength 2 over-spends on flat areas), QM from 8.
    # A 4K HDR anime film (2026-11-11, preset 4, ~15 fps vs x265 slow ~3.5): ties x265 anim2d on worst hmean at equal size
    # but a worse worst 1% (see anim2d). tune 0 (VQ) did not help. Not chosen there (DV needs x265 anyway).
    "av1_anim": dict(encoder="svtav1", crf=[20, 24, 28], params=(
        "tune=1:enable-variance-boost=1:variance-boost-strength=1:tf-strength=1:sharpness=1:"
        "enable-qm=1:qm-min=8:irefresh-type=2")),
    # --- SVT-AV1-HDR (fork, standalone EncApp). NOT calibrated. Its README: the defaults suit live action AND
    # animation, tune 0 (VQ) = more detail; the PQ variance-boost curve turns on by itself with transfer 16 (HDR10).
    # It spends bits differently from mainline: its CRF numbers are not comparable to av1_* (compare at equal size).
    # vs x265 "film" on a 4K DV GRAINY FILM (a 2010 UHD, 2026-11-21): size for worst hmean 95 = film
    # 81.5% vs av1hdr 104% of the remux; at equal size (72-82%) av1hdr -1.3 hmean, SSIMU2 +1 (a tie). Either way
    # ~80% of the remux -> not worth it.
    "av1hdr": dict(encoder="svtav1hdr", crf=[18, 24, 30], params="tune=0:irefresh-type=2"),
}
X265_FILM_GRAIN = PROFILES["film"]["params"]
X265_BT709 = "colorprim=bt709:transfer=bt709:colormatrix=bt709:range=limited"
ENCODERS = ("x265", "svtav1", "svtav1hdr")
DEFAULT_PRESET = {"x265": "slow", "svtav1": "4", "svtav1hdr": "4"}


def encoder_of(job_or_name):
    """job dict (key encoder, else its profile's) or profile name -> 'x265' | 'svtav1'."""
    if isinstance(job_or_name, str):
        return PROFILES[job_or_name].get("encoder", "x265")
    return job_or_name.get("encoder") or PROFILES[job_or_name.get("profile", "film")].get("encoder", "x265")


def profile_params(job_or_name):
    """job dict (keys profile / x265_params / svtav1_params) or profile name -> encoder params string."""
    if isinstance(job_or_name, str):
        return PROFILES[job_or_name]["params"]
    own = job_or_name.get("svtav1_params" if encoder_of(job_or_name) == "svtav1" else "x265_params")
    return own or PROFILES[job_or_name.get("profile", "film")]["params"]


def encoder_args(enc, params, crf, preset, hdr, width, film_grain=0, quiet=False):
    """(ffmpeg exe, output args from -c:v on) for one video encode. 10-bit 4:2:0 always; colour/HDR10 from hdr."""
    if enc == "x265":
        # -dolbyvision 0: ffmpeg 8.1's default "auto" could write an RPU itself (and x265 then demands VBV). The only
        # RPU must be the source's, injected by encode.py after the join.
        return FFMPEG, ["-c:v", "libx265", "-preset", str(preset), "-crf", f"{crf:g}", "-pix_fmt", "yuv420p10le",
                        "-profile:v", "main10", "-dolbyvision", "0", *ffmpeg_color(hdr),
                        "-x265-params", f"{params}:{x265_color(hdr)}" + (":log-level=error" if quiet else "")]
    if enc == "svtav1hdr":
        raise ValueError("svtav1hdr is a standalone encoder: use run_encode (calibrate.py); encode.py does not support it yet")
    if enc != "svtav1":
        raise ValueError(f"unknown encoder {enc}")
    return FFMPEG_FULL, ["-c:v", "libsvtav1", "-preset", str(preset), "-pix_fmt", "yuv420p10le", *ffmpeg_color(hdr),
                         "-svtav1-params", svt_params(params, crf, hdr, width, film_grain)]


def svt_params(params, crf, hdr, width, film_grain=0):
    """SVT-AV1 key=value:... string (libsvtav1 -svtav1-params, or --key value for the EncApp) incl. CRF and colour."""
    if film_grain:   # synthetic grain on top of the (not denoised) picture: only when the user asked for it
        params += f":film-grain={int(film_grain)}:film-grain-denoise=0"
    if "tile-columns" not in params:   # log2 columns: 4 at 4K, 2 at 1080p (decoder threads on TVs/players)
        params += f":tile-columns={2 if width > 2560 else 1}"
    # crf in the params: ffmpeg's -crf is integer-only, SVT takes quarter steps (e.g. 21.5)
    return f"crf={crf:g}:{params}:{svtav1_color(hdr)}"


def run_encode(enc, params, crf, preset, hdr, width, src, out, vf=None, film_grain=0):
    """Encode the first video stream of src (optionally through vf) to the MKV out, quietly.
    ffmpeg encoders: one ffmpeg command. svtav1hdr: ffmpeg decodes to y4m (10-bit) -> pipe -> SvtAv1EncApp -> IVF ->
    mkvmerge. Colour/HDR10 go as EncApp options (no side data on a pipe)."""
    vfa = ["-vf", vf] if vf else []
    if enc != "svtav1hdr":
        exe, vargs = encoder_args(enc, params, crf, preset, hdr, width, film_grain, quiet=True)
        run([exe, "-hide_banner", "-v", "error", "-y", "-i", src, *vfa, "-map", "0:v:0", *vargs, out])
        return
    cli = []
    for kv in svt_params(params, crf, hdr, width, film_grain).split(":"):
        k, v = kv.split("=", 1)
        cli += [f"--{k}", v]
    ivf = out + ".ivf"
    # -fps_mode passthrough: the y4m muxer is constant frame rate, without it ffmpeg duplicated a frame (137 vs 136)
    dec = subprocess.Popen([FFMPEG, "-hide_banner", "-v", "error", "-i", src, *vfa, "-map", "0:v:0",
                            "-fps_mode", "passthrough", "-pix_fmt", "yuv420p10le", "-strict", "-1", "-f", "yuv4mpegpipe", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    r = subprocess.run([SVTAV1_HDR, "-i", "stdin", "--preset", str(preset), *cli, "-b", ivf], stdin=dec.stdout,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    dec.stdout.close()
    derr = dec.stderr.read().decode("utf-8", "replace"); dec.wait()
    if r.returncode or dec.returncode:
        raise RuntimeError(f"svtav1hdr encode failed (ffmpeg {dec.returncode}, EncApp {r.returncode}): "
                           f"{derr[-800:]} {r.stderr[-800:]}")
    run([MKVMERGE, "-q", "-o", out, ivf])
    os.remove(ivf)


def run(args, check=True, capture=True, **kw):
    r = subprocess.run(args, capture_output=capture, text=True, encoding="utf-8", errors="replace", **kw)
    if check and r.returncode not in (0,):
        # stdout too: mkvmerge/mkvextract print their errors there, not on stderr
        raise RuntimeError(f"{os.path.basename(args[0])} failed ({r.returncode}): {(r.stderr or r.stdout or '')[-1500:]}")
    return r


def write_json(path, value, **how):
    """Whole or not at all: a power cut in the middle must not leave half a file under the real name."""
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(value, fh, **{"indent": 1, **how})
        fh.flush(); os.fsync(fh.fileno())
    for left in range(50, -1, -1):
        try:
            return os.replace(path + ".tmp", path)
        except PermissionError:   # Windows: somebody is reading it right now
            if not left:
                raise
            time.sleep(0.1)


def settle(path):
    """Wait until the disk really has the file, before a name says that it is finished."""
    with open(path, "r+b") as fh:
        os.fsync(fh.fileno())


def place(made, out):
    """Give a finished file its final name, never over another file. made is ours and disappears."""
    if os.path.lexists(out):
        raise FileExistsError(f"there is already a file at {out}")
    try:
        if os.name == "nt":
            os.rename(made, out)   # refuses if out exists
        else:
            os.link(made, out); os.remove(made)
        return
    except FileExistsError:
        raise
    except OSError:   # another disk, or one without hard links
        if os.stat(made).st_dev == os.stat(os.path.dirname(out)).st_dev:
            os.close(os.open(out, os.O_CREAT | os.O_EXCL))   # take the name first: here rename() would write over anybody's
            os.replace(made, out)
            return
    part = out + ".firmament.part"   # ours alone: what a cut left there is written again
    with open(made, "rb") as a, open(part, "wb") as b:
        shutil.copyfileobj(a, b, 1 << 24)
        b.flush(); os.fsync(b.fileno())
    place(part, out)
    os.remove(made)


def mkv_json(path):
    """mkvmerge -J (identification) of a file as a dict."""
    return json.loads(run([MKVMERGE, "-J", path]).stdout.lstrip("﻿"))


def probe(path, *extra):
    r = run([FFPROBE, "-v", "error", *extra, "-of", "json", path])
    return json.loads(r.stdout or "{}")


def video_info(path):
    """fps (float), frame duration, first DECODED frame pts and basic stream info of the first video stream."""
    d = probe(path, "-select_streams", "v:0", "-show_streams", "-show_format")
    s = d["streams"][0]
    num, den = (int(x) for x in s["r_frame_rate"].split("/"))
    fps = num / den
    # First decoded frame pts: VC-1/H.264 with B-frames often start at 1 frame (e.g. 0.042 s), not 0.
    f = probe(path, "-select_streams", "v:0", "-read_intervals", "%+#3",
              "-show_entries", "frame=best_effort_timestamp_time")
    ts = [float(x["best_effort_timestamp_time"]) for x in f.get("frames", []) if x.get("best_effort_timestamp_time")]
    if not ts:
        raise RuntimeError(f"{path}: no frame decoded from the first 3 video packets: check the start of the file by hand")
    first = min(ts)
    return dict(fps=fps, fps_str=s["r_frame_rate"], fdur=den / num, first_pts=first,
                width=s.get("width"), height=s.get("height"), codec=s.get("codec_name"),
                pix_fmt=s.get("pix_fmt"), duration=float(d["format"]["duration"]),
                lang=(s.get("tags") or {}).get("language", "und"),
                color_transfer=s.get("color_transfer"))


def dovi_profile(stream):
    """Dolby Vision profile of an ffprobe stream, or None."""
    return next((d.get("dv_profile") for d in stream.get("side_data_list", []) if "DOVI" in d.get("side_data_type", "")), None)


def source_tags(path):
    """Filter that says BT.709 on an HD source that does not say its matrix, or "". Without it FFmpeg 8 takes it for BT.601
    and changes the colours when the output asks for BT.709; VMAF did not see it because its reference was changed too.
    An SD source without tags usually is BT.601: there the conversion is right."""
    s = probe(path, "-select_streams", "v:0", "-show_streams")["streams"][0]
    unknown = lambda key: s.get(key) in (None, "unknown", "unspecified")
    if not unknown("color_space") or not unknown("color_transfer") and s["color_transfer"] != "bt709":
        return ""
    if (s.get("height") or 0) < 720 and (s.get("width") or 0) < 1280:
        return ""
    return "setparams=" + ":".join(f"{name}=bt709" for name, key in (
        ("colorspace", "color_space"), ("color_primaries", "color_primaries"), ("color_trc", "color_transfer")) if unknown(key))


def hdr_info(path):
    """HDR10 static metadata of the first video frame, or None for SDR (no PQ transfer).
    libx265 does not carry Dolby Vision / HDR10+ over by itself: encode.py re-injects the source DV RPU
    (dovi_* below, profile 8.1); HDR10+ is dropped."""
    s = probe(path, "-select_streams", "v:0", "-show_streams")["streams"][0]
    if dovi_profile(s) == 5:   # its picture is in a colour space of its own (IPT): without its metadata the colours are false
        raise RuntimeError("Dolby Vision profile 5 source: it has no HDR10 or SDR picture to encode, these tools do not support it")
    if s.get("color_transfer") != "smpte2084":
        if s.get("color_transfer") == "arib-std-b67":
            raise RuntimeError("HLG source: not supported by these tools yet")
        return None
    # %+#16, not %+#1: open-GOP starts (a UHD anime film: 3 leading packets) decode to no frame, so the first
    # packet alone gives no side data. The frames read are the first decoded ones: all carry the same static metadata.
    f = probe(path, "-select_streams", "v:0", "-read_intervals", "%+#16", "-show_frames", "-show_entries", "frame=side_data_list")
    sd = {d["side_data_type"]: d for fr in f.get("frames", []) for d in fr.get("side_data_list", [])}
    md, cll = sd.get("Mastering display metadata"), sd.get("Content light level metadata")
    if not md:
        raise RuntimeError("PQ source without mastering display metadata: check it by hand")
    val = lambda k: (lambda n, d: int(n) / int(d))(*md[k].split("/"))
    xy = {c: (val(f"{c}_x"), val(f"{c}_y")) for c in ("red", "green", "blue", "white_point")}
    lum = (val("max_luminance"), val("min_luminance"))   # cd/m2
    dovi = any("DOVI" in d.get("side_data_type", "") for d in s.get("side_data_list", []))
    plus = any("2094-40" in k for k in sd)
    return dict(xy=xy, lum=lum, maxcll=int(cll["max_content"]) if cll else 0, maxfall=int(cll["max_average"]) if cll else 0,
                chroma_loc=s.get("chroma_location") or "left", dovi=dovi, hdr10plus=plus)


# x265 chromaloc / mkvmerge --chroma-siting for the chroma_location names ffprobe reports
_CHROMA = {"left": (0, "1,2"), "center": (1, "2,2"), "topleft": (2, "1,1"), "top": (3, "2,1")}


def x265_color(hdr):
    """x265 colour/HDR params: BT.709 for SDR (BD sources often lack tags), HDR10 pass-through otherwise."""
    if not hdr:
        return X265_BT709
    p = lambda c, k: round(hdr["xy"][c][k] * 50000)                 # x265 units: 0.00002 (chroma), 0.0001 cd/m2
    md = (f"G({p('green', 0)},{p('green', 1)})B({p('blue', 0)},{p('blue', 1)})R({p('red', 0)},{p('red', 1)})"
          f"WP({p('white_point', 0)},{p('white_point', 1)})L({round(hdr['lum'][0] * 10000)},{round(hdr['lum'][1] * 10000)})")
    return (f"colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited:chromaloc={_CHROMA[hdr['chroma_loc']][0]}:"
            f"master-display={md}:max-cll={hdr['maxcll']},{hdr['maxfall']}:hdr10=1:hdr10-opt=1:repeat-headers=1")


def svtav1_color(hdr):
    """SVT-AV1 colour/HDR10 params. Same metadata as x265_color but SVT takes FLOATS (x265: integer units).
    ffmpeg also forwards the source's mastering/CLL side data to SVT (it wins over these): both carry the same values."""
    if not hdr:
        return "color-primaries=1:transfer-characteristics=1:matrix-coefficients=1:color-range=0"
    xy = lambda c: f"({hdr['xy'][c][0]:g},{hdr['xy'][c][1]:g})"
    md = f"G{xy('green')}B{xy('blue')}R{xy('red')}WP{xy('white_point')}L({hdr['lum'][0]:g},{hdr['lum'][1]:g})"
    # AV1 can only signal left (vertical) or topleft (colocated) chroma siting
    pos = {"left": "left", "topleft": "topleft"}.get(hdr["chroma_loc"], "unknown")
    return (f"color-primaries=9:transfer-characteristics=16:matrix-coefficients=9:color-range=0:"
            f"chroma-sample-position={pos}:mastering-display={md}"
            + (f":content-light={hdr['maxcll']},{hdr['maxfall']}" if hdr["maxcll"] else ""))


def ffmpeg_color(hdr):
    """Matching ffmpeg output colour tags (the container/VUI must agree with the x265 params)."""
    if not hdr:
        return ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    return ["-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
            "-color_range", "tv", "-chroma_sample_location", hdr["chroma_loc"]]


def mkvmerge_color(hdr, tid=0):
    """mkvmerge colour + HDR10 mastering metadata for the video track (players read these, not only the SEI)."""
    t = f"{tid}:"
    if not hdr:
        return ["--color-matrix-coefficients", t + "1", "--color-primaries", t + "1",
                "--color-transfer-characteristics", t + "1", "--color-range", t + "1"]
    xy = hdr["xy"]
    return ["--color-matrix-coefficients", t + "9", "--color-primaries", t + "9",
            "--color-transfer-characteristics", t + "16", "--color-range", t + "1",
            "--chroma-siting", t + _CHROMA[hdr["chroma_loc"]][1],
            "--chromaticity-coordinates", t + ",".join(f"{v:g}" for c in ("red", "green", "blue") for v in xy[c]),
            "--white-colour-coordinates", t + ",".join(f"{v:g}" for v in xy["white_point"]),
            "--max-luminance", t + f"{hdr['lum'][0]:g}", "--min-luminance", t + f"{hdr['lum'][1]:g}",
            *(["--max-content-light", t + str(hdr["maxcll"]), "--max-frame-light", t + str(hdr["maxfall"])]
              if hdr["maxcll"] else [])]


def crop_idet(src, points):
    """(Counter of the crop cropdetect settles on at each point, interlaced frames, progressive frames) over 20 s per point."""
    # limit as a fraction (= 24 on 8-bit, scaled to the bit depth). An absolute 24 on a 10-bit source is below black (64):
    # A 4K anthology reported "no crop" on a letterboxed film.
    crops, inter, prog = collections.Counter(), 0, 0
    for t in points:
        r = run([FFMPEG, "-hide_banner", "-ss", fmt(t), "-i", src, "-t", "20", "-map", "0:v:0",
                 "-vf", "cropdetect=limit=0.094:round=2:reset=0,idet", "-an", "-sn", "-f", "null", "-"], check=False)
        c = re.findall(r"crop=(\d+:\d+:\d+:\d+)", r.stderr)
        if c: crops[c[-1]] += 1
        m = re.findall(r"Multi frame detection: TFF:\s*(\d+) BFF:\s*(\d+) Progressive:\s*(\d+)", r.stderr)
        if m:
            tff, bff, p = map(int, m[-1]); inter += tff + bff; prog += p
    return crops, inter, prog


def frame_stats(src, crop=None, ss=None, t=None, keyframes=False):
    """[(pts_time, mean luma, SI, TI)] on 270p 8-bit frames (ffmpeg signalstats + siti; siti is 8x slower at 480p): every frame of a window, or
    only the keyframes of the whole file (their TI means nothing: they are seconds apart)."""
    vf = (f"crop={crop}," if crop else "") + "scale=-2:270:flags=fast_bilinear,format=yuv420p,siti,signalstats,metadata=print:file=-"
    r = run([FFMPEG, "-hide_banner", "-v", "error", *(["-skip_frame", "nokey"] if keyframes else []),
             *(["-ss", fmt(ss), "-t", fmt(t)] if ss is not None else []), "-i", src, "-map", "0:v:0", "-vf", vf,
             "-fps_mode", "passthrough", "-f", "null", "-"])
    g = lambda k, blk: float(re.search(k + r"[:=]([\d.]+)", blk).group(1))
    return [(g("pts_time", b), g("YAVG", b), g(r"siti\.si", b), g(r"siti\.ti", b)) for b in r.stdout.split("frame:")[1:]]


def count_packets(path):
    # json, not csv: HDR streams carry a side_data_list that csv prints as extra empty fields ("48,")
    d = probe(path, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets")
    return int(d["streams"][0]["nb_read_packets"])


def frame_times(path):
    """When each frame is shown, in order. Frame N is not at N / fps where the source has a jump. Reads the whole file."""
    d = probe(path, "-select_streams", "v:0", "-show_entries", "packet=pts_time")
    return sorted(float(p["pts_time"]) for p in d["packets"] if "pts_time" in p)


def exact_times(times, fdur):
    """Whole-ms times put back on the frame grid (ms), so that mkvmerge --timestamps still knows the real frame rate.
    A jump, or a time that is not on the grid, begins a new grid there: it is kept."""
    out, start = [], None
    for t in times:
        if start is None or abs(start + round((t - start) / fdur) * fdur - t) > 1.1:
            start = t
        out.append(start + round((t - start) / fdur) * fdur)
    return out


# --- Dolby Vision (profile 8.1 out). Flow (encode.py): source RPU -> drop the RPUs of leading packets that decode
# to no frame -> inject into the x265 bitstream -> MKV. Checked on 4K samples (2026-11-11): count equal, L5 0,
# DV config record P8.1 in the MKV, RPU L1 avg vs measured luma aligned at lag 0 (corr 0.6, +-1..4 frames ~0). ---
def dovi_extract(path, out, crop=False):
    """RPU of the first video track of an MKV/HEVC file -> out (binary). Mode 2 = profile 8.1 (P7 MEL/FEL sources too:
    the enhancement layer is not kept). crop=True sets the L5 active-area offsets to 0: right when the encode crops
    exactly the letterbox the RPU describes."""
    import tempfile
    ff = subprocess.Popen([FFMPEG, "-v", "error", "-i", path, "-map", "0:v:0", "-c", "copy", "-bsf:v", "hevc_mp4toannexb",
                           "-f", "hevc", "-"], stdout=subprocess.PIPE)
    with tempfile.TemporaryFile() as msg:
        d = subprocess.Popen([DOVI_TOOL, "-m", "2", *(["-c"] if crop else []), "extract-rpu", "-", "-o", out],
                             stdin=subprocess.PIPE, stdout=msg, stderr=msg)
        try:
            _copy_hevc_params_first(ff.stdout, d.stdin)
            d.stdin.close()
        except OSError:   # dovi_tool exited early: its message and return code below say why
            pass
        d.wait()
        ff.stdout.close()
        msg.seek(0)
        err = msg.read().decode("utf-8", "replace")
    if ff.wait() or d.returncode:
        raise RuntimeError(f"dovi_tool extract-rpu failed ({ff.returncode}/{d.returncode}): {err[-800:]}")


def _copy_hevc_params_first(src, dst, limit=64 << 20):
    """Copy an Annex B HEVC stream, moving the first VPS/SPS/PPS set in front when slices come before it.
    A remux that starts on a non-IRAP picture (a UHD film: 1 AU of slices, then the first IRAP with the parameter sets)
    gives hevc_mp4toannexb nothing to prepend and dovi_tool stops with "Invalid PPS index". The prepended NALs are
    not pictures: the RPU count stays one per source packet (one film: 723 RPUs for 723 packets, 720 decoded frames)."""
    buf = b""
    while len(buf) < limit:
        c = src.read(1 << 20)
        if not c:
            break
        buf += c
        st = [m.start() for m in re.finditer(rb"\x00\x00\x01", buf)]
        types = [(buf[s + 3] >> 1) & 0x3F for s in st if s + 3 < len(buf)]
        if 32 in types:
            i = types.index(32)
            j = i
            while j < len(types) and types[j] in (32, 33, 34):
                j += 1
            if j < len(st):   # the NAL after the PPS has started, so the parameter sets are complete
                if any(t < 32 for t in types[:i]):   # slices first: put the parameter sets in front of them
                    buf = b"\x00" + buf[st[i]:st[j]].rstrip(b"\x00") + buf
                break
    dst.write(buf)
    while True:
        c = src.read(1 << 20)
        if not c:
            break
        dst.write(c)


def dovi_summary(rpu):
    """(frame count, summary text) of a binary RPU."""
    s = run([DOVI_TOOL, "info", "-i", rpu, "-s"]).stdout
    return int(re.search(r"Frames: (\d+)", s).group(1)), s


def dovi_l1_avg(rpu, csv_path):
    """Per-frame L1 avg_pq (12-bit PQ) of a binary RPU, in frame order."""
    run([DOVI_TOOL, "export", "-i", rpu, "-l", f"level1={csv_path}"])
    rows = open(csv_path, encoding="utf-8").read().split()[1:]
    return [int(r.split(",")[3]) for r in rows]


def fmt(x, nd=3):
    return f"{x:.{nd}f}"


def vmaf_pairs(dist, ref, crop=None, ss=None, t=None, ref_ss=None, log="vmaf.json", threads=16):
    """VMAF of dist vs ref, frames paired by ORDER (setpts=N). Only valid when both start on the same frame:
    use ss/ref_ss (timestamp seeks) for windows. log must be a RELATIVE path (':' breaks the filter)."""
    # -seek_timestamp 1: -ss is an ABSOLUTE timestamp. Without it ffmpeg offsets -ss by each file's start_time,
    # which cancels a constant A/V offset between the files and hides exactly the bug we want to catch.
    # AV1 dist: full build (dav1d; the essentials build would decode with slow libaom). Same libvmaf + model in both
    # builds (checked 2026-10-19: identical scores), so x265 and AV1 results are comparable.
    av1 = probe(dist, "-select_streams", "v:0", "-show_entries", "stream=codec_name")["streams"][0]["codec_name"] == "av1"
    a = [FFMPEG_FULL if av1 else FFMPEG, "-hide_banner", "-v", "error"]
    if ss is not None: a += ["-seek_timestamp", "1", "-ss", fmt(ss)]
    if t is not None: a += ["-t", fmt(t)]
    a += ["-i", dist]
    if ref_ss is not None or ss is not None: a += ["-seek_timestamp", "1", "-ss", fmt(ref_ss if ref_ss is not None else ss)]
    if t is not None: a += ["-t", fmt(t)]
    a += ["-i", ref]
    c = f"crop={crop}," if crop else ""
    tags = source_tags(ref)
    # one time base for both: with each file's own, the same N rounds to different times and frames pair one off
    lav = (f"[0:v]format=yuv420p10le,settb=1/1000,setpts=N*40[d];"
           f"[1:v]{tags and tags + ','}{c}format=yuv420p10le,settb=1/1000,setpts=N*40[r];"
           f"[d][r]libvmaf=n_threads={threads}:log_fmt=json:log_path={log}")
    run(a + ["-lavfi", lav, "-an", "-sn", "-f", "null", "-"])
    d = json.load(open(log, encoding="utf-8"))
    v = [f["metrics"]["vmaf"] for f in d["frames"]]
    s = sorted(v)
    hm = len(v) / sum(1.0 / (x + 1) for x in v) - 1 if v else 0   # same definition as libvmaf pool=harmonic_mean
    return dict(frames=len(v), hmean=hm, mean=sum(v) / len(v) if v else 0, p1=s[len(s) // 100] if v else 0,
                min=s[0] if v else 0, per_frame=v)


def vmaf_note(width, hdr):
    """What a VMAF number does not say by itself here. Empty for an SDR picture up to 1080p."""
    why = [*(["the model is the 1080p one"] if width > 2560 else []), *(["it runs on PQ values, not made for HDR"] if hdr else [])]
    return f"NOTE: VMAF on this picture compares encodes of the same source, it is not an absolute mark ({'; '.join(why)})" if why else ""


def ssimu2(dist, ref, crop=None, window=120):
    """SSIMULACRA2 of dist vs ref with FFVship (GPU, ffms2 decoding). ffms2 can pair the files one frame off where
    ffmpeg does not (a source cut with 1 leading undecodable packet: a 4K sample -> -1), so the frame offset is
    MEASURED first on a window (best mean of -4..+4, error at the edge), then the whole file runs at that offset.
    Returns mean, p5 (5th percentile), min, the offset and the window means (best clearly above the rest = aligned)."""
    cr = []
    if crop:
        w, h, x, y = (int(v) for v in crop.split(":"))
        ri = video_info(ref)
        cr = ["--cropLeftSource", str(x), "--cropRightSource", str(ri["width"] - w - x),
              "--cropTopSource", str(y), "--cropBottomSource", str(ri["height"] - h - y)]

    def go(off, start=None, end=None):
        js = os.path.abspath("ssimu2.json")
        run([FFVSHIP, "-s", ref, "-e", dist, "-m", "SSIMULACRA2", *cr, "--encoded-offset", str(off), "--cache-index",
             "--json", js, *(["--start", str(start), "--end", str(end)] if start is not None else [])])
        return [f[0] for f in json.load(open(js, encoding="utf-8"))]

    st = min(240, count_packets(dist) // 4)
    win = {off: (lambda v: sum(v) / len(v))(go(off, st, st + window)) for off in range(-4, 5)}
    best = max(win, key=win.get)
    if abs(best) == 4:
        raise RuntimeError(f"SSIMULACRA2: best frame offset {best} is at the edge of the search, check alignment: {win}")
    v = go(best)
    s = sorted(v)
    return dict(mean=sum(v) / len(v), p5=s[len(s) // 20], min=s[0], frames=len(v), offset=best, window=win)


def log(msg, path=None):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
