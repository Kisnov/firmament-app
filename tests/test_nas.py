import hashlib
import os
import time
import unittest
from unittest.mock import Mock, patch

from server import check, nas
from server.app import App
from server.base import Error, read, write
from server.system import WINDOWS
from tests.support import temporary


def mkv(*tracks):
    return [dict(id=i, type=t[0], properties=dict(dict(tag_duration="01:30:00.5", language="und"), **t[1])) for i, t in enumerate(tracks)]


class NasTests(unittest.TestCase):
    def setUp(self):
        base = self.enterContext(temporary())
        self.root, self.share = base / "root", base / "share"
        for name in ("jobs", "entrada", "sortida"):
            (self.root / name).mkdir(parents=True)
        for name in ("per-fer/film", "per-fer/anim2d", "per-fer/altres", "fets/movies", "fets/tv"):
            (self.share / name).mkdir(parents=True)
        self.app = App(self.root, base / "state")
        self.addCleanup(self.app.sky.pool.shutdown)
        self.nas = self.app.nas
        self.nas.data["me"] = "pc"
        self.enterContext(patch("server.nas.SETTLE", 0))
        self.enterContext(patch("server.nas.ROOM", 0))
        self.problems = self.enterContext(patch("server.nas.check.problems", return_value=[]))
        self.nas.settings(dict(share=str(self.share)))

    def drop(self, name, data=b"film" * 1000):
        write(self.share / "per-fer" / name, data)
        return self.share / "per-fer" / name

    def view(self):
        self.app.until = 0
        return self.app.snapshot()["nas"]

    def title(self, name="Alba", state="publish", source="Alba.mkv", data=b"encode" * 5000):
        """A finished title, as the reader would give it."""
        out = self.root / "sortida" / (name + ".mkv")
        write(out, data)
        write(self.root / "jobs" / name / "job.json", dict(source=str(self.root / "entrada" / source), output=str(out)))
        self.verdict = state
        self.enterContext(patch.object(self.nas, "titles", lambda: [dict(name=name, kind="film", gone=False, verdict=dict(state=self.verdict))]))
        return out

    def test_settings(self):
        for body in ({}, dict(share="encodes"), dict(share=str(self.root)), dict(share=str(self.root / "jobs")), dict(share=str(self.root.parent)),
                     dict(share="\\\\?\\C:\\x"), dict(share="C:\\a\\..\\b"), dict(share=3), dict(paused=1), dict(other=1)):
            with self.assertRaises(Error, msg=body):
                self.nas.settings(body)
        self.nas.settings(dict(share=f' "{self.share}\\" '))
        self.assertEqual(self.view()["share"], str(self.share))
        self.nas.settings(dict(share=str(self.share / "no hi és")))
        self.nas.tick()
        self.assertEqual(self.view()["state"], "away")
        self.nas.settings(dict(share=str(self.share / "fets")))
        self.nas.tick()
        self.assertEqual(self.view()["state"], "folders")
        self.nas.settings(dict(share=None))
        self.nas.tick()
        self.assertEqual(self.view()["state"], "off")

    def test_takes_a_film_once(self):
        source = self.drop("anim2d/Alba.mkv")
        self.drop("anim2d/@eaDir/Alba.mkv")
        self.drop("altres/Boira.mkv")
        self.drop("film/llegeix-me.txt")
        self.nas.tick()
        local = self.root / "entrada/Alba.mkv"
        self.assertEqual(local.read_bytes(), source.read_bytes())
        self.assertEqual([p.name for p in (self.root / "entrada").iterdir()], ["Alba.mkv"])
        self.assertTrue(source.exists())
        self.assertEqual(int(local.stat().st_mtime), int(source.stat().st_mtime))
        self.assertEqual([(a["name"], a["profile"], a["count"]) for a in self.view()["arrived"]], [("Alba.mkv", "anim2d", 1)])
        self.assertEqual(self.nas.origin(str(local)), "anim2d")
        self.nas.tick()
        self.assertEqual(self.view()["rows"], [])
        write(self.root / "jobs/Alba/job.json", dict(source=local.as_posix(), output=str(self.root / "sortida/Alba.mkv")))
        self.assertEqual(self.view()["arrived"], [])  # it has a title now

    def test_waits_until_it_is_whole(self):
        source = self.drop("film/Alba.mkv")
        with patch("server.nas.SETTLE", 180), patch("server.nas.time.monotonic", side_effect=lambda: self.now):
            self.now = 1000
            self.nas.tick()
            self.now = 1170
            write(source, b"longer" * 1000)
            self.nas.tick()
            self.now = 1200
            self.nas.tick()
            self.assertEqual([r["state"] for r in self.nas.rows], ["settling"])
            self.assertEqual(list((self.root / "entrada").iterdir()), [])
            self.now = 1351
            self.nas.tick()
        self.assertEqual((self.root / "entrada/Alba.mkv").read_bytes(), b"longer" * 1000)

    @unittest.skipUnless(WINDOWS, "only Windows can tell")
    def test_waits_for_whoever_is_still_writing_it(self):
        source = self.drop("film/Alba.mkv")  # a copy from Windows has its whole size and date from the start
        with source.open("r+b"):
            self.nas.tick()
            self.assertEqual((list((self.root / "entrada").iterdir()), self.nas.trouble, self.nas.seen), ([], {}, {}))
        self.nas.tick()
        self.assertTrue((self.root / "entrada/Alba.mkv").is_file())

    def test_goes_on_after_a_cut(self):
        source, data = self.drop("film/Alba.mkv", os.urandom(300_000)), None
        with patch("server.nas.BLOCK", 65536), patch("server.nas.BACK", 65536):
            real, seen = self.nas.tell, []

            def cut(*args):
                step = real(*args)

                def inner(done):
                    seen.append(done)
                    if len(seen) == 3:
                        self.nas.settings(dict(paused=True))
                    step(done)
                return inner

            with patch.object(self.nas, "tell", cut):
                self.nas.tick()
                part = self.root / "entrada/Alba.mkv.firmament.part"
                self.assertEqual(part.stat().st_size, 3 * 65536)
                self.nas.tick()
                self.assertEqual(len(seen), 3)
                self.nas.settings(dict(paused=False))
                self.nas.tick()
            self.assertEqual(seen[3], 3 * 65536)  # the last block again, not the whole file
        self.assertEqual((self.root / "entrada/Alba.mkv").read_bytes(), source.read_bytes())
        self.assertFalse(part.exists())

    def test_never_writes_over_what_is_there(self):
        source = self.drop("film/Alba.mkv")
        local = self.root / "entrada/Alba.mkv"
        write(local, b"mine" * 1000)  # as long as the one that comes
        write(self.root / "entrada/Boira.mkv.part", b"not ours")
        self.drop("film/Boira.mkv")
        for _ in range(3):
            self.nas.tick()
        self.assertEqual([(r["name"], r["state"]) for r in self.view()["rows"]], [("Alba.mkv", "problem")])
        self.assertEqual((local.read_bytes(), self.nas.origin(str(local))), (b"mine" * 1000, None))
        self.assertEqual((self.root / "entrada/Boira.mkv.part").read_bytes(), b"not ours")
        # Another film of the same size and name, later: the one already taken stays, and it is said.
        write(source.with_name("Boira.mkv"), b"FILM" * 1000)
        os.utime(source.with_name("Boira.mkv"), (1, 1))
        for _ in range(3):
            self.nas.tick()
        self.assertEqual([r["name"] for r in self.view()["rows"]], ["Alba.mkv", "Boira.mkv"])
        self.assertEqual((self.root / "entrada/Boira.mkv").read_bytes(), b"film" * 1000)

    def test_a_file_that_appears_during_the_copy_stays(self):
        real, spots = nas.copy, dict(take=self.root / "entrada/Alba.mkv", give=self.share / "fets/movies/Alba.mkv")
        self.drop("film/Alba.mkv")
        for spot in spots.values():
            def meanwhile(*args):
                write(spot, b"somebody else's")
                return real(*args)
            with patch("server.nas.copy", meanwhile):
                self.nas.tick()
            self.assertEqual(spot.read_bytes(), b"somebody else's")
            self.title()
            self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.assertEqual([r["reason"] for r in self.nas.rows], ["Ja hi ha un altre fitxer amb aquest nom."])

    def test_a_source_that_changes_during_the_copy(self):
        source, real = self.drop("film/Alba.mkv"), nas.copy

        def meanwhile(*args):
            done = real(*args)
            write(source, b"FILM" * 1500)
            return done

        with patch("server.nas.copy", meanwhile):
            self.nas.tick()
        self.assertFalse((self.root / "entrada/Alba.mkv").exists())
        self.nas.tick()
        self.assertEqual((self.root / "entrada/Alba.mkv").read_bytes(), b"FILM" * 1500)

    def test_a_change_within_the_same_second(self):
        source, real = self.drop("film/Alba.mkv"), nas.copy
        size, at = source.stat().st_size, source.stat().st_mtime_ns // 10**9 * 10**9

        def meanwhile(*args):
            done = real(*args)
            write(source, b"x" * size)
            os.utime(source, ns=(at + 5000, at + 5000))
            return done

        os.utime(source, ns=(at, at))
        with patch("server.nas.copy", meanwhile):
            self.nas.tick()
        self.assertFalse((self.root / "entrada/Alba.mkv").exists())

    def test_a_copy_that_a_power_cut_spoiled_is_made_again(self):
        data = os.urandom(300_000)
        self.drop("film/Alba.mkv", data)

        def cut(source, part, resume, tell):
            part.write_bytes(data[:65536] + bytes(65536) + data[131072:262144])
            raise OSError("power")

        with patch("server.nas.BLOCK", 65536), patch("server.nas.BACK", 65536):
            with patch("server.nas.copy", cut):
                self.nas.tick()
            self.nas.tick()
        self.assertEqual((self.root / "entrada/Alba.mkv").read_bytes(), data)

    def test_what_cannot_be_read_does_not_stop_the_rest(self):
        self.drop("film/Alba.mkv")
        real = nas.stamp

        def broken(path):
            if path.name == "Boira.mkv":
                raise PermissionError(13, "Denied")
            return real(path)

        self.drop("anim2d/Boira.mkv")
        with patch("server.nas.stamp", broken):
            self.nas.tick()
            self.nas.tick()
        self.assertEqual((self.nas.state, [(r["name"], r["state"]) for r in self.nas.rows]), ("ok", [("Boira.mkv", "problem")]))
        self.assertTrue((self.root / "entrada/Alba.mkv").is_file())

    def test_a_name_too_long_for_its_temporary_one(self):
        name = "L" * 240 + ".mkv"
        self.assertEqual(nas.temporary(self.root / "Alba.mkv", "pc").name, "Alba.mkv.pc.firmament.part")
        self.assertLess(len(nas.temporary(self.root / name).name), 100)

    @unittest.skipIf(WINDOWS, "making links needs a special account there")
    def test_a_share_that_is_a_link(self):
        link = self.share.with_name("link")
        link.symlink_to(self.share)
        self.nas.settings(dict(share=str(link)))
        self.drop("film/Alba.mkv")
        self.nas.tick()
        self.assertTrue((self.root / "entrada/Alba.mkv").is_file())

    @unittest.skipIf(WINDOWS, "making links needs a special account there")
    def test_a_link_into_the_workspace_is_refused(self):
        for target in (self.root / "entrada", self.root.parent):
            link = self.share.with_name("link")
            link.unlink(missing_ok=True)
            link.symlink_to(target)
            with self.assertRaisesRegex(Error, "espai de treball"):
                self.nas.settings(dict(share=str(link)))

    def test_looks_less_often_when_there_is_nothing(self):
        self.nas.tick()
        self.assertEqual(self.nas.every, nas.QUIET)
        self.drop("film/Alba.mkv")
        self.nas.tick()
        self.assertEqual(self.nas.every, 30)

    def test_dies_between_the_name_and_the_note(self):
        self.drop("film/Alba.mkv")
        self.nas.tick()
        key, record = next(iter(self.nas.data["taken"].items()))
        self.nas.note("taken", key, dict(record, done=False, whole=True))
        self.nas.tick()
        self.nas.tick()
        self.assertEqual((self.nas.data["taken"][key]["done"], self.view()["rows"]), (True, []))

    def test_does_not_go_on_with_the_copy_of_another_nas(self):
        source, data = self.drop("film/Alba.mkv", b"a" * 300_000), b"b" * 300_000
        os.utime(source, (9, 9))
        other = self.share.with_name("other")
        for name in ("per-fer/film", "fets"):
            (other / name).mkdir(parents=True)
        write(other / "per-fer/film/Alba.mkv", data)
        os.utime(other / "per-fer/film/Alba.mkv", (9, 9))
        with patch("server.nas.BLOCK", 65536), patch("server.nas.BACK", 65536):
            real = nas.copy

            def cut(source, part, resume, tell):
                def step(done):
                    if done == 3 * 65536:
                        self.nas.settings(dict(share=str(other)))
                    tell(done)
                real(source, part, resume, step)

            with patch("server.nas.copy", cut):
                self.nas.tick()
            self.assertTrue((self.root / "entrada/Alba.mkv.firmament.part").exists())
            self.nas.tick()
        self.assertEqual((self.root / "entrada/Alba.mkv").read_bytes(), data)

    def test_links_on_the_nas_are_not_followed(self):
        outside = self.share.with_name("outside.mkv")
        write(outside, b"mine")
        source = self.share / "per-fer/film/Alba.mkv"
        try:
            source.symlink_to(outside)
        except OSError:
            self.skipTest("this Windows account cannot make links")
        self.nas.tick()
        self.assertEqual((list((self.root / "entrada").iterdir()), list(self.nas.trouble)), ([], ["film/Alba.mkv"]))
        self.title()
        (self.share / "fets/movies/Alba.mkv.pc.firmament.part").symlink_to(outside)
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.nas.tick()
        self.assertEqual((self.nas.of("Alba")["state"], outside.read_bytes()), ("failed", b"mine"))

    def test_a_folder_is_a_series_and_grows(self):
        self.drop("anim2d/Cel/S01E01.mkv")
        self.nas.tick()
        self.drop("anim2d/Cel/S01E02.mkv", b"two" * 1000)
        self.nas.tick()
        self.assertEqual(sorted(p.name for p in (self.root / "entrada/Cel").iterdir()), ["S01E01.mkv", "S01E02.mkv"])
        self.assertEqual([(a["name"], a["count"]) for a in self.view()["arrived"]], [("Cel", 2)])
        self.drop("anim2d/Cel/S01E03.mp4")
        self.nas.tick()
        self.assertIn("MKV", self.view()["rows"][0]["reason"])

    def test_waits_for_room(self):
        self.drop("film/Alba.mkv")
        with patch("server.nas.shutil.disk_usage", return_value=Mock(free=7000, total=9000)):  # twice 4000 is needed
            self.nas.tick()
        self.assertEqual([r["state"] for r in self.nas.rows], ["room"])
        self.assertEqual(list((self.root / "entrada").iterdir()), [])

    def test_sends_by_itself_only_what_came_from_the_nas(self):
        self.title()
        self.nas.tick()
        self.assertEqual(list((self.share / "fets/movies").iterdir()), [])  # an old title: nobody asked for it
        self.assertIsNone(self.nas.about(self.nas.titles()[0]))
        (self.root / "entrada/Alba.mkv").unlink(missing_ok=True)
        self.drop("film/Alba.mkv")
        self.nas.tick()
        self.assertEqual(self.nas.about(self.nas.titles()[0])["state"], "waiting")
        write(self.root / "jobs/Alba/descripcion_es.txt", b"Hola")
        self.nas.tick()
        self.assertEqual({p.name: p.read_bytes() for p in (self.share / "fets/movies").iterdir()},
                         {"Alba.mkv": b"encode" * 5000, "Alba.descripcion.txt": b"Hola"})
        self.assertEqual(self.nas.of("Alba")["state"], "done")
        (self.share / "fets/movies/Alba.mkv").unlink()  # taken away by whoever watches the folder
        self.nas.tick()
        self.assertFalse((self.share / "fets/movies/Alba.mkv").exists())
        self.assertEqual(self.nas.about(self.nas.titles()[0])["state"], "done")
        other = self.share.with_name("other")
        for name in ("per-fer", "fets"):
            (other / name).mkdir(parents=True)
        self.nas.settings(dict(share=str(other)))
        self.assertIsNone(self.nas.about(self.nas.titles()[0]))  # it is not there, and it only leaves by itself once
        self.nas.tick()
        self.assertEqual(list((other / "fets").iterdir()), [])
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.nas.tick()
        self.assertTrue((other / "fets/movies/Alba.mkv").is_file())
        self.assertEqual(self.nas.about(self.nas.titles()[0])["state"], "done")

    def test_only_what_can_be_published_goes_out(self):
        out = self.title(state="review")
        card = lambda: dict(name="Alba", kind="film", gone=False, verdict=dict(state=self.verdict))
        with self.assertRaises(Error):
            self.nas.send(card(), {})
        self.nas.send(card(), dict(accept=True))
        self.verdict = "reject"  # the person saw loss meanwhile
        self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["state"], "failed")
        with self.assertRaises(Error):
            self.nas.send(card(), dict(accept=True))
        self.verdict = "publish"
        self.problems.return_value = ["Falta una pista."]
        self.nas.send(card(), {})
        self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["reason"], "Falta una pista.")
        self.assertTrue(self.nas.of("Alba")["warned"])
        self.assertEqual(list((self.share / "fets/movies").iterdir()), [])
        self.nas.send(card(), dict(accept=True))
        self.nas.tick()
        self.assertEqual((self.share / "fets/movies/Alba.mkv").read_bytes(), out.read_bytes())

    def test_a_bad_copy_never_gets_its_name(self):
        self.title()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        real = nas.copy

        def broken(source, part, resume, tell):
            real(source, part, resume, tell)
            with part.open("r+b") as file:
                file.write(b"?")

        with patch("server.nas.copy", broken), patch("server.nas.BACK", 10):
            self.nas.tick()
        self.assertIn("no és igual", self.nas.of("Alba")["reason"])
        self.assertFalse(self.nas.of("Alba")["warned"])  # nothing to force: only another try can help
        self.assertEqual([p.name for p in (self.share / "fets/movies").iterdir()], ["Alba.mkv.pc.firmament.part"])
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        with patch("server.nas.BACK", 10):  # what was there is bad at its start, far from where the copy goes on
            self.nas.tick()
        self.assertEqual([p.name for p in (self.share / "fets/movies").iterdir()], ["Alba.mkv"])

    def test_another_file_on_the_nas_is_left_alone(self):
        self.title()
        write(self.share / "fets/movies/Alba.mkv", b"somebody else's")
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["state"], "failed")
        self.assertEqual((self.share / "fets/movies/Alba.mkv").read_bytes(), b"somebody else's")

    def test_another_description_on_the_nas_is_told(self):
        self.title()
        write(self.root / "jobs/Alba/descripcion_es.txt", b"Hola")
        note = self.share / "fets/movies/Alba.descripcion.txt"
        write(note, b"Adeu")
        for state, text in (("failed", b"Adeu"), ("done", b"Hola")):
            self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
            self.nas.tick()
            self.assertEqual((self.nas.of("Alba")["state"], note.read_bytes()), (state, text))
            write(note, b"Hola")

    def test_sent_again_while_its_pictures_travel(self):
        self.title()
        again = lambda: self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        again()
        self.nas.tick()
        write(self.root / "sortida/Alba.comparativa/comparativa.json", dict(version=1, pairs=[]))
        with patch.object(self.nas, "show", side_effect=lambda *_: again() and "done"):
            self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["state"], "waiting")

    def test_the_comparison_pictures_go_beside_it(self):
        self.title()
        ours, theirs = self.root / "sortida/Alba.comparativa", self.share / "fets/movies/Alba.comparativa"
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.nas.tick()
        self.assertFalse(theirs.exists())
        write(ours / "1a_source.png", b"one")
        write(ours / "1b_encode.png", b"two")
        write(ours / "meu.txt", b"mine")
        self.nas.tick()
        self.assertFalse(theirs.exists())  # not whole without its list
        write(ours / "comparativa.json", dict(version=1, pairs=[dict(source="1a_source.png", encode="1b_encode.png")]))
        self.nas.tick()  # made after the film left
        self.assertEqual(sorted(p.name for p in theirs.iterdir()), ["1a_source.png", "1b_encode.png", "comparativa.json"])
        self.assertEqual((self.nas.of("Alba")["state"], self.nas.of("Alba")["pictures"]), ("done", "done"))
        write(theirs / "1a_source.png", b"another")
        (self.share / "fets/movies/Alba.mkv").unlink()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        self.nas.tick()  # the film goes all the same, and nothing is written over
        self.assertEqual((self.nas.of("Alba")["state"], (theirs / "1a_source.png").read_bytes()), ("done", b"another"))
        self.assertIn("una altra carpeta", self.nas.of("Alba")["pictures"])

    def test_waits_for_a_nas_that_went_away(self):
        self.title()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        gone = self.share.with_name("asleep")

        def vanish(source, target, resume, step):
            step(10)
            self.share.rename(gone)
            raise OSError("network")

        with patch("server.nas.copy", vanish):
            self.nas.tick()
        self.assertEqual((self.nas.state, self.nas.of("Alba")["state"]), ("away", "copying"))
        self.nas.tick()
        view = self.view()
        self.assertEqual((view["copy"], view["held"]["name"], view["held"]["done"]), (None, "Alba", 10))
        self.assertLess(abs(view["seen"] - time.time()), 60)
        gone.rename(self.share)
        self.nas.tick()
        self.assertEqual((self.nas.state, self.nas.of("Alba")["state"], self.nas.held), ("ok", "done", None))

    def test_tries_again_what_may_pass(self):
        self.title()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        with patch("server.nas.copy", side_effect=OSError(22, "Invalid argument")):  # a cut the NAS is already back from
            self.nas.tick()
            self.assertEqual((self.nas.state, self.nas.of("Alba")["state"]), ("ok", "copying"))
        self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["state"], "done")
        (self.share / "fets/movies/Alba.mkv").unlink()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        with patch("server.nas.copy", side_effect=PermissionError(13, "Denied")):
            for _ in range(nas.TRIES):
                self.nas.tick()
        self.assertIn("permís", self.nas.of("Alba")["reason"])

    def test_a_no_at_the_last_moment(self):
        self.title()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        real, count = nas.sha, []

        def reject(path, tell):
            count.append(path)
            self.verdict = "reject" if len(count) == 2 else "publish"
            return real(path, tell)

        with patch("server.nas.sha", reject):
            self.nas.tick()
        self.assertEqual(self.nas.of("Alba")["state"], "failed")
        self.assertFalse((self.share / "fets/movies/Alba.mkv").exists())

    def test_a_new_folder_stops_what_goes_to_the_old_one(self):
        self.title()
        self.nas.send(dict(name="Alba", verdict=dict(state="publish")), {})
        real = nas.sha

        def move(path, tell):
            found = real(path, tell)
            self.nas.settings(dict(share=str(self.share.with_name("other"))))
            return found

        with patch("server.nas.sha", move):
            self.nas.tick()
        self.assertFalse((self.share / "fets/movies/Alba.mkv").exists())
        self.assertEqual(self.nas.of("Alba")["state"], "copying")

    def test_a_series_leaves_when_it_is_whole(self):
        job, out = self.root / "jobs/Cel", self.root / "sortida/Cel S01"
        write(job / "series.json", dict(output_dir=str(out), expected=2, job={}))
        card = dict(name="Cel", kind="series", gone=False, verdict=dict(state="publish"))
        self.enterContext(patch.object(self.nas, "titles", lambda: [card]))
        for i, text in ((1, "Falten episodis."), (2, None)):
            write(out / f"S01E0{i}.mkv", b"ep" * i)
            write(job / f"episodes/S01E0{i}/job.json", dict(source="x", output=str(out / f"S01E0{i}.mkv")))
            self.nas.send(card, {})
            self.nas.tick()
            self.assertEqual(self.nas.of("Cel")["reason"], text)
        self.assertEqual(sorted(p.name for p in (self.share / "fets/tv/Cel S01").iterdir()), ["S01E01.mkv", "S01E02.mkv"])

    def test_two_episodes_with_the_same_file(self):
        job, out = self.root / "jobs/Cel", self.root / "sortida/Cel S01"
        write(job / "series.json", dict(output_dir=str(out), expected=2, job={}))
        write(out / "S01E01.mkv", b"ep")
        for i in (1, 2):
            write(job / f"episodes/S01E0{i}/job.json", dict(source="x", output=str(out / "S01E01.mkv")))
        with self.assertRaises(Error):
            self.nas.parcel("Cel")

    def test_reads_back_without_the_cache(self):
        path = self.root / "x.bin"
        for size in (0, 1, 4096, nas.BLOCK, nas.BLOCK + 5):
            data = os.urandom(size)
            path.write_bytes(data)
            self.assertEqual(nas.sha(path, lambda done: None), hashlib.sha256(data).hexdigest())

    def test_failure_is_an_alert_of_its_title(self):
        write(self.root / "jobs/Alba/job.json", dict(source="x"))
        self.nas.note("sent", "Alba", dict(state="failed", reason="Falta una pista.", at=1, ours=[]))
        snap = self.app.snapshot()
        self.assertEqual(snap["titles"][0]["nas"]["state"], "failed")
        self.assertIn("Falta una pista.", snap["alerts"][-1]["text"])
        self.assertNotIn("nas", next(iter(read(self.app.history).values())))


