"""A folder of episodes as one title: what is in it, its series.json and the decisions that every episode shares."""
from concurrent.futures import ThreadPoolExecutor
from fnmatch import translate
from functools import lru_cache
from pathlib import Path
import re
import time

from .base import Error, ident, read, require, safe, write
from .sources import CROP, PROFILES, _filename, by_hand, flac_name, mux, probe, retire, source_path, turned, uhd_hdr

EPISODE = re.compile(r"(S\d+)E\d+", re.I)
MARKS = (("forced", r"for[cçz]|forced"), ("hi", r"\bSDH\b|\bsord[oae]?s\b|\bdeaf\b"), ("commentary", r"comment|comenta"))


def ep_id(path):
    """The name series.py gives an episode."""
    match = EPISODE.search(path.name)
    return match[0].upper() if match else path.stem


def natural(text):
    return [int(s) if s.isdigit() else s.casefold() for s in re.split(r"(\d+)", text)]


def files(root, job, data):
    """The episodes series.py would take."""
    source, pattern = Path(data["source_dir"]), data.get("pattern", "*.mkv")
    safe(job if source.is_relative_to(job) else root / "entrada", source)
    require(re.fullmatch(r"[^:/\\]+\.mkv", pattern, re.I), "El patró dels episodis no és vàlid.")
    match = re.compile(translate(pattern), re.I).match  # as Windows does, also where names tell capitals apart
    found = [safe(source, path) for path in (source.iterdir() if source.is_dir() else ()) if not path.name.startswith(".") and match(path.name)]
    require(all(path.is_file() for path in found), "Un episodi no és un fitxer.")
    return sorted(found, key=lambda path: natural(path.name))


def sample(root, job, data):
    """The episode that is analysed and calibrated for all of them."""
    found = files(root, job, data)
    require(found, "No es troba cap episodi a la carpeta de la sèrie.")
    return next((path for path in found if path.name == data.get("sample")), found[0])


def plan(root, job, data):
    """[(episode, source, finished file)] as series.py will make them. Refuses what it could not make."""
    output = safe(root / "sortida", Path(data["output_dir"]))
    rows, names, targets = [], set(), set()
    for path in files(root, job, data):
        name, episode = path.stem, ep_id(path)
        for old, new in data.get("rename", []):
            require(old and not re.search(r'[<>:"/\\|?*\x00-\x1f]', new), "El nom dels fitxers finals no és vàlid.")
            name = name.replace(old, new)
        target = safe(output, output / _filename(name + ".mkv"))
        safe(job, job / "episodes" / episode)
        require(episode not in names, f"Hi ha dos fitxers per al mateix episodi: {episode}.")
        require(target not in targets, "Dos episodis tindrien la mateixa sortida.")
        names.add(episode)
        targets.add(target)
        rows.append((episode, path, target))
    return rows


@lru_cache(1024)
def known(path, stamp):
    return probe(Path(path))


def probes(paths):
    """What each file holds, or None where it cannot be read."""
    def one(path):
        try:
            return known(str(path), path.stat().st_mtime_ns)
        except (Error, OSError):
            return None
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(one, paths))


def shapes(tracks):
    """One name per track, equal in every episode where it is the same track. Two alike in one file are told apart by their order."""
    seen, result = {}, []
    for t in tracks:
        marks = [key for key, words in MARKS if t.get(key) or (key != "forced" or t["type"] == "subtitles")
                 and re.search(words, t.get("name") or "", re.I)]
        shape = "|".join(map(str, (t["type"], t["codec"], t.get("language"), t.get("channels"), *marks)))
        seen[shape] = seen.get(shape, 0) + 1
        result.append(f"{shape}|{seen[shape]}")
    return result


def laid(keys, tracks):
    """What has to be equal for two episodes to share their decisions. series.py looks at the old language field, and stops if it differs."""
    return [f"{key}|{t.get('old')}" for key, t in zip(keys, tracks)]


def picture(metas):
    """The picture of several episodes: the largest size, the smallest one, and the most demanding of the rest."""
    first, hdr = metas[0], {m["hdr"] for m in metas}
    return dict(width=max(m["width"] or 0 for m in metas) or None, height=max(m["height"] or 0 for m in metas) or None,
                least=[min(m[key] or 0 for m in metas) for key in ("width", "height")], fps=first["fps"], duration=first["duration"],
                hdr=True if True in hdr else None if None in hdr else False, dovi=any(m["dovi"] for m in metas), plus=any(m.get("plus") for m in metas))


