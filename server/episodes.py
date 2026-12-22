"""Crops of every finished episode of a series that has none yet. Runs from the tools directory."""
from pathlib import Path
import subprocess
import sys


def main(job):
    todo = [d for d in sorted((job / "episodes").iterdir())
            if (d / "encode_state.json").is_file() and not (d / "crops/crops.txt").is_file()]
    failed = 0
    for i, episode in enumerate(todo, 1):
        print(f"{i}/{len(todo)} {episode.name}", flush=True)
        failed += bool(subprocess.call([sys.executable, "-B", "-u", "crops.py", str(episode)]))
    return failed


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
