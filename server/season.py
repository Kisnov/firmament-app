"""A whole series: tools/series.py, and then the crops of the episodes it finished. Runs from the tools directory.

The crops come at the end, also when an episode failed, and not between two episodes: nobody can approve them while the series runs.
How the series ended is what counts: crops that fail are made again from the page."""
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import episodes
else:
    import episodes


def over(job, code):
    """Whether the series ended by itself. series.py also says 0 when it was told to stop, and when another one has the folder."""
    if (job / "STOP").exists():
        return False
    log = job / "series.log"
    last = log.read_text("utf-8", "replace").splitlines()[-1:] if log.is_file() else []
    return bool(code) or "] SERIES DONE" in "".join(last)


def main(job):
    code = subprocess.call([sys.executable, "-B", "-u", "series.py", str(job)])
    if over(job, code):
        try:
            episodes.main(job, stdout=subprocess.DEVNULL)  # the end of this log says why an episode failed: keep it in sight
        except OSError as exc:
            print(f"No crops: {exc}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
