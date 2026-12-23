"""Detached worker of tracks.py: new tracks put on the clock of the picture and checked, and everything joined by mkvmerge."""
from pathlib import Path
import re
import subprocess
import sys
import traceback

from . import audio, fonts, sources, tracks
from .audiojob import FFMPEG, build, verify
from .base import Error, read, require, safe, write
from .system import move_new, recycle

BARE = ["--no-video", "--no-buttons", "--no-track-tags", "--no-global-tags", "--no-chapters"]
MOVED = (".ts", ".m2ts", ".mp4", ".m4v")
EMPTY = 40  # bytes: a PGS packet this small only clears the screen


def place(plan, t):
    """Where a moment of the other file belongs. What the picture does not have collapses into the cut."""
    pieces = plan["pieces"]
    i = next((i for i in reversed(range(len(pieces))) if pieces[i]["a0"] <= t), 0)
    return plan["k"] * (t if i == len(pieces) - 1 else min(t, pieces[i]["a1"])) + pieces[i]["off"]


def lines(packets, plan):
    """packets: [(time, duration, size)]. The lines that stay, as {n: (time, duration)}. None gets longer where the picture has more."""
    out = {}
    for n, (t, d, _) in enumerate(packets):
        a = place(plan, t)
        b = min(place(plan, t + d), a + plan["k"] * d)
        a = max(a, 0)
        if b - a > .0015:
            out[n] = (a, b - a)
    return out


def pictures(packets, plan):
    """The same for packets that stay on screen until the next one. Of those that fall in a cut only the last one counts."""
    out, pieces = {}, plan["pieces"]
    for n, (t, _, size) in enumerate(packets):
        gone = next((q["a0"] for p, q in zip(pieces, pieces[1:]) if p["a1"] <= t < q["a0"]), None)
        after = packets[n + 1][0] if n + 1 < len(packets) else None
        if gone is not None and after is not None and after <= gone:
            continue
        a = place(plan, t)
        if n and size < EMPTY:  # it takes away what was shown before a cut: no later than it would have
            a = min(a, place(plan, packets[n - 1][0]) + plan["k"] * (t - packets[n - 1][0]))
        if a < 0 and (after is None or place(plan, after) <= 0):
            continue
        out[n] = (max(a, 0), None)
    return out


def shifted(var, plan):
    """place(), for a bitstream filter, in ms."""
    pieces, parts = plan["pieces"], []
    for i, p in enumerate(pieces):
        last = i == len(pieces) - 1
        when = ([f"gte({var},{p['a0'] * 1000:.3f})"] if i else []) + ([] if last else [f"lt({var},{pieces[i + 1]['a0'] * 1000:.3f})"])
        t = var if last else f"min({var},{p['a1'] * 1000:.3f})"
        parts.append("*".join([*when, f"({plan['k']!r}*{t}+({p['off'] * 1000:.3f}))"]))
    return "+".join(parts)


def packets(path, index):
    data = sources._inspect(sources.FFPROBE, "-v", "error", "-select_streams", str(index), "-show_entries",
                            "packet=pts_time,duration_time,size,data_hash", "-show_data_hash", "md5", "-of", "json", str(path))["packets"]
    return [(float(p["pts_time"]), float(p.get("duration_time") or 0), int(p["size"]), p["data_hash"]) for p in data]


