"""What waits for the machine: one heavy run after another, in the order the person left them."""
import re
import threading
import time
import traceback

from .base import Busy, Error, ident, read, safe, write
from .runs import require

HEAVY = ("calibrate", "encode", "verify", "series", "crops", "patch", "trim")
KEEP = 10  # finished rows still shown


class Queue:
    """Items are replaced, never changed in place: the snapshot reads them without waiting for a launch."""
    every = 5

    def __init__(self, root, state, runs):
        self.root, self.runs = root, runs
        self.file = safe(state, state / "queue.json")
        self.data = read(self.file, dict(paused=False, items=[]))
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.why = None

    def view(self):
        return dict(self.data, why=self.why)

    def save(self, items=None, **fields):
        items = self.data["items"] if items is None else items
        over = [i for i in items if i["state"] not in ("waiting", "running")][:-KEEP]
        data = dict(self.data, items=[i for i in items if i not in over], **fields)
        write(self.file, data)
        self.data = data

    def waiting(self):
        return [i for i in self.data["items"] if i["state"] == "waiting"]

    def add(self, job, body):
        key, action, options = body.get("requestId"), body.get("action"), body.get("options", {})
        require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9-]{1,64}", key) and body.keys() <= {"requestId", "action", "options"})
        with self.lock:
            old = next((i for i in self.data["items"] if i["id"] == key), None)
            if old and (old["name"], old["action"], old["options"]) != (job.name, action, options):
                raise Error(409, "Aquest identificador ja és d’una altra feina.")
            if not old:
                require(action in HEAVY and (action != "crops" or options == {"missing": True}), "Aquesta feina no va a la cua.")
                if any(i["name"] == job.name for i in self.waiting()):
                    raise Error(409, "Aquest títol ja és a la cua.")
                self.runs.plan(job, action, options)  # refuse now what would be refused later
                self.save([*self.data["items"], dict(id=key, titleId=ident(job), name=job.name, action=action, options=options,
                                                     state="waiting", added=time.time(), ended=None, runId=None, reason=None)])
        self.wake.set()
        return {"id": key}

    def remove(self, key):
        with self.lock:
            item = self.find(key)
            if item["state"] == "running":
                raise Error(409, "Aquesta feina ja ha començat.")
            self.save([i for i in self.data["items"] if i is not item])
        return {}

    def move(self, key, to):
        with self.lock:
            item, line = self.find(key), self.waiting()
            require(item in line and type(to) is int and 0 <= to < len(line))
            line.remove(item)
            line.insert(to, item)
            self.save([i for i in self.data["items"] if i["state"] != "waiting"] + line)
        return {}

    def clear(self):
        with self.lock:
            self.save([i for i in self.data["items"] if i["state"] in ("waiting", "running")])
        return {}

    def pause(self, on):
        require(type(on) is bool)
        with self.lock:
            if on != self.data["paused"]:
                self.save(paused=on)
        self.why = None
        self.wake.set()
        return {"paused": on}

    def stopped(self):
        """Somebody stopped a run by hand: starting the next one at once is not what they wanted."""
        if self.waiting():
            self.pause(True)

    def find(self, key):
        for item in self.data["items"]:
            if item["id"] == key:
                return item
        raise Error(404, "Aquesta feina ja no és a la cua.")

    def replace(self, item, **fields):
        self.save([dict(i, **fields) if i["id"] == item["id"] else i for i in self.data["items"]])

    def follow(self, item):
        """How a started item ended. A run whose exit code was lost only says that it is over."""
        try:
            job = safe(self.root, self.root / "jobs" / item["name"])
            run = next((r for r in self.runs.records(job) if r["id"] == item["runId"]), {})
        except Error:
            return
        if run.get("running") or run.get("unknown"):
            return
        code = run.get("code")
        state = "stopped" if run.get("stopped") else "over" if code is None else "failed" if code else "done"
        self.replace(item, state=state, ended=time.time())

    def tick(self):
        with self.lock:
            for item in self.data["items"]:
                if item["state"] == "running":
                    self.follow(item)
            why = None
            for item in [] if self.data["paused"] else self.waiting():
                try:
                    job = safe(self.root, self.root / "jobs" / item["name"])
                    body = dict(requestId=item["id"], action=item["action"], options=item["options"])
                    self.replace(item, state="running", runId=self.runs.post(job, "runs", body)["runId"])
                except Busy as exc:
                    why = str(exc)
                    break
                except Error as exc:
                    self.replace(item, state="failed", ended=time.time(), reason=str(exc))
                except Exception:
                    traceback.print_exc()
                    self.replace(item, state="failed", ended=time.time(), reason="No s’ha pogut engegar.")
            self.why = why
