"""Build Firmament.exe: one file with the app, the encode scripts, this Python and NumPy inside.
usage: python packaging/windows.py [OUT_DIR]      (default: dist/)

Needs nothing but Windows, Python and NumPy: the launcher is compiled with the C# compiler that comes with Windows.
FFmpeg and MKVToolNix are not inside: the first start offers to install them."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

import tree as inside

CSC = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def python(target):
    base = Path(sys.base_prefix)
    target.mkdir()
    for pattern in ("python.exe", "python3*.dll", "vcruntime*.dll", "LICENSE.txt"):
        for file in base.glob(pattern):
            shutil.copy2(file, target)
    for name in ("DLLs", "Lib"):
        inside.copy(base / name, target / name)


def icon(path, size=64):
    """The three stars of the page's icon."""
    stars = [(9, 20, 2, (191, 214, 255)), (16, 10, 3.4, (244, 242, 238)), (24, 22, 2.4, (255, 180, 92))]
    rows = b""
    for y in range(size):
        rows += b"\0"
        for x in range(size):
            u, v = (x + .5) * 32 / size, (y + .5) * 32 / size
            corner = max(0, abs(u - 16) - 9) ** 2 + max(0, abs(v - 16) - 9) ** 2
            r, g, b = next((c for a, d, s, c in stars if (u - a) ** 2 + (v - d) ** 2 <= s * s), (6, 10, 24))
            rows += bytes((r, g, b, 255 if corner <= 49 else 0))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    path.write_bytes(struct.pack("<HHHBBBBHHII", 0, 1, 1, size, size, 0, 0, 1, 32, len(png), 22) + png)


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        tree = tmp / "tree"
        tree.mkdir()
        python(tree / "python")
        version = inside.fill(tree, tree / "python/Lib/site-packages")
        payload = tmp / "payload.zip"
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as pack:
            for file in inside.files(tree):
                pack.writestr(zipfile.ZipInfo(file.relative_to(tree).as_posix(), (2026, 1, 1, 0, 0, 0)), file.read_bytes(), zipfile.ZIP_DEFLATED)
        (tmp / "version").write_text(version)
        icon(tmp / "firmament.ico")
        exe = out / "Firmament.exe"
        subprocess.run([CSC, "/nologo", "/optimize", "/target:exe", "/platform:x64", f"/out:{exe}", f"/win32icon:{tmp / 'firmament.ico'}",
                        f"/resource:{payload},payload", f"/resource:{tmp / 'version'},version",
                        "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll",
                        inside.HOME / "packaging/launcher.cs"], check=True)
    print(f"{exe}  {exe.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else inside.HOME / "dist").resolve())
