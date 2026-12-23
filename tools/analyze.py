"""Analyze a source before encoding (read-only).
usage: python analyze.py SOURCE [--darkness]
Prints tracks, crop, interlacing, color/HDR, source defects (defects.py), grain estimate and (optional) darkness profile."""
import argparse, json, re, sys
from common import *

ap = argparse.ArgumentParser()
ap.add_argument("source")
ap.add_argument("--darkness", action="store_true", help="luma profile over all keyframes (~3-4 min)")
a = ap.parse_args()
src = a.source

# --- Tracks (mkvmerge knows names/flags/BPS better than ffprobe) ---
j = mkv_json(src)
print(f"\n== {src}")
print(f"duration {int(j['container']['properties'].get('duration', 0)) / 1e9 / 60:.1f} min")
for t in j["tracks"]:
    p = t["properties"]
    extra = p.get("pixel_dimensions") or (f"{p.get('audio_channels')}ch {p.get('audio_sampling_frequency')}Hz" if t["type"] == "audio" else "")
    bps = p.get("tag_bps")
    print(f"  #{t['id']} {t['type']:<9} {t['codec']:<22} {p.get('language', ''):<4} default={str(p.get('default_track')):<5} "
          f"forced={str(p.get('forced_track')):<5} {extra:<12} {(str(round(int(bps)/1000)) + ' kb/s') if bps else '':<11} {p.get('track_name', '')}")
print(f"  chapters: {sum(c.get('num_entries', 0) for c in j.get('chapters', []))}  attachments: {len(j.get('attachments', []))}")

vi = video_info(src)
print(f"\n== Video: {vi['codec']} {vi['width']}x{vi['height']} {vi['pix_fmt']} {vi['fps']:.3f} fps, first decoded frame pts {vi['first_pts']:.3f} s")
hdr = vi["color_transfer"] in ("smpte2084", "arib-std-b67")
print(f"  color_transfer={vi['color_transfer']}  HDR={hdr}  (no tags on BD SDR is normal -> tag BT.709 when encoding)")
if hdr and dovi_profile(probe(src, "-select_streams", "v:0", "-show_streams")["streams"][0]) != 5:   # defects.py says it
    h = hdr_info(src)
    print(f"  HDR10: mastering {h['lum'][0]:g}/{h['lum'][1]:g} nits, MaxCLL/MaxFALL {h['maxcll']}/{h['maxfall']}, chroma {h['chroma_loc']}"
          f"{'  DOLBY VISION present (x265: RPU kept as profile 8.1; SVT-AV1: HDR10 only)' if h['dovi'] else ''}"
          f"{'  HDR10+ present: it is dropped' if h['hdr10plus'] else ''}"
          " -> encode.py keeps HDR10 automatically")
    print("  NOTE: grain PSNR / darkness below are measured on PQ code values: not comparable with SDR sources")

dur = vi["duration"]
points = [dur * x for x in (0.1, 0.25, 0.4, 0.55, 0.7, 0.85)]

# --- Crop (several points, must agree) + interlacing ---
crops, inter, prog = crop_idet(src, points)
idet = dict(interlaced=inter, progressive=prog)
print(f"\n== Crop per point: {dict(crops)}")
if len(crops) == 1:
    print(f"  -> consistent crop: {next(iter(crops))}")
else:
    print("  -> crop NOT consistent (variable aspect ratio?): check manually, prefer the largest")
tot = sum(idet.values()) or 1
print(f"== Interlacing: {idet['interlaced']}/{tot} interlaced frames -> {'DEINTERLACE NEEDED' if idet['interlaced'] / tot > 0.05 else 'progressive'}")

# --- Source defects with a simple fix: colour tags, levels/range, chroma shift (defects.py) ---
import defects
defects.report(src, crops.most_common(1)[0][0] if len(crops) == 1 else None)

# --- Grain estimate: PSNR between frame and its denoised version (lower = more grain) ---
best = crops.most_common(1)[0][0] if crops else None
g = []
for t in points[1::2]:
    r = run([FFMPEG, "-hide_banner", "-ss", fmt(t), "-i", src, "-frames:v", "240", "-map", "0:v:0", "-vf",
             (f"crop={best}," if best else "") + "split[a][b];[b]hqdn3d=4:3:6:4.5[d];[a][d]psnr", "-f", "null", "-"], check=False)
    m = re.findall(r"average:([\d.]+)", r.stderr)
    if m: g.append(float(m[-1]))
if g:
    avg = sum(g) / len(g)
    level = "heavy" if avg < 41 else "moderate/fine" if avg < 47 else "low/clean"
    print(f"== Grain PSNR vs denoised: {', '.join(f'{x:.1f}' for x in g)} dB -> {level} grain "
          f"(a grainy 35 mm film = 45.3: fine grain, expensive)")

# --- Darkness profile (keyframes only) ---
if a.darkness:
    y = [f[1] for f in frame_stats(src, best, keyframes=True)]
    if y:
        y.sort()
        print(f"== Darkness ({len(y)} keyframes): median YAVG {y[len(y)//2]:.0f} | <60: {sum(x < 60 for x in y)/len(y):.0%} "
              f"| <80: {sum(x < 80 for x in y)/len(y):.0%}  (dark film -> aq-mode=3, 10-bit)")
print()