def made(episodes):
    """The encoder's mark (`sources.mark`) of several episodes, and which ones carry it. No CRF where they differ."""
    marks = [m["made"] for _, m in episodes if m.get("made")]
    names, crfs = sorted({m["encoder"] for m in marks}), {m["crf"] for m in marks}
    return dict(encoder=" i ".join(names), crf=crfs.pop() if len(crfs) == 1 else None, eps=[ep for ep, m in episodes if m.get("made")]) if marks else None


def groups(paths):
    """Episodes with the same tracks in the same places, the largest group first."""
    found, unread = {}, []
    for path, meta in zip(paths, probes(paths)):
        if meta:
            found.setdefault(tuple(laid(shapes(meta["tracks"]), meta["tracks"])), []).append((ep_id(path), meta))
        else:
            unread.append(ep_id(path))
    result = []
    for layout, episodes in sorted(found.items(), key=lambda item: -len(item[1])):
        tracks = []
        for i, key in enumerate(shapes(episodes[0][1]["tracks"])):
            same = [meta["tracks"][i] for _, meta in episodes]
            lines = [t["events"] for t in same if t.get("events") is not None]
            weights = [t.get("bytes") for t in same]
            profiles = {t.get("profile") for t in same}
            tracks.append(dict(same[0], key=key, profile=None if None in profiles else " / ".join(sorted(profiles)), bytes=None if None in weights else sum(weights), rough=any(t.get("rough") for t in same),
                               names=sorted({t.get("name") or "" for t in same}),
                               lines=[min(filter(None, lines), default=0), max(lines)] if lines else None,
                               empty=[ep for (ep, _), t in zip(episodes, same) if t.get("events") == 0]))
        metas = [meta for _, meta in episodes]
        result.append(dict(eps=[ep for ep, _ in episodes], bare=[ep for ep, meta in episodes if meta.get("chapters") == 0], layout=list(layout), durations=[meta["duration"] for meta in metas], tracks=tracks,
                           made=made(episodes), **picture(metas)))
    return result, unread


def folder(root, source_id):
    """What a folder of entrada holds, season by season, to make a title of one of them."""
    path = source_path(root, source_id).parent
    require(path != root / "entrada", "Posa els episodis dins d’una carpeta d’entrada.")
    every = sorted((p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".mkv"), key=lambda p: natural(p.name))
    seasons = {}
    for p in every:
        match = EPISODE.search(p.name)
        seasons.setdefault(match[1].upper() if match else None, []).append(p)
    left = seasons.pop(None, []) if len(seasons) > 1 else []
    result = []
    for season, paths in seasons.items():
        kinds, unread = groups(paths)
        result.append(dict(season=season, groups=kinds, unread=unread, episodes=[
            dict(ep=ep_id(p), id=ident(p), name=p.name, size=p.stat().st_size, copying=time.time() - p.stat().st_mtime < 30) for p in paths]))
    return dict(folder=path.relative_to(root / "entrada").as_posix(), seasons=result, left=[p.name for p in left])


def create(root, body, coming=lambda folder: False):
    source = source_path(root, body.get("sourceId")).parent
    require(source != root / "entrada", "Posa els episodis dins d’una carpeta d’entrada.")
    require(not coming(source.relative_to(root / "entrada")), "Encara hi arriben episodis del NAS. Espera que acabi la còpia.", 409)
    season, rename = body.get("season"), body.get("rename", [])
    require(season is None or isinstance(season, str) and re.fullmatch(r"S\d+", season))
    require(isinstance(rename, list) and len(rename) <= 20
            and all(isinstance(r, list) and len(r) == 2 and all(isinstance(s, str) for s in r) for r in rename))
    job = safe(root, root / "jobs" / _filename(body.get("name")))
    output = safe(root, root / "sortida" / _filename(body.get("output")))
    data = dict(source_dir=source.as_posix(), pattern=f"*{season}E*.mkv" if season else "*.mkv", expected=0, output_dir=output.as_posix(),
                rename=[r for r in rename if r[0] != r[1]], vmaf_target=95, full_vmaf=True, sample=body.get("sample"), job={})
    episodes = plan(root, job, data)
    require(data["sample"] in [path.name for _, path, _ in episodes], "Tria un episodi de mostra.")
    unread = groups([path for _, path, _ in episodes])[1]
    require(not unread, f"No es poden llegir: {', '.join(unread)}. Potser encara s’estan copiant.")
    if output.exists() or job.exists():
        raise Error(409, "Ja existeix la carpeta de feina o la de sortida.")
    try:
        job.mkdir(parents=True)
    except FileExistsError:
        raise Error(409, "Ja existeix la carpeta.") from None
    write(job / "series.json", dict(data, expected=len(episodes)))
    return {"id": ident(job)}


