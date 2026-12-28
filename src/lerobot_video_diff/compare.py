"""Compare per-episode frame intervals and pooled coverage within each video."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from .snapshot import PARTS, check_pair, movie_index, read_snapshot

TOLERANCE = 0.001  # frames, not seconds
STATES = ("resolved", "regression", "still_invalid", "review", "unchanged")


@dataclass(frozen=True)
class Interval:
    chunk: int
    file: int
    start: int
    end: int
    flags: tuple[str, ...]


def interval(camera, values, length, fps, files):
    chunk, file, start, end = values
    if type(chunk) is not int or type(file) is not int:
        raise ValueError("Expected integer video indexes")
    if any(type(t) not in (int, float) or not math.isfinite(t * fps) for t in (start, end)):
        raise ValueError("Expected finite timestamps")
    a, b = round(start * fps), round(end * fps)
    flags = []
    if max(abs(start * fps - a), abs(end * fps - b)) > TOLERANCE:
        flags.append("off_grid")
    if a < 0 or b <= a:
        flags.append("invalid_bounds")
    if b - a != length:
        flags.append("length_mismatch")
    target = files.get((camera, chunk, file))
    if target is None:
        flags.append("missing_file")
    elif b > target.movie.frames:
        flags.append("past_end")
    return Interval(chunk, file, a, b, tuple(flags))


def coverage(ranges, frames):
    """Union of clipped half-open intervals, with overlaps counted by multiplicity."""
    cursor = covered = assigned = 0
    for start, stop in sorted(ranges):
        start, stop = max(0, start), min(stop, frames)
        if stop <= start:
            continue
        assigned += stop - start
        covered += max(0, stop - max(start, cursor))
        cursor = max(cursor, stop)
    return {"unassigned": frames - covered, "duplicate": assigned - covered}


def classify(old, new, changed):
    if new.flags:
        return "still_invalid" if old.flags else "regression"
    if old.flags:
        return "resolved"
    return "review" if changed else "unchanged"


def _fields(prefix, item):
    return {
        f"{prefix}_chunk": item.chunk,
        f"{prefix}_file": item.file,
        f"{prefix}_start": item.start,
        f"{prefix}_end": item.end,
        f"{prefix}_flags": "|".join(item.flags),
    }


def _inspect_pair(before, after, files, emit):
    """Emit numeric per-camera observations, retaining only intervals for coverage."""
    per_file = defaultdict(list)
    totals = {}
    for camera in before.cameras:
        cols = [f"videos/{camera}/{key}" for key in PARTS]
        counts = Counter(
            dict.fromkeys(
                (
                    *STATES,
                    "files",
                    "video_frames",
                    "before_unassigned",
                    "after_unassigned",
                    "before_duplicate",
                    "after_duplicate",
                ),
                0,
            )
        )
        lengths = before.rows["length"].to_pylist()
        old_cols = [before.rows[k].to_pylist() for k in cols]
        new_cols = [after.rows[k].to_pylist() for k in cols]
        for episode, (length, old, new) in enumerate(zip(lengths, zip(*old_cols), zip(*new_cols))):
            a = interval(camera, old, length, before.info["fps"], files)
            b = interval(camera, new, length, before.info["fps"], files)
            state = classify(a, b, old != new)
            counts[state] += 1
            counts["changed"] += old != new
            counts["before_invalid"] += bool(a.flags)
            counts["after_invalid"] += bool(b.flags)
            counts["resolved_frames"] += length if state == "resolved" else 0
            for side, item in (("before", a), ("after", b)):
                per_file[camera, item.chunk, item.file, side].append((item.start, item.end))
            emit(
                {
                    "episode": episode,
                    "camera": camera,
                    "frames": length,
                    "status": state,
                    "changed": int(old != new),
                    **_fields("before", a),
                    **_fields("after", b),
                }
            )
        totals[camera] = counts
    return totals, per_file


def compare(before, after, files, emit):
    totals, ranges = _inspect_pair(before, after, files, emit)
    videos = []
    for (camera, chunk, index), file in sorted(files.items()):
        counts = totals[camera]
        counts["files"] += 1
        counts["video_frames"] += file.movie.frames
        item = {
            "camera": camera,
            "chunk": chunk,
            "file": index,
            "frames": file.movie.frames,
            "fps": str(file.movie.fps),
            "bytes": file.size,
            "header_bytes": file.movie.bytes_read,
            "object_id": file.object_id,
        }
        for side in ("before", "after"):
            stats = coverage(ranges[camera, chunk, index, side], file.movie.frames)
            for kind, n in stats.items():
                key = f"{side}_{kind}"
                item[key] = n
                counts[key] += n
        videos.append(item)
    combined = Counter()
    for counts in totals.values():
        combined.update(counts)
    needs_review = any(
        combined[key] for key in ("after_invalid", "review", "after_unassigned", "after_duplicate")
    )
    return {
        "schema": 1,
        "before": before.source,
        "after": after.source,
        "metadata_sha256": {"before": before.digests, "after": after.digests},
        "fps": before.info["fps"],
        "grid_tolerance_frames": TOLERANCE,
        "episodes": before.info["total_episodes"],
        "frames_per_camera": before.info["total_frames"],
        "episode_camera_pairs": len(before.cameras) * before.info["total_episodes"],
        "video_bytes": sum(v["bytes"] for v in videos),
        "header_bytes": sum(v["header_bytes"] for v in videos),
        "counts": dict(combined),
        "cameras": {k: dict(v) for k, v in totals.items()},
        "needs_review": needs_review,
    }, videos


def check(left, right, emit, workers=3):
    before, after = read_snapshot(left), read_snapshot(right)
    check_pair(before, after)
    files = movie_index(left, right, before, workers)
    return compare(before, after, files, emit)
