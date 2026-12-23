"""Whole frames of the source and the encode, in pairs, to compare them where it is published. They are kept beside the encode,
in a folder of their own, and nothing here sends them anywhere: a person uploads them, and pastes the links."""
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import time

from . import release
from .base import Busy, Error, ident, read, require, safe, write
from .describe import Describe
from .scenes import FFMPEG, looking, tone, video
from .sources import _number
from .system import move_new
from .words import WORDS

END, LIST = ".comparativa", "comparativa.json"
TYPICAL = 3  # besides the weakest one and a dark one
LINK = re.compile(r"https?://[^\s,\[\]\"'<>()]+\.(?:png|jpe?g|webp|avif)\b(?:\?[^\s,\[\]\"'<>()]*)?", re.I)
SMALL = re.compile(r"/(show|thumbs?)/|\.(th|md)\.\w+$|_t\.\w+$", re.I)  # the page of a picture, or its thumbnail


def folder(root, job):
    """Beside the encode; for a series, beside its folder. Never inside: a finished folder is not touched."""
    series = read(safe(job, job / "series.json"), None)
    out = Path(series["output_dir"] if series else read(safe(job, job / "job.json"), {})["output"])
    return safe(root / "sortida", out.with_name((out.name if series else out.stem) + END))


def partial(target):
    return target.with_name(target.name + ".firmament.part")


def one(listed, folder, name):
    """One of the pictures of the list, as it is."""
    require(any(name in (p["source"], p["encode"]) for p in listed), "Aquesta imatge no hi és.", 404)
    path = safe(folder, folder / name)
    require(path.is_file(), "Aquesta imatge ja no hi és.", 404)
    return path.read_bytes()


