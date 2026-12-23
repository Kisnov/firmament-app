import json
from pathlib import Path
import unittest
from unittest.mock import patch

from server import release
from server.base import Error, ident, write
from tests.support import temporary
from tests.test_http import Http


def track(tid, kind, codec="AC-3", language="spa", **more):
    return dict(dict(tid=tid, type=kind, codec=codec, language=language, name=None, channels=6 if kind == "audio" else None, bytes=None,
                     default=False, forced=False, hi=False), **more)


META = dict(width=1920, height=1080, duration=100, dovi=False, hdr=False, chapters=12, tracks=[
    track(0, "video", "AVC/H.264/MPEG-4p10", bytes=350_000_000), track(1, "audio"), track(2, "audio", "DTS-HD Master Audio", "jpn"),
    track(3, "audio", "AC-3", "eng"), track(4, "subtitles", "HDMV PGS", forced=True), track(5, "subtitles", "SubRip/SRT", "cat")])
VMAF = dict(hmean=95.268, p1=88.4, min=81.575, per30=[95.72, 94.37])


def title(**more):
    return dict(dict(name="La neu (2004)", kind="film", gone=False, trim=None, patch=None, step="done", align="ok", profile="film", crf=18, target=95,
                     hdr4k=False, cropsSeen=True, ssimu2=None, vmaf=VMAF, verdict=dict(state="publish")), **more)


class Release(unittest.TestCase):
    def setUp(self):
        self.job = self.enterContext(temporary())
        write(self.job / "verify_result.json", dict(packets_src=181920, packets_enc=181920, alignment_bad=0, dolby_vision_bad=None))

    def text(self, config=None, after=META, meta=META, **more):
        write(self.job / "job.json", dict(source="C:/x/La neu Remux.mkv", output="C:/x/La neu.mkv", **(config or {})))
        with patch.object(release, "probes", return_value=[meta, after]):
            return release.draft(self.job, title(**more))

    def test_measures_are_in_and_the_rest_is_asked(self):
        text = self.text({"mkvmerge_source_args": ["--no-video", "--audio-tracks", "1,2,3"]})
        for piece in ("AVC 1920×1080 ~28 Mb/s", "La neu Remux", "(181.920)", "Media armónica: 95,27   |   Peor 1%: 88,40   |   Mínimo: 81,58",
                      "95,7 · 94,4", "castellano DD 5.1, japonés DTS-HD MA 5.1 e inglés DD 5.1, tal cual. No se ha quitado ninguna pista.",
                      "castellano forzados (PGS), catalán (SRT).", "Capítulos: 12, los de la fuente."):
            self.assertIn(piece, text)
        self.assertEqual(release.missing(text), ["títol en castellà", "direcció", "edició de la font (país, disc o plataforma)"])

    def test_a_conversion_is_told_only_with_its_proof(self):
        config = {"mkvmerge_source_args": ["--no-video", "--audio-tracks", "1", "--no-subtitles"],
                  "mkvmerge_extra": ["--language", "0:jpn", str(self.job / "flac" / "audio_2.flac.mka")]}
        self.assertIn("{FALTA: d’on surt la pista audio_2.flac.mka}", self.text(config))
        write(self.job / "flac" / "audio_flac.json", {"2": {"ok": True}})
        text = self.text(config)
        self.assertIn("el japonés DTS-HD MA 5.1 pasado a FLAC sin pérdida", text)
        self.assertIn("No se incluye: inglés DD 5.1.", text)
        self.assertIn("Subtítulos: ninguno. No se incluyen: castellano forzados (PGS), catalán (SRT).", text)

    def test_what_cannot_be_known_is_asked(self):
        text = self.text({"extra_vf": "eq=gamma=1.1"}, after=dict(META, chapters=3), meta=None, vmaf=None)
        for piece in ("filtre «eq=gamma=1.1»", "còdec, resolució", "l’àudio}", "els subtítols}", "VMAF de la pel·lícula sencera"):
            self.assertIn(piece, text)
        write(self.job / "verify_result.json", dict(packets_src=100, packets_enc=99, alignment_bad=0))
        self.assertIn("la font té 100 fotogrames i l’encode 99}", self.text())

    def test_4k_hdr_says_that_it_is_not_measured(self):
        self.assertIn("comparando imágenes", self.text(vmaf=None, hdr4k=True))
        self.assertIn("{FALTA: mira els crops", self.text(vmaf=None, hdr4k=True, cropsSeen=False))

    def test_the_reason_of_the_crf(self):
        def rows(*values):
            write(self.job / "samples/calibrate_results.json", [dict(minute=m, set="film", crf=c, hmean=v) for m, c, v in values])
        write(self.job / "samples/scenes.json", dict(picks=[dict(t=240, role="exigent"), dict(t=1620, role="fosca")]))
        rows((4, 18.0, 97), (27, 18.0, 95.5), (4, 20, 96), (27, 20, 94))
        self.assertIn("Elegido CRF 18: el más alto de los medidos en el que todas las muestras llegan a 95.", self.text())
        self.assertIn("min 27 (oscura)", self.text())
        self.assertIn("todas las muestras menos la oscura. {FALTA:", self.text(crf=20))
        self.assertIn("Elegido CRF 16. {FALTA: per què el CRF 16}", self.text(crf=16))
        self.assertNotIn("calibración", self.text(profile="anim2d"))

    def test_series_group_what_is_equal(self):
        eps = [dict(ep=f"S01E0{i}", vmaf=dict(hmean=95 + i, p1=90 + i, min=80 + i)) for i in range(1, 4)]
        for i, e in enumerate(eps):
            write(self.job / "episodes" / e["ep"] / "job.json", dict(source="a", output="b"))
            write(self.job / "episodes" / e["ep"] / "verify_result.json", dict(packets_src=100 + i, packets_enc=100 + i))
        metas = [META] * 4 + [dict(META, chapters=0)] * 2
        with patch.object(release, "probes", return_value=metas):
            text = release.draft(self.job, title(kind="series", episodes=eps, vmaf=None))
        self.assertIn("[*]Capítulos: 12, los de la fuente. S01E03: no hay.", text)
        self.assertIn("en cada episodio, con la alineación comprobada en todos.", text)
        self.assertIn("Media armónica: 96,00 – 98,00 (media 97,00)   |   Peor 1%: 91,00 – 93,00   |   Mínimo: 81,00", text)
        self.assertIn("· 3 episodios", text)

    def test_when_there_is_something_to_tell(self):
        self.assertTrue(release.ready(title()))
        for more in (dict(align=None), dict(step="verify", vmaf=None), dict(gone=True), dict(trim={}, verdict=dict(state="reject")), dict(verdict=dict(state="reject")),
                     dict(kind="series", step="encode"), dict(kind="calibration")):
            self.assertFalse(release.ready(title(**more)), more)