def begun(job):
    """Once an episode has its folder, they all have to follow it."""
    return any((job / "episodes").glob("*"))


def episodes(root, job):
    data = read(safe(job, job / "series.json"))
    kinds, unread = groups(files(root, job, data))
    return dict(groups=kinds, unread=unread, sample=ep_id(sample(root, job, data)))


def decisions(root, job, body):
    file = safe(job, job / "series.json")
    data = read(file)
    if begun(job):
        raise Error(409, "Aquesta sèrie ja ha començat: les decisions ja no es poden canviar.")
    require(isinstance(data, dict) and isinstance(data.get("job"), dict))
    over = data.get("overrides", {})
    if (any(data.get(key) for key in ("eac3_tids", "srt_fix_tids")) or by_hand(data["job"], data.get("flac_tids") or [])
            or any(o.keys() - {"job", "layout", "flac_tids"} or by_hand({**data["job"], **o.get("job", {})}, o.get("flac_tids", data.get("flac_tids")) or []) for o in over.values())):
        raise Error(409, "Aquesta sèrie té pistes o arguments posats a mà. Canvia’ls directament al series.json.")
    profile, crop, asked = body.get("profile"), body.get("crop"), body.get("groups")
    require(profile in PROFILES and (crop is None or isinstance(crop, str) and re.fullmatch(CROP, crop)))
    require(isinstance(asked, list) and all(isinstance(g, dict) and isinstance(g.get("eps"), list) for g in asked))
    kinds, unread = groups(files(root, job, data))
    if unread or [k["eps"] for k in kinds] != [g["eps"] for g in asked]:
        raise Error(409, "Els episodis de la carpeta han canviat. Torna a obrir les decisions.")
    if crop:
        width, height, left, top = map(int, crop.split(":"))
        require(all(left + width <= k["least"][0] and top + height <= k["least"][1] for k in kinds), "El retall no cap a tots els episodis.")
    config, *others = [mux(g.get("tracks"), g.get("order"), k) for g, k in zip(asked, kinds)]
    old = data["job"]
    if (old.get("profile"), old.get("crop") or None) != (profile, crop or None):
        retire(job)
        old.pop("crf", None)
    # The tracks these decisions are for. They also keep two groups apart for series.py, that compares the episodes with the same overrides.
    data["layout"] = kinds[0]["layout"]
    flac = [c.pop("flac_tids") for c in (config, *others)]
    data["flac_tids"] = flac[0]
    before = data.pop("rename_dts", data.get("rename", []))  # the names before FLAC, to have them back
    # One rule names every episode: it says FLAC only when it is true of all of them.
    data["rename"] = [[a, flac_name(b)] for a, b in before] if turned(*((g["tracks"], k) for g, k in zip(asked, kinds))) else before
    if data["rename"] != before:
        data["rename_dts"] = before
    # An empty list has to be written where the first group has some: what is not in an override is taken from there.
    data["overrides"] = {ep: dict(layout=k["layout"], job=c, **{"flac_tids": f} if f or flac[0] else {}) for k, c, f in zip(kinds[1:], others, flac[1:]) for ep in k["eps"]}
    if not flac[0]:
        del data["flac_tids"]
    seen = picture([dict(k, width=w, height=h) for k in kinds for w, h in ((k["width"], k["height"]), k["least"])])
    data["job"] = {**old, **config, "profile": profile, "crop": crop, **{key: seen[key] for key in ("width", "height", "hdr", "dovi", "fps")}}
    data.update(expected=sum(len(k["eps"]) for k in kinds), full_vmaf=not uhd_hdr(seen))
    write(file, data)
    return {"id": ident(job)}


def agrees(data, paths):
    """Whether every episode still has the tracks that were decided for it."""
    (kinds, unread), over = groups(paths), data.get("overrides", {})
    return not unread and all(over.get(ep, data).get("layout") == k["layout"] for k in kinds for ep in k["eps"])
