"""What only Windows does: process identity, detached trees, locks, the Recycle Bin and uncached reads."""
import ctypes as C
from ctypes import wintypes
import msvcrt
import os
from pathlib import Path
import subprocess
import threading
import time
import winreg

kernel = C.WinDLL("kernel32", use_last_error=True)
kernel.GetTickCount64.restype = C.c_ulonglong
kernel.OpenProcess.restype = kernel.CreateJobObjectW.restype = kernel.OpenJobObjectW.restype = C.c_void_p
HANDLE = C.c_void_p
FONTS = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),  # where the installed ones are: for everybody, and for this user
         os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]


def in_job(handle=HANDLE(-1), group=None):
    result = C.c_int()
    if not kernel.IsProcessInJob(handle, group, C.byref(result)):
        raise C.WinError(C.get_last_error())
    return bool(result.value)


def created(handle):
    times = [C.c_ulonglong() for _ in range(4)]
    if not kernel.GetProcessTimes(handle, *(C.byref(t) for t in times)):
        raise C.WinError(C.get_last_error())
    return times[0].value


def matches(record, stamp):
    if "filetime" in record:
        return stamp == record["filetime"]
    return abs(stamp / 1e7 - 11644473600 - record["start"]) <= 10


def process(record, stop=False):
    """Query and, if requested, stop the same process tree via pinned handles."""
    handle = HANDLE(kernel.OpenProcess(0x1000, False, record["pid"]))
    if not handle:
        # A service that lets nobody look may have got the number of a run from before the PC was last started.
        return False if C.get_last_error() == 87 or record["start"] < time.time() - kernel.GetTickCount64() / 1000 - 60 else None
    try:
        code = C.c_ulong()
        if not kernel.GetExitCodeProcess(handle, C.byref(code)):
            return None
        if code.value != 259 or not matches(record, created(handle)):
            return False
        if stop:
            group = HANDLE(kernel.OpenJobObjectW(0xC, False, "Firmament-" + record["id"]))
            if not group:
                return False
            try:
                return in_job(handle, group) and bool(kernel.TerminateJobObject(group, 1))
            finally:
                kernel.CloseHandle(group)
        return True
    except OSError:
        return None
    finally:
        kernel.CloseHandle(handle)


def launch(argv, cwd, log):
    # The child inherits a job handle so its tree remains addressable after restart.
    group = HANDLE(kernel.CreateJobObjectW(None, "Firmament-" + log.stem))
    if not group:
        raise C.WinError(C.get_last_error())
    try:
        os.set_handle_inheritable(group.value, True)
        startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [group.value]})
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.BELOW_NORMAL_PRIORITY_CLASS
        with log.open("xb") as out:
            for extra in (subprocess.CREATE_BREAKAWAY_FROM_JOB, 0):
                try:
                    child = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out,
                                             stderr=subprocess.STDOUT, startupinfo=startup,
                                             creationflags=flags | extra | 4,  # CREATE_SUSPENDED
                                             env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
                    break
                except PermissionError:
                    if not extra:
                        raise
        try:
            handle = HANDLE(child._handle)
            child.filetime = created(handle)
            child.in_job = in_job(handle)
            if not kernel.AssignProcessToJobObject(group, handle):
                raise C.WinError(C.get_last_error())
            if C.windll.ntdll.NtResumeProcess(handle):
                raise OSError()
            return child
        except Exception:
            child.kill()
            raise
    finally:
        kernel.CloseHandle(group)


def gentle(argv, **options):
    """subprocess.run, giving way to whoever uses the PC."""
    return subprocess.run(argv, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS, **options)


def lock(file):
    """Hold this open file until it is closed; OSError if another one holds it."""
    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)


def unlock(file):
    msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def opened(path, share, flags):
    create = C.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.restype, create.argtypes = wintypes.HANDLE, [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                                        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    handle = create(str(path), 0x80000000, share, None, 3, flags, None)  # GENERIC_READ, OPEN_EXISTING
    if handle in (None, wintypes.HANDLE(-1).value):
        raise C.WinError(C.get_last_error())
    return open(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb", buffering=0)


def fresh(path):
    """Open without the system's cache, so that what is read back is what the disk or the NAS holds."""
    return opened(path, 7, 0x20000000 | 0x08000000)  # share all, NO_BUFFERING | SEQUENTIAL_SCAN


def writing(path):
    """Whether somebody still has it open to write. A copy from Windows shows its whole size from the start, and one date."""
    try:
        opened(path, 5, 0).close()  # share to read and to delete, not to write
        return False
    except OSError as exc:
        if exc.winerror in (32, 33):
            return True
        raise


def move_new(source, target):
    """Give a finished file its name. FileExistsError if somebody has it: MoveFile never writes over a file."""
    os.rename(source, target)


def fits(path, size):
    """Whether the Recycle Bin of its disk takes so many bytes. What does not fit, and the oldest things of a full Bin, Windows deletes for good."""
    class Info(C.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("size", C.c_int64), ("items", C.c_int64)]
    root, volume, info = C.create_unicode_buffer(1024), C.create_unicode_buffer(64), Info(cbSize=C.sizeof(Info))
    if (not kernel.GetVolumePathNameW(str(path), root, len(root)) or not kernel.GetVolumeNameForVolumeMountPointW(root, volume, len(volume))
            or C.windll.shell32.SHQueryRecycleBinW(root, C.byref(info))):
        return False  # a network folder has no Bin
    explorer = r"Software\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, explorer + r"\Policies\Explorer") as key:
                if winreg.QueryValueEx(key, "NoRecycleFiles")[0]:
                    return False
        except OSError:
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, explorer + r"\Explorer\BitBucket\Volume" + "\\" + volume.value[len("\\\\?\\Volume"):].rstrip("\\")) as key:
            return not winreg.QueryValueEx(key, "NukeOnDelete")[0] and info.size + size <= winreg.QueryValueEx(key, "MaxCapacity")[0] * 2**20
    except OSError:
        return False  # nobody knows how much it takes


def recycle(path):
    """To the Recycle Bin: nothing in this app deletes for good. False if it is still where it was."""
    class Op(C.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("source", wintypes.LPCWSTR), ("target", wintypes.LPCWSTR),
                    ("flags", C.c_ushort), ("aborted", wintypes.BOOL), ("mappings", wintypes.LPVOID), ("title", wintypes.LPCWSTR)]
    # FO_DELETE; ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI | WANTNUKEWARNING. The list of names ends with a double null.
    # The last one: Windows asks before it deletes for good what does not fit in the Bin.
    op, done = Op(func=3, source=str(Path(path).resolve()) + "\0", flags=0x40 | 0x10 | 0x04 | 0x400 | 0x4000), []
    ask = threading.Thread(target=lambda: done.append(C.windll.shell32.SHFileOperationW(C.byref(op))), daemon=True)
    ask.start()
    ask.join(60)  # nobody there to answer: the folder stays, and the question goes when this process ends
    return done == [0] and not op.aborted


def show(path):
    """Opens a folder in the file explorer."""
    os.startfile(path)


def priority():
    """This thread gives way to the rest."""
    C.windll.kernel32.SetThreadPriority(C.windll.kernel32.GetCurrentThread(), -1)
