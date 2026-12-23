"""What goes inside the one file of every system: the app, the Python that runs this and its NumPy."""
import compileall
import hashlib
import importlib.util
from pathlib import Path
from py_compile import PycInvalidationMode
import shutil

HOME = Path(__file__).resolve().parents[1]
SKIP = ("__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "_tkinter*", "_test*", "_ctypes_test*",
        "tcl*", "tk*", "libtcl*", "libtk*", "itcl*", "thread*.*.*", "config-*", "pkgconfig", "*.pdb", "*.pyi", "*.lib", "*.a")


def copy(source, target, skip=SKIP):
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(*skip), dirs_exist_ok=True)


def fill(tree, site):
    """The app and NumPy, all compiled once: the app never writes beside its code. Returns the version, a digest of it all."""
    numpy = Path(importlib.util.find_spec("numpy").origin).parent
    for folder in (numpy, numpy.with_name("numpy.libs"), *numpy.parent.glob("numpy-*.dist-info")):
        if folder.is_dir():
            copy(folder, site / folder.name, ("__pycache__", "tests", "*.pyi", "*.lib", "*.a"))
    for name in ("server", "tools", "web"):
        copy(HOME / name, tree / "app" / name, ("__pycache__",))
    shutil.copy2(HOME / "LICENSE", tree / "app")
    # Checked by nothing at run time, so file dates do not matter.
    compileall.compile_dir(tree, quiet=2, workers=0, stripdir=tree, invalidation_mode=PycInvalidationMode.UNCHECKED_HASH)
    digest = hashlib.sha256()
    for file in files(tree):
        digest.update(file.relative_to(tree).as_posix().encode() + b"\0" + file.read_bytes())
    return digest.hexdigest()[:16]


def files(tree):
    return sorted(p for p in tree.rglob("*") if p.is_file())
