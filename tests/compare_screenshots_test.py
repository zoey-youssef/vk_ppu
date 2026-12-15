#!/usr/bin/env python3
"""Tests the screenshot comparer's exit codes, its mask above all, on two-pixel pictures.

    tests/compare_screenshots_test.py COMPARE     run by make test-scripts (no GPU)

Prints "PASS <case>" or "FAIL <case>" per case, and exits 1 if any fails.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
from png import write_png

BLACK, GRAY, WHITE = b"\0\0\0", b"\x80\x80\x80", b"\xff\xff\xff"
RED, NEAR_RED = b"\xff\0\0", b"\xfb\0\0"

# (case, received pixels, tolerance, mask pixels or None, exit status); approved is two red pixels
CASES = (
    ("same", (RED, RED), 0, None, 0),
    ("different", (RED, WHITE), 0, None, 1),
    ("within-tolerance", (RED, NEAR_RED), 4, None, 0),
    ("past-tolerance", (RED, NEAR_RED), 3, None, 1),
    ("another-size", (RED, RED, RED), 0, None, 1),
    ("difference-under-white", (RED, WHITE), 0, (BLACK, WHITE), 0),
    ("difference-under-black", (RED, WHITE), 0, (WHITE, BLACK), 1),
    ("difference-under-gray", (RED, WHITE), 0, (WHITE, GRAY), 1),
    ("differences-under-both", (WHITE, WHITE), 0, (BLACK, WHITE), 1),
    ("black-mask", (RED, WHITE), 0, (BLACK, BLACK), 1),
    ("same-with-mask", (RED, RED), 0, (BLACK, WHITE), 0),
    ("mask-of-another-size", (RED, RED), 0, (BLACK, WHITE, WHITE), 2),
)


def main():
    compare = Path(sys.argv[1]).resolve()
    failures = 0
    with tempfile.TemporaryDirectory() as directory:
        approved, received, mask = (Path(directory) / f"{n}.png" for n in ("approved", "received", "mask"))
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

        for case, pixels, tolerance, mask_pixels, expected in CASES:
            write_png(received, len(pixels), 1, [b"".join(pixels)])
            arguments = [str(tolerance)]
            if mask_pixels:
                write_png(mask, len(mask_pixels), 1, [b"".join(mask_pixels)])
                arguments.append(mask)
            failures += check(case, expected, *arguments)
        received.write_bytes(b"not a PNG")
        failures += check("unreadable", 2)
        write_png(received, 2, 1, [RED + RED])
        mask.write_bytes(b"not a PNG")
        failures += check("unreadable-mask", 2, "0", mask)
        mask.unlink()
        failures += check("missing-mask", 2, "0", mask)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
