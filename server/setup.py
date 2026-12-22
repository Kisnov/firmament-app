"""First start of the installed app: the working folder and the programs it needs. Stands in for App until both are there."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request

from tools import programs

from .base import Error, read, require, write

FOLDERS = ("entrada", "jobs", "sortida")
DOVI = "https://github.com/quietvoid/dovi_tool/releases/download/2.3.4/dovi_tool-2.3.4-"
FFMPEG = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
HOMEBREW = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
NEEDED = ("ffmpeg", "mkvtoolnix")
ABOUT = dict(ffmpeg=("FFmpeg", "Codifica i mesura la qualitat.", "https://ffmpeg.org/download.html"),
             mkvtoolnix=("MKVToolNix", "Llegeix i munta els MKV.", "https://mkvtoolnix.download/"),
             dovi=("dovi_tool", "Només per a fonts amb Dolby Vision.", "https://github.com/quietvoid/dovi_tool/releases"))


def recipes():
    """How each program is installed here: a function to run, or a command for the person to type (it needs their password)."""
    if os.name == "nt":
        found = dict(ffmpeg=lambda: winget("Gyan.FFmpeg"), mkvtoolnix=lambda: winget("MoritzBunkus.MKVToolNix")) if shutil.which("winget") else {}
        found["dovi"] = lambda: fetch(DOVI + "x86_64-pc-windows-msvc.zip",
                                      "0d9733d311dfe49f9dca0c350f7e6d978182673d333c6f07f7365daf9e6c81eb", "dovi_tool.exe")
        return found
    if sys.platform == "darwin":
        brew = programs.find("brew")
        found = {key: (lambda formula=formula: homebrew(brew, formula)) if brew else HOMEBREW
                 for key, formula in dict(ffmpeg="ffmpeg-full", mkvtoolnix="mkvtoolnix").items()}  # the plain ffmpeg lacks zscale and drawtext
        found["dovi"] = lambda: fetch(DOVI + "universal-macOS.zip", "30d4f512eb67b7f1632cd28be5c62989bedad23f4710578aafc20c384b48ece6", "dovi_tool")
        return found
    if sys.platform != "linux":
        return {}
    managers = dict(apt="sudo apt install mkvtoolnix", dnf="sudo dnf install mkvtoolnix", pacman="sudo pacman -S mkvtoolnix-cli",
                    zypper="sudo zypper install mkvtoolnix")
    found = {"mkvtoolnix": next((line for name, line in managers.items() if shutil.which(name)), None)}
    if arch := dict(x86_64=("linux64", "1844258e13c26607b32224bf1fa82b595d3b35949f5467405fda560daad32b3f"),
                    aarch64=("linuxarm64", "b4f22a7db56954efe4ed8d02276d0f991799e84602f3584711be6c9df950cb15")).get(platform.machine()):
        build, dovi = arch
        # The FFmpeg of a distribution may lack x265 or VMAF. This build is renewed every day, so its sum is read beside it.
        found["ffmpeg"] = lambda: fetch(name := f"{FFMPEG}ffmpeg-n8.1-latest-{build}-gpl-8.1.tar.xz", listed(name), "ffmpeg", "ffprobe")
        found["dovi"] = lambda: fetch(f"{DOVI}{platform.machine()}-unknown-linux-musl.tar.gz", dovi, "dovi_tool")
    return found


def present(key):
    if key == "ffmpeg":
        return bool(programs.find("ffmpeg", *programs.X265) and programs.find("ffprobe"))
    if key == "mkvtoolnix":
        return all(map(programs.find, ("mkvmerge", "mkvextract", "mkvpropedit")))
    return bool(programs.find("dovi_tool"))


def missing():
    return [key for key in NEEDED if not present(key)]


def winget(package):
    """In a window of its own: the person sees what is installed and accepts its terms there."""
    line = f"winget install --id {package} -e --source winget || pause"
    subprocess.run(["cmd", "/c", line], creationflags=subprocess.CREATE_NEW_CONSOLE)


def homebrew(brew, formula):
    subprocess.run([brew, "install", formula], stdin=subprocess.DEVNULL, env={**os.environ, "NONINTERACTIVE": "1", "HOMEBREW_NO_ASK": "1"})


def listed(url):
    """The sha256 that the same release gives for that file."""
    folder, name = url.rsplit("/", 1)
    with urllib.request.urlopen(folder + "/checksums.sha256", timeout=60) as answer:
        return next(row.split()[0] for row in answer.read().decode().splitlines() if row.split()[1:] == [name])


def fetch(url, expected, *names):
    """Download, compare its sha256, and keep only those programs of it."""
    own = Path(programs.OWN)
    own.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=own) as tmp:
        file = Path(tmp) / url.rsplit("/", 1)[-1]
        with urllib.request.urlopen(url, timeout=60) as answer, file.open("wb") as out:
            shutil.copyfileobj(answer, out, 1 << 20)
        with file.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == expected, "El fitxer baixat no és el que s’esperava. Torna-ho a provar.")
        shutil.unpack_archive(file, Path(tmp) / "open", **{} if file.suffix == ".zip" else {"filter": "data"})
        for name in names:
            program = next(p for p in (Path(tmp) / "open").rglob(name) if p.is_file())
            program.chmod(0o755)
            os.replace(program, own / name)


class Setup:
    def __init__(self, data, folder, done):
        self.settings, self.done = Path(data) / "settings.json", done
        self.folder = str(folder or Path.home() / ("Videos/Firmament" if os.name == "nt" else "Firmament"))
        self.lock = threading.Lock()
        self.installing = self.error = None

    def get(self, route, query):
        if route != ["setup"]:
            raise Error(404, "Encara falta preparar l’app.")
        how = recipes()
        return dict(folder=self.folder, installing=self.installing, error=self.error,
                    programs=[dict(id=key, name=name, use=use, needed=key in NEEDED, page=page, ok=present(key), install=callable(how.get(key)),
                                   command=how[key] if isinstance(how.get(key), str) else None) for key, (name, use, page) in ABOUT.items()])

    def post(self, route, body):
        if route == ["setup", "install"]:
            key = body.get("id")
            how = recipes().get(key) if isinstance(key, str) else None
            require(callable(how), "Programa desconegut.")
            with self.lock:
                require(not self.installing, "Ja s’està instal·lant un programa.", 409)
                self.installing, self.error = key, None
            threading.Thread(target=self.install, args=(key, how), daemon=True).start()
            return dict(installing=key)
        if route != ["setup"]:
            raise Error(404, "Encara falta preparar l’app.")
        value = body.get("folder")
        require(isinstance(value, str) and value.strip(), "Escriu la carpeta de treball.")
        folder = Path(value.strip().strip('"'))
        require(folder.is_absolute() and ".." not in folder.parts, "Escriu el camí sencer, com " + ("D:\\Encodes." if os.name == "nt" else "/home/tu/Encodes."))
        require(not missing(), "Encara falten programes.", 409)
        with self.lock:
            try:
                for name in FOLDERS:
                    (folder / name).mkdir(parents=True, exist_ok=True)
                folder = folder.resolve(strict=True)
            except OSError:
                raise Error(422, "No s’ha pogut crear la carpeta. Prova’n una altra.") from None
            self.done(folder)
            write(self.settings, dict(read(self.settings, {}), root=str(folder)))
        return dict(ready=True)

    def install(self, key, how):
        name = ABOUT[key][0]
        try:
            how()
            if not present(key):
                self.error = f"{name} encara no hi és. Torna-ho a provar o instal·la’l des de la seva pàgina."
        except Error as exc:
            self.error = str(exc)
        except Exception as exc:
            print(f"{name}: {exc}", flush=True)
            self.error = f"No s’ha pogut instal·lar {name}. Comprova la connexió."
        finally:
            self.installing = None
