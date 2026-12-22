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
- Whole-film VMAF is skipped for 4K HDR: chain encode -> verify -> crops, through `server/chain.py`.
- Never use `series.py --dry-run` as a preview: it writes job.json.
- The app does not remove `STOP`; it says so and the user removes it.

## Files
`firmament.cmd`, `server/*.py`, `tests/` run the app. `web/` is the page (`index.html`, `css/`, `js/`), served as static files.
`state/` (git-ignored) holds the cache and approvals.

## GET /api/v1/snapshot   (ETag / If-None-Match)
```
{rev, now, health:{inJob, root, version}, disk:{free,total}, 
 titles:[Title], active:[Active], alerts:[{titleId,level:"bad"|"warn",text,logId?}], sky:{ready,total}, queue:Queue, nas:Nas}
Title  {id, name, kind:"film"|"series"|"calibration"|"other", gone, mtime, profile, crf, target,
        step:"source"|"decisions"|"calibrate"|"crf"|"encode"|"verify"|"crops"|"done"|null,
        size, srcSize, vmaf:{hmean,p1,min,per30:[..]}|null, ssimu2:{mean,p5}|null,
        align:"ok"|"bad"|null, dv:"ok"|"bad"|null, hdr4k:bool|null, cropsDone:bool, cropsSeen:bool, cropsBad:bool (the person saw loss),
        verdict:{state:"publish"|"review"|"reject"|"pending", reasons:[text]}, sky:skyId|null,
        cut:{chunk,chunks}|null      (a film whose encode was interrupted: launching it again goes on from this chunk),
        nas:{state:"waiting"|"copying"|"done"|"failed", reason, at, accept, warned}|null      (its copy to the NAS; "waiting" with `at` null: it will leave by itself; warned: the track check stopped it, `accept` sends it all the same)
        trim:{titleId, ep, name, parts, frames}|null         (the encode it was cut from)
        patch:{titleId, ep, name, scenes, crf}|null           (the encode it comes from, when only some scenes of it were encoded again)
        expected, stopPending, episodes:[Episode]}          (last three: series only)
Episode{ep, state:"pending"|"running"|"done"|"low"|"bad"|"failed", size, vmaf, align, cropsDone, cropsSeen, cropsBad, sky}
Active {titleId, ep, tool, stage, external:bool, runId|null, since, lastNews, chunk, chunks, frame, frames, fps, rate (source fps), total (frames of the film), pct, eta,
        joining, waiting, done, expected, etaAll, stale:bool (no news for 90 s in an encode, 30 min in the rest), lastLine}
```
`kind:"other"` = folders that are not encodes (subtitles, theme clips...): listed, never an error.

## Reading
| Route | Returns |
|---|---|
| `GET /api/v1/titles/{id}` | `{title, config, fps (of a film, from its job; null if not known), proposed (profile of the NAS folder it came from, or null), rev, scenes, calibrations:[{dir,results,scenes}], crops:[{dir,ranking,rankingHash,bad,items:[{m,level,url,minute,frame|null}]}], darkGrids:[{url,minute,q,mode}], logs:[{id,name,size,mtime}], runs:[Run]}` |
| `GET /api/v1/sky` | `{entries:[{id,titleId,title,ep,frames,fps,hmean,p1,min,below:{90,85,80},url}]}`; only measured and correctly aligned encodes |
| `GET /api/v1/sky/{digest}.bin` | immutable, 4 bytes per frame, see below |
| `GET /api/v1/sky/{id}/worst?n=40` | `[{frame,t,from,to,len,low,vmaf,cropUrl|null,cropMinute|null}]` (`from`-`to` = first and last frame of the scene, `low` = how many of them are under the target): consecutive frames under the target grouped (gap <= 1 s), worst first; first and last second excluded and said so |
| `GET /api/v1/logs/{id}?offset=N` | `{text,next,size,reset}`; without offset, the last 64 KB |
| `GET /api/v1/files/{id}` | registered PNG only |
| `GET /api/v1/sources` | `[{id,name,size,mtime,copying,titleId|null,profile (as proposed)}]` from `entrada/` (episodes folders included) |
| `GET /api/v1/sources/{id}/probe` | `{tracks:[{tid,type,codec,language,name,default,forced,hi,commentary,original,channels,kbps,events}],width,height,fps,duration,hdr,dovi,chapters}` (mkvmerge -J + ffprobe) |
| `GET /api/v1/sources/{id}/series` | the folder this file is in, season by season: `{folder, coming (episodes still on their way from the NAS), left:[name] (files with no episode number), seasons:[{season|null, unread:[ep], episodes:[{ep,id,name,size,copying}], groups:[Group]}]}` |
| `GET /api/v1/titles/{id}/film?ep=` | `{frames, fps, chapters:[{frame, name}]}` of a finished encode, for the cutting page |
| `GET /api/v1/titles/{id}/frame?ep=&n=` | JPEG of its n-th frame, 960 px wide (HDR brought to a normal screen, only to find the place) |
| `GET /api/v1/titles/{id}/episodes` | `{groups:[Group], unread:[ep], sample:ep}` of a series that is a title already |

