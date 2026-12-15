#!/usr/bin/env python3
"""Tests the screenshot comparer's exit codes on two-pixel pictures.

    tests/compare_screenshots_test.py COMPARE     run by make test-scripts (no GPU)

Prints "PASS <case>" or "FAIL <case>" per case, and exits 1 if any fails.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from png import write_png

RED, NEAR_RED, WHITE = b"\xff\0\0", b"\xfb\0\0", b"\xff\xff\xff"

# (case, received pixels, tolerance, exit status); approved is two red pixels
CASES = (
    ("same", (RED, RED), 0, 0),
    ("different", (RED, WHITE), 0, 1),
    ("within-tolerance", (RED, NEAR_RED), 4, 0),
    ("past-tolerance", (RED, NEAR_RED), 3, 1),
    ("another-size", (RED, RED, RED), 0, 1),
)


def main():
    compare = Path(sys.argv[1]).resolve()
    failures = 0
    with tempfile.TemporaryDirectory() as directory:
        approved, received = (Path(directory) / f"{n}.png" for n in ("approved", "received"))
        write_png(approved, 2, 1, [RED + RED])

        def check(case, expected, *arguments):
            result = subprocess.run(
                [compare, approved, received, *arguments], capture_output=True, text=True, check=False
            )
            ok = result.returncode == expected
            print(f"{'PASS' if ok else 'FAIL'} {case}")
            if not ok:
                print(f"  status {result.returncode}, not {expected}: {result.stderr}")
            return 0 if ok else 1

        for case, pixels, tolerance, expected in CASES:
            write_png(received, len(pixels), 1, [b"".join(pixels)])
            failures += check(case, expected, str(tolerance))
        received.write_bytes(b"not a PNG")
        failures += check("unreadable", 2)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
