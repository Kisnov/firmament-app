"""Subtitles that are pictures (PGS): a few of them, drawn, without reading the whole file when it has an index."""
from collections import namedtuple
from pathlib import Path
import struct
import tempfile
import zlib

from .mkv import Matroska, Unknown
from .scenes import FFMPEG
from .system import gentle

LARGEST = 1 << 24  # pixels
Shown = namedtuple("Shown", "t read")  # read() gives its segments


def segments(data):
    """(type, content) of the segments of one picture, as Matroska keeps them."""
    at = 0
    while at + 3 <= len(data):
        kind, size = data[at], struct.unpack_from(">H", data, at + 1)[0]
        yield kind, data[at + 3:at + 3 + size]
        at += 3 + size


def shows(data):
    """Whether it puts something on the screen: most of the others only clear it, and some only change the colours of what was there."""
    first = next(segments(data), (0, b""))
    return first[0] == 0x16 and len(first[1]) > 10 and first[1][10] > 0 and not first[1][8] & 128


def loose(sup):
    """Every picture of a .sup file. Its segments also say the time."""
    out, at, parts, t = [], 0, b"", 0
    while at + 13 <= len(sup) and sup[at:at + 2] == b"PG":
        size = struct.unpack_from(">H", sup, at + 11)[0]
        if sup[at + 10] == 0x16:
            t = struct.unpack_from(">I", sup, at + 2)[0] / 90000
        parts += sup[at + 10:at + 13 + size]
        if sup[at + 10] == 0x80:
            if shows(parts):
                out.append(Shown(t, lambda parts=parts: parts))
            parts = b""
        at += 13 + size
    return out


def unrolled(data, width, height):
    """The pixels of an object, as numbers of its palette."""
    out, line, at = bytearray(), bytearray(), 0
    while at < len(data) and len(out) < width * height:
        colour, n, at = data[at], 1, at + 1
        if not colour:
            flags, at = data[at], at + 1
            n = flags & 63
            if flags & 64:
                n, at = n << 8 | data[at], at + 1
            if flags & 128:
                colour, at = data[at], at + 1
            if not flags:  # end of the line
                out += line[:width].ljust(width, b"\xff")
                line = bytearray()
                continue
        if len(line) < width:
            line += bytes((colour,)) * n
    if len(out) != width * height:
        raise Unknown
    return out


def piece(x, y, width, height, data, part):
    """(x, y, width, height, pixels) of an object where it goes, or of the part of it that is wanted."""
    if width * height > LARGEST:
        raise Unknown
    pixels = unrolled(data, width, height)
    if part:
        left, top, w, h = part
        if not w or not h or left + w > width or top + h > height:
            raise Unknown
        pixels = b"".join(pixels[(top + row) * width + left:(top + row) * width + left + w] for row in range(h))
        width, height = w, h
    return x, y, width, height, pixels


def png(width, height, pixels, palette):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = b"".join(b"\0" + pixels[y * width:(y + 1) * width] for y in range(height))
    colours, clear = bytearray(768), bytearray(256)
    for i, (y, cr, cb, alpha) in palette.items():
        y, cr, cb = 1.1644 * (y - 16), cr - 128, cb - 128
        colours[i * 3:i * 3 + 3] = bytes(min(255, max(0, round(v))) for v in (y + 1.7927 * cr, y - .5329 * cr - .2132 * cb, y + 2.1124 * cb))
        clear[i] = alpha
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)) + chunk(b"PLTE", bytes(colours))
            + chunk(b"tRNS", bytes(clear)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def drawn(data):
    """(width, height, PNG) of the part of the screen that has something, or None: it only clears, or needs what came before."""
    placed, palettes, objects, use = [], {}, {}, None
    try:
        for kind, body in segments(data):
            if kind == 0x16:
                use, at = body[9], 11
                for _ in range(body[10]):
                    no, _, flags, x, y = struct.unpack_from(">HBBHH", body, at)
                    part = struct.unpack_from(">HHHH", body, at + 8) if flags & 128 else None  # only this part of it
                    at += 16 if part else 8
                    placed.append((no, x, y, part))
            elif kind == 0x14:
                palettes.setdefault(body[0], {}).update({body[i]: tuple(body[i + 1:i + 5]) for i in range(2, len(body) - 4, 5)})
            elif kind == 0x15:
                no, first = struct.unpack_from(">H", body)[0], body[3] & 128
                if first:
                    objects[no] = (*struct.unpack_from(">HH", body, 7), bytearray(body[11:]))
                else:
                    objects[no][2].extend(body[4:])
        if not placed or not palettes.get(use):
            return None
        pieces = [piece(x, y, *objects[no], part) for no, x, y, part in placed]
    except (IndexError, KeyError, struct.error, Unknown):
        return None
    left, top = min(p[0] for p in pieces), min(p[1] for p in pieces)
    width, height = max(p[0] + p[2] for p in pieces) - left, max(p[1] + p[3] for p in pieces) - top
    if width * height > LARGEST:
        return None
    pixels = bytearray(b"\xff") * (width * height)
    for x, y, w, h, own in pieces:
        for row in range(h):
            at = (y - top + row) * width + x - left
            pixels[at:at + w] = own[row * w:(row + 1) * w]
    return width, height, png(width, height, pixels, palettes[use])


def some(shown, n):
    """[(second, width, height, PNG)]: up to n of them, from the first to the last. One that cannot be drawn alone gives its place to the nearest that can."""
    out, bad, count = {}, set(), min(n, len(shown))
    for k in range(count):
        want = round(k * (len(shown) - 1) / max(1, count - 1))
        for i in sorted(range(len(shown)), key=lambda i: abs(i - want)):
            if i in out or i in bad:
                continue
            if picture := drawn(shown[i].read()):
                out[i] = (shown[i].t, *picture)
                break
            bad.add(i)
    return [out[i] for i in sorted(out)]


def taken(path, tid, take):
    """What take() makes of the pictures of a track, from the first to the last. By the index when it has one, else reading the whole file."""
    try:
        with open(path, "rb") as f:
            shown = [Shown(b.t, b.read) for b in Matroska(f).blocks(tid) if shows(b.read())]
            if shown:
                return take(shown)
    except (Unknown, IndexError, KeyError, zlib.error):
        pass
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder, "track.sup")
        gentle([FFMPEG, "-v", "error", "-nostdin", "-copyts", "-i", path, "-map", f"0:{tid}", "-c", "copy", str(out)],
               capture_output=True, timeout=900, check=True)
        return take(loose(out.read_bytes()))


def pictures(path, tid, n):
    """(how many there are, some of them) of a track."""
    return taken(path, tid, lambda shown: (len(shown), some(shown, n)))
