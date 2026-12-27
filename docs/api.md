# Contract between server and interface, v1

Paths below without a prefix start with `/api/v1`. Frozen: to change it, edit this file in the same commit and say so. Python 3.14 stdlib, `ThreadingHTTPServer`, 127.0.0.1:8770.
JSON is UTF-8; sizes in bytes, times in epoch seconds, durations in seconds, percentages 0-1. **Unknown = `null`, never 0 or a guess.**
Errors: `{"error":{"code","message"}}` with 400/403/404/409/422/500; `message` is Catalan and shown to the user as is.

## Decisions taken from the two R+D reports
- No SQLite, no separate worker: `auto.py` and `series.py` already chain and resume. One heavy run at a time -> 409, or wait in the queue
  (below); an analysis or the crops of one title (a minute or two) may run beside another title's encode.
- Runs are detached processes, recorded as `jobs/<title>/lab_runs/<id>.json` + `.log`, same shape as lab.py's, so both apps list them.
  Launch with CREATE_BREAKAWAY_FROM_JOB when allowed; otherwise `health.inJob = true` and the interface warns that runs die with the
  parent app.
- Polling with ETag (2 s while something runs, 15 s idle). One shared snapshot build at a time.
- Process identity = PID + exact creation FILETIME (legacy lab records only have `start`: accept those within 10 s, never kill them).
- CRF approval is our own record (`state/approvals.json`), bound to the CRF and to the crops ranking file's hash. Without it nothing encodes.
- Two CRFs on the same pictures, only when asked: `server/pair.py`, from the samples that both already have (409 if one is missing). Each moment gives the worst window of each CRF, one picture if they nearly meet, else two.
  The PNG is source | lower CRF | higher CRF; the ranking, `crops_pair_crfA_crfB`, has the difference of each (`each` of an item, in that order; `m` is the higher). It can approve either CRF, one at a time, by `approve` with that `crf`;
  the page asks for the four pictures where that CRF differs most, seen **with that CRF**; until the encode begins the yes can go to the other one. It cannot be rejected: a no is said on the crops of one CRF, and takes back a yes that the same CRF got from a comparison.
- Whole-film VMAF is skipped for 4K HDR: chain encode -> verify -> crops, through `server/chain.py`. With Dolby Vision, `server/rehearse.py` goes first: it leaves the whole RPU in `dv_rpu.bin`, that `encode.py` takes, and `dv_rehearsal.json` says for which source and crop. While it runs, `stage` is `rehearse`; `pct` and `eta` are of reading the source (`dv_rehearsal/read.json`), the long part.
- `server/complaints.py` reads the whole log of every encode run, each byte once, for what FFmpeg says of a damaged source, and gives the second from the chunk and the
  frame it was at (a few seconds early: the encoder looks ahead). A chunk that is encoded again forgets what was said of it. Silence is never told as a good source.
- Never use `series.py --dry-run` as a preview: it writes job.json.
- The app does not remove `STOP`; it says so and the user removes it.

## Files
`firmament.cmd`, `server/*.py`, `tests/` run the app. `web/` is the page (`index.html`, `css/`, `js/`), served as static files.
`state/` (git-ignored) holds the cache and approvals.

## GET /api/v1/snapshot   (ETag / If-None-Match)
The tag ignores `now` and changes of free space under 0.1 GB.
```
{rev, now, health:{inJob, root, version}, disk:{free,total}, 
 titles:[Title], active:[Active], alerts:[{titleId (null: of the app itself),level:"bad"|"warn",text,logId?,step? (the step of the title that failed),help? (why, and what the person can do),kept? (of an encode: it left whole chunks to go on from),spots?:[{ep|null,t (s)}] (where FFmpeg complained of the source)}], sky:{ready,total}, queue:Queue, nas:Nas,
 describe:{auto, lang:"es"|"ca"|"en"} (whether descriptions are drafted by themselves, and in which language),
 pictures:{auto} (whether the comparison pictures are made by themselves)}
Title  {id, name, kind:"film"|"series"|"calibration"|"other", gone, mtime, profile, crf, target,
        step:"source"|"decisions"|"calibrate"|"crf"|"encode"|"verify"|"crops"|"done"|null,
        size, srcSize, vmaf:{hmean,p1,min,per30:[..]}|null, ssimu2:{mean,p5}|null,
        align:"ok"|"bad"|null, dv:"ok"|"bad"|null, hdr4k:bool|null, cropsDone:bool, cropsSeen:bool, cropsBad:bool (the person saw loss),
        verdict:{state:"publish"|"review"|"reject"|"pending", reasons:[text]}, sky:skyId|null,
        group:text|null              (the release group its file names end with: the newest finished title gives the one that a new title proposes)
        cut:{at, hand, ep, chunk, chunks, left, missing, secs, crops (the samples of its CRF were compared), leave}|null      (an encode or a series that began and neither ended nor failed; launching it again goes on. `at` = last sign of life; `hand` = stopped by a person;
             `left` = share of the film still to do, from the start of the chunk it was in (0 = only the join); `missing` = episodes; `secs` = at the speed it had; `leave` = the person does not want to be told of this one),
        nas:{state:"waiting"|"copying"|"done"|"failed", reason, at, accept, warned}|null      (its copy to the NAS; "waiting" with `at` null: it will leave by itself; warned: the track check stopped it, `accept` sends it all the same; once it is there, `pictures`: "done", or why its comparison pictures did not go)
        trim:{titleId, ep, name, parts, frames}|null         (the encode it was cut from)
        patch:{titleId, ep, name, scenes, crf}|null           (the encode it comes from, when only some scenes of it were encoded again)
        expected, stopPending, episodes:[Episode]}          (last three: series only)
Episode{ep, state:"pending"|"running"|"done"|"low"|"bad"|"failed", size, vmaf, align, cropsDone, cropsSeen, cropsBad, sky}
Active {titleId, ep, tool, stage, external:bool, runId|null, since, lastNews, chunk, chunks, frame, frames, fps, rate (source fps), total (frames of the film), pct, eta,
        joining, waiting, done, expected, etaAll, stale:bool (no news for 90 s in an encode, 30 min in the rest), lastLine}
```
"publish" needs every listed episode finished, the file still in `sortida/`, and as many frames and the same start as the source (0 to 8 frames less is normal).
`kind:"other"` = folders that are not encodes (subtitles, theme clips...): listed, never an error.

