"""The description to publish an encode with: a draft with what was measured, and a mark wherever only a person knows."""
from collections import Counter
from pathlib import Path
import re

from .base import read, require, safe, write
from .check import wanted
from .serie import natural, probes
from .sources import TWO
from .words import WORDS

GAP = re.compile(r"\{FALTA:([^}]*)\}")
LIMIT = 200_000
CODECS = {"AC-3": "DD", "AC-3 Dolby Surround EX": "DD EX", "E-AC-3": "DD+", "DTS-HD Master Audio": "DTS-HD MA", "DTS-HD High Resolution Audio": "DTS-HD HRA",
          "HDMV PGS": "PGS", "SubRip/SRT": "SRT", "SubStationAlpha": "ASS", "AVC/H.264/MPEG-4p10": "AVC", "HEVC/H.265/MPEG-H": "HEVC", "MPEG-1/2": "MPEG-2"}
CHANNELS = {1: "1.0", 2: "2.0", 6: "5.1", 7: "6.1", 8: "7.1"}


def gap(text):
    """What a person has to fill in. In Catalan: it is for whoever writes, and never published."""
    return "{FALTA: " + re.sub(r"[{}\s]+", " ", text).strip() + "}"


def missing(text):
    return list(dict.fromkeys(m.strip() for m in GAP.findall(text)))


def figure(w, value, digits=2):
    return f"{value:,.{digits}f}".translate(str.maketrans(",.", w.thousands + w.point))


def number(w, crf):
    return f"{crf:g}".replace(".", w.point) if crf is not None else gap("el CRF")


def one_or_many(pair, n):
    return pair[n != 1]


def codec(name):
    return CODECS.get(name, name)


def spoken(w, track, options):
    code = (options.get("--language") or track.get("language") or "und").split("-")[0].lower()
    return w.langs.get(TWO.get(code, code)) or gap(f"l’idioma de la pista {track['tid']}")


def sound(w, track, options):
    return " ".join(filter(None, [spoken(w, track, options), codec(track["codec"]), CHANNELS.get(track.get("channels"))]))


def subtitle(w, track, options):
    def on(flag, key):
        return options[flag] in ("1", "yes", "") if flag in options else track.get(key)
    kind = w.forced if on("--forced-display-flag", "forced") else w.deaf if on("--hearing-impaired-flag", "hi") else (
        w.full if re.search("complet", options.get("--track-name", track.get("name") or ""), re.I) else "")
    return " ".join(filter(None, [spoken(w, track, options), kind])), codec(track["codec"])


def added(config):
    """The files that mkvmerge_extra brings, in order."""
    found, args = [], iter(config.get("mkvmerge_extra", []))
    for arg in args:
        if not arg.startswith("--"):
            found.append(Path(arg))
        elif not arg.startswith("--no-"):
            next(args, None)
    return found


def unknown(w):
    return {w.audio: gap("què s’ha fet amb l’àudio"), w.subtitles: gap("què s’ha fet amb els subtítols")}


def tracks(w, config, meta):
    """The lines about audio and subtitles."""
    source = {t["tid"]: t for t in meta["tracks"]}
    try:
        rows = wanted(config, [dict(id=t["tid"], type=t["type"]) for t in meta["tracks"]])[0]
        extra = added(config)
    except (ValueError, StopIteration):
        return unknown(w)
    same, exact, changed, subs, used = [], {}, [], [], set()
    for row in rows:
        (number, tid), options = row["id"], row["options"]
        if row["type"] == "video":
            continue
        if number == 1:
            track = source[tid]
            used.add(tid)
            if row["type"] == "subtitles":
                name, kind = subtitle(w, track, options)
                subs.append(f"{name} ({kind})")
            elif "--reduce-to-core" in options:
                changed.append(w.core.format(w.the(sound(w, track, options))))
            else:
                same.append(sound(w, track, options))
            if options.get("--sync", "0") != "0":
                changed.append(gap(f"per què s’ha desplaçat la pista {tid} ({options['--sync']})"))
            continue
        path = extra[number - 2]
        made = re.fullmatch(r"(audio|sub)_(\d+)\.(?:(flac|pcm|eac3)\.mka|srt)", path.name)
        track = source.get(int(made[2])) if made else None
        proof = {}
        if track:
            proof = read(path.parent / (f"audio_{made[3]}.json" if made[3] else "subs_fix.json"), {}).get(made[2], {})
        if not proof.get("ok") or track["type"] != row["type"]:
            (subs if row["type"] == "subtitles" else changed).append(gap(f"d’on surt la pista {path.name}"))
            continue
        used.add(track["tid"])
        if made[3] in ("flac", "pcm"):
            exact.setdefault(made[3].upper(), []).append(w.the(sound(w, track, options)))
        elif made[3]:
            changed.append(w.ddp.format(w.the(sound(w, track, options))))
        else:
            name, kind = subtitle(w, track, options)
            lines = len(proof.get("changes", []))
            subs.append(f"{name} ({kind}{', ' + one_or_many(w.fixed, lines).format(lines) if lines else ''})")
    kept = [w.untouched.format(w.join(same))] if same else []
    kept += [one_or_many(w.lossless, len(names)).format(w.join(names), kind) for kind, names in exact.items()]
    out = {}
    for kind, name, text in (("audio", w.audio, "; ".join(kept + changed)), ("subtitles", w.subtitles, ", ".join(subs))):
        gone = [t for t in meta["tracks"] if t["type"] == kind and t["tid"] not in used]
        there = any(t["type"] == kind for t in meta["tracks"])
        rest = [sound(w, t, {}) if kind == "audio" else "{} ({})".format(*subtitle(w, t, {})) for t in gone]
        out[name] = (text or w.nothing) + "." + (one_or_many(w.left_out, len(gone)).format(", ".join(rest)) if gone else w.all_kept if there else "")
    return out