class Written(Http):
    def setUp(self):
        super().setUp()
        write(self.job / "job.json", dict(source="C:/x/a.mkv", output="C:/x/b.mkv"))
        write(self.job / "encode_state.json", {})
        self.url = f"/api/v1/titles/{ident(self.job)}/description"

    def send(self, status, **body):
        return self.fetch(self.url, status, self.headers, json.dumps(body).encode())

    def test_draft_and_final(self):
        self.fetch(self.url, 409)
        self.send(409, text="x", final=False)
        write(self.job / "verify_result.json", dict(alignment_bad=0, packets_src=5, packets_enc=5))
        self.fetch(self.url, 409)  # aligned, but its VMAF is still being measured
        write(self.job / "vmaf_full.json", dict(hmean=96, p1=90, min=80, per_30min=[96]))
        self.assertEqual(self.fetch(self.url)["state"], "new")
        self.assertFalse(list(self.job.glob("descripcion*")))  # looking writes nothing
        self.send(200, text="Título: {FALTA: direcció}\r\n", final=False)
        found = self.fetch(self.url)
        self.assertEqual((found["state"], found["text"], found["missing"]), ("draft", "Título: {FALTA: direcció}\n", ["direcció"]))
        self.assertIn("[center]", self.fetch(self.url + "?new=1")["text"])
        self.assertFalse((self.job / release.FINAL).exists())
        self.send(422, text="a {FALTA: b}", final=True)
        self.send(422, text="a {FALTA b", final=True)
        self.send(422, text="  ", final=True)
        self.send(422, text="a", final=1)
        self.assertEqual(self.send(200, text="Hecho", final=True)["state"], "final")
        self.assertEqual((self.job / release.FINAL).read_text("utf-8"), "Hecho\n")
        for final in (True, False):
            self.send(409, text="Otro", final=final)
        self.assertEqual(self.fetch(self.url)["text"], "Hecho\n")
        said = self.fetch(self.url.removesuffix("/description"))["description"]
        self.assertEqual((said["state"], said["stale"], said["at"]), ("final", False, (self.job / release.FINAL).stat().st_mtime))


if __name__ == "__main__":
    unittest.main()
