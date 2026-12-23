"""What Linux and macOS do their own way: process identity, detached trees, locks, the trash and uncached reads."""
import ctypes
import errno
import fcntl
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from urllib.parse import quote

NICE = 10  # as Below Normal: the computer is in use meanwhile
FONTS = [os.path.expanduser(p) for p in (("/System/Library/Fonts", "/Library/Fonts", "~/Library/Fonts") if sys.platform == "darwin" else
                                         ("/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts", "~/.fonts"))]  # the installed ones
THREADS = "4"  # of NumPy: with one for each core they wait for each other in a loop, and take the whole processor


def created(pid):
    """A number that no other process with this pid has, or None if there is none."""
    if sys.platform == "linux":
        try:
            state, *rest = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
            boot = Path("/proc/sys/kernel/random/boot_id").read_text()
        except OSError:
            return None
        return None if state == "Z" else int(boot[:8], 16) * 10**10 + int(rest[18])  # ticks since that boot
    done = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    state, _, start = done.stdout.strip().partition(" ")
    return int(time.mktime(time.strptime(start.strip()))) if start and state[0] != "Z" else None


def matches(record, stamp):
    return stamp is not None and stamp == record.get("filetime")


def process(record, stop=False):
    """Query and, if requested, stop the process and all that it started."""
    pid = record["pid"]
    if not matches(record, created(pid)):
        return False
    if stop:
        try:
            if os.getpgid(pid) != pid:
                return False
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            return False
    return True


def in_job():
    return False


def launch(argv, cwd, log):
    # A session of its own: closing the app or its terminal does not reach it, and its tree stops as one group.
    with log.open("xb") as out:
        child = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                                 env={"OPENBLAS_NUM_THREADS": THREADS, **os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    child.filetime, child.in_job = created(child.pid), False
    try:
        os.setpriority(os.PRIO_PGRP, child.pid, max(NICE, os.getpriority(os.PRIO_PROCESS, 0)))  # never up: only root may
    except ProcessLookupError:
        pass  # it has already ended
    return child


def gentle(argv, **options):
    """subprocess.run, giving way to whoever uses the PC."""
    return subprocess.run(["nice", "-n", "5", *argv], **options)


def lock(file):
    """Hold this open file until it is closed; OSError if another one holds it."""
    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(file):
    fcntl.flock(file, fcntl.LOCK_UN)


def fresh(path):
    """Open without what the system remembers of it, so that what is read back is what the disk or the NAS holds."""
    file = open(path, "rb")
    if sys.platform == "darwin":
        fcntl.fcntl(file, fcntl.F_NOCACHE, 1)
    else:
        os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    return file


def writing(path):
    """Nobody can tell here whether a file is still open somewhere else: the wait until nothing changes has to do."""
    return False


def move_new(source, target):
    """Give a finished file, or folder, its name. FileExistsError if somebody has it: rename() alone would write over it."""
    libc, names = ctypes.CDLL(None, use_errno=True), (os.fsencode(source), os.fsencode(target))
    try:
        if sys.platform == "darwin":
            failed = libc.renamex_np(*names, 4)  # RENAME_EXCL
        else:
            failed = libc.renameat2(-100, names[0], -100, names[1], 1)  # AT_FDCWD, RENAME_NOREPLACE
    except AttributeError:
        failed = True
        ctypes.set_errno(errno.ENOSYS)
    if not failed:
        return
    code = ctypes.get_errno()
    if code not in (errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
        raise OSError(code, os.strerror(code), str(source), None, str(target))
    # Some shares know neither that nor links: there the name is taken first, with an empty file of our own.
    if os.path.isdir(source):  # a folder has no links, and only takes the place of an empty one
        os.mkdir(target)
        try:
            return os.rename(source, target)
        except OSError:
            os.rmdir(target)
            raise
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:
        os.close(os.open(target, os.O_CREAT | os.O_EXCL))
        try:
            os.rename(source, target)
        except OSError:
            os.unlink(target)
            raise
    else:
        os.unlink(source)


def fits(path, size):
    """This trash has no limit, and never deletes by itself."""
    return True


def recycle(path):
    """To the trash of the desktop: nothing in this app deletes for good."""
    path = Path(path).resolve()
    top = path.parent
    while not os.path.ismount(top):
        top = top.parent
    same = path.stat().st_dev == Path.home().stat().st_dev
    if sys.platform == "darwin":
        files, info = (Path.home() / ".Trash" if same else top / ".Trashes" / str(os.getuid())), None
    else:
        trash = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash" if same else top / f".Trash-{os.getuid()}"
        files, info = trash / "files", trash / "info"
    try:
        for folder in filter(None, (files, info)):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        name, n = path.name, 1
        while (files / name).exists() or info and (info / f"{name}.trashinfo").exists():
            n += 1
            name = f"{path.stem} {n}{path.suffix}"
        if info:
            where = path if same else path.relative_to(top)
            (info / f"{name}.trashinfo").write_text(
                f"[Trash Info]\nPath={quote(str(where))}\nDeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
        path.rename(files / name)
        return True
    except OSError:
        return False


def show(path):
    """Opens a folder in the file explorer."""
    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def priority():
    """This thread gives way to the rest. On macOS it would slow the whole app."""
    if sys.platform == "linux":
        os.nice(5)
