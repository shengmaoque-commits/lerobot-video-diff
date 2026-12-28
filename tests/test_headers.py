import io
import json
import struct
import unittest
from fractions import Fraction
from unittest.mock import patch

from lerobot_video_diff.demo import box, movie
from lerobot_video_diff.hub import Hub, _request, validate_source
from lerobot_video_diff.mp4 import MAX_MOOV, inspect_movie


def inspect(raw):
    return inspect_movie(len(raw), lambda offset, n: raw[offset : offset + n])


class HeaderTests(unittest.TestCase):
    def test_skip_payload_and_use_extended_offsets(self):
        head = box(b"ftyp", b"isom") + struct.pack(">I4sQ", 1, b"mdat", 2**33)
        pos = 12 + 2**33
        tail = movie(97000, 30)
        requests = []

        def read(start, n):
            requests.append((start, n))
            return head.ljust(n, b"\0") if not start else tail

        result = inspect_movie(pos + len(tail), read)
        self.assertEqual(result.frames, 97000)
        self.assertEqual(result.fps, Fraction(30))
        self.assertEqual(requests, [(0, 1024), (pos, len(tail))])
        self.assertEqual(result.bytes_read, 1024 + len(tail))

    def test_fast_start_and_multiple_boxes(self):
        r = inspect(box(b"free", b"abc") + movie(17) + box(b"mdat", bytes(5000)))
        self.assertEqual((r.frames, r.bytes_read), (17, 1024))

    def test_inconsistent_sample_counts(self):
        bad = movie(5).replace(
            b"stts" + struct.pack(">IIII", 0, 1, 5, 1), b"stts" + struct.pack(">IIII", 0, 1, 4, 1)
        )
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            inspect(bad)

    def test_unsupported_or_truncated_video(self):
        for raw in (
            b"",
            b"12345",
            movie(3)[:-1],
            movie(3).replace(b"vide", b"soun"),
            box(b"moof", b"") + movie(1),
            box(b"moov", box(b"mvex", bytes(5))),
            struct.pack(">I4s", 2, b"mdat"),
            box(b"free", b"") * 100,
        ):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                inspect(raw)

    def test_no_large_allocations_on_bad_length(self):
        size = MAX_MOOV + 1
        header = struct.pack(">I4s", size, b"moov")
        with self.assertRaisesRegex(ValueError, "32 MiB"):
            inspect_movie(size, lambda offset, n: header.ljust(n, b"\0"))
        with self.assertRaisesRegex(ValueError, "Short"):
            inspect_movie(2048, lambda offset, n: bytes(1))


class Response(io.BytesIO):
    def __init__(self, data, code=206, span="bytes 10-13/50"):
        super().__init__(data)
        self.status = code
        self.headers = {"Content-Range": span}


class HubTests(unittest.TestCase):
    def test_pin_public_source_before_network(self):
        validate_source("lerobot/berkeley_autolab_ur5", "0" * 40)
        for name, revision in (
            ("a/b", "main"),
            ("owner/../r", "0" * 40),
            ("http://a/b", "1" * 40),
            ("a/b", "x" * 40),
        ):
            with self.assertRaises(ValueError):
                validate_source(name, revision)

    @patch("lerobot_video_diff.hub.build_opener")
    def test_range_response_must_be_exact(self, build):
        send = build.return_value.open
        send.return_value = Response(b"abcd")
        url = "https://huggingface.co/example"
        self.assertEqual(_request(url, 4, (10, 4, 50)), b"abcd")
        self.assertEqual(send.call_args.args[0].get_header("Range"), "bytes=10-13")
        for bad in [Response(b"xyz"), Response(b"longer"), Response(b"abcd", span="bytes 0-3/50")]:
            send.return_value = bad
            with self.assertRaises(ValueError):
                _request(url, 4, (10, 4, 50))
        full = Response(b"full video", code=200)
        send.return_value = full
        with (
            patch.object(full, "read", side_effect=AssertionError("read full body")),
            self.assertRaisesRegex(ValueError, "206"),
        ):
            _request(url, 4, (10, 4, 50))

    @patch("lerobot_video_diff.hub.build_opener")
    def test_paginated_tree_stops_before_partial_report(self, build):
        page = Response(b"[]", code=200)
        page.headers["Link"] = '<https://huggingface.co/next>; rel="next"'
        build.return_value.open.return_value = page
        with self.assertRaisesRegex(ValueError, "Paginated"):
            Hub("a/b", "1" * 40)

    @patch("lerobot_video_diff.hub._request")
    def test_verify_metadata_bytes(self, request):
        row = {"type": "file", "size": 2, "path": "meta/test", "lfs": {"oid": "f" * 64}}
        request.side_effect = [json.dumps([row]).encode(), b"{}"]
        store = Hub("a/b", "a" * 40)
        self.assertEqual(store.identity("meta/test"), ("f" * 64, 2))
        with self.assertRaisesRegex(ValueError, "digest"):
            store.metadata("meta/test")