## Reading
| Route | Returns |
|---|---|
| `GET /api/v1/titles/{id}` | `{title, config, length (seconds of its source, or null), fps (of a film, from its job; null if not known), proposed (profile of the NAS folder it came from, or null), rev, weight, scenes, calibrations:[{dir,results,scenes}], crops:[{dir,ranking,rankingHash,bad,items:[{m,level,url,minute,frame|null,each?}]}], darkGrids:[{url,minute,q,mode}], logs:[{id,name,size,mtime}], runs:[Run]}`. `weight` = `{video, kept, unknown, rough}`, while the encode is still to come: bytes of the video of the source, and of everything that is copied whole beside it (`unknown` audio tracks do not say theirs; one that will be FLAC counts as what it weighs now, `rough`). A calibration's `size` is a share of the **video**: the final file is `size * video + kept`. For a series, of all its episodes |
| `GET /api/v1/sky` | `{entries:[{id,titleId,title,ep,frames,fps,hmean,p1,min,below:{90,85,80},url}]}`; only measured and correctly aligned encodes |
| `GET /api/v1/sky/{digest}.bin` | immutable, 4 bytes per frame, see below |
| `GET /api/v1/sky/{id}/worst?n=40` | `[{frame,t,from,to,len,low,vmaf,cropUrl|null,cropMinute|null}]` (`from`-`to` = first and last frame of the scene, `low` = how many of them are under the target): consecutive frames under the target grouped (gap <= 1 s), worst first; first and last second excluded and said so |
| `GET /api/v1/logs/{id}?offset=N` | `{text,next,size,reset}`; without offset, the last 64 KB |
| `GET /api/v1/files/{id}` | registered PNG only |
| `GET /api/v1/sources` | `[{id,name,size,mtime,copying,titleId|null,profile (as proposed)}]` from `entrada/` (episodes folders included) |
| `GET /api/v1/sources/{id}/probe` | `{tracks:[{tid,type,codec,language,name,default,forced,hi,commentary,original,channels,kbps,profile,events,bytes,rough}],width,height,fps,duration,hdr,dovi,plus,chapters,attached,made}` (mkvmerge -J + ffprobe). `made` = `{encoder:x264\|x265, crf}` that the encoder wrote in the first frame, or null: a clue and no proof, either way (`crf` null if it was not made by CRF). `plus` = it carries HDR10+, that no encode keeps (looked for at three moments; null if it could not be read). `profile` (audio) = what ffprobe says; it is what tells DTS:X from DTS-HD MA, that have the same `codec`. `bytes` = weight of the track as the muxer counted it, else from its bit rate (`rough`), else null; `attached` = bytes of the fonts and pictures |
| `GET /api/v1/sources/{id}/series` | the folder this file is in, season by season: `{folder, coming (episodes still on their way from the NAS), left:[name] (files with no episode number), seasons:[{season|null, unread:[ep], episodes:[{ep,id,name,size,copying}], groups:[Group]}]}` |
| `GET /api/v1/titles/{id}/elsewhere` | the last comparison of its audio tracks, `{ref, tracks:[{tid, pieces:[{from,to,off,corr}], marks, step, known, total}]}` in seconds, or null if there is none of this source. From `from` to `to` the track sounds like what `ref` has `off` seconds later; `marks` = one letter each `step` seconds: `h` in its place, `e` from elsewhere, `-` not known; `known` = how much of `total` could be compared. No pieces does not mean that it is right. `?now=1`: the same of the comparison that is running, with the last track up to where it is, or null |
| `GET /api/v1/titles/{id}/sound?tid=&ms=` | WAV: 20 s of an audio track of the source of a film, from `ms` milliseconds |
| `GET /api/v1/titles/{id}/film?ep=` | `{frames, fps, chapters:[{frame, name}]}` of a finished encode, for the cutting page |
| `GET /api/v1/titles/{id}/description?lang=` | `{state:"final"|"draft"|"new", lang, at (when it was written, or null), stale (older than the last measure), text, missing:[what a person has to say]}`: the text to publish it with, see below. Without `lang`, what is kept, or a new one in the language of the settings. `?new=1` makes it again from the measures. 409 until the encode is verified; a series, until it is complete. The title's detail has `description:{state,lang,at,stale}` or null |
| `GET /api/v1/titles/{id}/pictures` | `{state:"new"|"making"|"done"|"failed", folder, pairs, stale, reason}` of the comparison pictures (`pairs`: while `making`, the ones made so far), see below; null while the encode is not verified or has no final crops |
| `GET /api/v1/titles/{id}/pictures/{name}` | one of its pictures, a PNG: `source` or `encode` of a pair |
| `GET /api/v1/titles/{id}/frame?ep=&n=` | JPEG of its n-th frame, 960 px wide (HDR brought to a normal screen, only to find the place) |
| `GET /api/v1/titles/{id}/look?n=&v=` | JPEG, 1280 px wide, of the source of a film, whole, at the n-th (0-5) of the moments where the analysis looks for the crop (.1, .25, .4, .55, .7, .85 of its length; up to 16 s later if there it is black). HDR is brought to a normal screen. The page draws on it the crops of the report (`Crop per point`), and what a person picks is saved with the decisions, also `W:H:0:0` for none: an empty crop is looked for by `auto.py`. With `v` (any text that changes with the source) the browser keeps it |
| `GET /api/v1/titles/{id}/poster?ep=&v=` | JPEG, 720 px wide, to know a title by: one of a few key frames from 30 % on, of its encode if it is whole and of its source if not. Kept in `state/posters`; with `v` (any text that changes with the title) the browser keeps it too |
| `GET /api/v1/titles/{id}/play?ep=` | `{duration, start, fps, width, height, codec (as a browser names it; null = none plays it), format, hdr, dovi, audio:[{index,codec,language,name,default,channels}], subs:[{index,codec,language,name,default,text (can be shown), styled}]}` of any encode that got to its end |
| `GET /api/v1/titles/{id}/play/stream?ep=&t=&audio=&convert=` | fragmented MP4 from the key frame before `t`, see Player |
| `GET /api/v1/titles/{id}/play/subs?ep=&n=` | `{vtt}` of a text subtitle track |
| `GET /api/v1/titles/{id}/subs?ep=&tid=` | `{count, noise, rows:[{t,text}]}`: what a subtitle track of its source says, at most 8 lines from the first to the last. Of pictures (PGS), `rows:[{t,w,h,image}]`, each one a PNG as a `data:` address, and `count` leaves out what only clears the screen: `server/mkv.py` finds them by the index of the MKV, in a few seconds; without an index the file is read whole. `noise` = lines with sounds in brackets or who speaks in capitals, as the tracks for the deaf have; up to three of them are among the rows. The first question about a file reads it whole (half a minute for a 4K film) |
| `GET /api/v1/titles/{id}/episodes` | `{groups:[Group], unread:[ep], sample:ep}` of a series that is a title already |

