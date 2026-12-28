"""Read bounded ISO BMFF metadata. Never deserialize or decode video payloads."""

from dataclasses import dataclass
from fractions import Fraction

MAX_MOOV = 32 * 1024**2


@dataclass(frozen=True)
class Movie:
    frames: int
    fps: Fraction
    bytes_read: int


def _header(header, remaining):
    if min(len(header), remaining) < 8:
        raise ValueError("Incomplete MP4 box header")
    length = int.from_bytes(header[:4], "big")
    offset = 8
    if length == 1:
        if len(header) < 16:
            raise ValueError("Incomplete extended MP4 size")
        length = int.from_bytes(header[8:16], "big")
        offset = 16
    elif not length:
        length = remaining
    if not offset <= length <= remaining:
        raise ValueError("Invalid MP4 box length")
    return header[4:8], offset, length


def _boxes(data):
    pos = 0
    while pos < len(data):
        tag, skip, length = _header(data[pos : pos + 16], len(data) - pos)
        yield bytes(tag), data[pos + skip : pos + length]
        pos += length


def _one(data, key):
    matches = [payload for tag, payload in _boxes(data) if tag == key]
    if len(matches) != 1:
        raise ValueError(f"Expected one {key!r} in MP4")
    return matches[0]


def _number(data, start):
    if len(data) < start + 4:
        raise ValueError("Truncated MP4 sample table")
    return int.from_bytes(data[start : start + 4], "big")


def _video_track(moov):
    tracks = []
    for key, item in _boxes(moov):
        if key == b"mvex":
            raise ValueError("Fragmented MP4 is unsupported")
        if key == b"trak":
            media = _one(item, b"mdia")
            if _one(media, b"hdlr")[8:12] == b"vide":
                tracks.append(media)
    if len(tracks) != 1:
        raise ValueError("Expected one MP4 video track")
    return tracks[0]


def _timing(moov):
    media = _video_track(moov)
    mdhd = _one(media, b"mdhd")
    if not mdhd or mdhd[0] not in (0, 1):
        raise ValueError("Unsupported mdhd version")
    timescale = _number(mdhd, 12 if mdhd[0] == 0 else 20)
    table = _one(_one(media, b"minf"), b"stbl")
    sizes = _one(table, b"stsz")
    frames = _number(sizes, 8)
    if not frames or (_number(sizes, 4) == 0 and len(sizes) != 12 + frames * 4):
        raise ValueError("Invalid MP4 sample count")
    timing = _one(table, b"stts")
    entries = _number(timing, 4)
    if len(timing) != 8 + entries * 8 or not 0 < entries <= frames:
        raise ValueError("Invalid MP4 timing table")
    delta = _number(timing, 12)
    count = 0
    for i in range(entries):
        if _number(timing, 12 + 8 * i) != delta:
            raise ValueError("Variable frame duration is unsupported")
        count += _number(timing, 8 + 8 * i)
    if count != frames or not timescale or not delta:
        raise ValueError("Inconsistent MP4 timing and sample tables")
    return frames, Fraction(timescale, delta)


def inspect_movie(size, read):
    """read(offset, length) returns exactly that byte range. Skip large mdat boxes."""
    consumed = 0

    def get(offset, length):
        nonlocal consumed
        data = read(offset, length)
        if len(data) != length:
            raise ValueError("Short MP4 range")
        consumed += length
        return data

    pos = 0
    start = 0
    buf = b""
    for _ in range(64):
        if pos == size:
            break
        if pos + min(16, size - pos) > start + len(buf):
            start = pos
            # A typical trailing moov follows a large mdat. Fetch that tail once.
            length = size - pos if pos > 8192 and size - pos <= MAX_MOOV else min(1024, size - pos)
            buf = get(pos, length)
        key, skip, length = _header(buf[pos - start : pos - start + 16], size - pos)
        if key == b"moof":
            raise ValueError("Fragmented MP4 is unsupported")
        if key == b"moov":
            if length > MAX_MOOV:
                raise ValueError("MP4 metadata exceeds the 32 MiB safety limit")
            payload = buf[pos - start + skip : pos - start + length]
            missing = length - skip - len(payload)
            if missing:
                payload += get(pos + length - missing, missing)
            return Movie(*_timing(memoryview(payload)), consumed)
        pos += length
    raise ValueError("Missing MP4 moov box or excessive top-level boxes")
