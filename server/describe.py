"""Drafts the description of each encode when it is verified, in the language of the settings."""
import threading
import time
import traceback

from . import release
from .base import Busy, ident, require, restore, safe, write
from .words import WORDS


class Describe:
    every = 30
    name, what, defaults = "describe.json", "la configuració de les descripcions", dict(auto=True, lang="es", since=None)

    def __init__(self, root, state, titles, writes):
        self.root, self.titles, self.writes = root, titles, writes
        self.file, self.lost = safe(state, state / self.name), []
        # since: what was verified before is not touched. None until the app that keeps this workspace has looked once.
        self.data = dict(self.defaults, **restore(self.file, {}, self.what, self.lost))
        self.wake = threading.Event()
        self.failed = {}

    def view(self):
        return dict(auto=self.data["auto"], lang=self.data["lang"])

    def save(self, **fields):
        data = dict(self.data, **fields)
        write(self.file, data)
        self.data = data

    def settings(self, body):
        require(body and body.keys() <= {"auto", "lang"} and type(body.get("auto", False)) is bool)
        require(isinstance(body.get("lang", "es"), str) and body.get("lang", "es") in WORDS, "Aquesta llengua no hi és.")
        return self.keep(body)

    def keep(self, body):
        """What was verified while it was off stays as it is."""
        self.save(**body, **(dict(since=time.time()) if body.get("auto") and not self.data["auto"] else {}))
        self.wake.set()
        return self.view()

    def due(self, job, title):
        """When it was verified, if its description is still to be drafted."""
        if not self.data["auto"] or not release.ready(title) or title["hdr4k"] and not release.looked(title):  # what 4K HDR tells of its quality is what was seen in the crops
            return None
        at = release.checked(job)
        return at if at >= self.data["since"] and self.failed.get(job) != at and release.written(job)[0] == "new" else None

    def tick(self):
        if self.data["since"] is None:
            with self.writes:
                self.save(since=time.time())
        for title in self.titles():
            job = safe(self.root, self.root / "jobs" / title["name"])
            if title["id"] != ident(job) or not (at := self.due(job, title)):
                continue
            try:
                self.work(job, title, at)
            except Busy:
                continue  # the next time
            except Exception:  # one that cannot be told does not stop the others
                traceback.print_exc()
                self.failed[job] = at

    def work(self, job, title, at):
        lang = self.data["lang"]
        text = release.draft(job, title, lang)
        with self.writes:  # nobody saves one meanwhile
            if release.written(job)[0] == "new":
                write(safe(job, job / WORDS[lang].draft), text.encode())
