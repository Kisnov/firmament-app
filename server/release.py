"""The Spanish description of a release: a draft with what was measured, and a mark wherever only a person knows."""
from collections import Counter
from pathlib import Path
import re

from .base import read, require, safe, write
from .check import wanted
from .serie import natural, probes
from .sources import TWO

FINAL, DRAFT = "descripcion_es.txt", "descripcion_es.borrador.txt"  # only the final one goes to the NAS
GAP = re.compile(r"\{FALTA:([^}]*)\}")
LIMIT = 200_000
LANGS = dict(cat="catalán", spa="castellano", eng="inglés", jpn="japonés", fra="francés", ita="italiano", deu="alemán", por="portugués",
             kor="coreano", zho="chino", rus="ruso", eus="euskera", glg="gallego", nld="neerlandés", swe="sueco", dan="danés", nor="noruego",
             nob="noruego", fin="finés", pol="polaco", ces="checo", hun="húngaro", ron="rumano", ell="griego", tur="turco", ara="árabe",
             heb="hebreo", hin="hindi", tha="tailandés", vie="vietnamita", ukr="ucraniano")
CODECS = {"AC-3": "DD", "AC-3 Dolby Surround EX": "DD EX", "E-AC-3": "DD+", "DTS-HD Master Audio": "DTS-HD MA", "DTS-HD High Resolution Audio": "DTS-HD HRA",
          "HDMV PGS": "PGS", "SubRip/SRT": "SRT", "SubStationAlpha": "ASS", "AVC/H.264/MPEG-4p10": "AVC", "HEVC/H.265/MPEG-H": "HEVC", "MPEG-1/2": "MPEG-2"}
CHANNELS = {1: "1.0", 2: "2.0", 6: "5.1", 7: "6.1", 8: "7.1"}
ROLES = dict(exigent="exigente", fosca="oscura", representativa="típica", detall="detalle", moviment="movimiento")


def gap(text):
    """What a person has to fill in. In Catalan: it is for whoever writes, and never published."""
    return "{FALTA: " + re.sub(r"[{}\s]+", " ", text).strip() + "}"


def missing(text):
    return list(dict.fromkeys(m.strip() for m in GAP.findall(text)))


def es(value, digits=2):
    return f"{value:,.{digits}f}".translate(str.maketrans(",.", ".,"))


def number(crf):
    return f"{crf:g}".replace(".", ",") if crf is not None else gap("el CRF")


def join(items):
    return (" e " if items and items[-1].startswith("i") else " y ").join(filter(None, [", ".join(items[:-1]), *items[-1:]]))


def codec(name):
    return CODECS.get(name, name)


def spoken(track, options):
    code = (options.get("--language") or track.get("language") or "und").split("-")[0].lower()
    return LANGS.get(TWO.get(code, code)) or gap(f"l’idioma de la pista {track['tid']}")


def sound(track, options):
    return " ".join(filter(None, [spoken(track, options), codec(track["codec"]), CHANNELS.get(track.get("channels"))]))


def subtitle(track, options):
    def on(flag, key):
        return options[flag] in ("1", "yes", "") if flag in options else track.get(key)
    kind = "forzados" if on("--forced-display-flag", "forced") else "para sordos" if on("--hearing-impaired-flag", "hi") else (
        "completos" if re.search("complet", options.get("--track-name", track.get("name") or ""), re.I) else "")
    return " ".join(filter(None, [spoken(track, options), kind])), codec(track["codec"])


def added(config):
    """The files that mkvmerge_extra brings, in order."""
    found, args = [], iter(config.get("mkvmerge_extra", []))
    for arg in args:
        if not arg.startswith("--"):
            found.append(Path(arg))
        elif not arg.startswith("--no-"):
            next(args, None)
    return found


