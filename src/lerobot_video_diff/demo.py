"""Tiny synthetic Parquet and ISO BMFF sample tables. No video payload or frames."""

import json
import struct

import pyarrow as pa
import pyarrow.parquet as pq

from .snapshot import PARTS, TEMPLATE


def box(tag, payload):
    return struct.pack(">I4s", len(payload) + 8, tag) + payload


def movie(frames, fps=5):
    mdhd = box(b"mdhd", bytes(12) + struct.pack(">II", fps, frames) + bytes(4))
    handler = box(b"hdlr", bytes(8) + b"vide" + bytes(12))
    sizes = box(b"stsz", struct.pack(">III", 0, 1, frames))
    timing = box(b"stts", struct.pack(">IIII", 0, 1, frames, 1))
    table = box(b"minf", box(b"stbl", sizes + timing))
    return box(b"moov", box(b"trak", box(b"mdia", mdhd + handler + table)))


def fixture(root, mappings):
    camera = "observation.images.wrist"
    meta = root / "meta" / "episodes" / "chunk-000"
    meta.mkdir(parents=True)
    info = {
        "codebase_version": "v3.0",
        "fps": 5,
        "total_frames": 9,
        "total_episodes": 3,
        "video_path": TEMPLATE,
        "features": {camera: {"dtype": "video"}},
    }
    (root / "meta/info.json").write_text(json.dumps(info), encoding="utf-8")
    rows = []
    start = 0
    for episode, (length, (index, offset)) in enumerate(zip((4, 2, 3), mappings)):
        row = {
            "episode_index": episode,
            "dataset_from_index": start,
            "dataset_to_index": start + length,
            "length": length,
        }
        for part, value in zip(PARTS, (0, index, offset / 5, (offset + length) / 5)):
            row[f"videos/{camera}/{part}"] = value
        start += length
        rows.append(row)
    pq.write_table(pa.Table.from_pylist(rows), meta / "file-000.parquet")
    for i, n in enumerate((4, 5)):
        path = root / TEMPLATE.format(video_key=camera, chunk_index=0, file_index=i)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(movie(n))
