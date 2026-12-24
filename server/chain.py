"""Run the 4K HDR steps from the tools directory."""
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import lossless
else:
    import lossless


def main(job):
    """Dolby Vision is rehearsed first, unless the film is encoded already."""
    if code := lossless.convert(job):
        return code
    for tool in ("rehearse", "encode", "verify", "crops"):
        if tool in ("rehearse", "encode") and (job / "encode_state.json").exists():
            import json
            if Path(json.loads((job / "job.json").read_text("utf-8"))["output"]).is_file():
                continue
        script = Path(__file__).with_name("rehearse.py") if tool == "rehearse" else tool + ".py"
        code = subprocess.call([sys.executable, "-B", "-u", str(script), str(job)])
        if code:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
