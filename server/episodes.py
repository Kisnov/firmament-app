"""Crops of every finished episode of a series that has none yet. Runs from the tools directory."""
from pathlib import Path
import re
import subprocess
import sys


def compared(episode):
    """The same that the page asks of them: made after the encode, and with a picture at least."""
    ranking = episode / "crops/crops.txt"
    return (ranking.is_file() and ranking.stat().st_mtime >= (episode / "encode_state.json").stat().st_mtime
            and any((ranking.parent / name).is_file() for name in re.findall(r"(?m)^\s*[\d.]+\s+\S+\s+(\S+\.png)\s*$", ranking.read_text(encoding="utf-8-sig", errors="replace"))))


def main(job, **options):
    todo = [d for d in sorted((job / "episodes").glob("*")) if (d / "encode_state.json").is_file() and not compared(d)]
    failed = 0
    for i, episode in enumerate(todo, 1):
        print(f"Crops {i}/{len(todo)} {episode.name}", flush=True)
        failed += bool(subprocess.call([sys.executable, "-B", "-u", "crops.py", str(episode)], **options))
    return failed


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
