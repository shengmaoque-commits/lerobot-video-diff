import csv
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from lerobot_video_diff.__main__ import main
from lerobot_video_diff.compare import coverage
from lerobot_video_diff.demo import fixture, movie

CLEAN = [(0, 0), (1, 0), (1, 2)]
BROKEN = [(0, 0), (0, 4), (1, 2)]


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old = self.root / "old"
        self.new = self.root / "new"
        self.out = self.root / "result"

    def setup_pair(self, first=BROKEN, second=CLEAN):
        fixture(self.old, first)
        fixture(self.new, second)

    def invoke(self, *args, code=0, out=None):
        err = io.StringIO()
        dest = out or self.out
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            try:
                actual = main([*map(str, args), "--out", str(dest)])
            except SystemExit as exc:
                actual = exc.code
        self.assertEqual(actual, code, err.getvalue())
        if code == 2:
            return err.getvalue()
        return json.loads((dest / "summary.json").read_text(encoding="utf-8"))

    def local(self, code=0):
        return self.invoke("--local", self.old, self.new, code=code)

    def rows(self, name="changes.csv"):
        with (self.out / name).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def edit(self, **values):
        path = next(self.new.rglob("*.parquet"))
        rows = pq.read_table(path).to_pylist()
        rows[1].update(values)
        pq.write_table(pa.Table.from_pylist(rows), path)

    def test_demo_is_offline(self):
        with patch("socket.socket.connect", side_effect=AssertionError):
            data = self.invoke("--demo")
        self.assertEqual(data["counts"]["resolved"], 1)
        html = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertNotIn("<!--DATA-->", html)
        self.assertIn('"before_flags":"past_end"', html)
        self.assertNotIn(str(self.root), html)
        self.assertEqual(data["counts"]["resolved_frames"], 2)
        self.assertEqual(data["counts"]["before_unassigned"], 2)
        self.assertEqual(data["counts"]["after_unassigned"], 0)
        self.assertFalse(data["needs_review"])
        self.assertEqual(len(self.rows("per_episode.csv")), 3)
        self.assertEqual(len(self.rows("files.csv")), 2)
        (row,) = self.rows()
        self.assertEqual(
            (row["episode"], row["before_flags"], row["after_file"]), ("1", "past_end", "1")
        )
        self.assertEqual((row["after_start"], row["after_end"]), ("0", "2"))

    def test_reversed_repair_is_a_regression(self):
        self.setup_pair(CLEAN, BROKEN)
        counts = self.local(1)["counts"]
        self.assertEqual(counts["regression"], 1)
        self.assertEqual(counts["after_unassigned"], 2)
        self.assertEqual(self.rows()[0]["after_flags"], "past_end")

    def test_noop_and_shuffled_parquet_rows(self):
        self.setup_pair(CLEAN, CLEAN)
        path = next(self.new.rglob("*.parquet"))
        rows = pq.read_table(path).to_pylist()
        pq.write_table(pa.Table.from_pylist(rows[::-1]), path)
        self.assertEqual(self.local()["counts"]["unchanged"], 3)
        self.assertEqual(self.rows(), [])

    def test_unresolved_missing_file(self):
        self.setup_pair(second=[(0, 0), (42, 0), (1, 2)])
        self.assertEqual(self.local(1)["counts"]["still_invalid"], 1)
        self.assertEqual(self.rows()[0]["after_flags"], "missing_file")

    def test_clean_but_moved_intervals_need_review(self):
        # Reorder the second file's two episodes. No gaps, overlaps or overflows.
        self.setup_pair(CLEAN, [(0, 0), (1, 3), (1, 0)])
        stats = self.local(1)["counts"]
        self.assertEqual(stats["after_invalid"], 0)
        self.assertEqual(stats["after_duplicate"], 0)
        self.assertEqual(stats["after_unassigned"], 0)
        self.assertEqual(stats["review"], 2)

    def test_previously_invalid_now_overlapping(self):
        self.setup_pair(second=[(0, 0), (1, 1), (1, 2)])
        stats = self.local(1)["counts"]
        self.assertEqual(stats["after_invalid"], 0)
        self.assertEqual(stats["after_unassigned"], 1)
        self.assertEqual(stats["after_duplicate"], 1)

    def test_off_grid_and_duration(self):
        self.setup_pair()
        self.edit(**{"videos/observation.images.wrist/to_timestamp": 0.28})
        self.local(1)
        self.assertEqual(self.rows()[0]["after_flags"], "off_grid|length_mismatch")

    def test_reject_nonfinite_timestamps(self):
        self.setup_pair()
        self.edit(**{"videos/observation.images.wrist/from_timestamp": float("nan")})
        self.assertIn("finite timestamps", self.local(2))
        self.assertFalse(self.out.exists())

    def test_bad_episode_indexes(self):
        self.setup_pair()
        self.edit(episode_index=0)
        self.assertIn("episode index", self.local(2))
        self.assertFalse(self.out.exists())

    def test_non_video_metadata_diff(self):
        self.setup_pair()
        for folder in (self.old, self.new):
            path = next(folder.rglob("*.parquet"))
            table = pq.read_table(path)
            table = table.append_column("tasks", pa.array(["private"] * 3))
            pq.write_table(table, path)
        self.edit(tasks="changed-private")
        error = self.local(2)
        self.assertIn("Non-video", error)
        self.assertNotIn("private", error)
        self.assertFalse(self.out.exists())

    def test_changed_video_is_not_a_metadata_only_fix(self):
        self.setup_pair()
        path = next(self.new.rglob("*.mp4"))
        path.write_bytes(movie(7))
        self.assertIn("content changed", self.local(2))
        self.assertFalse(self.out.exists())

    def test_mismatched_fps(self):
        self.setup_pair()
        for folder in (self.old, self.new):
            next(folder.rglob("file-000.mp4")).write_bytes(movie(4, 10))
        self.assertIn("FPS mismatch", self.local(2))

    def test_prevent_existing_output_or_nested_write(self):
        self.setup_pair()
        self.out.mkdir()
        (self.out / "keep").write_text("keep")
        self.assertIn("new output", self.local(2))
        self.assertEqual((self.out / "keep").read_text(), "keep")
        error = self.invoke("--local", self.old, self.new, code=2, out=self.new / "report")
        self.assertIn("outside", error)
        self.assertFalse((self.new / "report").exists())

    def test_interval_union_and_multiplicity(self):
        self.assertEqual(
            coverage([(-4, 3), (0, 2), (1, 4), (7, 15)], 10), {"unassigned": 3, "duplicate": 4}
        )
        self.assertEqual(coverage([(0, 5), (5, 10)], 10), {"unassigned": 0, "duplicate": 0})
        self.assertEqual(coverage([], 10), {"unassigned": 10, "duplicate": 0})
