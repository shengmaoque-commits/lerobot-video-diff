"""Command line entry point."""

import argparse
import tempfile
from pathlib import Path

from . import __version__
from .demo import fixture
from .hub import Hub, validate_source
from .report import audit
from .snapshot import Local


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Review changes to LeRobot v3 episode/video mappings"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--local",
        nargs=2,
        metavar=("BEFORE", "AFTER"),
        type=Path,
        help="Two local dataset roots. Reads all MP4 bytes for identity checks",
    )
    mode.add_argument("--hub", metavar="OWNER/DATASET", help="Public Hugging Face dataset")
    mode.add_argument("--demo", action="store_true", help="Run a synthetic metadata-only example")
    parser.add_argument("--base", help="Full Hub revision before the proposed repair")
    parser.add_argument("--head", help="Full Hub revision after the proposed repair")
    parser.add_argument("--workers", type=int, default=3, help="Concurrent file checks (1 to 8)")
    parser.add_argument("--out", required=True, type=Path, help="Fresh output directory")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)
    if not 1 <= args.workers <= 8:
        parser.error("--workers must be between 1 and 8")
    if args.hub and not (args.base and args.head):
        parser.error("--hub requires --base and --head")
    if not args.hub and (args.base or args.head):
        parser.error("--base and --head require --hub")
    if args.out.exists() or args.out.is_symlink():
        parser.error("Choose a new output directory")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            if args.demo:
                roots = [Path(tmp) / name for name in ("before", "after")]
                fixture(roots[0], [(0, 0), (0, 4), (1, 2)])
                fixture(roots[1], [(0, 0), (1, 0), (1, 2)])
                left, right = Local(roots[0], "demo-before"), Local(roots[1], "demo-after")
            elif args.hub:
                for rev in (args.base, args.head):
                    validate_source(args.hub, rev)
                left, right = Hub(args.hub, args.base), Hub(args.hub, args.head)
            else:
                if any(args.out.resolve().is_relative_to(path.resolve()) for path in args.local):
                    parser.error("Write reports outside the input snapshots")
                left, right = (
                    Local(args.local[0], "local-before"),
                    Local(args.local[1], "local-after"),
                )
            summary = audit(left, right, args.out, args.workers)
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        parser.error(str(exc))
    print((args.out / "report.md").read_text(encoding="utf-8"))
    print(f"Open {args.out / 'report.html'} to inspect the mappings.")
    return int(summary["needs_review"])


if __name__ == "__main__":
    raise SystemExit(main())
