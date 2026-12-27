"""The fonts that loose ASS subtitles ask for: which ones the new file would lack, and where there is one to add. It only warns."""
from collections import Counter
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from . import audio, sources
from .base import Error, require, write
from .system import FONTS

MIME = {".ttf": "font/ttf", ".otf": "font/otf", ".ttc": "font/collection", ".otc": "font/collection"}
STYLE = "name,fontname"
EVENT = "layer,start,end,style,name,marginl,marginr,marginv,effect,text"
FAILED = (Error, OSError, subprocess.SubprocessError, ValueError, KeyError)


def text(path):
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def wanted(ass):
    """{font: lines that show words in it}. One that is only in the styles, in a comment or in a drawing does not count."""
    section, orders, styles, events = "", {}, {}, []
    for line in ass.splitlines():
        if re.fullmatch(r"\[[\w+ ]+\]\s*", line):
            section = line.strip().lower()
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if key == "format":
            orders[section] = [x.strip().lower() for x in value.split(",")]
        elif key == "style" and "styles" in section:
            row = dict(zip(orders.get(section, STYLE.split(",")), (x.strip() for x in value.split(","))))
            styles[row.get("name", "").lstrip("*")] = row.get("fontname", "")
        elif key == "dialogue" and section == "[events]":
            order = orders.get(section, EVENT.split(","))
            events.append(dict(zip(order, value.split(",", len(order) - 1))))
    plain = next((font for name, font in styles.items() if name.lower() == "default"), "Arial")  # what libass falls back to
    found, called = Counter(), {}
    for event in events:
        own = base = font = styles.get(event.get("style", "").strip().lstrip("*"), plain)
        drawing, seen = False, set()
        for tags, words in re.findall(r"\{([^}]*)\}|([^{]+|\{)", event.get("text", "")):
            for tag, value in re.findall(r"\\(fn|r|p(?=\d|\s*(?:\\|$)))([^\\]*)", tags):
                value = value.strip()
                if tag == "p":
                    drawing = int(re.match(r"\d*", value)[0] or 0) > 0
                elif tag == "r":
                    font = base = styles.get(value, own)
                else:
                    font = base if value in ("", "0") else value
            if not drawing and re.sub(r"\\[Nnh]", "", words).strip():
                name = font.lstrip("@").strip()  # @: the same one, for vertical text
                seen.add(name.lower())
                called.setdefault(name.lower(), name)
        found.update(seen - {""})
    return {called[key]: n for key, n in found.most_common()}


def names(file):
    """What libass finds an attached font by, in small letters: its family, and its full name, or the PostScript one if its outlines are.
    Empty if it is not a font."""
    def take(at, form):
        file.seek(at)
        return struct.unpack(form, file.read(struct.calcsize(form)))

    out = set()
    try:
        starts = take(12, f">{take(8, '>I')[0]}I") if take(0, "4s")[0] == b"ttcf" else (0,)
        for start in starts:
            windows, others = set(), set()
            kinds = (1, 6) if take(start, "4s")[0] == b"OTTO" else (1, 4)
            tables = {tag: at for tag, _, at, _ in (take(start + 12 + 16 * i, ">4sIII") for i in range(take(start + 4, ">H")[0]))}
            at = tables[b"name"]
            _, count, texts = take(at, ">HHH")
            for i in range(count):
                platform, _, _, kind, length, offset = take(at + 6 + 12 * i, ">6H")
                if kind in kinds:
                    raw = take(at + texts + offset, f"{length}s")[0]
                    said = raw.decode("mac_roman" if platform == 1 else "utf-16-be", "ignore").strip("\0 ").lower()
                    (windows if platform == 3 else others).add(said)
            out |= windows or others
    except (struct.error, KeyError, OSError, OverflowError, MemoryError):
        pass
    return frozenset(out - {""})


@lru_cache(4096)
def _names(path, stamp):
    with open(path, "rb") as file:
        return names(file)


def known(path):
    try:
        return _names(str(path), path.stat().st_mtime_ns)
    except OSError:
        return frozenset()


