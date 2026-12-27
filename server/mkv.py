"""Where the blocks of a Matroska file are, by its index (Cues): a few of them can be read without reading the whole file."""
from collections import namedtuple
import zlib

LARGE = 1 << 24  # bytes: no block or list of parts is this big
SEGMENT, SEEKHEAD, INFO, TRACKS, CUES, CLUSTER = 0x18538067, 0x114D9B74, 0x1549A966, 0x1654AE6B, 0x1C53BB6B, 0x1F43B675
Track = namedtuple("Track", "number codec packing strip")
Block = namedtuple("Block", "t read")  # read() gives what it holds


class Unknown(ValueError):
    """The file is not as this expects: another way has to be tried."""


def vint(data, at, marked=False):
    """(value, next position) of a number of EBML; an identifier keeps its mark. None is a size that is not known."""
    if at >= len(data) or not data[at]:
        raise Unknown
    n = 9 - data[at].bit_length()
    if at + n > len(data):
        raise Unknown
    value = int.from_bytes(data[at:at + n], "big")
    if not marked:
        value &= (1 << 7 * n) - 1
        if value == (1 << 7 * n) - 1:
            value = None
    return value, at + n


def children(data, start=0, end=None):
    """(id, start, end) of the elements of a piece that is in memory."""
    end = len(data) if end is None else end
    while start < end:
        name, start = vint(data, start, True)
        size, start = vint(data, start)
        if size is None or start + size > end:
            raise Unknown
        yield name, start, start + size
        start += size


def number(data, start, end):
    return int.from_bytes(data[start:end], "big")


class Matroska:
    def __init__(self, f):
        self.f = f
        name, start, size = self.head(0)
        if name != 0x1A45DFA3 or size is None:
            raise Unknown
        name, self.base, _ = self.head(start + size)
        if name != SEGMENT:
            raise Unknown
        self.at = {}
        self.seek(self.base)
        for want in (INFO, TRACKS, CUES):
            if want not in self.at:
                raise Unknown
        scale = next((number(d, a, b) for d in [self.whole(INFO)] for name, a, b in children(d) if name == 0x2AD7B1), 1_000_000)
        self.scale = scale / 1e9
        data = self.whole(TRACKS)
        self.tracks = [self.track(data, a, b) for name, a, b in children(data) if name == 0xAE]

    def bytes(self, at, size):
        self.f.seek(at)
        return self.f.read(size)

    def head(self, at):
        """(id, start of its data, size) of the element at this place."""
        data = self.bytes(at, 12)
        name, n = vint(data, 0, True)
        size, n = vint(data, n)
        return name, at + n, size

    def seek(self, at):
        """The places of the parts of the file: what comes before the pictures, and what the index of parts says of the rest."""
        while True:
            name, start, size = self.head(at)
            if name == CLUSTER or size is None:
                return
            self.at.setdefault(name, at)
            if name == SEEKHEAD and size < LARGE:
                data = self.bytes(start, size)
                for _, a, b in children(data):
                    said = {k: number(data, x, y) for k, x, y in children(data, a, b)}
                    if 0x53AB in said and 0x53AC in said:
                        self.at.setdefault(said[0x53AB], self.base + said[0x53AC])
            at = start + size

    def whole(self, name):
        found, start, size = self.head(self.at[name])
        if found != name or size is None or size > 1 << 28:
            raise Unknown
        return self.bytes(start, size)

    def track(self, data, start, end):
        no, codec, packing, strip = None, "", None, b""
        for name, a, b in children(data, start, end):
            if name == 0xD7:
                no = number(data, a, b)
            elif name == 0x86:
                codec = data[a:b].decode("ascii", "replace")
            elif name == 0x6D80:  # what was done to its blocks
                for _, c, d in children(data, a, b):
                    how = {kind: (e, f) for kind, e, f in children(data, c, d)}
                    if 0x5032 in how and not number(data, *how[0x5032]) & 1:  # not to its blocks
                        continue
                    if packing is not None or 0x5034 not in how or 0x5035 in how:  # more than one, or encrypted
                        raise Unknown
                    said = {k: (x, y) for k, x, y in children(data, *how[0x5034])}
                    packing = number(data, *said[0x4254]) if 0x4254 in said else 0
                    strip = data[slice(*said[0x4255])] if 0x4255 in said else b""
        return Track(no, codec, packing, strip)

    def blocks(self, tid):
        """Every block of a track that is in the index: mkvmerge writes there all those of subtitles."""
        track = self.tracks[tid]
        if track.packing not in (None, 0, 3):
            raise Unknown
        data, places = self.whole(CUES), []
        for _, a, b in children(data):
            t, here = 0, []
            for name, c, d in children(data, a, b):
                if name == 0xB3:
                    t = number(data, c, d)
                elif name == 0xB7:
                    said = {k: number(data, x, y) for k, x, y in children(data, c, d)}
                    if said.get(0xF7) == track.number:
                        if 0xF0 not in said:
                            raise Unknown
                        here.append((said[0xF1], said[0xF0]))
            places += [(t * self.scale, *place) for place in here]
        clusters, out = {}, []
        for t, cluster, inside in places:
            if cluster not in clusters:
                name, clusters[cluster], _ = self.head(self.base + cluster)
                if name != CLUSTER:
                    raise Unknown
            at, size = self.block(clusters[cluster] + inside, track.number)
            out.append(Block(t, lambda at=at, size=size: self.unpacked(track, at, size)))
        return out

    def block(self, at, want):
        """(start, size) of what the block at this place holds."""
        data = self.bytes(at, 48)
        name, a = vint(data, 0, True)
        size, a = vint(data, a)
        if name == 0xA0:  # a group: the block is its first part
            name, a = vint(data, a, True)
            size, a = vint(data, a)
        if name not in (0xA1, 0xA3) or size is None:
            raise Unknown
        no, b = vint(data, a)
        if no != want or data[b + 2] & 6:  # 6: several in one
            raise Unknown
        return at + b + 3, size - (b + 3 - a)

    def unpacked(self, track, at, size):
        if not 0 <= size <= LARGE:
            raise Unknown
        data = self.bytes(at, size)
        if track.packing != 0:
            return track.strip + data
        unpack = zlib.decompressobj()
        data = unpack.decompress(data, LARGE)
        if unpack.unconsumed_tail:
            raise Unknown
        return data
