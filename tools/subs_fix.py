"""Extract SRT tracks and fix the typical OCR confusion lowercase l <-> uppercase I (source is only read).
usage: python subs_fix.py SOURCE OUTDIR TID [TID ...]      (TID = mkvmerge track id of an SRT track)
Writes OUTDIR/sub_<TID>.srt (fixed, UTF-8) + sub_<TID>.orig.srt + subs_fix.json/.log with every change.
Only text lines change: indices/timings are checked identical, so timing and event count can't break.
Rules (conservative, everything else is left as is):
  * any language: an all-caps word with an l inside ("TlERRA", "SlSTEMA", "UNlVERSlDAD") -> I
  * English only: the OCR words "l", "l'm"/"l've"/"l'll"/"l'd", "lt", "lt's", "ln", "lf", "ls" -> I..."""
import json, os, re, sys
from common import *

src, outdir, tids = sys.argv[1], os.path.abspath(sys.argv[2]), [int(x) for x in sys.argv[3:]]
os.makedirs(outdir, exist_ok=True)
LOG = os.path.join(outdir, "subs_fix.log")
WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
EN_OCR = {"l": "I", "l'm": "I'm", "l've": "I've", "l'll": "I'll", "l'd": "I'd", "lt": "It", "lt's": "It's",
          "ln": "In", "lf": "If", "ls": "Is"}
TIMING = re.compile(r"^\d+$|^\d\d:\d\d:\d\d,\d{3} --> \d\d:\d\d:\d\d,\d{3}")


def fix_word(w, lang):
    if lang == "eng" and w in EN_OCR:
        return EN_OCR[w]
    others = [c for c in w if c != "l"]
    if "l" in w and len(others) >= 2 and all(c.isupper() for c in others):   # caps word: "El" (1 other) untouched
        return w.replace("l", "I")
    return w


tracks = {t["id"]: t for t in mkv_json(src)["tracks"]}
for tid in tids:
    if tracks[tid]["codec"] != "SubRip/SRT":
        sys.exit(f"track {tid} is {tracks[tid]['codec']}, not SRT")
orig_of = lambda tid: os.path.join(outdir, f"sub_{tid}.orig.srt")
run([MKVEXTRACT, src, "tracks", *[f"{tid}:{orig_of(tid)}" for tid in tids]])   # one pass over the source
res = {}
for tid in tids:
    t = tracks[tid]
    lang = t["properties"].get("language", "und")
    orig, out = orig_of(tid), os.path.join(outdir, f"sub_{tid}.srt")
    lines = open(orig, encoding="utf-8-sig").read().splitlines()
    new, changes = [], []
    for n, line in enumerate(lines):
        f = line if TIMING.match(line) else WORD.sub(lambda m: fix_word(m.group(0), lang), line)
        if f != line:
            changes.append(dict(line=n + 1, old=line, new=f))
        new.append(f)
    ok = (len(new) == len(lines) and [x for x in new if TIMING.match(x)] == [x for x in lines if TIMING.match(x)])
    open(out, "w", encoding="utf-8", newline="\n").write("\n".join(new) + "\n")
    events = sum(1 for x in lines if "-->" in x)
    res[tid] = dict(ok=ok, lang=lang, name=t["properties"].get("track_name"), events=events, changes=changes)
    log(f"Track {tid} ({lang}, {t['properties'].get('track_name')}): {events} events, {len(changes)} lines fixed"
        f"{'' if ok else '  BAD: timings/indices changed'}", LOG)
    for c in changes:
        log(f"    {c['old']!r} -> {c['new']!r}", LOG)

json.dump(res, open(os.path.join(outdir, "subs_fix.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
bad = [t for t, r in res.items() if not r["ok"]]
log("ALL SUBS OK" if not bad else f"PROBLEMS on tracks {bad}", LOG)
sys.exit(1 if bad else 0)