def run(args, message):
    result = subprocess.run([str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8", errors="replace")
    print(result.stdout, flush=True)
    require(result.returncode == 0 or args[0] == sources.MKVMERGE and result.returncode == 1, message)


def charset(path):
    """How a loose text subtitle is written: mkvmerge would take the one of this Windows."""
    if path.suffix.lower() not in (".srt", ".ass"):
        return []
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # it says so itself
        return []
    try:
        data.decode("utf-8")
        return ["--sub-charset", "0:UTF-8"]
    except UnicodeDecodeError:
        return ["--sub-charset", "0:WINDOWS-1252"]


def retime(path, rows, plan, tmp, number):
    """The subtitles of a file on the clock of the picture: one new file with a track for each of rows. Only their times change."""
    old, new = tmp / f"subs_{number}.mkv", tmp / f"subs_{number}_new.mkv"
    run([sources.MKVMERGE, "-q", "-o", old, *BARE, "--no-audio", "--no-attachments", "--subtitle-tracks", ",".join(str(t["tid"]) for t in rows),
         *charset(path), path, "--track-order", ",".join(f"0:{t['tid']}" for t in rows)], "No s’han pogut llegir els subtítols.")
    for n, row in enumerate(rows):
        arrived(path, row["tid"], 0, old, n, row["name"])
    args, want = [], []
    for n, row in enumerate(rows):
        before = packets(old, n)
        timed = all(p[1] for p in before)
        stay = (lines if timed else pictures)([p[:3] for p in before], plan)
        require(stay, f"«{row['name']}» queda buida: cap subtítol cau dins de la pel·lícula.")
        want.append(([a for a, _ in stay.values()], [before[i][3] for i in stay]))
        times, lengths = [shifted("PTS", plan)], [f"{plan['k']!r}*DURATION"]  # one formula for all, and by their number the few that do not follow it
        for i, (a, d) in stay.items():
            if abs(a - place(plan, before[i][0])) > .0005:
                times.append(f"eq(N,{i})*({(a - place(plan, before[i][0])) * 1000:.3f})")
            if timed and abs(d - plan["k"] * before[i][1]) > .0005:
                lengths.append(f"eq(N,{i})*({(d - plan['k'] * before[i][1]) * 1000:.3f})")
        spans = []
        for i in stay:
            spans[-1:] = [(spans[-1][0], i)] if spans and spans[-1][1] == i - 1 else [*spans[-1:], (i, i)]
        moves = f"ts='{'+'.join(times)}'" + (f":duration='{'+'.join(lengths)}'" if timed else "")
        drop = f"not({'+'.join(f'between(n,{a},{b})' for a, b in spans)})"
        args += [f"-bsf:s:{n}", "setts=" + moves.replace(",", "\\,") + ",noise=drop='" + drop.replace(",", "\\,") + "'"]
    run([FFMPEG, "-v", "error", "-nostdin", "-copyts", "-i", old, "-map", "0:s", "-c", "copy", *args, "-max_interleave_delta", "0",
         "-avoid_negative_ts", "disabled", new], "No s’han pogut moure els subtítols.")
    for n, (times, hashes) in enumerate(want):
        got = packets(new, n)
        require([p[3] for p in got] == hashes and all(abs(p[0] - a) < .0021 for p, a in zip(got, times)),
                f"Els subtítols de «{rows[n]['name']}» no han quedat on havien de ser.")
    return new


def moments(path, tid):
    """The time of each packet of a track. It may have to read a whole film."""
    result = subprocess.run([sources.FFPROBE, "-v", "error", "-select_streams", str(tid), "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
                            stdout=subprocess.PIPE, encoding="utf8", errors="replace")
    return sorted(float(t) for t in result.stdout.replace(",", " ").split() if t != "N/A")


def arrived(path, tid, off, new, index, name):
    """Subtitles taken by mkvmerge out of a container that it makes begin at 0 (TS): the first and the last are where they belong."""
    if path.suffix.lower() not in MOVED:
        return
    want, got = ([t for t in times if t > .0021] for times in ([t + off for t in moments(path, tid)], moments(new, index)))
    require(want and got and abs(got[0] - want[0]) < .0021 and abs(got[-1] - want[-1]) < .0021,
            f"Els subtítols de «{name}» no han quedat on havien de ser. Passa abans aquest fitxer a MKV i torna-ho a provar.")


def content(path, ids, seen):
    """One hash of the packets of each of these tracks. What is copied has the same one before and after."""
    maps = [x for i in ids for x in ("-map", f"0:{i}")]
    with subprocess.Popen([FFMPEG, "-v", "error", "-nostdin", "-progress", "pipe:2", "-i", path, *maps, "-c", "copy", "-f", "streamhash",
                           "-hash", "md5", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf8", errors="replace") as proc:
        for line in proc.stderr:
            if line.startswith("out_time_us=") and line[12:].strip().isdigit():
                seen(int(line[12:]) / 1e6)
            elif not re.match(r"\w+=", line):  # not progress: what went wrong
                print(line, end="", flush=True)
        rows = [r for r in proc.stdout.read().split("\n") if r and r[0] != "#"]  # FFmpeg 9 writes a header
        require(proc.wait() == 0 and len(rows) == len(ids), "No s’ha pogut rellegir el fitxer.")
    return [r.split("=")[-1] for r in rows]


def options(track, tid):
    """What a track is called and how it is marked, for mkvmerge."""
    return ["--language", f"{tid}:{track['language']}", "--track-name", f"{tid}:{track['name']}",
            *(x for key, (_, flag) in sources.FLAGS.items() for x in (flag, f"{tid}:{int(track[key])}"))]


def sound(work, file, track, plan, tmp, progress):
    """An audio track of another file, on the clock of the picture: (new file, what was found comparing it)."""
    base, sync = work.source(work.data["base"]), work.sync(file)
    ref = sync.data["ref"]["info"]["tid"] if sync else tracks.reference(work)
    mine = tracks.track_plan(plan, file["info"][str(track["tid"])])
    mine["ref"] = dict(path=str(base), tid=0) if ref is None else audio.start(work.root, base, ref)
    progress(f"Preparant «{track['name']}»", 0)
    extra, tol = build(work.root, mine, tmp, track["reencode"])
    found = dict(file=file["id"], tid=track["tid"], name=track["name"], ok=False, compared=ref is not None)
    if ref is not None:
        progress(f"Comprovant que «{track['name']}» quadra", .5)
        v = verify(work.root, mine, extra, tol, tmp)
        found.update(ok=v["ok"], blind=v["blind"])
        if sync and sync.data["dub"]["info"]["tid"] == track["tid"]:  # the audio workshop shows where it does not fit
            sync = work.sync(file)
            sync.data["verify"] = dict(v, rev=audio.digest(sync.path(sync.filename)))
            write(sync.config, sync.data)
    return extra, found


def create(job, body, tmp, progress):
    work = tracks.command(job, body)
    data = work.data
    base = data["base"]
    main = work.source(base)
    kept = [t for t in data["tracks"] if t["keep"]]
    new = [t for t in kept if t["file"] != base["id"] and t["type"] == "audio"]
    spot, checked = {}, []  # spot: where mkvmerge finds each track, "file:track"

    inputs = [[]]
    for kind, keep, drop in (("audio", "--audio-tracks", "--no-audio"), ("subtitles", "--subtitle-tracks", "--no-subtitles")):
        mine = work.kept(kind, base["id"])
        inputs[0] += [keep, ",".join(str(t["tid"]) for t in mine)] if mine else [drop]
        for t in mine:
            inputs[0] += options(t, t["tid"])
            spot[t["file"], t["tid"]] = f"0:{t['tid']}"
    inputs[0].append(main)

    for n, file in enumerate(data["files"]):
        if not any(t["file"] == file["id"] for t in kept):
            continue
        path, plan = work.source(file), work.plan(file)
        for t in work.kept("audio", file["id"]):
            folder = tmp / f"{n}_{t['tid']}"
            folder.mkdir()
            extra, found = sound(work, file, t, plan, folder, lambda stage, part: progress(stage, .4 * (len(checked) + part) / len(new)))
            checked.append(found)
            spot[t["file"], t["tid"]] = f"{len(inputs)}:0"
            inputs.append([*options(t, 0), extra])
        subs = work.kept("subtitles", file["id"])
        if not subs:
            continue
        progress("Posant els subtítols a lloc", .42)
        still = plan["k"] == 1 and len(plan["pieces"]) == 1  # one step for all: mkvmerge does it
        args = [*BARE, "--no-audio", "--no-attachments", "--subtitle-tracks", ",".join(str(t["tid"]) for t in subs), *charset(path)] if still else []
        for i, t in enumerate(subs):
            tid = t["tid"] if still else i
            args += [*(["--sync", f"{tid}:{round(plan['pieces'][0]['off'] * 1000)}"] if still else []), *options(t, tid)]
            spot[t["file"], t["tid"]] = f"{len(inputs)}:{tid}"
        inputs.append([*args, path if still else retime(path, subs, plan, tmp, n)])
        if any("SubStation" in t["codec"] for t in subs):  # with the letters they are written in
            inputs.append([*BARE, "--no-audio", "--no-subtitles", path])

    doubt = [c for c in checked if not c["ok"]]
    made = read(work.path("made.json"), {})
    if doubt and not body.get("accept"):
        write(work.path("made.json"), dict(made, doubt=dict(rev=body["rev"], tracks=doubt)))
        raise Error(409, "Hi ha àudio que no s’ha pogut comprovar que quadri. Escolta’l abans de continuar.")

    progress("Ajuntant-ho tot", .45)
    videos = [t for t in sources._inspect(sources.MKVMERGE, "-J", main)["tracks"] if t["type"] == "video"]
    output = tmp / "result.mkv"
    letters = fonts.chosen(work)
    order = [*(f"0:{t['id']}" for t in videos), *(spot[t["file"], t["tid"]] for t in kept)]
    run([sources.MKVMERGE, "-q", "-o", output, *fonts.attach(letters), *(a for args in inputs for a in args), "--track-order", ",".join(order)],
        "No s’han pogut ajuntar les pistes.")

    progress("Rellegint el resultat", .6)
    found = sources.probe(output)["tracks"]
    require([t["type"] for t in found] == ["video"] * len(videos) + [t["type"] for t in kept], "Les pistes del resultat no són les que has triat.")
    for t, now in zip(kept, found[len(videos):]):
        require(now["language"] == t["language"] and sources.same_name(now["name"], t["name"]) and all(bool(now[k]) == t[k] for k in tracks.MARKS)
                and (t["file"] != base["id"] or now["codec"] == t["codec"]), f"«{t['name']}» no ha quedat com l’has demanat.")
        require(t["type"] != "subtitles" or now["events"] != 0, f"«{t['name']}» queda buida: no s’ha pogut llegir cap subtítol.")
    attached = [(a.get("file_name"), a["size"]) for a in sources._inspect(sources.MKVMERGE, "-J", output).get("attachments", [])] if letters else []
    require(all(any(size == path.stat().st_size and sources.same_name(name, path.name) for name, size in attached) for path in letters), "Els tipus de lletra no han arribat al fitxer nou.")
    for i, t in enumerate(kept, len(videos)):
        file = next((f for f in data["files"] if f["id"] == t["file"]), None)
        plan = file and t["type"] == "subtitles" and work.plan(file)
        if plan and plan["k"] == 1 and len(plan["pieces"]) == 1:
            arrived(work.source(file), t["tid"], round(plan["pieces"][0]["off"], 3), output, i, t["name"])
    copied = [(t["id"], i) for i, t in enumerate(videos)] + [(t["tid"], i) for i, t in enumerate(kept, len(videos)) if t["file"] == base["id"]]
    before, after = (content(file, ids, lambda s: progress("Comprovant que la còpia és idèntica", start + .19 * min(1, s / (base["duration"] or 1))))
                     for file, ids, start in ((main, [a for a, _ in copied], .61), (output, [b for _, b in copied], .8)))
    require(before == after, "La còpia no és idèntica a l’original.")
    require(audio.stamp(main) == base["stamp"], "El fitxer ha canviat mentre es copiava.")

    dest = tracks.destination(work)
    dest.parent.mkdir(exist_ok=True)
    try:
        move_new(output, dest)
    except FileExistsError:
        raise Error(409, f"A sortida ja hi ha un altre fitxer que es diu {dest.name}.") from None
    write(work.path("made.json"), dict(rev=body["rev"], output=dest.name, checked=checked, doubt=made.get("doubt")))


def main(job, rid):
    work = tracks.Work(job)
    body = read(safe(job, job / "lab_runs" / (rid + ".json")))["request"]
    status = work.path(rid + ".json")
    require(not status.exists(), "Ja existeix el registre de progrés.")

    def progress(stage, pct, error=None):
        write(status, dict(stage=stage, pct=pct, error=error))

    try:
        progress("Començant", 0)
        folder = work.path(rid)
        folder.mkdir()
        try:
            create(job, body, folder, progress)
        finally:
            if not recycle(folder):
                print(f"Left where it was, not in the trash: {folder}", flush=True)
        progress("Enllestit", 1)
    except Exception as exc:
        traceback.print_exc()
        progress("S’ha aturat", None, str(exc) if isinstance(exc, Error) else "Ha fallat el procés. Consulta el registre.")
        sys.exit(1)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
