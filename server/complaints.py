"""What FFmpeg said of the source while encoding, from the whole log of each run. It does not notice every damage: its silence proves nothing."""
import re

BLOCK = 1 << 22
# Only what comes with a damaged picture or file. Sound files make FFmpeg say other things too (mmco, co located POCs, reordering).
DAMAGE = re.compile(
    rb"error while decoding MB|Invalid NAL unit size|splitting the input into NAL|Error submitting packet to decoder|invalid as first byte of an EBML"
    rb"|exceeds containing master element|File ended prematurely|Read error|CABAC_MAX_BIN|cu_qp_delta \S+ is outside|cabac decode of .* failed"
    rb"|unavailable for requested intra|Reference \d+ >= \d+|corrupt (?:decoded frame|input packet)|Packet corrupt|concealing \d+|(?:ac-tex|dc-tex|MB) damaged|Error parsing OBU")
MISSING = re.compile(rb"Could not find ref with POC|Error constructing the frame RPS")  # also said of a sound file, just after a seek
LINE = re.compile(rb"(?:^|[\r\n])(\[[^\r\n]*)")
FRAME = re.compile(rb"frame= *(\d+)")
SOURCE = re.compile(rb"\[[\d:]+\] Source .*: (\d+(?:\.\d+)?) fps, (?:first frame (\d+(?:\.\d+)?)s)?.*?(\d+) chunks x (\d+) frames")
CHUNK = re.compile(rb"\[[\d:]+\] Chunk (\d+)/\d+: frames (\d+)-")
EPISODE = re.compile(rb"\[[\d:]+\] (.+): encode\s*$")
OVER = re.compile(rb"\[[\d:]+\] (?:Joined video|ERROR)")


class Log:
    """One log, read once: each look goes on from where the last one ended."""
    def __init__(self):
        self.at, self.rest, self.ep = 0, b"", None
        self.fps = self.chunk = None
        self.frame = 0
        self.found = {}  # episode or None -> (shape, {chunk: [seconds]})

    def update(self, path):
        size = path.stat().st_size
        if size < self.at:
            self.__init__()
        if size == self.at:
            return self.found
        with path.open("rb") as f:
            f.seek(self.at)
            while data := f.read(BLOCK):
                self.at += len(data)
                data = self.rest + data
                end = max(data.rfind(b"\r"), data.rfind(b"\n"))
                self.rest = data[end:] if end >= 0 else data  # a line cut in half waits, with the break before it
                if end >= 0:
                    self.block(data[:end])
        return self.found

    def block(self, data):
        done = 0
        for match in LINE.finditer(data):
            self.count(data, done, match.start())
            done = match.end()
            self.line(match[1])
        self.count(data, done, len(data))

    def count(self, data, start, end):
        at = data.rfind(b"frame=", start, end)
        if at >= 0 and (said := FRAME.match(data, at)):
            self.frame = int(said[1])

    def line(self, text):
        if said := EPISODE.match(text):
            self.ep, self.fps, self.chunk = said[1].decode("utf-8", "replace"), None, None
        elif said := SOURCE.match(text):
            self.fps, self.start, self.chunk = float(said[1]), float(said[2] or 0), None
            self.chunks = self.found.setdefault(self.ep, (said.groups(), {}))[1]
            if self.found[self.ep][0] != said.groups():
                self.chunks = {}
                self.found[self.ep] = said.groups(), self.chunks
        elif said := CHUNK.match(text):
            if self.fps:
                self.chunk, self.first, self.frame = int(said[1]), int(said[2]), 0
                self.chunks[self.chunk] = []  # encoded again: what was said of it before does not count
        elif OVER.match(text):
            self.chunk = None
        elif self.chunk and (DAMAGE.search(text) or MISSING.search(text) and (self.frame or self.chunk == 1)):
            self.chunks[self.chunk].append(self.start + (self.first + self.frame) / self.fps)


def spots(logs, near=60):
    """[(episode or None, second, which of the logs says it)] of the encode that these runs made between them, oldest first. One for what is close together."""
    whole = {}
    for n, found in enumerate(logs):
        for ep, (shape, chunks) in found.items():
            if whole.get(ep, (None,))[0] != shape:
                whole[ep] = shape, {}
            whole[ep][1].update({k: [(t, n) for t in times] for k, times in chunks.items()})
    out = []
    for ep, (_, chunks) in whole.items():
        last = None
        for at, n in sorted(said for times in chunks.values() for said in times):
            if last is None or at - last > near:
                out.append((ep, at, n))
            last = at
    return out


def text(found):
    """The same in words, for a person."""
    def place(ep, at):
        return ("del principi" if at < 60 else f"del minut {int(at // 60)}") + (f" de {ep}" if ep else "")

    named = [place(ep, at) for ep, at, _ in found[:3]]
    if more := len(found) - 3 if len(found) > 3 else 0:
        named.append(f"de {more} {'lloc' if more == 1 else 'llocs'} més")
    where = " i ".join(filter(None, (", ".join(named[:-1]), named[-1])))
    return f"FFmpeg s’ha queixat en llegir la font, a prop {where}. Hi pot haver un tros malmès."
