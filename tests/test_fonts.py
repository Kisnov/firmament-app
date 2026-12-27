import struct
import subprocess
import unicodedata
import unittest
from unittest.mock import patch

from server import demo, fonts, sources, tracks
from server.app import App
from server.base import Error
from tests.support import temporary

HEAD = "[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
EVENTS = "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"


def ass(styles, lines):
    return HEAD + "".join(f"Style: {name},{font},20\n" for name, font in styles) + EVENTS + "".join(
        f"Dialogue: 0,0:00:0{n % 10}.00,0:00:0{n % 10}.50,{style},,0,0,0,,{text}\n" for n, (style, text) in enumerate(lines))


def font(*said, platform=3, kinds=(1, 4, 6), kind=b"\0\1\0\0"):
    """The smallest file with a name table: its family, full and PostScript names."""
    rows, texts = b"", b""
    for name, n in zip(said, kinds):
        raw = name.encode("utf-16-be" if platform == 3 else "mac_roman")
        rows += struct.pack(">6H", platform, 1, 0x409, n, len(raw), len(texts))
        texts += raw
    table = struct.pack(">HHH", 0, len(said), 6 + len(rows)) + rows + texts
    return kind + struct.pack(">HHHH", 1, 0, 0, 0) + struct.pack(">4sIII", b"name", 0, 28, len(table)) + table


class WantedTests(unittest.TestCase):
    STYLES = [("Default", "Gill"), ("Cartell", "@Matisse"), ("Mai", "Papyrus")]

    def wanted(self, *lines):
        return fonts.wanted(ass(self.STYLES, lines))

    def test_only_what_a_line_shows(self):
        self.assertEqual(self.wanted(("Default", "Hola"), ("Default", "Adéu"), ("Cartell", "Bar")), {"Gill": 2, "Matisse": 1})
        self.assertEqual(self.wanted(("Mai", r"{\p1}m 0 0 l 9 9{\p0}"), ("Mai", r"{\i1}\N\h"), ("Mai", "")), {})
        self.assertEqual(self.wanted(("Default", r"{\p1}m 0 0{\p}Hola{\p1}m 0 0{\p\fnUn}nens")), {"Gill": 1, "Un": 1})  # empty: the drawing ends
        self.assertEqual(self.wanted(("*Cartell", "Bar"), ("No hi és", "Cau al Default")), {"Matisse": 1, "Gill": 1})

    def test_the_font_changes_inside_a_line(self):
        self.assertEqual(self.wanted(("Default", r"{\fnDumbledor 1\fs30}Hola {\fngill}nens")), {"Dumbledor 1": 1, "gill": 1})
        self.assertEqual(self.wanted(("Default", r"{\fnUn}{\fnDos}Hola")), {"Dos": 1})
        self.assertEqual(self.wanted(("Default", r"{\fnUn}{\r}a{\rCartell}b{\fn}c")), {"Gill": 1, "Matisse": 1})
        self.assertEqual(self.wanted(("Default", r"{\pos(3,4)\pbo2\fnUn}a")), {"Un": 1})  # neither of the two is a drawing

    def test_the_empty_tag_goes_back_to_the_last_style(self):
        self.assertEqual(self.wanted(("Default", r"{\rCartell\fnUn}a{\fn}b")), {"Un": 1, "Matisse": 1})

    def test_without_a_default_style_it_is_arial(self):
        self.assertEqual(fonts.wanted(ass([("Cartell", "Impact")], [("No hi és", "a")])), {"Arial": 1})

    def test_a_comment_does_not_count(self):
        self.assertEqual(fonts.wanted(ass(self.STYLES, [("Default", "a")]) + "Comment: 0,0:00:01.00,0:00:02.00,Mai,,0,0,0,,nota\n"), {"Gill": 1})


class NamesTests(unittest.TestCase):
    def test_names(self):
        with temporary() as root:
            for data, want in ((font("Gill", "Gill Sans"), {"gill", "gill sans"}), (font("Vella", platform=1), {"vella"}),
                               (font("Gill", "Gill Sans", "GillSans"), {"gill", "gill sans"}),
                               (font("Gill", "Gill Sans", "GillSans", kind=b"OTTO"), {"gill", "gillsans"}), (b"", set()), (b"no soc cap lletra", set()), (font("Gill")[:40], set())):
                (root / "x.ttf").write_bytes(data)
                with open(root / "x.ttf", "rb") as file:
                    self.assertEqual(fonts.names(file), want)


class LooseTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.entry, self.out = self.root / "entrada", self.root / "sortida"
        self.entry.mkdir()
        self.out.mkdir()
        (self.root / "pc").mkdir()
        self.enterContext(patch.object(fonts, "FONTS", [self.root / "pc"]))
        self.app = App(self.root, self.root / "state")
        self.addCleanup(self.app.sky.pool.shutdown)
        demo.audio_files(self.entry, 20, .137)
        ref, dub = sorted(self.entry.iterdir(), key=lambda p: "CA" in p.name)
        self.base, self.other = self.entry / "base.mkv", self.entry / "altra.mkv"
        for path, out, name in ((ref, self.base, "Gill"), (dub, self.other, "Matisse")):
            (self.root / f"{name}.ttf").write_bytes(font(name))
            subprocess.run([sources.MKVMERGE, "-q", "-o", out, path, *fonts.attach([self.root / f"{name}.ttf"])], check=True)
        self.lines = [("A", "u"), ("A", "dos"), ("B", "tres"), ("C", "quatre"), ("D", "cinc")]
        self.ass = self.entry / "solt.ass"
        self.ass.write_text(ass([("A", "gill"), ("B", "Matisse"), ("C", "Dumbledor"), ("D", "Comic"), ("E", "Papyrus")], self.lines), "utf8")

    def source(self, path):
        return next(s["id"] for s in self.app.get(["tracks", "sources"], {}) if s["name"] == path.name)

    def do(self, d, action, **body):
        return self.app.post(["tracks", d["id"], action], dict(body, rev=d["rev"]))

    def begin(self, *others, base=None):
        d = self.app.get(["tracks", self.app.post(["tracks"], dict(sourceId=self.source(base or self.base)))["id"]], {})
        for path in others:
            d = self.do(d, "files", add=self.source(path))
        return d

    def keep(self, d, output="final.mkv"):
        rows = [{k: t[k] for k in ("file", "tid", "keep", "reencode", "name", "language", *tracks.MARKS)} for t in d["tracks"]]
        loose = {f["id"] for f in d["files"] if f["file"].endswith(".ass")}
        for row in rows:
            if row["file"] in loose:
                row.update(keep=True, name="Català", language="cat")
        d = self.do(d, "save", tracks=rows, output=output)
        for file in loose:
            d = self.do(d, "files", file=file, ms=0)
        return d

    def make(self, d, code=0):
        rid = self.app.post(["tracks", d["id"], "runs"], dict(requestId=d["rev"][:20], action="create", rev=d["rev"]))["runId"]
        child = self.app.runs.children[rid]
        self.addCleanup(child.wait, 300)
        self.assertEqual(child.wait(300), code, (self.app.job(d["id"]) / "lab_runs" / (rid + ".log")).read_text("utf8"))
        return self.app.get(["tracks", d["id"]], {})

    def missing(self, d, file=0):
        return {m["font"]: m["found"] and (m["found"]["place"], m["found"]["files"]) for m in d["files"][file]["fonts"]["missing"]}

    def test_from_the_warning_to_the_new_file(self):
        (self.entry / "dúmb.otf").write_bytes(font("Dumbledor"))
        (self.root / "pc" / "comic.ttf").write_bytes(font("Comic"))
        d = self.begin(self.ass, self.other)
        self.assertIsNone(d["files"][0]["fonts"])  # it does not go in yet
        d = self.keep(d)
        self.assertIsNone(d["files"][1]["fonts"])
        self.assertEqual(self.missing(d), dict(Matisse=("file", ["Matisse.ttf"]), Dumbledor=("entrada", ["dúmb.otf"]), Comic=("pc", ["comic.ttf"])))
        before = d["rev"]
        with self.assertRaises(Error):
            self.do(d, "fonts", add=["Papyrus"])
        d = self.do(d, "fonts", add=["Matisse", "Dumbledor"])
        self.assertNotEqual(d["rev"], before)
        self.assertEqual(self.missing(d), dict(Comic=("pc", ["comic.ttf"])))
        self.assertEqual({a["font"] for a in d["files"][0]["fonts"]["added"]}, {"Matisse", "Dumbledor"})
        d = self.do(d, "files", remove=d["files"][1]["id"])  # it was copied: the film it came from can go
        (self.entry / "dúmb.otf").unlink()
        d = self.make(d)  # one is still missing, and that stops nothing
        self.assertEqual({unicodedata.normalize("NFC", name) for name, _ in fonts.carried(self.out / d["made"])}, {"Gill.ttf", "Matisse.ttf", "dúmb.otf"})
        d = self.do(d, "fonts", remove="Dumbledor")
        self.assertIsNone(d["made"])
        self.assertEqual(self.missing(d), dict(Dumbledor=None, Comic=("pc", ["comic.ttf"])))
        with self.assertRaises(Error):
            self.do(d, "fonts", remove="Dumbledor")

    def test_nothing_is_said_when_nothing_is_missing(self):
        self.lines = self.lines[:2]
        self.ass.write_text(ass([("A", "Gill"), ("B", "Papyrus")], self.lines), "utf8")
        d = self.keep(self.begin(self.ass))
        self.assertEqual(d["files"][0]["fonts"], dict(missing=[], added=[], read=True))
        self.assertFalse(self.make(d)["error"])

    def test_the_episode_before_lends_its_fonts(self):
        self.ass.write_text(ass([("A", "Matisse")], self.lines[:1]), "utf8")
        d = self.keep(self.begin(self.ass, self.other), "primer.mkv")
        self.make(self.do(d, "fonts", add=["Matisse"]))
        self.other.unlink()
        d = self.keep(self.begin(self.ass, self.out / "primer.mkv", base=self.base), "segon.mkv")
        self.assertEqual(self.missing(d), dict(Matisse=("file", ["Matisse.ttf"])))

    def test_fonts_written_inside_the_ass(self):
        raw, out = font("Matisse"), ""  # 3 bytes in 4 letters, from the sign 33 on
        for at in range(0, len(raw), 3):
            piece = raw[at:at + 3]
            bits = int.from_bytes(piece.ljust(3, b"\0"))
            out += "".join(chr((bits >> shift & 63) + 33) for shift in (18, 12, 6, 0))[:len(piece) + 1]
        body = "\n".join(out[i:i + 80] for i in range(0, len(out), 80))
        self.ass.write_text(ass([("A", "Matisse")], self.lines[:1]).replace("\n[Events]", f"\n[Fonts]\nfontname: matisse.ttf\n{body}\n\n[Events]"), "utf8")
        d = self.keep(self.begin(self.ass))
        self.assertEqual(self.missing(d), {})
        self.assertIn("matisse", {said for _, names in fonts.carried(self.out / self.make(d)["made"]) for said in names})

    def test_a_file_that_cannot_be_read_stops_nothing(self):
        with patch.object(fonts, "carried", side_effect=Error(500, "x")):
            d = self.keep(self.begin(self.ass))
        self.assertEqual(d["files"][0]["fonts"], dict(missing=[], added=[], read=False))
        with patch.object(fonts, "carried", side_effect=Error(500, "x")):
            self.assertEqual(fonts.chosen(tracks.Work(self.app.job(d["id"]))), [])
        (self.entry / "u").mkdir()
        (self.entry / "u" / "tipus.ttf").write_bytes(font("Matisse"))  # two weights, each in its folder, with the same name
        (self.entry / "tipus.ttf").write_bytes(font("Matisse", "Matisse Bold"))
        d = self.do(d, "fonts", add=["Matisse"])
        work = tracks.Work(self.app.job(d["id"]))
        with patch.object(fonts, "carried", side_effect=Error(500, "x")):  # what was chosen is not lost in silence
            self.assertEqual([path.name for path in fonts.chosen(work)], ["tipus.ttf"] * 2)


if __name__ == "__main__":
    unittest.main()
