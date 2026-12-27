"""Build a synthetic, non-executable workspace in an empty directory."""
import argparse
import math
import os
from pathlib import Path
import random
import struct
import time
import zlib

from .base import read, write
from .sky import metrics


def chart(seed, steps=None):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))

    # Grayscale source, quantized copy and amplified difference; or two copies, in steps of these.
    rows = bytearray()
    for y in range(240):
        line = bytes(int(112 + 80*math.sin(x/35+seed)*math.cos(y/45)
                         + 20*math.sin(x*x/500+y/8)) for x in range(320))
        rows.extend(b"\0" + line + (b"".join(bytes(x - x % s for x in line) for s in steps) if steps
                                    else bytes(x & 248 for x in line) + bytes((x % 8)*28 for x in line)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 960, 240, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def crops(job, rank="crops", count=20):
    rows = ["Worst window per frame"]
    for i in range(count):
        name = f"{rank}_{i+1:02}_{i*4+.5:05.1f}min_x12_y32.png"
        write(job / "crops" / name, chart(i))
        rows.append(f"{12-i*.4:.2f} {'dark' if i%4 == 0 else 'normal'} {name}")
    write(job / "crops" / f"{rank}.txt", "\n".join(rows).encode())


def pair(job, first, second):
    """The same pictures with two CRFs: the second one keeps fewer levels of grey."""
    rank = f"crops_pair_crf{first}_crf{second}"
    rows = ["Worst windows of both CRFs"]
    for i in range(12):
        name = f"{rank[6:]}_{(4, 27, 58)[i % 3]*60}_{i // 3 + 1}a_x12_y32.png"
        write(job / "crops" / name, chart(i, (4, 24)))
        rows.append(f"{12-i*.4:.2f} {'dark' if i%4 == 0 else 'normal'} {8-i*.3:.2f} {12-i*.4:.2f} {name}")
    write(job / "crops" / f"{rank}.txt", "\n".join(rows).encode())


def measured(job, n, seed):
    rng = random.Random(seed)
    scores = []
    with (job / "vmaf_full_frames.json").open("w", encoding="utf8") as file:
        file.write('{"version":"demo","fps":127.8,"frames":[\n')
        for i in range(n):
            motion = abs(math.sin(i/520+seed))**6 * 15 + rng.random()
            score = 95.7 + min(5, motion*.6) + rng.gauss(0, .8) - (2.8 if seed == 7 else 0)
            if (i+seed*79) % 7391 < 43:
                score -= rng.uniform(6, 20)
            score = round(min(100, score), 5)
            scores.append(score)
            if i:
                file.write(",\n")
            file.write('{"frameNum":%d,"metrics":{"vmaf":%s,"integer_motion2":%.4f,'
                       '"integer_vif_scale0":%.4f}}' % (i, score, motion, rng.uniform(.55, .97)))
        file.write('],"pooled_metrics":{},"aggregate_metrics":{}}')
    summary = metrics(scores)
    blocks = [scores[i:i+43200] for i in range(0, n, 43200)]
    write(job / "vmaf_full.json", dict(summary, per_30min=[sum(b)/len(b) for b in blocks]))
    return summary


def build(root, audio=False):
    root = root.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("Tria una carpeta buida.")
    for name in ("jobs", "entrada", "sortida"):
        (root / name).mkdir(parents=True)
    jobs = root / "jobs"

    def film(job, n=None, seed=0, hdr=False):
        name = f"{series.name} {job.name}" if job.parent.name == "episodes" else job.name
        src = root / "entrada" / (series.name if name != job.name else "") / (name+".mkv")
        out = root / "sortida" / (name+".mkv")
        src.parent.mkdir(exist_ok=True)
        src.touch()
        if n:
            out.touch()
        write(job / "job.json", dict(source=str(src), output=str(out), profile="anim2d" if seed else "film",
                                     crf=19, fps=24, width=3840 if hdr else 1920, hdr=hdr))
        if n:
            write(job / "encode_state.json", dict(total_frames=n, frames_per_chunk=21600, dolby_vision=hdr))
            write(job / "verify_result.json", dict(packets_src=n, packets_enc=n, alignment_bad=0,
                                                   dolby_vision_bad=0 if hdr else None))
            if not seed:
                crops(job)
            if not hdr:
                return measured(job, n, seed)

    series = jobs / "Cartes de Tramuntana"
    film(jobs / "El far de les hores", 144000)
    film(jobs / "La neu de juliol", 134400, hdr=True)
    write(series / "series.json", dict(expected=12, source_dir=str(root / "entrada" / series.name), job=dict(profile="anim2d", crf=19), vmaf_target=95))
    rows = []
    for i in range(1, 13):
        ep = f"S01E{i:02}"
        stats = film(series / "episodes" / ep, 32000 + 137*i, i)
        rows.append(dict(stats, ep=ep, hours=.62+i/100, size_gb=.86+i/100))
    write(series / "series_summary.json", rows)
    cal = jobs / "Òrbita de sal"
    film(cal)
    write(cal / "job.json", dict(read(cal / "job.json"), crf=None))
    picks = [dict(t=m*60, role=r, kbps=kb, luma=l, si=40, ti=20, score=.8)
             for m, r, kb, l in [(4, "moviment", 24500, 82), (27, "detall", 20100, 99), (58, "fosca", 8000, 23)]]
    write(cal / "samples/scenes.json", dict(source=cal.name + ".mkv", picks=picks, duration=5400, step=60, seconds=60, n=3,
                                          kbps=[10000+round(5000*math.sin(i)) for i in range(90)]))
    rows = []
    for crf in (18, 19, 20, 21):
        for i, pick in enumerate(picks):
            value = 97.4 - (crf-18)*.9 - i*.5 - (1 if i == 2 else 0)
            rows.append(dict(minute=pick["t"]//60, set="film", crf=crf, hmean=value, p1=value-4, min=value-9,
                             size=.56-.07*(crf-18), seconds=155, fps=9.3, encoder="x265", target=95,
                             ssimu2=None, ssimu2_p5=None))
    write(cal / "samples/calibrate_results.json", rows)
    crops(cal, "crops_samples_crf19", 12)
    pair(cal, 19, 20)
    failed = jobs / "El pont invisible"
    film(failed)
    write(failed / "samples/scenes.json", dict(read(cal / "samples/scenes.json"), source=failed.name + ".mkv"))
    write(failed / "samples/calibrate_results.json", rows)
    crops(failed, "crops_samples_crf19", 12)
    write(failed / "encode.log", b"[12:10:02] Source film: 24 fps, first frame 0s, 6 chunks x 21600 frames\n"
                                 b"[14:02:44] Chunk 3/6: frames 43200-64799\n[15:20:01] ERROR: ffmpeg failed on chunk 2\n")
    for name in ("chunk_000.mkv", "chunk_001.mkv"):
        write(failed / "chunks" / name, b"")
    write(failed / "auto.log", b"[15:20:01] ERROR: encode failed, stopping\n")
    cut = jobs / "La vall dels ecos"
    film(cut)
    write(cut / "samples/scenes.json", dict(read(cal / "samples/scenes.json"), source=cut.name + ".mkv"))
    write(cut / "samples/calibrate_results.json", rows)
    crops(cut, "crops_samples_crf19", 12)
    write(cut / "encode.log", b"[23:10:02] Source film: 24 fps, first frame 0s, 6 chunks x 21600 frames\n[01:02:44] Chunk 4/6: frames 64800-86399\n")
    write(cut / "chunks/progress.txt", b"frame=9120\nfps=8.9\nprogress=continue\n")
    for path in (cut / "encode.log", cut / "chunks/progress.txt"):
        os.utime(path, (time.time() - 3 * 86400,) * 2)
    log = b"[10:00:00] Source film: 24 fps, first frame 0s, 6 chunks x 21600 frames\n[10:00:01] Chunk 4/6: frames 64800-86399\nframe= 9120 fps=8.9\r[hevc @ 0000] CABAC_MAX_BIN : 7\n"
    write(cut / "lab_runs/a.log", log)
    write(cut / "lab_runs/a.json", dict(id="a", tool="encode", log="lab_runs/a.log", start=time.time() - 4 * 86400, code=None, stopped=True))
    if audio:
        # A simulated live encode would block the workshop's first run.
        audio_files(root / "entrada")
        return
    active = jobs / "Les illes de vidre"
    film(active)
    write(active / "encode.log", b"[15:33:44] Source film: 24 fps, first frame 0s, 6 chunks x 21600 frames\n"
          b"[16:22:05] Chunk 3/6: frames 43200-64799\n")
    write(active / "chunks/progress.txt", b"frame=14210\nfps=8.6\nprogress=continue\n")


def audio_files(folder, seconds=360, delay=.842, gap=2.4):
    import numpy as np
    import subprocess
    from .audiojob import FFMPEG

    rate = 24000
    rng = np.random.default_rng(2026)
    sound = np.zeros(seconds*rate, dtype=float)
    t = np.arange(rate)/rate
    for i, block in enumerate(sound.reshape(seconds, rate)):
        level = .15 + .85*math.sin(i/17)**2
        note = rng.choice([110, 147, 165, 220, 247, 294, 330])
        block[:] = level*np.sin(np.pi*t)**2*(.12*np.sin(math.tau*note*t)+.06*np.sin(math.tau*1.5*note*t))
        for _ in range(rng.integers(1, 5)):
            u = t-rng.uniform(.02, .83)
            hit = np.maximum(0, u)
            env = (1-np.exp(-500*hit))*np.exp(-rng.uniform(6, 40)*hit)
            noise = np.convolve(rng.standard_normal(rate), np.ones(8)/4, "same")
            block += level*env*(.23*noise+.15*np.sin(math.tau*rng.uniform(80, 980)*u))

    title = "La balena de vidre (2026) "
    for lang, suffix, pitch in [("jpn", "[Remux-1080p][JA]", 132), ("cat", "[WEB-DL][CA]", 193)]:
        mix = sound.copy()
        for block in mix.reshape(seconds, rate):
            phase = math.tau*(pitch+rng.uniform(-18, 18))*t+2*np.sin(29*t)
            block += .065*np.sin(phase)*np.sin(math.pi*t)**2*np.sin(12*t)**2
        if lang == "cat":
            cut = len(mix)//2
            mix = np.r_[np.zeros(round(rate*delay)), mix[:cut], mix[cut+round(rate*gap):]]
        subprocess.run([FFMPEG, "-v", "error", "-n", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-",
                        "-f", "lavfi", "-i", "color=c=0x102742:s=320x180:r=5", "-shortest", "-map", "1:v",
                        "-map", "0:a", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "flac",
                        "-metadata:s:a:0", "language="+lang, folder / (title+suffix+".mkv")],
                       input=(mix.clip(-1, 1)*32000).astype("<i2").tobytes(), check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--audio", action="store_true")
    args = parser.parse_args()
    try:
        build(args.directory, args.audio)
    except ValueError as exc:
        parser.error(str(exc))
