# Firmament

A local app to run and judge x265 / SVT-AV1 encodes, drawn as a night sky: every star is one real frame of an encode,
and its colour is the VMAF that frame got. Nothing in the sky is decorative.

It works on a folder with `entrada/`, `jobs/` and `sortida/`, and runs the Python tools in `tools/`. A workspace that has its own `tools/`
runs those instead. The interface is in Catalan.

The file of each system is in the [published versions](https://github.com/Kisnov/firmament-app/releases).

## Install it (Windows)

`Firmament.exe` is one file with everything of its own inside. Double click: the first time it asks for a working folder and offers to
install FFmpeg and MKVToolNix with winget, if they are missing. It is not signed, so Windows warns the first time.
Close its window to quit; an encode that is running goes on. Settings and the unpacked app are in `%LOCALAPPDATA%\Firmament`.
To update, close it and open the new file.

`python packaging/windows.py` builds it in `dist/`: it takes the Python and the NumPy it runs with, and the C# compiler of Windows.

## Install it (Linux)

`Firmament.run` is also one file: `sh Firmament.run` in a terminal. The first start fetches FFmpeg if it is missing (a fixed build, checked by its sha256), and gives the command that installs
MKVToolNix. After that it is in the applications menu. Settings and the unpacked app are in `~/.local/share/firmament`.

`python packaging/unix.py` builds it, on Linux and with a Python that can be moved (python-build-standalone) and has NumPy.

## Install it (macOS)

`Firmament.zip` holds one file, `Firmament.command`: double click. It is not signed, so macOS blocks it the first time: allow it in System Settings,
Privacy & Security, or run it with `sh Firmament.command` in a terminal. The first start installs FFmpeg and MKVToolNix with Homebrew, or gives the
command that installs Homebrew. Settings and the unpacked app are in `~/Library/Application Support/Firmament`.

`python packaging/unix.py` builds it, on a Mac and with a Python like that of Linux. It runs on the kind of processor that built it.

## Uninstall it

Close Firmament, wait until no encode is running, and delete the file and its folder of settings, the one named above for each system. **That folder
also holds your approvals, the queue and the NAS settings.** On Linux delete `~/.local/share/applications/firmament.desktop` too. Your working folder
(`entrada/`, `jobs/`, `sortida/`) is somewhere else and is not touched. FFmpeg and MKVToolNix are removed with what installed them: winget (Windows
Settings), Homebrew or the package manager; what the app fetched itself is in `programs/`, inside its folder.

## Run it from the code

```
firmament.cmd               (Windows)
python3 -m server           (Linux, macOS)
```

Opens http://127.0.0.1:8770. It needs a recent Python 3 (3.13 or newer), FFmpeg and MKVToolNix: no packages, no build, no network. The audio workshop also
needs NumPy. Run like this, settings are in `state/`, beside the code: the installed app does not see them.

| Option | |
|---|---|
| `--root DIR` | encodes workspace (default: `../encodes`) |
| `--port N` | default 8770 |
| `--read-only` | look, but start nothing |
| `--no-browser` | do not open the browser |

`python -m server.demo DIR` builds a made-up workspace to try it with; `--audio` adds two files with a known delay and cut.

## What it does

- **Start page.** What is running, what waits for you with one button each, and what you can watch, with a picture and a strip that hangs where
  the encode loses quality: click there and it plays from that moment. The sky is one click away, with notes that say what it shows.
- **What was cut.** If the machine went off in the middle of an encode, the start page says when, and how much is left. Two buttons: go on, or leave it, and
  then it is not said again. Nothing goes on by itself.
- **Sky and chart.** One galaxy per title, one turn per episode (or per 15 minutes of film). `C` turns the same stars into
  a VMAF-over-time chart. A running encode grows as grey stars.
- **The whole path of a title.** Source, decisions, calibration, CRF, encode, verification, final crops, verdict.
  If no CRF of the profile reaches the target on a film, the calibration of x265 goes on down one by one, never below 18. You approve the CRF.
- **A whole series at once.** Choose a folder of episodes and the app writes the `series.json` for you: names, one CRF measured on a
  sample episode, one crop, and the tracks. Episodes with other tracks are shown apart and get their own.
  When the last episode is done, or one fails, it makes the crops of the finished ones by itself.
- **Only some scenes again.** Pick the weakest scenes of a finished encode, or type a start and an end, and choose a lower CRF: only
  those are encoded, the rest is copied as it is. It comes out as a new file; the first one stays.
- **Cut.** Take parts out of a finished encode while looking at its frames: sound, subtitles and chapters are cut too, and everything is copied
  but the few frames beside each cut. It is a new file; the first one is not touched.
- **Compare it.** The final crops open with a bar to drag over the picture: source on the left, encode on the right. Also side by side, in turns, or the difference.
- **The description to publish it.** When an encode is verified, its draft is made by itself, with its measures, tracks and samples filled in, in
  Spanish, Catalan or English. What only you know (the edition, the director, why that CRF) is asked for, one box each; it cannot be called finished while
  something is missing. *Configuració* turns it off and chooses the language; each title can have another.
- **Pictures to compare.** Some whole frames of the source and the encode, in pairs, in a folder beside the encode (and on the NAS, if it goes there).
  Firmament uploads nothing: you do, paste the links, and it writes the comparison in the description.
- **Watch it.** A finished film or episode plays in the page, from any moment, with its sound and text subtitles. Its time bar draws the
  VMAF of the whole of it, hanging lower where more is lost, and two buttons go from one weak moment to another. It is the encode's own
  picture, not compressed again; when what you see differs from the file (a browser without HEVC, HDR on a normal screen, another size), it says so.
- **What it will weigh.** The size shown before an encode counts the tracks that are copied whole, not only the video, and each
  audio track says its own weight. A plain DTS beside a DTS-HD in the same language is pointed out; you decide.
- **Audio from another scene.** For a film, a button in the decisions compares each audio track with the one of the original version, on the music and
  effects they share, and says from which minute to which it sounds like another scene, how much could not be compared, and lets you hear both. It takes
  some minutes a track, needs NumPy, does not look at small delays, and never leaves a track out by itself.
- **DTS-HD MA to FLAC.** A box on each DTS-HD MA track, for the televisions that do not read DTS: it sounds exactly the same, and every sample is
  checked before the encode begins. Never ticked by itself, and not offered for DTS:X, that would lose its objects.
- **A source that was already encoded.** If x264 or x265 left its mark in the video, the app says so when you add the title. It is a
  clue, not a proof, and it blocks nothing; no mark does not mean that it is a remux.
- **What the source lacks.** The analysis reads the whole file and says at which moments its picture or its sound jump forward, and for how long:
  the VMAF cannot see it. No jump does not prove that it is whole. The decisions also say when HDR10+ will be lost, and which episodes have no chapters.
- **See the source before the crop.** When the black bars are not the same all through a film, the decisions show six pictures of it with every
  crop that was found drawn over them, what each one would cut or leave, one that holds them all, and none. You click one, or type your own.
- **What a subtitle says.** Every subtitle track says how many lines it holds, and one of text shows some of them before you choose.
- **Dolby Vision is tried first.** Before a 4K film with Dolby Vision is encoded, its metadata is read whole and put into a short clip. A
  source that cannot be used stops there, in minutes; a pass does not promise that the whole film will be right. Not yet for series.
- **Desktop notices.** If you turn them on, the browser tells you when a run ends, fails or needs you, as long as the page is open somewhere.
  Nothing is shown while you are looking at it.
- **A queue.** Heavy runs go one at a time; the others wait their turn, as long as the app is open.
  Stopping a run by hand pauses the queue.
- **NAS folders.** Drop an MKV (or a series folder) in `per-fer/<profile>/` of a shared folder and it is copied in once it is
  whole; its folder proposes the profile. A film that came that way leaves by itself for `fets/movies` when it is fit to
  publish; a series (`fets/tv`) or anything else, when you ask. The tracks are checked against the decisions, and the copy is
  read back and compared before it gets its final name.
- **Audio workshop.** Adds a track of one file to another (a Catalan dub to a Japanese-only remux). Both waves lie over one
  another and turn grey where both are equally loud; it measures the offset and the cuts, and you listen, drag and correct.
  The result is checked again on the finished track, and it is a new file.
- **Tracks.** Puts right the audio and subtitles of a finished file (add, leave out, order, names, languages, marks) and joins the
  best of several versions: the picture of one, the tracks of others, each file put in sync by the audio workshop or by hand. Picture and copied
  tracks are compared with the originals, and it is a new file. When a loose ASS subtitle uses fonts that the video does not carry, it
  says which ones, finds them in your other files or in the computer, and adds the ones you choose.
- **People decide.** The CRF needs its crops looked at and approved; so does the finished encode. A new profile or crop
  sets the old measurements aside.
- **Room on the disk.** When an encode is finished and its check is good, a button sends its intermediate pieces to the Recycle Bin: they are already
  inside the final file. Never the source nor the final file, and nothing if it does not fit in the Bin. The space comes back when you empty it.
- **Jobs outlive the app.** They run detached at Below Normal priority, and the app finds them again.
- **Nothing is deleted for good.** The app never moves or renames anything in `sortida/`. In `entrada/` it only adds what it copies
  from the NAS, and on the NAS it never deletes, moves or overwrites a file that is not its own.

## Layout

`server/` HTTP server and workspace reader · `tools/` the encode scripts · `packaging/` the one file of each system · `web/` the page (ES modules, WebGL2) · `tests/` ·
`docs/api.md` the contract between both · `docs/design.md` the look

```
python -m unittest discover -s tests
node --test tests/web/*.mjs
```

## Licence

GPL-3.0, see `LICENSE`. FFmpeg, MKVToolNix and dovi_tool are not part of it: each person gets them from their own projects.