def tracks(config, meta):
    """The lines about audio and subtitles."""
    source = {t["tid"]: t for t in meta["tracks"]}
    try:
        rows = wanted(config, [dict(id=t["tid"], type=t["type"]) for t in meta["tracks"]])[0]
        extra = added(config)
    except (ValueError, StopIteration):
        return dict(Audio=gap("què s’ha fet amb l’àudio"), Subtítulos=gap("què s’ha fet amb els subtítols"))
    same, exact, changed, subs, used = [], {}, [], [], set()
    for row in rows:
        (number, tid), options = row["id"], row["options"]
        if row["type"] == "video":
            continue
        if number == 1:
            track = source[tid]
            used.add(tid)
            if row["type"] == "subtitles":
                name, kind = subtitle(track, options)
                subs.append(f"{name} ({kind})")
            elif "--reduce-to-core" in options:
                changed.append(f"el {sound(track, options)} reducido a su núcleo DTS")
            else:
                same.append(sound(track, options))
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
            exact.setdefault(made[3].upper(), []).append(f"el {sound(track, options)}")
        elif made[3]:
            changed.append(f"el {sound(track, options)} convertido a DD+")
        else:
            name, kind = subtitle(track, options)
            lines = len(proof.get("changes", []))
            subs.append(f"{name} ({kind}{f', {lines} líneas corregidas' if lines > 1 else ', 1 línea corregida' if lines else ''})")
    kept = [f"{join(same)}, tal cual"] if same else []
    for kind, names in exact.items():
        many = len(names) > 1
        kept.append(f"{join(names)} pasado{'s' if many else ''} a {kind} sin pérdida (el MD5 del audio decodificado coincide con el de la fuente{' en cada pista' if many else ''})")
    out = {}
    for kind, name, text in (("audio", "Audio", "; ".join(kept + changed)), ("subtitles", "Subtítulos", ", ".join(subs))):
        gone = [t for t in meta["tracks"] if t["type"] == kind and t["tid"] not in used]
        there = any(t["type"] == kind for t in meta["tracks"])
        rest = [sound(t, {}) if kind == "audio" else "{} ({})".format(*subtitle(t, {})) for t in gone]
        tail = f" No se incluye{'n' if len(gone) > 1 else ''}: {', '.join(rest)}." if gone else " No se ha quitado ninguna pista." if there else ""
        out[name] = (text or "ninguno") + "." + tail
    return out


def picture(config, meta):
    size = f"{meta['width']}:{meta['height']}" if meta and meta.get("width") else None
    crop = config.get("crop")
    if not crop:
        cut = "Sin recorte."
    elif size and crop.startswith(size + ":"):
        cut = f"Sin recorte (la imagen ocupa los {size.replace(':', '×')})."
    else:
        cut = f"Recorte de las franjas negras: imagen de {'×'.join(crop.split(':')[:2])}."
    extra = config.get("extra_vf")
    return (gap(f"què fa el filtre «{extra}» i per què") if extra else "ninguno") + ". " + cut


def video(meta):
    """Codec, size and bit rate of the picture of a source."""
    track = next((t for t in meta["tracks"] if t["type"] == "video"), None) if meta else None
    if not track:
        return gap("còdec, resolució i Mb/s de la font")
    rate = track["bytes"] and meta["duration"] and f"~{es(track['bytes'] * 8 / meta['duration'] / 1e6, 0)} Mb/s"
    return " ".join(filter(None, [codec(track["codec"]), f"{meta['width']}×{meta['height']}", "Dolby Vision" if meta.get("dovi") else "HDR" if meta.get("hdr") else "", rate]))


def notes(job, before, after):
    """The lines about one file: a film, or an episode."""
    config, check = read(job / "job.json", {}), read(job / "verify_result.json", {})
    source, made = check.get("packets_src"), check.get("packets_enc")
    lines = {"Filtros": picture(config, before)}
    lines["Fotogramas"] = (f"los mismos que la fuente ({es(made, 0)}), con la alineación comprobada en varios puntos." if made and source == made else
                           gap(f"per què la font té {source} fotogrames i l’encode {made}"))
    if check.get("dolby_vision_bad") == 0:
        lines["Dolby Vision"] = "conservado, y comprobado contra los cambios de plano."
    elif before and after and before.get("dovi") and not after.get("dovi"):
        lines["Dolby Vision"] = "no se conserva."
    lines.update(tracks(config, before) if before else dict(Audio=gap("què s’ha fet amb l’àudio"), Subtítulos=gap("què s’ha fet amb els subtítols")))
    count, had = (m and m.get("chapters") for m in (after, before))
    lines["Capítulos"] = gap("els capítols") if count is None else "no hay." if not count and not had else (
        f"{count}, los de la fuente." if count == had else f"{count}. " + gap(f"la font en té {had or 'cap'}: d’on surten els capítols"))
    return lines


