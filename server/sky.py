import hashlib
import json
import math
import os
import re
import struct
import threading
from concurrent.futures import ThreadPoolExecutor

from .base import Error, ident, read, safe, write
from .system import priority


def metrics(values):
    ordered = sorted(values)
    n = len(values)
    return dict(frames=n, hmean=n / sum(1.0 / (x + 1) for x in values) - 1,
                mean=sum(values) / n, p1=ordered[n // 100], min=ordered[0])


def windows(scores, fps, target):
    if target is None:
        return []
    known, fps = fps, fps or 24  # Without a rate, group by frames and give no time.
    groups = []
    end = -math.inf
    for i, score in enumerate(scores):
        if i < fps or i >= len(scores) - fps or score is None or score >= target:
            continue
        if i - end - 1 > fps:
            groups.append([i, i, i, score, 0])
        row = groups[-1]
        row[1] = end = i
        row[4] += 1
        if score < row[3]:
            row[2:4] = [i, score]
    return [dict(frame=i, t=i / fps if known else None, len=b-a+1, vmaf=v,
                 **{"from": a, "to": b, "low": n})
            for a, b, i, v, n in sorted(groups, key=lambda g: g[3])]


def convert(raw, count):
    # Decode one complete document so truncated writes never become generations.
    frames = json.loads(raw)["frames"]
    if not frames or len(frames) != count:
        raise ValueError
    data = bytearray(count * 4)
    scores = []
    for i, frame in enumerate(frames):
        if frame["frameNum"] != i:
            raise ValueError
        m = frame["metrics"]
        v = m.get("vmaf")
        if v is not None and not 0 <= v <= 100:
            raise ValueError
        scores.append(v)
        motion = min(255, round(35 * math.log2(1 + m["integer_motion2"])))
        detail = round(255 * min(1, max(0, (m["integer_vif_scale0"] - .4) / .6)))
        struct.pack_into("<HBB", data, 4*i, 65535 if v is None else round(v*600), motion, detail)
    return bytes(data), scores


def stamp(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns


def video_fps(job):
    config = read(safe(job, job / "job.json"), {})
    if config.get("fps"):
        return config["fps"]
    state = read(safe(job, job / "encode_state.json"), {})
    times = state.get("boundaries_s") or []
    if len(times) >= 2 and times[1] > times[0]:
        return state["frames_per_chunk"] / (times[1] - times[0])
    log = safe(job, job / "encode.log")
    if log.is_file():
        matches = re.findall(r"Source .*?: ([\d.]+) fps,", log.read_text(errors="replace", encoding="utf8"))
        if matches:
            return float(matches[-1])


class Sky:
    def __init__(self, state):
        self.state = state
        self.pool = ThreadPoolExecutor(1, initializer=priority)
        self.lock = threading.Lock()
        self.pending = {}
        self.entries = {}
        self.jobs = {}
        self.seen = set()
        self.errors = {}
        self.tasks = {}

    def begin(self):
        self.seen.clear()

    def finish(self, gone):
        with self.lock:
            for key in self.pending.keys() - self.seen - gone:
                self.pending.pop(key)
                self.entries.pop(key, None)
                self.errors.pop(key, None)
            for key, args in self.tasks.items():
                if key in self.seen:
                    self.pool.submit(self.build, *args)
            self.tasks.clear()
            for key in gone - self.seen - self.entries.keys():
                saved = read(safe(self.state, self.state / f"{key}.json"))
                if saved:
                    self.pending[key] = None
                    self.entries[key] = saved

    def register(self, job, titleId, title, ep, target):
        key = ident(job)
        files = [safe(job, job / name) for name in
                 ("verify_result.json", "vmaf_full.json", "vmaf_full_frames.json")]
        try:
            stamps = tuple(map(stamp, files))
        except FileNotFoundError:
            return None
        check, summary = read(files[0]), read(files[1])
        if (not check or check.get("alignment_bad") != 0 or check.get("dolby_vision_bad")
                or not summary or not summary.get("frames")
                or stamps[0][-1] > stamps[1][-1] and not check.get("ssimu2")):
            return None
        fps = video_fps(job)
        entry = dict(id=key, titleId=titleId, title=title, ep=ep, fps=fps)
        version = stamps, fps, target
        self.seen.add(key)
        self.jobs[key] = job
        with self.lock:
            if self.pending.get(key) != version:
                self.pending[key] = version
                self.entries.pop(key, None)
                self.errors.pop(key, None)
                self.tasks[key] = files, version, entry, summary["frames"]
            return key if key not in self.errors else None

    def build(self, files, version, entry, count):
        key = entry["id"]
        stamps, fps, target = version
        try:
            raw = files[-1].read_bytes()
            signature = [2, hashlib.sha256(raw).hexdigest(), fps, target, count]  # 2 = shape of the saved entry
            meta = safe(self.state, self.state / f"{key}.json")
            try:
                cached = read(meta, {})
                if cached.get("signature") == signature:
                    name = cached["entry"]["url"].split("/")[-1]
                    dest = safe(self.state, self.state / name)
                    if (dest.is_file() and hashlib.sha256(dest.read_bytes()).hexdigest() + ".bin" == name
                            and stamps == tuple(map(stamp, files))):
                        with self.lock:
                            if self.pending.get(key) == version:
                                self.entries[key] = cached
                        return
            except (Error, KeyError, AttributeError):
                pass
            data, scores = convert(raw, count)
            values = [x for x in scores if x is not None]
            stats = metrics(values)
            name = hashlib.sha256(data).hexdigest() + ".bin"
            entry.update(frames=count, hmean=stats["hmean"], p1=stats["p1"], min=stats["min"],
                         below={str(t): sum(x < t for x in values) for t in (90, 85, 80)},
                         url="/api/v1/sky/" + name)
            saved = dict(entry=entry, worst=windows(scores, fps, target), signature=signature)
            if stamps != tuple(map(stamp, files)):
                raise ValueError
            dest = safe(self.state, self.state / name)
            if not dest.exists() or dest.read_bytes() != data:
                write(dest, data)
            write(meta, saved)
            with self.lock:
                if self.pending.get(key) == version:
                    self.entries[key] = saved
        except (Error, OSError, LookupError, TypeError, ValueError, ArithmeticError, AttributeError,
                struct.error, RecursionError):
            with self.lock:
                if self.pending.get(key) == version:
                    self.errors[key] = dict(titleId=entry["titleId"], level="warn",
                                            text="No s’han pogut validar els fotogrames del VMAF.")

    def worst(self, key, n, reader):
        with self.lock:
            if key not in self.entries:
                raise Error(404, "Mesura no disponible.")
            rows = self.entries[key]["worst"][:n]
        crops = reader.crop_items(self.jobs[key]) if key in self.jobs else []
        items = [c for c in crops if c["minute"] is not None]
        items = items if all(row["t"] is not None for row in rows) else []
        distance = lambda row, crop: abs(crop["minute"] * 60 - row["t"])
        result = []
        for row in rows:
            crop = min(items, key=lambda c: distance(row, c), default=None)
            crop = crop if crop and distance(row, crop) <= 90 else {}
            result.append(dict(row, cropUrl=crop.get("url"), cropMinute=crop.get("minute")))
        return result
