"""Anonymous, revision-pinned reads from public Hugging Face dataset repositories."""

import hashlib
import json
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_TREE = 32 << 20
MAX_METADATA = 256 << 20
ATTEMPTS = 5
HUB = "https://huggingface.co"


class _HTTPS(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise ValueError("Expected HTTPS redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request(url, max_size, interval=None):
    headers = {"User-Agent": "lerobot-video-diff/0.1", "Accept-Encoding": "identity"}
    if interval:
        offset, length, size = interval
        extent = f"{offset}-{offset + length - 1}"
        headers["Range"] = f"bytes={extent}"
    for attempt in range(ATTEMPTS):
        try:
            with build_opener(_HTTPS()).open(Request(url, headers=headers), timeout=25) as response:
                if interval:
                    if (
                        response.status != 206
                        or response.headers.get("Content-Range") != f"bytes {extent}/{size}"
                    ):
                        raise ValueError(
                            "Expected exact HTTP 206 range. Full video download refused"
                        )
                elif response.status != 200:
                    raise ValueError("Expected a complete metadata response")
                if 'rel="next"' in response.headers.get("Link", ""):
                    raise ValueError("Paginated Hub tree. Use local snapshots for this dataset")
                block = response.read(max_size + 1)
                if len(block) > max_size:
                    raise ValueError("Remote data exceeds read limit")
                if interval and len(block) != length:
                    raise ValueError("Short video range")
                return block
        except HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt + 1 == ATTEMPTS:
                raise ValueError(f"Hub request failed with HTTP {exc.code}") from None
        except (OSError, URLError, HTTPException) as exc:
            if attempt + 1 == ATTEMPTS:
                raise ValueError(f"Hub connection failed ({type(exc).__name__})") from None
        time.sleep(2**attempt)
    raise AssertionError("unreachable")


def validate_source(dataset, revision):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*", dataset):
        raise ValueError("Use owner/dataset for a public Hub dataset")
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Pin each Hub revision to a full lowercase 40-character commit ID")


class Hub:
    def __init__(self, dataset, revision):
        validate_source(dataset, revision)
        self.source = f"{dataset}@{revision}"
        self.base = f"{HUB}/datasets/{dataset}/resolve/{revision}/"
        raw = _request(f"{HUB}/api/datasets/{dataset}/tree/{revision}?recursive=true", MAX_TREE)
        self.tree = {row["path"]: row for row in json.loads(raw) if row["type"] == "file"}

    def paths(self):
        return set(self.tree)

    def identity(self, path):
        item = self.tree[path]
        oid = item.get("lfs", {}).get("oid") or item["oid"]
        if (
            not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", oid)
            or type(item["size"]) is not int
            or item["size"] <= 0
        ):
            raise ValueError("Invalid Hub object identity or size")
        return oid, item["size"]

    def metadata(self, path):
        size = self.tree[path]["size"]
        if not 0 < size <= MAX_METADATA:
            raise ValueError("Hub metadata file exceeds the 256 MiB limit or is empty")
        content = _request(self.base + quote(path), size)
        if len(content) != size:
            raise ValueError(f"Metadata size mismatch for {path}")
        expected = self.tree[path].get("lfs", {}).get("oid")
        if expected and hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f"Metadata digest mismatch for {path}")
        return content

    def read(self, path, offset, length):
        return _request(self.base + quote(path), length, (offset, length, self.tree[path]["size"]))
