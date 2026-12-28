"""Verify a UR5 report against its own per-file and per-episode numbers and the pinned case."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

BASE = "c4e26a697fc4c04776b0558f83e563d14be0109f"
HEAD = "4d00d96130dbf01663629b4c3ca61d9feb97612c"
DATASET = "lerobot/berkeley_autolab_ur5"


def rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def verify(folder):
    data = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert data["before"] == f"{DATASET}@{BASE}"
    assert data["after"] == f"{DATASET}@{HEAD}"
    assert data["fps"] == 5 and data["episodes"] == 1000
    assert not data["needs_review"]
    files = rows(folder / "files.csv")
    assert len(files) == 31
    lengths = {(r["camera"], r["chunk"], r["file"]): int(r["frames"]) for r in files}
    assert len(lengths) == len(files)
    assert sum(int(r["bytes"]) for r in files) == data["video_bytes"] == 15484984177
    assert sum(int(r["header_bytes"]) for r in files) == data["header_bytes"]
    frames = Counter()
    for r in files:
        assert r["fps"] == "5"
        frames[r["camera"]] += int(r["frames"])
    assert len(frames) == 3 and set(frames.values()) == {97939}

    pairs = rows(folder / "per_episode.csv")
    assert len(pairs) == data["episode_camera_pairs"] == 3000
    assert {(r["camera"], int(r["episode"])) for r in pairs} == {
        (cam, i) for cam in frames for i in range(1000)
    }
    changed = [r for r in pairs if int(r["changed"])]
    assert changed == rows(folder / "changes.csv")
    assert len(changed) == len({r["episode"] for r in changed}) == data["counts"]["resolved"] == 28
    assert sum(int(r["frames"]) for r in changed) == data["counts"]["resolved_frames"] == 2721
    assert Counter(r["camera"] for r in changed) == {
        "observation.images.image_with_depth": 25,
        "observation.images.image": 3,
    }

    # Reconstruct actual assignments from the CSV, independently of interval-union code.
    usage = {
        side: {key: bytearray(n) for key, n in lengths.items()} for side in ("before", "after")
    }
    for r in pairs:
        assert r["after_flags"] == ""
        for side in usage:
            key = r["camera"], r[f"{side}_chunk"], r[f"{side}_file"]
            start, stop = int(r[f"{side}_start"]), int(r[f"{side}_end"])
            assert 0 <= start < stop and stop - start == int(r["frames"])
            for position in range(start, min(lengths[key], stop)):
                usage[side][key][position] += 1
        if r["status"] == "resolved":
            original = r["camera"], r["before_chunk"], r["before_file"]
            assert r["before_flags"] == "past_end" and int(r["before_start"]) == lengths[original]
            assert int(r["after_file"]) == int(r["before_file"]) + 1 and r["after_start"] == "0"
        else:
            assert r["status"] == "unchanged" and r["changed"] == "0"
            assert all(
                r["before_" + p] == r["after_" + p]
                for p in ("chunk", "file", "start", "end", "flags")
            )
    for side in usage:
        gap = 0
        for r in files:
            key = r["camera"], r["chunk"], r["file"]
            assignments = usage[side][key]
            assert max(assignments) == 1 and int(r[side + "_duplicate"]) == 0
            assert assignments.count(0) == int(r[side + "_unassigned"])
            gap += assignments.count(0)
        assert gap == data["counts"][side + "_unassigned"] == (2721 if side == "before" else 0)
    print(
        "Verified 31 files, 3,000 episode-camera pairs, 28 corrected ranges and 2,721 camera frames."
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
