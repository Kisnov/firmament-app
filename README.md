# Firmament

A local app to run and judge x265 / SVT-AV1 encodes, drawn as a night sky: every star is one real frame of an encode,
and its colour is the VMAF that frame got. Nothing in the sky is decorative.

It works on a folder with `entrada/`, `jobs/` and `sortida/`, and runs the Python tools in `tools/`. A workspace that has its own `tools/`
runs those instead. The interface is in Catalan.

## Install it (Windows)

`Firmament.exe` is one file with everything of its own inside. Double click: the first time it asks for a working folder and offers to
install FFmpeg and MKVToolNix with winget, if they are missing. It is not signed, so Windows warns the first time.
Close its window to quit; an encode that is running goes on. Settings and the unpacked app are in `%LOCALAPPDATA%\Firmament`.

`python packaging/windows.py` builds it in `dist/`: it takes the Python and the NumPy it runs with, and the C# compiler of Windows.

## Install it (Linux)

`Firmament.run` is also one file: `sh Firmament.run` in a terminal. The first start fetches FFmpeg if it is missing, and gives the command that installs
MKVToolNix. After that it is in the applications menu. Settings and the unpacked app are in `~/.local/share/firmament`.

`python packaging/unix.py` builds it, on Linux and with a Python that can be moved (python-build-standalone) and has NumPy.

## Install it (macOS)

`Firmament.zip` holds one file, `Firmament.command`: double click. It is not signed, so macOS blocks it the first time: allow it in System Settings,
Privacy & Security, or run it with `sh Firmament.command` in a terminal. The first start installs FFmpeg and MKVToolNix with Homebrew, or gives the
command that installs Homebrew. Settings and the unpacked app are in `~/Library/Application Support/Firmament`.

`python packaging/unix.py` builds it, on a Mac and with a Python like that of Linux. It runs on the kind of processor that built it.

## Run it from the code

```
firmament.cmd
```

Opens http://127.0.0.1:8770. Python 3 on Windows is all it needs: no packages, no build, no network. The audio workshop
also needs NumPy, which the workspace's `audio_sync.py` already uses.

| Option | |
|---|---|
| `--root DIR` | encodes workspace (default: `../encodes`) |
| `--port N` | default 8770 |
| `--read-only` | look, but start nothing |
| `--no-browser` | do not open the browser |

`python -m server.demo DIR` builds a made-up workspace to try it with; `--audio` adds two files with a known delay and cut.

## What it does

- **Sky and chart.** One galaxy per title, one turn per episode (or per 15 minutes of film). `C` turns the same stars into
  a VMAF-over-time chart. A running encode grows as grey stars.
- **The whole path of a title.** Source, decisions, calibration, CRF, encode, verification, final crops, verdict.
- **A whole series at once.** Choose a folder of episodes and the app writes the `series.json` for you: names, one CRF measured on a
  sample episode, one crop, and the tracks. Episodes with other tracks are shown apart and get their own.
- **Only some scenes again.** Pick the weakest scenes of a finished encode, or type a start and an end, and choose a lower CRF: only
  those are encoded, the rest is copied as it is. It comes out as a new file; the first one stays.
- **Cut.** Take parts out of a finished encode while looking at its frames: sound, subtitles and chapters are cut too, and everything is copied
  but the few frames beside each cut. It is a new file; the first one is not touched.
- **A queue.** Heavy runs go one at a time; the others wait their turn, as long as the app is open.
  Stopping a run by hand pauses the queue.
- **NAS folders.** Drop an MKV (or a series folder) in `per-fer/<profile>/` of a shared folder and it is copied in once it is
  whole; its folder proposes the profile. A film that came that way leaves by itself for `fets/movies` when it is fit to
  publish; a series (`fets/tv`) or anything else, when you ask. The tracks are checked against the decisions, and the copy is
  read back and compared before it gets its final name.
- **Audio workshop.** Adds a track of one file to another (a Catalan dub to a Japanese-only remux). Both waves lie over one
  another and turn grey where both are equally loud; it measures the offset and the cuts, and you listen, drag and correct.
  The result is checked again on the finished track, and it is a new file.
- **People decide.** The CRF needs its crops looked at and approved; so does the finished encode. A new profile or crop
  sets the old measurements aside.
- **Jobs outlive the app.** They run detached at Below Normal priority, and the app finds them again.
- **Nothing is deleted.** The app never moves or renames anything in `sortida/`. In `entrada/` it only adds what it copies
  from the NAS, and on the NAS it never deletes, moves or overwrites a file that is not its own.

## Layout

`server/` HTTP server and workspace reader · `tools/` the encode scripts · `packaging/` the .exe · `web/` the page (ES modules, WebGL2) · `tests/` ·
`docs/api.md` the contract between both · `docs/design.md` the look

```
python -m unittest discover -s tests
```

## License

[GPL-3.0](LICENSE).
