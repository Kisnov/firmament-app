"""The DTS-HD MA tracks of a film that go to FLAC, before the hours of encoding. A series has this step in series.py. Runs from the tools directory.
usage: lossless.py JOBDIR        makes them, and then auto.py"""
import json
from pathlib import Path
import subprocess
import sys


def made(job, tids):
    """Whether audio_flac.py left each of them, and found it equal to its source."""
    try:
        done = json.loads((job / "audio/audio_flac.json").read_text("utf-8"))
        return all(done[str(tid)]["ok"] and (job / f"audio/audio_{tid}.flac.mka").is_file() for tid in tids)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def convert(job):
    config = json.loads((job / "job.json").read_text("utf-8"))
    tids = config.get("flac_tids") or []
    if not tids or config.get("crf") is None or made(job, tids) or (job / "encode_state.json").exists() and Path(config["output"]).is_file():
        return 0
    print("FLAC: tracks " + ", ".join(map(str, tids)), flush=True)
    code = subprocess.call([sys.executable, "-B", "-u", "audio_flac.py", config["source"], str(job / "audio"), *map(str, tids)])
    print("FLAC: FAILED" if code else "FLAC: done", flush=True)
    return code


def main(job):
    return convert(job) or subprocess.call([sys.executable, "-B", "-u", "auto.py", str(job)])


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