def choose(rows):
    """rows: the final crops, [dict(ep, minute, m, level)] in the order of the film. The weakest, a dark one and some typical ones."""
    rows, chosen = [r for r in rows if r["minute"] is not None], []

    def take(kind, among):
        left = [r for r in among if r not in [c for _, c in chosen]]
        if left:
            middle = statistics.median_low(r["m"] for r in left)
            chosen.append((kind, max(left, key=lambda r: r["m"]) if kind != "typical" else next(r for r in left if r["m"] == middle)))
    take("weakest", rows)
    take("dark", [r for r in rows if r["level"] == "dark"])
    rest = [r for r in rows if r["level"] != "dark"]
    for i in range(TYPICAL):
        take("typical", rest[i * len(rest) // TYPICAL:(i + 1) * len(rest) // TYPICAL])
    return sorted(chosen, key=lambda c: rows.index(c[1]))


def picture(file, at, before, after):
    """The frame shown at `at`, through these filters."""
    with looking:
        try:
            return subprocess.run([FFMPEG, "-v", "error", "-nostdin", "-copyts", "-seek_timestamp", "1", "-ss", f"{max(0, at):.4f}", "-i", str(file), "-map", "0:v:0",
                                   "-frames:v", "1", "-vf", before, *after, "-"], capture_output=True, timeout=180, check=True,
                                  creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            raise Error(422, f"No s’ha pogut llegir una imatge de {file.name}.") from None


def colours(stream):
    """Both files to the same kind of picture. An HD one that does not say its colours is BT.709: FFmpeg would take it for BT.601."""
    if stream.get("color_transfer") == "smpte2084":
        return tone(stream, "pc").replace("tonemap=hable", "tonemap=hable:peak=5")  # one peak for both, whatever each file says of itself
    known = stream.get("color_space") not in (None, "unknown", "unspecified")
    return "" if known or (stream.get("height") or 0) < 720 and (stream.get("width") or 0) < 1280 else "scale=in_color_matrix=bt709,"  # setparams does nothing after a seek


def pair(root, job, minute):
    """(frame, seconds, whether it was HDR, picture of the source, picture of the encode), or None where there is nothing to see."""
    config = read(safe(job, job / "job.json"), {})
    source, output = safe(root / "entrada", Path(config["source"])), safe(root / "sortida", Path(config["output"]))
    require(source.is_file(), "La font ja no hi és, i cal per fer les imatges.", 409)
    require(output.is_file(), "El fitxer encodat ja no hi és.", 409)
    (theirs, _), (ours, _) = video(source), video(output)
    fps, start = _number(ours["r_frame_rate"]), _number(ours.get("start_time")) or 0
    for more in range(0, 10, 2):  # the minute of a crop is rounded: it may fall in a fade or in black
        frame = round((minute * 60 + more) * fps)
        at = start + (frame - .5) / fps  # the middle of the frame before: a rounded timestamp cannot give two different frames
        small = picture(output, at, "scale=64:36,format=gray", ["-f", "rawvideo"])
        if small and statistics.pstdev(small) > 3:
            break
    else:
        return None
    png = ["-c:v", "png", "-f", "image2pipe"]
    crop = f"crop={config['crop']}," if config.get("crop") else ""
    found = [picture(file, at, before + colours(stream) + "format=rgb24", png) for file, stream, before in ((source, theirs, crop), (output, ours, ""))]
    require(all(found) and found[0][16:24] == found[1][16:24], "Les imatges de la font i de l’encode no fan la mateixa mida.", 422)  # width and height of a PNG
    return frame, frame / fps, ours.get("color_transfer") == "smpte2084", *found


def make(root, job, title, crops):
    """The folder with its pictures and their list. It gets its name when it is whole, and never over another one."""
    target = folder(root, job)
    require(not target.exists(), "Ja hi ha una carpeta d’imatges d’aquest títol.", 409)
    places = {e["ep"]: safe(job, job / "episodes" / e["ep"]) for e in title["episodes"]} if title["kind"] == "series" else {None: job}
    rows = [dict(r, ep=ep) for ep, path in places.items() for r in sorted(crops(path), key=lambda r: r["minute"] or 0)]
    part, pairs = safe(root, partial(target)), []
    shutil.rmtree(part, ignore_errors=True)  # what a failed try left
    write(part / LIST, dict(version=1, pairs=[]))
    for kind, row in choose(rows):
        if not (found := pair(root, places[row["ep"]], row["minute"])):
            continue
        frame, seconds, hdr, *both = found
        names = [f"{len(pairs) + 1}{side}.png" for side in ("a_source", "b_encode")]
        for name, data in zip(names, both):
            write(safe(root, part / name), data)
        pairs.append(dict(kind=kind, ep=row["ep"], frame=frame, time=round(seconds, 3), hdr=hdr, source=names[0], encode=names[1]))
        write(part / LIST, dict(version=1, pairs=pairs))
    require(pairs, "No s’ha trobat cap escena amb prou imatge per comparar.")
    move_new(part, target)


def links(text, names):
    """The addresses of the pictures among what was pasted, in the order of `names`."""
    every = list(dict.fromkeys(LINK.findall(text)))
    found = [u for u in every if not SMALL.search(u)]
    if not found and every:
        require(False, "Aquests enllaços són de miniatures o de la pàgina de cada imatge. Calen els directes, els de la imatge sencera.")
    said = [[u for u in found if re.search(rf"(?<![a-z0-9]){name[:2]}[_-]{name[3:-4]}", u, re.I)] for name in names]
    if any(said):  # the host keeps the names: the order does not matter
        wrong = [name for name, urls in zip(names, said) if len(urls) != 1]
        require(not wrong, f"Cal un enllaç, i només un, de cada imatge. Mira {', '.join(wrong)}.")
        return [urls[0] for urls in said]
    require(len(found) == len(names), f"Calen {len(names)} enllaços directes, un per imatge, i n’hi ha {len(found)}.")
    return found


def block(listed, body):
    """The comparison as UNIT3D writes it, from the links that a person pastes."""
    require(body.keys() == {"links", "lang"} and all(isinstance(v, str) for v in body.values()) and body["lang"] in WORDS and len(body["links"]) < 50_000)
    w, pairs = WORDS[body["lang"]], listed["pairs"]
    urls = links(body["links"], [p[side] for p in pairs for side in ("source", "encode")])
    return "\n".join([f"[b][size=16]{w.comparison}[/size][/b]", *([w.toned] if any(p["hdr"] for p in pairs) else []), f"[comparison={w.source}, Encode]",
                      *(" ".join(urls[i:i + 2]) for i in range(0, len(urls), 2)), "[/comparison]"])


class Pictures(Describe):
    """Makes them once an encode is verified and has its crops, or when asked."""
    name, what, defaults = "pictures.json", "la configuració de les imatges", dict(auto=True, since=None, made={})

    def __init__(self, root, state, titles, writes, crops):
        super().__init__(root, state, titles, writes)
        self.crops, self.asked, self.now, self.why = crops, set(), None, {}

    def view(self):
        return dict(auto=self.data["auto"])

    def settings(self, body):
        require(body.keys() == {"auto"} and type(body["auto"]) is bool)
        return self.keep(body)

    @staticmethod
    def ready(title):
        return release.ready(title) and (all(e["cropsDone"] for e in title["episodes"]) if title["kind"] == "series" else title["cropsDone"])

    def about(self, job, title):
        """{state: "done" | "making" | "new" | "failed", folder, pairs (while making, the ones made so far), stale, reason}, or None while there is nothing to compare."""
        try:
            path = folder(self.root, job)
        except (KeyError, TypeError):
            return None
        listed = read(safe(path, path / LIST), None)
        if not listed and not self.ready(title):
            return None
        state = "done" if listed else "making" if ident(job) in self.asked or self.now == job else "failed" if job in self.why else "new"
        return dict(state=state, folder=str(path), pairs=(listed or state == "making" and read(partial(path) / LIST, None) or {}).get("pairs", []),
                    stale=bool(listed and release.stamp(path / LIST) < release.checked(job)),
                    reason=self.why[job] if state == "failed" else None)

    def ask(self, job, title):
        require(self.ready(title), "Les imatges es fan quan l’encode està verificat i té els crops finals.", 409)
        self.asked.add(ident(job))
        self.wake.set()
        return self.about(job, title)

    def due(self, job, title):
        at = release.checked(job)
        if not self.ready(title) or ident(job) not in self.asked and (
                not self.data["auto"] or at < self.data["since"] or self.data["made"].get(ident(job)) == at or self.failed.get(job) == at):
            return None  # one that was made and is no longer there was taken away by a person
        return at

    def work(self, job, title, at):
        self.now = job
        try:
            if not folder(self.root, job).exists():
                make(self.root, job, title, self.crops)
            self.why.pop(job, None)
            with self.writes:
                self.save(made={**self.data["made"], ident(job): at})
            self.asked.discard(ident(job))
        except Busy:
            raise
        except Exception as exc:
            self.asked.discard(ident(job))
            self.why[job] = exc.message if isinstance(exc, Error) else "No s’han pogut fer les imatges. Mira si queda espai al disc."
            raise
        finally:
            self.now = None