def calibration(job, profile, crf, target):
    """The table of the samples, and why this CRF, when the numbers say it."""
    for file in sorted([job / "samples/calibrate_results.json", *job.glob("calib*/samples/calibrate_results.json")]):
        rows = [r for r in read(safe(job, file), []) if r.get("set") == profile and r.get("hmean") is not None]
        if not rows:
            continue
        roles = {p["t"] // 60: p["role"] for p in read(file.with_name("scenes.json"), {}).get("picks", [])}
        crfs, minutes = (sorted({r[k] for r in rows}) for k in ("crf", "minute"))
        values = {(r["minute"], r["crf"]): r["hmean"] for r in rows}
        names = {m: f"min {m}" + (f" ({ROLES.get(roles[m], roles[m])})" if m in roles else "") for m in minutes}
        wide = max(len("Muestra"), *map(len, names.values()))
        table = ["Muestra".ljust(wide) + "".join(f"   CRF {number(c):<4}" for c in crfs)]
        for m in minutes:
            table.append(names[m].ljust(wide) + "".join("   " + (es(values[m, c]) if (m, c) in values else "–").rjust(6) + "  " for c in crfs))
        def top(minutes):
            return max((c for c in crfs if all(values.get((m, c), 0) >= target for m in minutes)), default=None)
        where = re.fullmatch(r"calib_?(.+)", file.parent.parent.name)
        light, goal = [m for m in minutes if roles.get(m) != "fosca"], es(target, 0 if target == int(target) else 1)
        why = (f": el más alto de los medidos en el que todas las muestras llegan a {goal}." if crf == top(minutes) else
               f": el más alto de los medidos en el que llegan a {goal} todas las muestras menos la oscura. " + gap("què es veu a la mostra fosca")
               if light and crf == top(light) else ". " + gap(f"per què el CRF {number(crf)}"))
        return [f"[spoiler=Pruebas de calibración ({f'episodio {where[1]}, ' if where else ''}muestras de 60 s, VMAF media armónica)]", "[code]",
                *(line.rstrip() for line in table), "[/code]", f"Elegido CRF {number(crf)}{why}", "[/spoiler]"]
    return []


def scores(v):
    return f"Media armónica: {es(v['hmean'])}   |   Peor 1%: {es(v['p1'])}   |   Mínimo: {es(v['min'])}"


def judged(title):
    """In the place of the measure, for 4K HDR."""
    return ["Es 4K HDR: el VMAF no se mide sobre la película entera. " + (
        "La calidad se ha comprobado comparando imágenes ampliadas del encode con las de la fuente." if title["cropsSeen"] else gap("mira els crops finals i digues què s’hi veu"))]


def film(job, title):
    config = read(job / "job.json", {})
    before, after = probes([Path(config.get(k, "")) for k in ("source", "output")])
    lines = notes(job, before, after)
    if title["patch"]:
        n = title["patch"]["scenes"]
        lines["Retoque"] = (f"{n} escenas codificadas" if n > 1 else "una escena codificada") + f" de nuevo a CRF {number(title['patch']['crf'])}; el resto es el primer encode."
    out, v = [], title["vmaf"]
    if v:
        out = ["[code]", scores(v), "[/code]"]
        blocks = v.get("per30") or []
        out.append("Medido sobre la película entera, no sobre muestras." + (f" Por bloques de 30 minutos: {' · '.join(es(b, 1) for b in blocks)}." if len(blocks) > 1 else ""))
    else:
        out = judged(title) if title["hdr4k"] else [gap("el VMAF de la pel·lícula sencera")]
    if ss := title["ssimu2"]:
        out.append(f"SSIMULACRA2: media {es(ss['mean'], 1)}, peor 5% {es(ss['p5'], 1)}.")
    return [f"{gap('edició de la font (país, disc o plataforma)')}, {video(before)}", Path(config.get("source", "")).stem], lines, "película completa", out


def series(job, title):
    eps = [e["ep"] for e in title["episodes"]]
    folders = [safe(job, job / "episodes" / ep) for ep in eps]
    configs = [read(f / "job.json", {}) for f in folders]
    metas = probes([Path(c.get(k, "")) for c in configs for k in ("source", "output")])
    each = {ep: notes(f, before, after) if c else {} for ep, f, c, before, after in zip(eps, folders, configs, metas[::2], metas[1::2])}
    same = "los mismos que la fuente ("
    lines = {}
    for name in dict.fromkeys(k for found in each.values() for k in found):
        texts = {}
        for ep, found in each.items():
            text = found.get(name, "nada que decir.")
            if text.startswith(same):  # the count is different in each one
                text = "los mismos que la fuente en cada episodio, con la alineación comprobada en todos."
            texts.setdefault(text, []).append(ep)
        main, *others = sorted(texts, key=lambda text: -len(texts[text]))
        if others and main.endswith("en todos."):
            main_text = main.replace("en cada episodio", f"en {len(texts[main])} episodios").replace("en todos.", "en cada uno.")
        else:
            main_text = main
        lines[name] = " ".join([main_text, *(f"{', '.join(texts[text])}: {text}" for text in others)])
    kinds = Counter(video(m) for m in metas[::2])
    shape = Counter(re.sub(r" ~\S+ Mb/s$", "", k) for k in kinds)
    rates = [t["bytes"] * 8 / m["duration"] / 1e6 for m in metas[::2] if m and m["duration"] for t in m["tracks"] if t["type"] == "video" and t["bytes"]]
    source = [f"{gap('edició de la font (país, disc o plataforma)')}, {join(list(shape))}" + (f" ~{es(sum(rates) / len(rates), 0)} Mb/s de media" if rates else "")]
    found = [(e["ep"], e["vmaf"]) for e in title["episodes"] if e["vmaf"]]
    if not found:
        return source, lines, "episodio completo", judged(title) if title["hdr4k"] else [gap("el VMAF dels episodis sencers")]
    def span(key):
        values = [v[key] for _, v in found]
        return f"{es(min(values))} – {es(max(values))}"
    mean = sum(v["hmean"] for _, v in found) / len(found)
    out = ["[code]", f"Media armónica: {span('hmean')} (media {es(mean)})   |   Peor 1%: {span('p1')}   |   Mínimo: {es(min(v['min'] for _, v in found))}", "[/code]",
           "Medido sobre cada episodio entero, no sobre muestras."]
    if len(found) < len(eps):
        out.append(gap("per què no tenen VMAF: " + ", ".join(e for e in eps if e not in dict(found))))
    wide = max(6, *(len(ep) for ep, _ in found))
    head = f"{'Ep':<{wide}}  Media arm.  Peor 1%  Mínimo"
    rows = [f"{ep:<{wide}}  {es(v['hmean']):>10}  {es(v['p1']):>7}  {es(v['min']):>6}" for ep, v in found]
    half = (len(rows) + 1) // 2 if len(rows) > 12 else len(rows)
    if half < len(rows):
        head, rows = f"{head}      {head}", [f"{a}      {b}".rstrip() for a, b in zip(rows[:half], rows[half:] + [""])]
    out += ["", "[spoiler=VMAF por episodio]", "[code]", head, *rows, "[/code]", "[/spoiler]"]
    return source, lines, f"episodio completo, {len(found)} episodios", out


def draft(job, title):
    many = title["kind"] == "series"
    source, lines, whole, quality = (series if many else film)(job, title)
    config = read(job / ("series.json" if many else "job.json"), {})
    name = title["patch"]["name"] if title["patch"] else title["name"]
    table = calibration(job, title["profile"], title["crf"], title["target"])
    if title["patch"]:
        table = []  # the samples are in the title that it retouches
    return "\n".join([
        f"[center][b][size=22]{name}[/size][/b]",
        f"[size=14]{gap('títol en castellà')} · {gap('direcció')}{f' · {len(title['episodes'])} episodios' if many else ''}[/size][/center]", "",
        "[b][size=16]Fuente[/size][/b]", "[code]", *source, "[/code]", "",
        "[b][size=16]Notas del encode[/size][/b]", "[list]", *(f"[*]{k}: {v}" for k, v in lines.items()), "[/list]", "",
        f"[b][size=16]Calidad — VMAF frente a la fuente ({whole})[/size][/b]" if title["vmaf"] or many and any(e["vmaf"] for e in title["episodes"]) else "[b][size=16]Calidad[/size][/b]",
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


def about(job, title):
    """{state: "final" | "draft" | "new", at (when it was written), stale}, or None while there is nothing to tell yet. Cheap: it reads no video."""
    state = "final" if safe(job, job / FINAL).is_file() else "draft" if safe(job, job / DRAFT).is_file() else "new"
    if state != "final" and not ready(title):
        return None
    file = {"final": FINAL, "draft": DRAFT}.get(state)
    checked = max([stamp(job / "verify_result.json"), stamp(job / "series_summary.json")])
    at = stamp(job / file) if file else None
    return dict(state=state, at=at, stale=bool(file and at < checked))


def get(job, title, new=False):
    said = about(job, title)
    require(said, "La descripció es fa quan l’encode està verificat.", 409)
    require(not new or ready(title), "La descripció es fa quan l’encode està verificat.", 409)
    if new or said["state"] == "new":
        text = draft(job, title)
    else:
        text = safe(job, job / (FINAL if said["state"] == "final" else DRAFT)).read_text(encoding="utf-8-sig")
    return dict(said, text=text, missing=missing(text))


def post(job, title, body):
    require(body.keys() == {"text", "final"} and type(body["final"]) is bool and isinstance(body["text"], str))
    text = body["text"].replace("\r\n", "\n").strip() + "\n"
    require(1 < len(text) < LIMIT, "La descripció és buida o massa llarga.")
    require(ready(title), "La descripció es fa quan l’encode està verificat.", 409)
    final = safe(job, job / FINAL)
    require(not final.exists(), "Aquest títol ja té una descripció, i no s’hi escriu a sobre.", 409)
    if body["final"]:
        require("{FALTA" not in text, "Encara hi ha coses per omplir.")
        try:
            with final.open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except FileExistsError:
            require(False, "Aquest títol ja té una descripció, i no s’hi escriu a sobre.", 409)
    else:
        write(safe(job, job / DRAFT), text.encode())
    return about(job, title)