class CheckTests(unittest.TestCase):
    SOURCE = mkv(("video", dict(pixel_dimensions="1920x1080")), ("audio", dict(language="jpn")), ("audio", dict(language="spa")), ("subtitles", {}))
    CFG = dict(source=__file__, crop="1920:800:0:140",
               mkvmerge_source_args=["--no-video", "--audio-tracks", "2,1", "--no-subtitles", "--language", "2:es-419", "--track-name", "2:Latino DD 5.1",
                                     "--default-track-flag", "2:1", "--language", "1:jpn", "--default-track-flag", "1:0"],
               mkvmerge_extra=["--track-order", "0:0,1:2,1:1"])

    def found(self, *tracks, cfg=None):
        with patch("server.check.tracks", side_effect=[self.SOURCE, mkv(*tracks)]):
            return check.problems(cfg or self.CFG, "x.mkv")

    def test_a_clean_file(self):
        video = ("video", dict(pixel_dimensions="1920x800"))
        spa, jpn = ("audio", dict(language="spa", language_ietf="es-419", default_track=True, track_name="Latino DD 5.1")), (
            "audio", dict(language="jpn", default_track=False))
        self.assertEqual(self.found(video, spa, jpn), [])
        self.assertEqual(len(self.found(video, jpn, spa)), 5)                       # swapped: two languages, two flags, one name
        self.assertIn("comentaris", self.found(video, spa, jpn, cfg=dict(self.CFG, mkvmerge_source_args=[
            *self.CFG["mkvmerge_source_args"], "--commentary-flag", "1:1"]))[0])
        self.assertIn("1 de àudio", self.found(video, spa)[0])
        self.assertIn("La imatge fa", self.found(("video", dict(pixel_dimensions="1920x1080")), spa, jpn)[0])
        self.assertIn("s’acaba 1800 s abans", self.found(video, spa, ("audio", dict(jpn[1], tag_duration="01:00:00")))[0])

    def test_a_name_with_its_accents_apart(self):
        cfg = dict(source=__file__, mkvmerge_source_args=["--no-video", "--audio-tracks", "2", "--no-subtitles", "--track-name", "2:Catal\u00e0"])
        video = ("video", dict(pixel_dimensions="1920x1080"))
        self.assertEqual(self.found(video, ("audio", dict(track_name="Catala\u0300")), cfg=cfg), [])  # as mkvmerge does on a Mac
        self.assertIn("«Catal»", self.found(video, ("audio", dict(track_name="Catal")), cfg=cfg)[0])

    def test_tracks_from_other_files(self):
        cfg = dict(source=__file__, mkvmerge_source_args=["--no-video", "--no-audio"],
                   mkvmerge_extra=["--language", "0:fra", "{jobdir}/audio/a.mka", "--language", "0:cat", "--forced-display-flag", "0:1", "{jobdir}/srt/c.srt",
                                   "--track-order", "0:0,2:0,3:0,1:3"])
        video = ("video", dict(pixel_dimensions="1920x1080"))
        ok = [video, ("audio", dict(language="fre", language_ietf="fr")), ("subtitles", dict(language="cat", forced_track=True)), ("subtitles", {})]
        self.assertEqual(self.found(*ok, cfg=cfg), [])
        cfg["video_language"] = "jpn"
        self.assertIn("«jpn»", self.found(*ok, cfg=cfg)[0])
        del cfg["video_language"]
        ok[2] = ("subtitles", dict(language="cat"))
        self.assertIn("forçats", self.found(*ok, cfg=cfg)[0])

    def test_arguments_it_does_not_know(self):
        cfg = dict(source=__file__, mkvmerge_source_args=["--no-video", "--chapters", "x.xml"])
        self.assertIn("a mà", self.found(cfg=cfg)[0])
        self.assertIn("font", check.problems(dict(source="Z:/no.mkv"), "x.mkv")[0])

    def test_lengths_that_mkvmerge_does_not_tell(self):
        track = lambda: dict(id=1, type="audio", codec="FLAC", properties={})
        with patch("server.check._inspect", side_effect=[dict(tracks=[track()]), dict(streams=[dict(index=1, tags=dict(DURATION="00:01:30.500000000"))])]):
            self.assertEqual(check.seconds(check.tracks("x.mkv")[0]), 90.5)
