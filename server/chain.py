"""Run the 4K HDR steps from the tools directory."""
from pathlib import Path
import subprocess
import sys


def main(job):
    for tool in ("encode", "verify", "crops"):
        if tool == "encode" and (job / "encode_state.json").exists():
            import json
            if Path(json.loads((job / "job.json").read_text("utf-8"))["output"]).is_file():
                continue
        code = subprocess.call([sys.executable, "-B", "-u", tool + ".py", str(job)])
        if code:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
