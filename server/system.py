"""The parts that depend on the operating system, by one name."""
import os

WINDOWS = os.name == "nt"
if WINDOWS:
    from .windows import FONTS, fits, fresh, gentle, in_job, launch, lock, matches, move_new, priority, process, recycle, show, unlock, writing
else:
    from .posix import FONTS, fits, fresh, gentle, in_job, launch, lock, matches, move_new, priority, process, recycle, show, unlock, writing