def picture(w, config, meta):
    size = f"{meta['width']}:{meta['height']}" if meta and meta.get("width") else None
    crop = config.get("crop")
    if not crop:
        cut = w.no_crop
    elif size and crop.startswith(size + ":"):
        cut = w.whole.format(size.replace(":", "×"))
    else:
        cut = w.cropped.format("×".join(crop.split(":")[:2]))
    extra = config.get("extra_vf")
    return (gap(f"què fa el filtre «{extra}» i per què") if extra else w.nothing) + ". " + cut


def video(w, meta):
    """Codec, size and bit rate of the picture of a source."""
    track = next((t for t in meta["tracks"] if t["type"] == "video"), None) if meta else None
    if not track:
        return gap("còdec, resolució i Mb/s de la font")
    rate = track["bytes"] and meta["duration"] and f"~{figure(w, track['bytes'] * 8 / meta['duration'] / 1e6, 0)} Mb/s"
    return " ".join(filter(None, [codec(track["codec"]), f"{meta['width']}×{meta['height']}", "Dolby Vision" if meta.get("dovi") else "HDR" if meta.get("hdr") else "", rate]))


def notes(w, job, before, after):
    """The lines about one file: a film, or an episode."""
    config, check = read(job / "job.json", {}), read(job / "verify_result.json", {})
    source, made = check.get("packets_src"), check.get("packets_enc")
    lines = {w.filters: picture(w, config, before)}
    lines[w.frames] = w.same.format(figure(w, made, 0)) if made and source == made else gap(f"per què la font té {source} fotogrames i l’encode {made}")
    if check.get("dolby_vision_bad") == 0:
        lines["Dolby Vision"] = w.dv_kept
    elif before and after and before.get("dovi") and not after.get("dovi"):
        lines["Dolby Vision"] = w.dv_lost
    lines.update(tracks(w, config, before) if before else unknown(w))
    count, had = (m and m.get("chapters") for m in (after, before))
    lines[w.chapters] = gap("els capítols") if count is None else w.no_chapters if not count and not had else (
        w.chapters_kept.format(count) if count == had else f"{count}. " + gap(f"la font en té {had or 'cap'}: d’on surten els capítols"))
    return lines


