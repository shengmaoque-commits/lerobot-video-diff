"""Publish a complete numeric report in a fresh directory, never a partial scan."""

import csv
import json
import os
import tempfile
from pathlib import Path

from . import __version__
from .compare import check

FIELDS = ["episode", "camera", "frames", "status", "changed"] + [
    f"{prefix}_{field}"
    for prefix in ("before", "after")
    for field in ("chunk", "file", "start", "end", "flags")
]


def markdown(data):
    stats = data["counts"]
    verdict = "Review required" if data["needs_review"] else "No structural regressions detected"
    lines = [
        "# LeRobot video mapping comparison",
        "",
        f"**{verdict}**",
        "",
        f"- Before `{data['before']}`",
        f"- After `{data['after']}`",
        f"- {data['episodes']:,} episodes × {len(data['cameras'])} cameras at {data['fps']} fps",
        f"- {stats['files']:,} identical MP4 objects, {data['video_bytes']:,} bytes in total",
        f"- {data['header_bytes']:,} video bytes inspected for sample tables, excluding identity checks",
        "",
        "| Camera | Files | Video frames | Invalid before | Invalid after | Resolved | Frames in resolved pairs |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for camera, c in data["cameras"].items():
        lines.append(
            f"| {camera} | {c.get('files', 0)} | {c.get('video_frames', 0):,} | {c['before_invalid']} | {c['after_invalid']} | {c['resolved']} | {c['resolved_frames']:,} |"
        )
    lines += [
        "",
        f"Of {data['episode_camera_pairs']:,} episode-camera pairs, {stats['changed']} changed. "
        f"{stats['regression']} became invalid. {stats['review']} changed while valid in both revisions.",
        "",
        "| Frame coverage across all cameras | Before | After |",
        "| --- | ---: | ---: |",
        f"| Unassigned | {stats['before_unassigned']:,} | {stats['after_unassigned']:,} |",
        f"| Assigned more than once (extra assignments) | {stats['before_duplicate']:,} | {stats['after_duplicate']:,} |",
        "",
        "See [changes.csv](changes.csv) for changed or invalid pairs and [files.csv](files.csv) for coverage. "
        "Frame offsets are zero-based with the stop excluded. Counts sum camera frames separately.",
        "",
        "Scope is limited to structural checks on episode metadata and MP4 sample tables. "
        "Passing does not establish pixel identity, sensor synchronization or correct actions.",
    ]
    return "\n".join(lines) + "\n"


def render(folder, summary, files):
    with (folder / "changes.csv").open(encoding="utf-8", newline="") as stream:
        data = {"summary": summary, "files": files, "changes": list(csv.DictReader(stream))}
    # Keep embedded values inside the non-executable JSON element.
    payload = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("view.html").read_text(encoding="utf-8")
    (folder / "report.html").write_bytes(template.replace("<!--DATA-->", payload).encode())


def audit(left, right, out, workers=3):
    if os.path.lexists(out):
        raise ValueError("Choose a new output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "result"
        folder.mkdir()
        options = {"encoding": "utf-8", "newline": ""}
        with (
            (folder / "per_episode.csv").open("w", **options) as f,
            (folder / "changes.csv").open("w", **options) as changes,
        ):
            rows, selected = [
                csv.DictWriter(stream, FIELDS, lineterminator="\n") for stream in (f, changes)
            ]
            rows.writeheader()
            selected.writeheader()

            def emit(item):
                rows.writerow(item)
                if item["status"] != "unchanged":
                    selected.writerow(item)

            summary, files = check(left, right, emit, workers)
        summary["version"] = __version__
        with (folder / "files.csv").open("w", **options) as f:
            writer = csv.DictWriter(f, list(files[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(files)
        (folder / "summary.json").write_bytes((json.dumps(summary, indent=2) + "\n").encode())
        (folder / "report.md").write_bytes(markdown(summary).encode())
        render(folder, summary, files)
        if os.path.lexists(out):
            raise ValueError("Output already exists")
        folder.rename(out)
    return summary