`Group` = the episodes that have the same tracks in the same places, the largest group first (and with the old language field equal, that `series.py` compares): `{eps:[ep], bare:[ep] (without chapters), layout:[what is compared, one per track], durations:[seconds, one per episode], tracks:[Track], width, height, least:[w,h], fps, duration, hdr, dovi, plus, made}` (`made` also with `eps`: which ones carry the mark).
`Track` = as in `probe`, plus `key` (equal in two groups where it is the same track), `bytes` (of all the episodes), `names` (every name it has) and `lines` ([fewest, most] subtitle lines, without the episodes in `empty`, where it has none).

## Star buffer
Little-endian, one record per frame in order, no header: `u16 vmaf` = round(vmaf * 600) · `u8 motion` · `u8 detail`.
`vmaf` 65535 = not measured.

**Channels** (measured on 2.14 M real frames): `motion = min(255, round(35 * log2(1 + integer_motion2)))` (r 0.72 with vmaf; the raw value is
too skewed), `detail = round(255 * clamp((integer_vif_scale0 - 0.4) / 0.6))` (r 0.03: the only independent one). It is read one frame
at a time, and not again while its date and size are the same. A frames file is shown only when `vmaf_full.json` agrees on the frame count and the alignment is OK.
`align.json` and `samples/cal.json` have the same shape but are test windows: never quality. The file's `fps` is the speed of the VMAF
run, not the video's.