def calibration(w, job, profile, crf, target):
    """The table of the samples, and why this CRF, when the numbers say it."""
    for file in sorted([job / "samples/calibrate_results.json", *job.glob("calib*/samples/calibrate_results.json")]):
        rows = [r for r in read(safe(job, file), []) if r.get("set") == profile and r.get("hmean") is not None]
        if not rows:
            continue
        roles = {p["t"] // 60: p["role"] for p in read(file.with_name("scenes.json"), {}).get("picks", [])}
        crfs, minutes = (sorted({r[k] for r in rows}) for k in ("crf", "minute"))
        values = {(r["minute"], r["crf"]): r["hmean"] for r in rows}
        names = {m: f"min {m}" + (f" ({w.roles.get(roles[m], roles[m])})" if m in roles else "") for m in minutes}
        wide = max(len(w.sample), *map(len, names.values()))
        table = [w.sample.ljust(wide) + "".join(f"   CRF {number(w, c):<4}" for c in crfs)]
        for m in minutes:
            table.append(names[m].ljust(wide) + "".join("   " + (figure(w, values[m, c]) if (m, c) in values else "–").rjust(6) + "  " for c in crfs))
        def top(minutes):
            return max((c for c in crfs if all(values.get((m, c), 0) >= target for m in minutes)), default=None)
        where = re.fullmatch(r"calib_?(.+)", file.parent.parent.name)
        light, goal = [m for m in minutes if roles.get(m) != "fosca"], figure(w, target, 0 if target == int(target) else 1)
        why = (w.why_all.format(goal) if crf == top(minutes) else w.why_light.format(goal) + gap("què es veu a la mostra fosca")
               if light and crf == top(light) else ". " + gap(f"per què el CRF {number(w, crf)}"))
        return [f"[spoiler={w.calibration.format(w.of_episode.format(where[1]) if where else '')}]", "[code]",
                *(line.rstrip() for line in table), "[/code]", w.chosen.format(number(w, crf)) + why, "[/spoiler]"]
    return []


def looked(title):
    """Whether a person has seen all its final crops. In a series, `cropsSeen` is of the samples of its CRF: the final ones are of each episode."""
    return all(e["cropsSeen"] for e in title["episodes"]) if title["kind"] == "series" else title["cropsSeen"]


def judged(w, title):
    """In the place of the measure, for 4K HDR."""
    return [w.hdr4k + (w.looked if looked(title) else gap("mira els crops finals i digues què s’hi veu"))]


def film(w, job, title):
    config = read(job / "job.json", {})
    before, after = probes([Path(config.get(k, "")) for k in ("source", "output")])
    lines = notes(w, job, before, after)
    if title["patch"]:
        n = title["patch"]["scenes"]
        lines[w.retouch] = one_or_many(w.again, n).format(n=n, crf=number(w, title["patch"]["crf"]))
    out, v = [], title["vmaf"]
    if v:
        blocks = v.get("per30") or []
        out = ["[code]", w.scores.format(*(figure(w, v[k]) for k in ("hmean", "p1", "min"))), "[/code]",
               w.measured + (w.blocks.format(" · ".join(figure(w, b, 1) for b in blocks)) if len(blocks) > 1 else "")]
    else:
        out = judged(w, title) if title["hdr4k"] else [gap("el VMAF de la pel·lícula sencera")]
    if ss := title["ssimu2"]:
        out.append(w.ssimu2.format(figure(w, ss["mean"], 1), figure(w, ss["p5"], 1)))
    return [f"{gap('edició de la font (país, disc o plataforma)')}, {video(w, before)}", Path(config.get("source", "")).stem], lines, w.film, out


def series(w, job, title):
    eps = [e["ep"] for e in title["episodes"]]
    folders = [safe(job, job / "episodes" / ep) for ep in eps]
    configs = [read(f / "job.json", {}) for f in folders]
    metas = probes([Path(c.get(k, "")) for c in configs for k in ("source", "output")])
    each = {ep: notes(w, f, before, after) if c else {} for ep, f, c, before, after in zip(eps, folders, configs, metas[::2], metas[1::2])}
    lines = {}
    for name in dict.fromkeys(k for found in each.values() for k in found):
        texts = {}
        for ep, found in each.items():
            text = found.get(name, w.silent)
            if text.startswith(w.same.split("{")[0]):  # the count is different in each one
                text = w.same_all
            texts.setdefault(text, []).append(ep)
        main, *others = sorted(texts, key=lambda text: -len(texts[text]))
        main_text = w.same_some.format(len(texts[main])) if others and main == w.same_all else main
        lines[name] = " ".join([main_text, *(f"{', '.join(texts[text])}: {text}" for text in others)])
    shape = Counter(re.sub(r" ~\S+ Mb/s$", "", video(w, m)) for m in metas[::2])
    rates = [t["bytes"] * 8 / m["duration"] / 1e6 for m in metas[::2] if m and m["duration"] for t in m["tracks"] if t["type"] == "video" and t["bytes"]]
    source = [f"{gap('edició de la font (país, disc o plataforma)')}, {w.join(list(shape))}" + (" " + w.average.format(f"~{figure(w, sum(rates) / len(rates), 0)} Mb/s") if rates else "")]
    found = [(e["ep"], e["vmaf"]) for e in title["episodes"] if e["vmaf"]]
    if not found:
        return source, lines, w.episode, judged(w, title) if title["hdr4k"] else [gap("el VMAF dels episodis sencers")]
    def span(key):
        values = [v[key] for _, v in found]
        return f"{figure(w, min(values))} – {figure(w, max(values))}"
    mean = sum(v["hmean"] for _, v in found) / len(found)
    out = ["[code]", w.scores.format(span("hmean") + w.mean.format(figure(w, mean)), span("p1"), figure(w, min(v["min"] for _, v in found))), "[/code]", w.measured_each]
    if len(found) < len(eps):
        out.append(gap("per què no tenen VMAF: " + ", ".join(e for e in eps if e not in dict(found))))
    wide = max(6, *(len(ep) for ep, _ in found))
    head = "  ".join([f"{'Ep':<{wide}}", *(f"{c:>6}" for c in w.columns)])
    rows = ["  ".join([f"{ep:<{wide}}", *(figure(w, v[k]).rjust(max(6, len(c))) for k, c in zip(("hmean", "p1", "min"), w.columns))]) for ep, v in found]
    half = (len(rows) + 1) // 2 if len(rows) > 12 else len(rows)
    if half < len(rows):
        head, rows = f"{head}      {head}", [f"{a}      {b}".rstrip() for a, b in zip(rows[:half], rows[half:] + [""])]
    out += ["", f"[spoiler={w.by_episode}]", "[code]", head, *rows, "[/code]", "[/spoiler]"]
    return source, lines, f"{w.episode}, {w.episodes.format(len(found))}", out


def draft(job, title, lang):
    w, many = WORDS[lang], title["kind"] == "series"
    source, lines, whole, quality = (series if many else film)(w, job, title)
    name = title["patch"]["name"] if title["patch"] else title["name"]
    table = [] if title["patch"] else calibration(w, job, title["profile"], title["crf"], title["target"])  # the samples are in the title that it retouches
    measured = title["vmaf"] or many and any(e["vmaf"] for e in title["episodes"])
    return "\n".join([
        f"[center][b][size=22]{name}[/size][/b]",
        f"[size=14]{gap(w.title_gap)} · {gap('direcció')}{f' · {w.episodes.format(len(title['episodes']))}' if many else ''}[/size][/center]", "",
        f"[b][size=16]{w.source}[/size][/b]", "[code]", *source, "[/code]", "",
        f"[b][size=16]{w.notes}[/size][/b]", "[list]", *(f"[*]{k}: {v}" for k, v in lines.items()), "[/list]", "",
        f"[b][size=16]{w.against.format(whole) if measured else w.quality}[/size][/b]",
        *quality, *([""] + table if table else [])]) + "\n"


def ready(title):
    """Whether everything the description tells has been checked."""
    if title.get("gone") or title["trim"] or title["verdict"]["state"] == "reject":
        return False
    return title["step"] in ("crops", "done") and (title["kind"] == "series" or title["kind"] == "film" and title["align"] == "ok")  # a film waits for its VMAF in "verify"


def stamp(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def written(job):
    """(state, language, file) of what is kept. A title has one final description; of the drafts, the last one that was touched."""
    for lang, w in WORDS.items():
        if safe(job, job / w.final).is_file():
            return "final", lang, job / w.final
    drafts = [(lang, job / w.draft) for lang, w in WORDS.items() if safe(job, job / w.draft).is_file()]
    if not drafts:
        return "new", None, None
    return "draft", *max(drafts, key=lambda d: stamp(d[1]))


def checked(job):
    """When what the description tells was last measured."""
    return max(stamp(job / name) for name in ("verify_result.json", "series_summary.json", "vmaf_full.json"))


def about(job, title, lang="es"):
    """{state: "final" | "draft" | "new", lang, at (when it was written), stale}, or None while there is nothing to tell yet. Cheap: it reads no video."""
    state, own, file = written(job)
    if state != "final" and not ready(title):
        return None
    at = stamp(file) if file else None
    return dict(state=state, lang=own or lang, at=at, stale=bool(file and at < checked(job)))


def get(job, title, lang, asked=None, new=False):
    """lang: the one of the settings. asked: this one, whatever is kept."""
    require(asked is None or asked in WORDS, "Aquesta llengua no hi és.")
    said = about(job, title, lang)
    require(said, "La descripció es fa quan l’encode està verificat.", 409)
    require(not new or ready(title), "La descripció es fa quan l’encode està verificat.", 409)
    file = written(job)[2]
    if asked and said["state"] != "final" and asked != said["lang"]:
        file = safe(job, job / WORDS[asked].draft)
        file = file if file.is_file() else None
        at = stamp(file) if file else None
        said = dict(state="draft" if file else "new", lang=asked, at=at, stale=bool(file and at < checked(job)))
    text = draft(job, title, said["lang"]) if new or not file else file.read_text(encoding="utf-8-sig")
    return dict(said, text=text, missing=missing(text))


def post(job, title, body):
    require(body.keys() == {"text", "final", "lang"} and type(body["final"]) is bool and isinstance(body["text"], str) and isinstance(body["lang"], str) and body["lang"] in WORDS)
    w = WORDS[body["lang"]]
    text = body["text"].replace("\r\n", "\n").strip() + "\n"
    require(1 < len(text) < LIMIT, "La descripció és buida o massa llarga.")
    require(ready(title), "La descripció es fa quan l’encode està verificat.", 409)
    require(written(job)[0] != "final", "Aquest títol ja té una descripció, i no s’hi escriu a sobre.", 409)
    if body["final"]:
        require("{FALTA" not in text, "Encara hi ha coses per omplir.")
        try:
            with safe(job, job / w.final).open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except FileExistsError:
            require(False, "Aquest títol ja té una descripció, i no s’hi escriu a sobre.", 409)
    else:
        write(safe(job, job / w.draft), text.encode())
    return about(job, title)
