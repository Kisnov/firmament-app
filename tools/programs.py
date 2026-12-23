"""Where the external programs are. Used by the tools and by the server, so both run the same ones."""
import glob, os, re, shutil, subprocess

NT = os.name == "nt"
OWN = os.path.join(os.environ["FIRMAMENT_DATA"], "programs") if os.environ.get("FIRMAMENT_DATA") else ""   # what the app itself fetched


def places():
    """Folders to look in before PATH: PATH of a running program does not see what has just been installed."""
    if not NT:
        return [OWN, "/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin", "/opt/homebrew/bin", "/usr/local/bin"]
    files, local = os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")
    return [OWN, *sorted(glob.glob(os.path.join(files, "ffmpeg*", "bin")), reverse=True), os.path.join(files, "MKVToolNix"),
            *glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "**", "bin"), recursive=True),
            # Programs with no installer: one folder each, newest first.
            *sorted(glob.glob(os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Tools", "*")), reverse=True,
                    key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r"([0-9]+)", p)])]


def has(exe, option):
    """Whether this ffmpeg was built with it."""
    try:
        return option in subprocess.run([exe, "-version"], capture_output=True, text=True, errors="replace", timeout=20,
                                        creationflags=subprocess.CREATE_NO_WINDOW if NT else 0).stdout
    except (OSError, subprocess.SubprocessError):
        return False


def find(name, *options):
    """Full path of a program, or None. With options: the first ffmpeg built with all of them."""
    file = name + (".exe" if NT else "")
    found = [os.path.join(p, file) for p in places() if p and os.path.isfile(os.path.join(p, file))]
    found += filter(None, [shutil.which(name)])
    return next((p for p in found if all(has(p, o) for o in options)), None)


X265, AV1 = ("--enable-libx265", "--enable-libvmaf"), ("--enable-libsvtav1", "--enable-libvmaf")
