"""Try the one file of any system from nothing: first start, programs, and a whole small encode with the app closed in the middle.
usage: python packaging/smoke.py FILE [FOLDER]      (FOLDER: where to do it; default: a new temporary one)"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

PORT = 8795
NT = os.name == "nt"
HOME = f"http://127.0.0.1:{PORT}"


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(HOME + "/api/v1" + path, data, {"X-Lab": "1", "Origin": HOME, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            data = answer.read()
            return json.loads(data) if answer.headers["Content-Type"].startswith("application/json") else data
    except urllib.error.HTTPError as error:
        sys.exit(f"{path}: {error.code} {error.read().decode()}")


def start(file, log):
    app = subprocess.Popen([*([] if NT else ["sh"]), file, "--port", str(PORT), "--no-browser"], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                           start_new_session=True)
    for _ in range(120):
        try:
            urllib.request.urlopen(HOME, timeout=5).close()
            return app
        except OSError:
            time.sleep(.5)
    sys.exit("The app does not open.")


def close(app, cut=False):
    if NT:  # only the app: killing the whole tree would take the encode too
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"Get-CimInstance Win32_Process -Filter \"ParentProcessId={app.pid} AND Name='python.exe'\" | % {{ Stop-Process -Id $_.ProcessId -Force }}"],
                       check=True)
    else:
        os.killpg(app.pid, signal.SIGKILL if cut else signal.SIGTERM)
    app.wait(60)


def until(done, seconds):
    end = time.time() + seconds
    while not done():
        if time.time() > end:
            sys.exit("It takes too long.")
        time.sleep(2)


def main(file, top):
    data, root = top / "dades à", top / "Espai de treball"
    os.environ["FIRMAMENT_DATA"] = str(data)
    with (top / "app.log").open("a") as log:
        app = start(file, log)
        for program in call("/setup")["programs"]:
            print(program["id"], "present" if program["ok"] else "to install", flush=True)
            if not program["ok"] and program["install"]:
                call("/setup/install", dict(id=program["id"]))
                until(lambda: not call("/setup")["installing"], 1200)
        setup = call("/setup")
        if lacks := [p["id"] for p in setup["programs"] if not p["ok"]]:
            sys.exit(f"Missing: {lacks}. {setup['error']}")
        call("/setup", dict(folder=str(root)))

        ffmpeg = subprocess.run([next((data / "app").glob("*/python/python.exe" if NT else "*/python/bin/python3")), "-B", "-c", "import common; print(common.FFMPEG)"],
                                cwd=next((data / "app").glob("*/app/tools")), capture_output=True, text=True, check=True).stdout.strip()
        print(ffmpeg)
        subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i", "testsrc2=s=704x400:r=24:d=420", "-f", "lavfi", "-i", "sine=d=420",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-c:a", "flac", root / "entrada/Clip.mkv"], check=True)
        source = call("/sources")[0]
        tracks = [t["tid"] for t in call(f"/sources/{source['id']}/probe")["tracks"]]
        call("/titles", dict(sourceId=source["id"], name="Clip", output="Clip.mkv"))
        title = "/titles/" + call("/snapshot")["titles"][0]["id"]
        call(title + "/decisions", dict(rev=call(title)["rev"], profile="film", order=tracks, tracks=[
            dict(tid=t, keep=True, name="", language="und", default=True, forced=False, hi=False, commentary=False, original=False) for t in tracks]))

        def run(action, **options):
            call(title + "/runs", dict(requestId=uuid.uuid4().hex, action=action, options=options))

        def rest():
            return not any(r["running"] for r in call(title)["runs"])

        for action, options in (("analyze", {}), ("calibrate", dict(crfs=[22])), ("crops", dict(crf=22))):
            run(action, **options)
            until(rest, 900)
            last = call(title)["runs"][0]
            print(last["tool"], last["code"], flush=True)
            if last["code"]:
                sys.exit("It failed.")
        crops = call(title)["crops"][0]
        call(title + "/approve", dict(crf=22, rankingHash=crops["rankingHash"]))
        run("encode")
        time.sleep(5)
        close(app, cut=True)  # the encode goes on alone
        app = start(file, log)
        if rest():
            sys.exit("The encode did not outlive the app.")
        until(rest, 1500)
        film = call(title + "/film")
        if call(f"{title}/frame?n={film['frames'] // 2}")[:2] != b"\xff\xd8":
            sys.exit("No picture of the encode.")
        close(app)
    end = (root / "jobs/Clip/auto.log").read_text().splitlines()[-1]
    print(end)
    if "DONE: alignment OK" not in end or not (root / "sortida/Clip.mkv").is_file():
        sys.exit("The encode did not end well.")


if __name__ == "__main__":
    place = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(tempfile.mkdtemp())
    place.mkdir(parents=True, exist_ok=True)
    try:
        main(str(Path(sys.argv[1]).resolve()), place)
    except SystemExit:
        for file in [place / "app.log", *(place / "Espai de treball/jobs").glob("*/lab_runs/*.log")]:
            if file.is_file():
                print(f"== {file}\n" + "\n".join(file.read_text(errors="replace").splitlines()[-25:]))
        raise
