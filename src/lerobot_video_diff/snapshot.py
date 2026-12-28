"""Load comparable snapshots and refuse changes outside the video mappings."""

from __future__ import annotations

import hashlib
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .hub import MAX_METADATA
from .mp4 import Movie, inspect_movie

TEMPLATE = "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4"
PARTS = ("chunk_index", "file_index", "from_timestamp", "to_timestamp")
VIDEO = re.compile(r"videos/([a-zA-Z0-9_][a-zA-Z0-9_.-]*)/chunk-(\d{3,})/file-(\d{3,})\.mp4")


class Local:
    """Read ordinary local directories. Compare full file contents without decoding them."""

    def __init__(self, root, source):
        self.root = Path(root).resolve(strict=True)
        self.source = source
        self.files = {}
        for folder in ("videos", "meta"):
            for path in (self.root / folder).rglob("*"):
                if path.is_file():
                    resolved = path.resolve(strict=True)
                    if not resolved.is_relative_to(self.root):
                        raise ValueError("File outside snapshot root")
                    self.files[path.relative_to(self.root).as_posix()] = resolved

    def paths(self):
        return set(self.files)

    def identity(self, path):
        digest = hashlib.sha256()
        file = self.files[path]
        with file.open("rb") as stream:
            while block := stream.read(1 << 20):
                digest.update(block)
        return digest.hexdigest(), file.stat().st_size

    def metadata(self, path):
        if self.files[path].stat().st_size > MAX_METADATA:
            raise ValueError("Metadata file exceeds 256 MiB")
        return self.files[path].read_bytes()

    def read(self, path, offset, length):
        with self.files[path].open("rb") as stream:
            stream.seek(offset)
            return stream.read(length)


@dataclass(frozen=True)
class Snapshot:
    source: str
    info: dict
    cameras: list[str]
    rows: pa.Table
    digests: dict[str, str]


@dataclass(frozen=True)
class File:
    path: str
    object_id: str
    size: int
    movie: Movie


def read_snapshot(store):
    paths = store.paths()
    shards = sorted(p for p in paths if p.startswith("meta/episodes/") and p.endswith(".parquet"))
    if "meta/info.json" not in paths or not shards:
        raise ValueError("Expected meta/info.json and meta/episodes/*.parquet shards")
    digests = {}

    def get(path):
        raw = store.metadata(path)
        digests[path] = hashlib.sha256(raw).hexdigest()
        return raw

    info = json.loads(get("meta/info.json"))
    if (
        not isinstance(info, dict)
        or not isinstance(info.get("features"), dict)
        or not all(isinstance(s, dict) for s in info["features"].values())
    ):
        raise ValueError("Expected LeRobot feature descriptions")
    if info.get("codebase_version") != "v3.0" or info.get("video_path") != TEMPLATE:
        raise ValueError("Expected LeRobot v3.0 with the standard video path")
    fps = info.get("fps")
    if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
        raise ValueError("Invalid dataset FPS")
    cameras = sorted(key for key, spec in info["features"].items() if spec["dtype"] == "video")
    if not cameras or any(
        not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", name) for name in cameras
    ):
        raise ValueError("Expected standard video camera keys")
    tables = [pq.ParquetFile(pa.BufferReader(get(path))).read() for path in shards]
    table = pa.concat_tables(tables)
    if len(set(table.column_names)) != table.num_columns:
        raise ValueError("Ambiguous episode columns")
    expected = {f"videos/{camera}/{key}" for camera in cameras for key in PARTS}
    if expected != {key for key in table.column_names if key.startswith("videos/")}:
        raise ValueError("Unexpected or missing video columns")
    base = ["episode_index", "dataset_from_index", "dataset_to_index", "length"]
    if not set(base).issubset(table.column_names):
        raise ValueError("Missing episode indexes, lengths or global bounds")
    if (
        not table.num_rows
        or type(info["total_episodes"]) is not int
        or info["total_episodes"] != table.num_rows
    ):
        raise ValueError("Invalid episode count")
    table = table.sort_by("episode_index")
    stop = 0
    for i, row in enumerate(table.select(base).to_pylist()):
        if any(type(row[k]) is not int for k in base):
            raise ValueError("Expected integer episode metadata")
        if row["episode_index"] != i or row["length"] <= 0 or row["dataset_from_index"] != stop:
            raise ValueError(f"Inconsistent episode index, length or start at row {i}")
        stop += row["length"]
        if row["dataset_to_index"] != stop:
            raise ValueError(f"Inconsistent global bounds at episode {i}")
    if type(info["total_frames"]) is not int or info["total_frames"] != stop:
        raise ValueError("Total frame count disagrees with episode lengths")
    return Snapshot(store.source, info, cameras, table, digests)


def check_pair(before, after):
    if before.info != after.info:
        raise ValueError("meta/info.json differs between revisions")
    columns = [k for k in before.rows.column_names if not k.startswith("videos/")]
    if set(before.rows.column_names) != set(after.rows.column_names) or not before.rows.select(
        columns
    ).equals(after.rows.select(columns)):
        raise ValueError("Non-video episode metadata changed")


def movie_index(left, right, snapshot, workers):
    paths = {p for p in left.paths() if p.startswith("videos/") and p.endswith(".mp4")}
    if not paths or paths != {
        p for p in right.paths() if p.startswith("videos/") and p.endswith(".mp4")
    }:
        raise ValueError("Expected identical nonempty MP4 file sets")

    def read_file(path):
        match = VIDEO.fullmatch(path)
        if not match or match[1] not in snapshot.cameras:
            raise ValueError("Unexpected video path")
        key = match[1], int(match[2]), int(match[3])
        canonical = TEMPLATE.format(video_key=key[0], chunk_index=key[1], file_index=key[2])
        if canonical != path:
            raise ValueError("Noncanonical video path")
        oid, size = left.identity(path)
        if (oid, size) != right.identity(path):
            raise ValueError(f"Video content changed in {path}")
        try:
            movie = inspect_movie(size, lambda offset, n: left.read(path, offset, n))
        except ValueError as exc:
            raise ValueError(f"{path} — {exc}") from exc
        if not math.isclose(float(movie.fps), snapshot.info["fps"], rel_tol=1e-6):
            raise ValueError(f"FPS mismatch in {path}")
        return key, File(path, oid, size, movie)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(read_file, sorted(paths)))