`Group` = the episodes that have the same tracks in the same places, the largest group first (and with the old language field equal, that `series.py` compares): `{eps:[ep], layout:[what is compared, one per track], durations:[seconds, one per episode], tracks:[Track], width, height, least:[w,h], fps, duration, hdr, dovi}`.
`Track` = as in `probe`, plus `key` (equal in two groups where it is the same track), `names` (every name it has) and `lines` ([fewest, most] subtitle lines).

## Star buffer
Little-endian, one record per frame in order, no header: `u16 vmaf` = round(vmaf * 600) · `u8 motion` · `u8 detail`.
`vmaf` 65535 = not measured.

**Channels** (measured on 2.14 M real frames): `motion = min(255, round(35 * log2(1 + integer_motion2)))` (r 0.72 with vmaf; the raw value is
too skewed), `detail = round(255 * clamp((integer_vif_scale0 - 0.4) / 0.6))` (r 0.03: the only independent one). Fast parse: cut the buffer at
`"pooled_metrics"`, then one regex per metric. A frames file is shown only when `vmaf_full.json` agrees on the frame count and the alignment is OK.
`align.json` and `samples/cal.json` have the same shape but are test windows: never quality. The file's `fps` is the speed of the VMAF
run, not the video's.

## Acting (POST, `X-Lab: 1`, JSON, same Origin, exact Host)
| Route | Body | Does |
|---|---|---|
| `/api/v1/titles` | `{sourceId,name,output}` | creates `jobs/<name>/` with job.json; refuses an existing output or folder |
| `/api/v1/series` | `{sourceId,season|null,name,output,rename:[[old,new]],sample}` | creates `jobs/<name>/` with the series.json that `tools/series.py` reads. `output` = folder in `sortida/`, `rename` = plain replacements on the file names, `sample` = the file that is analysed and calibrated for all. Refuses what series.py could not make: two files for one episode, two episodes with one output |
| `/api/v1/titles/{id}/decisions` | `{rev (from the title's detail: digest of job.json),profile,crop?,tracks:[{tid,keep,name,language,default,forced,hi,commentary,original}],order:[tid]}` | writes job.json (atomic); typed mkvmerge args are built by the server. A new profile or crop sets the old samples and crops aside in `abans_<time>/`. 409 while this title runs, or when job.json has tracks added by hand. For a series: `groups:[{eps,tracks,order}]` instead of `tracks` and `order`, one per group and in the same order; the first one goes to `job` and the others to `overrides`. `layout` keeps the tracks each group had: `series` is refused if an episode has others now. 409 once an episode has begun |
| `/api/v1/titles/{id}/approve` | `{crf,rankingHash}` | records that a person looked at the crops: a samples ranking approves the CRF (and writes it to job.json), `crops.txt` confirms the final ones; `{ep,rankingHash}` those of one episode of a series. With `reject:true` it records that the person saw loss: no approval, and final crops turn the verdict to "reject" until a later yes |
| `/api/v1/titles/{id}/runs` | `{requestId,action,options}` | `action`: analyze, calibrate `{crfs?}` , crops `{crf?}` or, for a series, `{ep}` or `{missing:true}` (every episode without), or `{frames:[n],ep?}` for chosen frames of a finished encode (at most 24, kept in `crops_moments`), encode, verify, series. On a series that is being prepared, analyze (survey.py: the sample in full, then picture and interlacing of every episode), calibrate and crops `{crf}` work on its sample. No free-form arguments, ever |
| `/api/v1/titles/{id}/trim` | `{requestId,ep?,keep:[{from,to}]}` | keeps only these parts of a finished encode (frames, both included; at most 40, half a second or longer, not touching). Answers like `patch` |
| `/api/v1/titles/{id}/patch` | `{requestId,ep?,crf,ranges:[{from,to}]}` | encodes some scenes again (first and last frame, both included; at most 40) and copies the rest: see below. Makes the new title, puts it in the queue and answers its `{id}`; the same `requestId` twice is one |
| `/api/v1/runs/{id}/stop` | `{}` | only runs we started and still identify exactly; kills the tree |
| `/api/v1/titles/{id}/stop-after-episode` | `{}` | creates `STOP` |
`encode` = the approved chain (auto's second run, or chain.py for 4K HDR). It answers 409 without a matching approval.

## First start
Only in the installed app (`FIRMAMENT_DATA` is set) when there is no working folder yet or a needed program is missing. `/` is then `setup.html`,
and every other API route answers 404 until it is done.
| Route | Body | Does |
|---|---|---|
| `GET /api/v1/setup` | | `{folder (proposed), installing:id|null, error:string|null, programs:[{id,name,use,needed,page,ok, install:bool (the app can do it), command:string|null (what the person types: it needs their password)}]}` |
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
queue moves only while the server is open; what is running does not need it. One server per workspace: a second one opens the page of the first and leaves. Everything is checked when it is added and again when it starts:
an item that is refused then is shown as failed with its reason, and the next one goes on. The item's id is the run's `requestId`, so a crash
between the launch and the note cannot start it twice. Stopping a run by hand pauses the queue.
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
  the same NAS, renamed when the size matches. A file that was already in `entrada/` is never taken for it. The NAS side is only read. The profile
  is that of its folder, as a proposal.
- **Out.** By itself only a film that came from `per-fer`, with the verdict "publish" and the tracks, flags, audio lengths and picture size that
  `job.json` asks for (`server/check.py`). Anything else when the person asks (`send`). Copied as `<name>.firmament.part`, both sides hashed (the NAS
  one read without cache), the verdict looked at again, and renamed: a series only when every episode is there. Never over an existing file.
  Once for each title: in another `share` it is not said to be there, and goes when asked for. Links on the NAS are not followed.
  An error that may pass is tried again up to 5 times; no room or a name already taken is said at once.
  `descripcion_es.txt` of a film goes beside it as `<name>.descripcion.txt`; a different one already there stops the copy.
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
| `GET /audio` | `[{id,name,mtime,step}]` |
| `GET /audio/sources` | `[{id,name,place:"entrada"|"sortida",size,mtime,copying}]`: video and lone audio files (mkv mp4 m4v webm ts m2ts mka m4a flac ac3 eac3 dts wav) |
| `GET /audio/sources/{id}/probe` | as `/sources/{id}/probe` |
| `GET /audio/{id}` | `{id,name,rev,step,stage,pct,runId,error,ref:Side,dub:Side,plan:Plan|null,verify,output,logId}` |
| `GET /audio/{id}/wave/{side}/{level}/{tile}?v=` | binary, immutable: 4096 buckets of `i16 min, i16 max`, bucket = 4^level samples, level 0..8, the last tile is short |
| `GET /audio/{id}/pcm/{side}?from=&n=` | raw s16le, at most 60 s |
| `GET /audio/{id}/match?t=&win=&off=&span=` | best `off` near the given one for the dub window at `t`: `{off,corr,clear,curve:[corr],step}` (curve over ±span, at most 400 points; `clear` = no second peak above 90 %) |
```
step   "measure" (running or never done) | "align" (plan ready) | "add" (running) | "done"
Side   {file,place,tid,codec,channels,language,name,lossless,origin,duration,samples,v}      (v = version for the wave address; samples null until decoded)
Plan   {k,speed,offs,cuts,edited,measured:{offs,cuts,k}|null,windows:[{t,off,corr,good}],notes:[{t,uncertainty,sure}],
        method:"sync"|"frames"|"pcm"|"flac"|"reencode",formatChange:bool}          (off in seconds everywhere, t on the dub clock)
verify {ok,rev,tol,windows:[{t,off,corr,good}]} | null      (off here = what is left over in the finished track, 0 = in sync)
```
| POST | Body | Does |
|---|---|---|
| `/audio` | `{name,ref:{sourceId,tid},dub:{sourceId,tid}}` | creates the work, starts nothing → `{id}` |
| `/audio/{id}/plan` | `{rev,offs,cuts,k?}` or `{rev,reset:true}` | saves a hand edit in the tool's plan (measured values kept aside), 409 on another `rev` or while running |
| `/audio/{id}/runs` | `{requestId,action:"measure"}` | decode both sides, peaks, `audio_sync.py measure`. No correlation is not a failure: the plan is one piece at offset 0, `measured:null`, to align by hand |
| `/audio/{id}/runs` | `{requestId,action:"add",rev,track:{name,language,default},output,reencode?,accept?}` | `apply` → `verify` → mkvmerge into the job folder → checked → moved to `sortida/<output>.mkv`, never over an existing file |
`method:"reencode"` needs `reencode:true` (lossy to lossy is the user's call). A failed `verify` stops before the mux; `accept:true` is only
valid when this same `rev` already failed it (the user has listened). Order in the result: video, audio cat, spa, others, then subtitles;
when the new track is the default the other audio tracks lose that flag. The ref file is only read.
