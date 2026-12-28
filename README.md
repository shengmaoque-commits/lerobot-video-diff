# LeRobot Video Diff

[![Tests](https://github.com/shengmaoque-commits/lerobot-video-diff/actions/workflows/tests.yml/badge.svg)](https://github.com/shengmaoque-commits/lerobot-video-diff/actions/workflows/tests.yml)
[中文指南](README.zh-CN.md) · [Download the offline viewer](https://github.com/shengmaoque-commits/lerobot-video-diff/raw/refs/heads/main/examples/ur5/report.html) · [28 changed pairs](examples/ur5/changes.csv) · [All 3,000 pairs](examples/ur5/per_episode.csv)

**Review a LeRobot v3 video mapping fix before you merge it.** Compare two commits of a public Hugging Face dataset or two local snapshots. Find episodes that point past the end of a video, gaps, overlaps and formerly valid mappings that moved. The tool writes a report and leaves both datasets untouched.

[![UR5 episode 40 moved from past the end of file 0 to frames 0 through 113 of file 1](examples/preview.png)](examples/ur5/report.md)

## When the total frame count looks right

Each of the three cameras in the [Berkeley Autolab UR5 dataset](https://huggingface.co/datasets/lerobot/berkeley_autolab_ur5) has 97,939 frames. In the original snapshot, episode 40 asks one camera for frames `[3839, 3953)` of a video with exactly 3,839 frames. The proposed change points to `[0, 114)` in the next video instead.

We checked the two pinned revisions from [LeRobot issue #5039](https://github.com/huggingface/lerobot/issues/5039) and [the dataset repair proposal](https://huggingface.co/datasets/lerobot/berkeley_autolab_ur5/discussions/3). All 31 MP4 object IDs and sizes match across revisions.

| Check | Original | Proposed |
| --- | ---: | ---: |
| Out-of-bounds episode-camera pairs | 28 | 0 |
| Unassigned camera frames | 2,721 | 0 |
| Duplicate frame assignments | 0 | 0 |
| Valid pairs moved to another valid interval | — | 0 |

The MP4 ranges needed to read the sample tables total **1,943,993 bytes** across 15,484,984,177 bytes of video. These counts exclude the directory listings, Parquet metadata, transport overhead and retries. The check reads no action shards, decodes no pixels and requires no model or GPU.

[Read the report](examples/ur5/report.md) · [File coverage](examples/ur5/files.csv) · [Protocol and totals](examples/ur5/summary.json)

## Run it

Use Python 3.10+ with PyArrow. Install from source and run a tiny offline example with synthetic Parquet rows and MP4 sample tables.

```sh
python -m pip install git+https://github.com/shengmaoque-commits/lerobot-video-diff.git
lerobot-video-diff --demo --out demo-report
```

Open `demo-report/report.html` locally. Select a row to inspect both frame ranges. Each invocation needs a fresh output directory.

### Compare public dataset revisions

This example uses two immutable commits. The client requests public metadata and MP4 byte ranges anonymously over HTTPS. It rejects full-video responses to range reads.

```sh
lerobot-video-diff --hub lerobot/berkeley_autolab_ur5 --base c4e26a697fc4c04776b0558f83e563d14be0109f --head 4d00d96130dbf01663629b4c3ca61d9feb97612c --out ur5-report
```

### Compare local snapshots

```sh
lerobot-video-diff --local path/to/before path/to/after --out review-report
```

Local mode reads `meta/info.json`, the Parquet shards under `meta/episodes/` and the MP4 files under `videos/`. It streams all local video bytes to compare SHA-256 digests. Use `--workers 1` for slower disks or to limit parallel Hub requests. Report paths must be outside both local inputs.

## Read the result

| Exit | Meaning |
| ---: | --- |
| 0 | The candidate passes the structural checks and no valid-to-valid interval changed. An identical clean pair also passes. |
| 1 | Review the generated report. At least one candidate interval is invalid, coverage has gaps or duplicates, or a previously valid mapping moved. |
| 2 | The comparison could not be completed. Examples include different MP4 contents, changed non-video episode columns, unsupported media and incomplete downloads. |

- **report.html** is a standalone viewer with episode, camera and status filters. **report.md** summarizes results by camera.
- **per_episode.csv** gives one row per episode-camera pair, with both chunk IDs, file indexes, half-open frame ranges, length, flags and status. **changes.csv** selects changed or invalid pairs.
- **files.csv** gives one row per video with its object identity, sample count, frame rate and coverage on both sides. **summary.json** includes both revisions, metadata digests and aggregated counts.

A pair marked `resolved` now has a valid interval. A `regression` became invalid. A `review` pair changed while in bounds on both sides. A pair invalid in both snapshots is `still_invalid`. File coverage is checked independently, so a resolved pair can still overlap another interval.

## Protocol and limits

1. Require the same v3.0 info, standard video path template and non-video episode values. Check contiguous episode IDs, global row bounds, positive lengths and total counts.
2. Require identical MP4 paths, sizes and Hub object IDs or local content digests. Parse the single video track in each standard, non-fragmented MP4 and compare the `stsz` sample count to `stts` timing. The sample delta must be constant and agree with the dataset FPS.
3. Convert timestamps to frame positions with a tolerance of 0.001 frames. Check the half-open interval against the episode length and file bounds. Count coverage by the union of clipped ranges per file. Duplicate assignments count extra references beyond the first.
4. Treat uncovered frames as a review signal. If a dataset intentionally retains unused footage, review those gaps in context.

The tool targets **metadata-only** video repairs. It checks sample counts and timing tables, without inspecting presentation order, edit lists, pixel identity, actions, physical synchronization or actual decoder outputs. The current Hub reader supports one tree page, public datasets and metadata shards up to 256 MiB each. Movie metadata is limited to 32 MiB per file. Use complete local snapshots for larger trees. For deeper local decoder checks see [LeRobot Boundary Audit](https://github.com/SimaQie/lerobot-boundary-audit).

## Reproduce the checks

After cloning and installing with `python -m pip install .`, run

```sh
python -m unittest discover -s tests -v
python checks/verify_ur5.py examples/ur5
```

The second command independently reconstructs every camera-frame assignment from the CSV files. To re-read the public dataset, run the pinned Hub command above and then `python checks/verify_ur5.py ur5-report`. The [manual workflow](.github/workflows/live.yml) also compares every output with the committed example. For browser checks install Chrome and Playwright and run `python checks/browser.py examples/ur5/report.html`.

## Credit

[lucky07-07 reported the issue](https://github.com/huggingface/lerobot/issues/5039), [arun-elr documented the file boundaries](https://github.com/huggingface/lerobot/issues/5039#issuecomment-6564771579) and [CyberNativeAI linked the proposed repair](https://github.com/huggingface/lerobot/issues/5039#issuecomment-6988008346). This independent tool checks that change and other metadata-only fixes. See the [LeRobot v3 format guide](https://huggingface.co/docs/lerobot/lerobot-dataset-v3). The example contains derived counts and frame positions. Original media and Parquet files stay on the Hub.

[MIT license](LICENSE) for this tool.