## Acting (POST, `X-Lab: 1`, JSON, same Origin, exact Host)
| Route | Body | Does |
|---|---|---|
| `/api/v1/titles` | `{sourceId,name,output}` | creates `jobs/<name>/` with job.json; refuses an existing output or folder |
| `/api/v1/series` | `{sourceId,season|null,name,output,rename:[[old,new]],sample}` | creates `jobs/<name>/` with the series.json that `tools/series.py` reads. `output` = folder in `sortida/`, `rename` = plain replacements on the file names, `sample` = the file that is analysed and calibrated for all. Refuses what series.py could not make: two files for one episode, two episodes with one output |
| `/api/v1/titles/{id}/decisions` | `{rev (from the title's detail: digest of job.json),profile,crop?,tracks:[{tid,keep,name,language,default,forced,hi,commentary,original,flac?}],order:[tid]}` | writes job.json (atomic); typed mkvmerge args are built by the server. `flac:true` makes the track FLAC before the encode (`flac_tids`): only one whose `profile` is exactly `DTS-HD MA`, else 422. When no DTS-HD MA is left (in a series, in any episode), the output name says FLAC too (409 if that file exists); `output_dts` and `rename_dts` keep the one before. A new profile or crop sets the old samples and crops aside in `abans_<time>/`. 409 while this title runs, or when job.json has tracks added by hand. For a series: `groups:[{eps,tracks,order}]` instead of `tracks` and `order`, one per group and in the same order; the first one goes to `job` and the others to `overrides`. `layout` keeps the tracks each group had: `series` is refused if an episode has others now. 409 once an episode has begun |
| `/api/v1/titles/{id}/approve` | `{crf,rankingHash}` | records that a person looked at the crops: a samples ranking approves the CRF (and writes it to job.json), `crops.txt` confirms the final ones; `{ep,rankingHash}` those of one episode of a series. With `reject:true` it records that the person saw loss: no approval, and final crops turn the verdict to "reject" until a later yes |
| `/api/v1/titles/{id}/runs` | `{requestId,action,options}` | `action`: analyze, elsewhere `{ref,tids}` (films: compares these audio tracks with the original one, elsewhere.py; it can go beside another title's encode, and the decisions can be saved meanwhile), calibrate `{crfs?}` , crops `{crf?}` or, for a series, `{ep}` or `{missing:true}` (every episode without), or `{crfs:[a,b]}` for two CRFs on the same pictures (below), or `{frames:[n],ep?}` for chosen frames of a finished encode (at most 24, kept in `crops_moments`), encode, verify, series. `analyze` = survey.py: `tools/analyze.py`, then every file is read whole for moments where picture or sound jump forward (gaps.py, 0.2 s or more), one line for each in the log. On a series that is being prepared, analyze (the sample in full, then picture and interlacing of every episode), calibrate and crops `{crf}` work on its sample. `calibrate` without `crfs`, on a film without a CRF, is `auto.py`: with x265 it goes down one CRF at a time, to 18, until one reaches the target. The tracks with `flac` are made first when a film is encoded (lossless.py: active `stage:"FLAC"`), and it does not begin if one is not bit for bit the same. No free-form arguments, ever |
| `/api/v1/titles/{id}/trim` | `{requestId,ep?,keep:[{from,to}]}` | keeps only these parts of a finished encode (frames, both included; at most 40, half a second or longer, not touching). Answers like `patch` |
| `/api/v1/titles/{id}/patch` | `{requestId,ep?,crf,ranges:[{from,to}]}` | encodes some scenes again (first and last frame, both included; at most 40) and copies the rest: see below. Makes the new title, puts it in the queue and answers its `{id}`; the same `requestId` twice is one |
| `/api/v1/describe` | `{auto?,lang?}` | saves the settings of the descriptions (`state/describe.json`) |
| `/api/v1/titles/{id}/description` | `{text,final,lang}` | `final:false` keeps the draft of that language. `final:true` writes the description, once: 422 while something is missing, 409 when there is one already |
| `/api/v1/pictures` | `{auto}` | saves the setting of the comparison pictures (`state/pictures.json`) |
| `/api/v1/titles/{id}/pictures` | `{}` | makes them now, in the thread of the server: ask again with GET |
| `/api/v1/titles/{id}/pictures/open` | `{}` | opens their folder in the file explorer |
| `/api/v1/titles/{id}/pictures/block` | `{links,lang}` | `{block}`: the comparison for the description, from the links that a person pastes. Writes nothing; 422 when it is not one direct link for each picture |
| `/api/v1/titles/{id}/clean` | `{bytes}` | sends to the Recycle Bin what a finished encode no longer needs, see below. `bytes` is what the person was told; 409 if it is not that any more, if something runs on the title, or if it does not fit in the Bin → `{bytes}` |
| `/api/v1/titles/{id}/leave` | `{leave}` | do not tell again of this cut (`state/left.json`), or do. A later cut is told |
| `/api/v1/runs/{id}/stop` | `{}` | only runs we started and still identify exactly; kills the tree |
| `/api/v1/titles/{id}/stop-after-episode` | `{}` | creates `STOP` |
`encode` = the approved chain (auto's second run, or chain.py for 4K HDR). It answers 409 without a matching approval.
`series` = `server/season.py`: `tools/series.py`, and then the crops of its finished episodes that have none, also when an episode failed, not when it was told to stop.
The run is the same one: `Active` says stage `crops`, with `ep`, `done` and `expected` counting those crops. The series ends as `series.py` ended: crops that fail do not make it fail.

## Description
`server/release.py` writes it from job.json, the measures and the tracks of both files, and puts `{FALTA: …}` (in Catalan: it is for whoever writes)
wherever the files do not tell: the translated title, the director, the edition, the reason of a CRF that the samples do not explain, a filter, a track that
comes from elsewhere. A conversion is told only with the proof its tool left. Asking for it writes nothing. The words of each language are in
`server/words.py`, with the names of its files: `descripcion_es.txt`, `descripcio_ca.txt`, `description_en.txt`, and a draft beside, one per language, which never
leaves this PC. A title has one final description: it is the only one that `nas.py` sends, and it is never written over.
`server/describe.py` makes the draft by itself, in a thread of its own, once an encode is verified (4K HDR: once its final crops are seen, because the text tells
what was seen in them). Only what was verified after it was turned on, and never where there is a description already.

## Comparison pictures
`server/pictures.py`, for a page that shows comparisons (`[comparison=A, B]`, as UNIT3D writes them). From the final crops it takes the weakest scene, a dark one and three typical ones, and
saves the whole frame of the source (cropped like the encode) and the same one of the encode. HDR10 is brought to a normal screen, both in the same way.
They go to `sortida/<name>.comparativa/` (a series: beside its folder), which gets its name when it is whole and is never written over:
`1a_source.png`, `1b_encode.png`, `2a_source.png`… and `comparativa.json`:
```
{version:1, pairs:[{kind:"weakest"|"dark"|"typical", ep|null, frame, time (s), hdr (it was converted), source, encode (names of the files)}]}
```
Made by itself once an encode is verified and has its crops, only for what was verified after it was turned on, and once: if a person takes the folder away, it is not made again
unless asked. `nas.py` copies the folder beside the film or the series in `fets/`, with `comparativa.json` last: when it is there, all are. A problem with the pictures does not stop the film.
Nothing here uploads a picture. Pasted links are matched by the names of the files when the host keeps them, else by their order.

## Clean a finished title
`server/clean.py`. `clean:{bytes}|null` in the detail of a title: the weight of `chunks`, `video_joined.mkv` and `video_dv.mkv`, that are already inside the final file; of a series, those of all its episodes,
once it is complete. Null at any doubt: the final file is not in `sortida/` or weighs less than the joined video, the check is missing, bad or older than the encode, a piece is newer than the encode,
or a person rejected it. Nothing else goes: not the source, the final file, the measures, the logs, the crops or the audio. Only when a person asks. The space comes back when the Bin is emptied; Windows
deletes for good what does not fit in it, and the oldest things of a full one, so `system.fits` looks first and nothing is touched if it does not fit or that cannot be known.

## First start
Only in the installed app (`FIRMAMENT_DATA` is set) when there is no working folder yet or a needed program is missing. `/` is then `setup.html`,
and every other API route answers 404 until it is done. With the app open, `/setup.html` and these routes still install a program that was left out
(dovi_tool); the folder cannot be changed there (409).
| Route | Body | Does |
|---|---|---|
| `GET /api/v1/setup` | | `{folder (proposed), open:bool (the app is already open), installing:id|null, error:string|null, programs:[{id,name,use,needed,page,ok, install:bool (the app can do it), command:string|null (what the person types: it needs their password)}]}` |
| `POST /api/v1/setup/install` | `{id}` | installs one program: winget in a window of its own, Homebrew on macOS, or a download checked by its sha256 (dovi_tool; FFmpeg on Linux) |
| `POST /api/v1/setup` | `{folder}` | makes `entrada/`, `jobs/` and `sortida/` there, remembers it and opens the app |

## Patches
`server/patch.py`, for an encode that is finished and well aligned, with its source still in `entrada/`. The result is always a new title,
`jobs/<name>[ <ep>] (retoc N)`, with its own file in `sortida/`: the first one is only read. `job.json` is a copy of the
old one plus `patch:{base,job,title,ranges:[{from,to,crf}]}`. The only actions of such a title are patch, verify and crops.
- A piece grows to the key frames around it, plus the frames shown before the first one that need it (open GOP); pieces that touch become one. If the key frame
  that follows has the picture number of one of its last frames, FFmpeg would lose it: those frames are made as a piece of their own. Every joint is decoded before the file is accepted.
- It stops if the encoder writes other VPS/SPS/PPS than the old video, if a copied packet is not the old one (its first one only changes its NAL
  type, CRA to BLA), if a frame moves more than 2 ms, or if the frame rate changes. Dolby Vision metadata is taken from the old file.
- Then the joints are verified and the crops made, with one of the worst frame of each range. The VMAF is that of the old file with the new frames
  measured again, and some copied ones on each side that must score the same. No VMAF of every frame in the old one, none here.
- It is not sent to the NAS by itself.

## Player
`server/play.py` and `web/js/player.js`, over Media Source. The picture packets are copied, never encoded, so the browser decodes the encode itself; each frame keeps
its time in the film. The sound goes as 16-bit FLAC, because browsers do not read DTS or TrueHD. The page reads some 20 s ahead and then stops reading, so
FFmpeg waits; a jump out of that, or another sound track, is a new request, and FFmpeg ends when the page leaves.
- If the browser cannot decode that codec, or fails while trying, `convert=1` makes H.264 on the graphics card (libx264 without one), at most 1920 wide and
  with HDR brought to a normal screen. The page then says that it is not the picture of the encode.
- It also says when HDR is shown on a normal screen, when Dolby Vision is seen as HDR10, and when the picture is not at its real size.
- The time bar is the VMAF of the sky's file (a point per frame) with every scene that has a frame under 90 on top, and the moments of the final crops as triangles; without a measure it is plain.
- Subtitles that are pictures (PGS) are listed but cannot be chosen; ASS loses its style.

## Trims
`server/trim.py`, for the same encodes: keeps some parts and joins them. Also a new title, `jobs/<name>[ <ep>] (tall N)`, with its own file; `job.json` is a
copy of the old one plus `trim:{base,job,title,keep:[[first,last]]}` (shown frames, both included). Its only action is trim; to cut again, start from the whole encode.
- **Picture.** Built like a patch: whole groups are copied, and only the frames between a cut and the nearest key frame are encoded, from the source, at the CRF
  of the encode. The same checks apply.
- **Sound.** FLAC, ALAC (it becomes FLAC) and PCM are cut at the sample and stay lossless. Any other codec is never encoded again: its packets are copied, and each part begins at
  most half a packet early or late, which does not add up. TrueHD can only begin every so often, so a part may begin with up to 0.1 s of silence.
- **Subtitles and chapters** go through the same map of times. A line that crosses a cut is shortened; a chapter that begins in what is taken out
  moves to the cut if any of it is left. Languages, names, flags and attachments are kept.
- Then each new piece is compared with the source (PSNR, and one frame before and after must not be better). No VMAF and no crops: aligned is done.
- It is not sent to the NAS by itself.

## Queue
Heavy runs that wait for the machine (`state/queue.json`). A thread of the server starts the next one when nothing heavy runs, so the
queue moves only while the server is open; what is running does not need it. One server per workspace (`jobs/keeper.lock`): a second one opens the page of the first and leaves. Everything is checked when it is added and again when it starts:
an item that is refused then is shown as failed with its reason, and the next one goes on. The item's id is the run's `requestId`, so a crash
between the launch and the note cannot start it twice. Stopping a run by hand pauses the queue.
A cut run (the PC went off) whose results are not whole ends as `over`, never as done, and its reason says so. Nothing goes on by itself.
```
Queue {paused, why (what it is waiting for)|null, items:[{id,titleId,name,action,options,added,ended,runId,reason,
       length (of its film, s), work (of an encode, s, at the speed of its own samples)      (both only while it waits, or null)
       state:"waiting"|"running"|"done"|"failed"|"stopped"|"over" (ended, exit code unknown)}]}      (in order; the last 10 finished are kept)
```
| POST | Body | Does |
|---|---|---|
| `/titles/{id}/queue` | as `/runs` | adds it at the end: calibrate, encode, verify, series, patch, trim, crops `{missing:true}`. One waiting item per title |
| `/queue/{id}/move` | `{to}` | place among those waiting, from 0 |
| `/queue/{id}/remove` · `/queue/clear` | `{}` | takes out one that is not running · forgets the finished ones |
| `/queue/pause` | `{paused}` | |

## NAS folders
One setting, `share`: the folder that holds `per-fer/<profile>/` (in) and `fets/{movies,tv}/` (out). It is kept in `state/nas.json`, never in
the repository. One copy at a time in a thread of its own; a NAS that is away is waited for, never an error of a title.
- **In.** A file is a film, a folder is a series (its new episodes are taken as they come). Taken once nothing has changed for 3 minutes, nobody
  has it open to write and the disk has room for twice its size plus 20 GB; copied to `entrada/` as `<name>.firmament.part`, resumed after a cut if it is still the same file of
  the same NAS, renamed when what is read back is equal to the original. One that cannot be read is a `problem` of its own and the rest goes on. A file that was already in `entrada/` is never taken for it. The NAS side is only read. The profile
  is that of its folder, as a proposal.
- **Out.** By itself only a film that came from `per-fer`, with the verdict "publish" and the tracks, flags, audio lengths and picture size that
  `job.json` asks for (`server/check.py`). Anything else when the person asks (`send`). Copied as `<name>.<id of this app>.firmament.part`, both sides hashed (the NAS
  one read without cache), the verdict looked at again, and renamed: a series only when every episode is there. Never over an existing file.
  Once for each title: in another `share` it is not said to be there, and goes when asked for. Links on the NAS are not followed.
  An error that may pass is tried again up to 5 times; no room or a name already taken is said at once.
  The final description of a film goes beside it as `<name>.descripcion.txt`; a different one already there stops the copy.
```
Nas {state:"off"|"checking"|"ok"|"away"|"folders" (they are not there), share, paused,
     rows:[{name,profile,series,count,size,state:"settling"|"next"|"room"|"problem",reason}]       (in per-fer, not taken yet)
     copy:{what:"in"|"out",name,phase:"copy"|"check",done,total,rate}|null, held: the copy it left half way|null, seen: when it last answered|null,
     arrived:[{name,profile,count,size,sourceId,at}]}                                              (in entrada, without a title)
```
| POST | Body | Does |
|---|---|---|
| `/nas` | `{share?, paused?}` | saves the settings; it also tries again what had a problem |
| `/titles/{id}/send` | `{accept?}` | sends a title that can be published; `accept:true` also one to review, and skips the track check: the person has seen the warning |

## Audio workshop
Adds a track of one file (**dub**: e.g. Catalan from another release) to another file (**ref**: e.g. a Japanese-only remux), in sync.
The measuring and the lossless building are `tools/audio_sync.py`; this adds sight, hearing and hand edits. Everything lives in
`jobs/<name>/audio_sync/` (the folder may already belong to a title): `audio.json` (what was asked), `audio_sync_<tid>.json` (the tool's
plan, the one truth), `ref.s16` / `dub.s16` (whole track, mono 24 kHz s16le, **decoded from the start, never `-ss`**), their peaks.
numpy is allowed here only (`audio_sync.py` already needs it); without it these routes answer 409 and the rest of the app works.

**Clocks.** Sample `i` of a side is at `origin + i / 24000` s of its own file. A dub moment `t` belongs at `k * t + off` on the ref clock, with
`off` = that of its piece. Pieces are given by `offs` (n) and `cuts` (n - 1, dub clock, where each piece ends); the server derives
`a0`/`a1`: a piece starts `max(0, off[i-1] - off[i]) / k` after the cut (dub audio removed), otherwise silence fills the gap.

| Route | Returns |
|---|---|
| `GET /audio` | `[{id,name,mtime,step}]`, without those made for a tracks work |
| `GET /audio/sources` | `[{id,name,place:"entrada"|"sortida",size,mtime,copying}]`: video and lone audio files (mkv mp4 m4v webm ts m2ts mka m4a flac ac3 eac3 dts wav) |
| `GET /audio/sources/{id}/probe` | as `/sources/{id}/probe` |
| `GET /audio/{id}` | `{id,name,rev,step,stage,pct,runId,error,ref:Side,dub:Side,plan:Plan|null,verify,output,logId,mount}` (`mount` = id of the tracks work it measures for, or null: then nothing is added from here) |
| `GET /audio/{id}/wave/{side}/{level}/{tile}?v=` | binary, immutable: 4096 buckets of `i16 min, i16 max`, bucket = 4^level samples, level 0..8, the last tile is short |
| `GET /audio/{id}/pcm/{side}?from=&n=` | raw s16le, at most 60 s |
| `GET /audio/{id}/match?t=&win=&off=&span=` | best `off` near the given one for the dub window at `t`: `{off,corr,clear,curve:[corr],step}` (curve over ±span, at most 400 points; `clear` = no second peak above 90 %) |
```
step   "measure" (running or never done) | "align" (plan ready) | "add" (running) | "done"
Side   {file,place,tid,codec,channels,language,name,lossless,origin,duration,samples,v}      (v = version for the wave address; samples null until decoded)
Plan   {k,speed,offs,cuts,edited,measured:{offs,cuts,k}|null,inverted,windows:[{t,off,corr,good}],notes:[{t,uncertainty,sure}],
        method:"sync"|"frames"|"pcm"|"flac"|"reencode",formatChange:bool}          (off in seconds everywhere, t on the dub clock; inverted = the dub has the opposite polarity, only compared so)
verify {ok,rev,tol,windows:[{t,off,corr,good}],blind:[from,to]|null} | null      (off here = what is left over in the finished track, 0 = in sync;
        blind = longest stretch of the finished file with nothing to compare, only when it is long)
```
| POST | Body | Does |
|---|---|---|
| `/audio` | `{name,ref:{sourceId,tid},dub:{sourceId,tid}}` | creates the work, starts nothing → `{id}` |
| `/audio/{id}/plan` | `{rev,offs,cuts,k?}` or `{rev,reset:true}` | saves a hand edit in the tool's plan (measured values kept aside), 409 on another `rev` or while running |
| `/audio/{id}/runs` | `{requestId,action:"measure"}` | decode both sides, peaks, `audio_sync.py measure`. No correlation is not a failure: the plan is one piece at offset 0, `measured:null`, to align by hand. It can go beside another title's encode |
| `/audio/{id}/runs` | `{requestId,action:"add",rev,track:{name,language,default},output,reencode?,accept?}` | `apply` → `verify` → mkvmerge into the job folder → checked → moved to `sortida/<output>.mkv`, never over an existing file |
`method:"reencode"` needs `reencode:true` (lossy to lossy is the user's call). A failed `verify` stops before the mux (`verify` always runs with the app’s own
`tools/audio_sync.py`). When mkvmerge moves the ref (TS and MP4 begin at 0) the new track is moved with it and the finished file is verified again. `accept:true` is only
valid when this same `rev` already failed it (the user has listened). Order in the result: video, audio cat, spa, others, then subtitles;
when the new track is the default the other audio tracks lose that flag. The ref file is only read.

## Tracks
One new file out of several: the picture, chapters and tracks of a **base** MKV, and audio and subtitles of other files. The recipe is
`jobs/<name>/tracks/tracks.json`. The base and the others are only read. A run shows as `tool:"tracks"` and can go beside another title's encode.

**Sync.** Each other file has one, for all its tracks: an audio work that measured it (`jobs/<name>/audio_sync/`, with `mount` = this work), or
milliseconds typed by hand (positive = later). `rev` changes with the recipe and with every plan it leans on.

| Route | Returns |
|---|---|
| `GET /tracks` | `[{id,name,base (file name),files (names of the others),made,doubt (bool),running,mtime}]` |
| `GET /tracks/sources` | as `/audio/sources`, plus srt ass sup mks |
| `GET /tracks/sources/{id}/probe` | as `/sources/{id}/probe` |
| `GET /tracks/{id}` | `{id,name,rev,output,logId,runId,stage,pct,error,made (name of the finished file, for this rev)|null,checked:[{ok,..}]|null,doubt:[{file,name}]|null,reference (tid of the base audio to compare with),base:File,files:[File],tracks:[Track]}` |
| `GET /tracks/{id}/fit?file=&tid=&ref=` | what to propose for a loose subtitle (`tid` of `file`) beside one of the base that is in time (`ref`, in any language): `{ms:null}` when no shift stands out, or `{ms, same, count, parts:[beginning, middle, end]}`, each part `[{t, mine, beside, gap}]`: a line of it at its new moment, the nearest one of the base (null if none within 5 s) and the seconds between them. `mine` and `beside` = `{text}` or `{w,h,image}`. `server/fit.py`: a histogram of the differences between the beginnings of the lines, up to 10 minutes. It changes nothing and proves nothing (with another cut near an end it still finds the shift of the rest): the person says yes by sending `ms` to `/files` |
```
File   {id,place,file,size,duration,fps, sync:Sync|null, fonts:Fonts|null}      (neither in base; fonts: only of a loose .ass with a track kept, and not during a run)
Fonts  {read (false: a file could not be read, and nothing is known), missing:[{font,lines (that use it),found:{place:"file"|"entrada"|"sortida"|"pc",file (id, when place is "file")|null,files:[name]}|null}], added:[{font,files:[name]}]}
Sync   {audio (id of the audio work)|null, ms|null, ready, offs, cuts, k, measured, edited, points}      (from offs on, only when ready)
Track  {file,tid,type,codec,channels,kbps,events,was (its old name), keep,name,language,default,forced,hi,commentary,original,reencode,
        method:"sync"|"frames"|"pcm"|"flac"|"reencode"|null}      (method: only of another file that is in sync)
```
| POST | Body | Does |
|---|---|---|
| `/tracks` | `{sourceId}` | creates the work with every track kept → `{id}` |
| `/tracks/{id}/files` | `{rev,add:sourceId}`, `{rev,remove:id}` or `{rev,file:id,ms}` | brings in a file (its tracks not kept yet), takes it out, or says its shift by hand → detail |
| `/tracks/{id}/compare` | `{rev,file,tid,ref}` | makes the audio work for that file → detail + `compare` (its id); `measure` it with `/audio/{id}/runs` |
| `/tracks/{id}/save` | `{rev,output,tracks:[every Track, in order: file,tid,keep,reencode,name,language,marks]}` | → detail |
| `/tracks/{id}/fonts` | `{rev,add:[font]}` or `{rev,remove:font}` | adds the fonts found with these names, copied beside the recipe (`tracks/fonts/`), or takes one out → detail |
| `/tracks/{id}/runs` | `{requestId,action:"create",rev,accept?}` | makes `sortida/<output>`, never over an existing file |

Audio of another file goes through `audio_sync.py apply` and `verify`; subtitles are copied with their times moved (lines inside a removed part go).
**Fonts.** `server/fonts.py` reads which fonts the lines of a loose ASS show (not those only in a style, a comment or a drawing) and which ones the
files that go into the new one carry, by the names that a player looks for. What is missing is looked for in the work's other files, then loose in
`entrada/` and `sortida/`, then among those installed. It only warns: a missing font never stops a run.

A track that cannot be verified stops the run before the mux (`doubt`); `accept:true` is only valid for that same `rev`. `reencode` as in the
workshop. After the mux the tracks are read back, and the picture and every copied track must have the same MD5 as before.
