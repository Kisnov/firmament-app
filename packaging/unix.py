"""Build Firmament.run (Linux) or Firmament.zip (macOS): one file with the app, the encode scripts, this Python and NumPy inside.
usage: python packaging/unix.py [OUT_DIR]      (default: dist/)

Run it with a Python that can be moved to another folder (python-build-standalone, as uv installs it) and that has NumPy.
The Python of a distribution or of Homebrew cannot: it is tied to its folder. The file works on the kind of system and processor that built it.
On macOS a double click needs the name .command and the permission to run, which a browser drops: the zip keeps it."""
import io
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import zipfile

import tree as inside

START = "firmament.sh"


def main(out):
    base, lib = Path(sys.base_prefix), f"python{sys.version_info.major}.{sys.version_info.minor}"
    if base == Path("/usr") or "Frameworks" in base.parts:
        sys.exit("This Python belongs to the system and cannot be moved: use one from python-build-standalone.")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        python = tree / "python"
        (python / "bin").mkdir(parents=True)
        shutil.copy2(base / "bin" / lib, python / "bin/python3")
        for file in (base / "lib").glob("libpython*"):
            (python / "lib").mkdir(exist_ok=True)
            shutil.copy2(file, python / "lib", follow_symlinks=False)
        inside.copy(base / "lib" / lib, python / "lib" / lib)
        here = Path(__file__).parent
        shutil.copy2(here / START, tree / START)
        shutil.copy2(here / "firmament.svg", tree)
        version = inside.fill(tree, python / "lib" / lib / "site-packages")  # the last one: its digest covers the whole tree

        def plain(info):
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if info.isdir() or info.mode & 0o100 or info.name == START else 0o644
            return info
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz", compresslevel=9) as pack:
            for name in sorted(p.name for p in tree.iterdir()):
                pack.add(tree / name, name, filter=plain)
    head = (here / "launcher.sh").read_text("utf8").replace("@VERSION@", version)
    data = head.replace("@LINES@", str(head.count("\n") + 1)).encode() + payload.getvalue()
    if sys.platform == "darwin":
        file, inner = out / "Firmament.zip", zipfile.ZipInfo("Firmament.command", (2026, 1, 1, 0, 0, 0))
        inner.create_system, inner.external_attr = 3, 0o100755 << 16
        with zipfile.ZipFile(file, "w") as pack:
            pack.writestr(inner, data)
    else:
        file = out / "Firmament.run"
        file.write_bytes(data)
        file.chmod(0o755)
    print(f"{file}  {file.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else inside.HOME / "dist").resolve())
