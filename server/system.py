"""The parts that depend on the operating system, by one name."""
import os

WINDOWS = os.name == "nt"
if WINDOWS:
    from .windows import fresh, in_job, launch, lock, matches, move_new, priority, process, recycle, unlock, writing
else:
    from .posix import fresh, in_job, launch, lock, matches, move_new, priority, process, recycle, unlock, writing