def extract(path, folder):
    """The fonts that a file carries, taken out to a folder: [(its name there, file)]."""
    if path.suffix.lower() == ".ass":  # some carry them written as text: mkvmerge knows how to read that
        if "[fonts]" not in text(path).lower():
            return []
        carrier = folder / "fonts.mks"
        subprocess.run([sources.MKVMERGE, "-q", "-o", carrier, path], capture_output=True, timeout=60)
        path = carrier
    found = [(str(a["id"]), re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", a.get("file_name") or "font"), a.get("content_type") or "")
             for a in sources._inspect(sources.MKVMERGE, "-J", str(path)).get("attachments", [])]
    found = [(n, name) for n, name, kind in found if Path(name).suffix.lower() in MIME or re.search("font|truetype|opentype", kind)]
    if found:
        tool = Path(sources.MKVMERGE)
        subprocess.run([tool.with_name("mkvextract" + tool.suffix), path, "attachments", *(f"{n}:{folder / n}" for n, _ in found)],
                       capture_output=True, timeout=120)
    require(all((folder / n).is_file() for n, _ in found), "No s’han pogut llegir els tipus de lletra.")
    return [(name, folder / n) for n, name in found]


@lru_cache(64)
def _carried(path, stamp):
    with tempfile.TemporaryDirectory() as folder:
        return [(name, known(file)) for name, file in extract(Path(path), Path(folder))]


def carried(path):
    return _carried(str(path), path.stat().st_mtime_ns)


def files():
    """Those installed in this computer."""
    for folder in FONTS:
        for directory, _, found in Path(folder).walk():
            yield from (directory / name for name in found if name.lower().endswith(tuple(MIME)))


def parts(work):
    """The loose ASS that have a line in the new file, the files whose fonts go into it, and the rest of the files."""
    kept = {t["file"] for t in work.data["tracks"] if t["keep"] and "SubStation" in t["codec"]}
    goes = [f for f in work.files() if f["id"] in kept or f is work.data["base"]]
    return [f for f in goes if f["file"].lower().endswith(".ass")], goes, [f for f in work.files() if f not in goes]


def find(work, font):
    """The nearest place with a font of this name: (place, file of the work or None, [file names]), or None."""
    key = font.lower()
    for file in parts(work)[2]:
        try:
            if mine := [name for name, said in carried(work.source(file)) if key in said]:
                return "file", file, mine
        except FAILED:
            continue
    loose = [(place, path) for place, path in audio.media(work.root, tuple(MIME)) if key in known(path)]
    loose = loose or [("pc", path) for path in files() if key in known(path)]
    return (loose[0][0], None, [path for place, path in loose if place == loose[0][0]]) if loose else None


def look(work):
    """{id of a loose ASS: {missing:[{font, lines, found}], added:[{font, files}], read}} of those that go into the new file."""
    loose, goes, _ = parts(work)
    out, chosen = {}, work.data.get("fonts", {})
    try:
        have = {name for file in goes for _, said in carried(work.source(file)) for name in said} if loose else set()
        asked = {file["id"]: wanted(text(work.source(file))) for file in loose}
    except FAILED:
        return {file["id"]: dict(missing=[], added=[], read=False) for file in loose}
    for key, needed in asked.items():
        out[key] = row = dict(missing=[], added=[], read=True)
        for font, lines in needed.items():
            if font.lower() in have:
                continue
            if font.lower() in chosen:
                row["added"].append(dict(font=font, files=[Path(name).name for name in chosen[font.lower()]]))
                continue
            found = find(work, font)
            row["missing"].append(dict(font=font, lines=lines, found=found and dict(
                place=found[0], file=found[1] and found[1]["id"], files=sorted({Path(name).name for name in found[2]}))))
    return out


def choose(work, body):
    """Adds the fonts found with these names, or takes one out. They are copied beside the recipe: it does not depend on them staying."""
    fonts = work.data.setdefault("fonts", {})
    if body.keys() == {"rev", "remove"}:
        require(fonts.pop(str(body["remove"]).lower(), None), "Aquest tipus de lletra ja no hi és.", 409)
        return
    require(body.keys() == {"rev", "add"} and isinstance(body["add"], list) and all(isinstance(x, str) for x in body["add"]))
    missing = {row["font"].lower() for file in look(work).values() for row in file["missing"]}
    for font in body["add"]:
        place = find(work, font) if font.lower() in missing else None
        require(place, f"Ja no es troba «{font}».", 409)
        with tempfile.TemporaryDirectory() as folder:
            taken = [(name, path) for name, path in extract(work.source(place[1]), Path(folder)) if name in place[2]] if place[1] else [
                (path.name, path) for path in place[2]]
            kept = set()
            for name, path in taken:
                if font.lower() in known(path):
                    data = path.read_bytes()
                    kept.add(own := f"fonts/{hashlib.sha256(data).hexdigest()[:12]}/{name}")
                    if not work.path(own).exists():
                        write(work.path(own), data)
        fonts[font.lower()] = sorted(kept)


def chosen(work):
    """The files to attach: of the fonts chosen, those that some line still needs. All of them if that cannot be known."""
    files = look(work).values()
    needed = {row["font"].lower() for file in files for row in file["added"]}
    paths = {work.path(name) for font, names in work.data.get("fonts", {}).items()
             if font in needed or not all(file["read"] for file in files) for name in names}
    require(all(path.is_file() for path in paths), "Falta un dels tipus de lletra triats. Treu-lo i torna’l a afegir.", 409)
    return sorted(paths)


def attach(paths):
    return [x for path in paths for x in ("--attachment-mime-type", MIME.get(path.suffix.lower(), "font/ttf"), "--attachment-name", path.name, "--attach-file", path)]
